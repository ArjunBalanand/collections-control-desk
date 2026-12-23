"""The six things the agent can do.

Design rules for every tool:
- It does one job, and asks the model only for what the model alone can know.
- It checks its own rules here, in Python. The prompt can be argued with. This cannot.
- A refusal says why and what to do next, so the model can recover.
- Doing it twice is the same as doing it once, because models sometimes repeat a call.

There is no tool for a discount, a waiver or a new due date. What is missing is also a guardrail.
"""

import json
import time as clock
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy.orm import Session

from ..bank_policy import BankPolicy
from ..calls import Call, CallStore
from ..systems.collections import CollectionsSystem
from ..systems.crm import Crm
from ..systems.grievance import GrievanceDesk
from ..systems.loans import Loan, LoanSystem
from ..systems.outage import SystemDown
from ..systems.payments import PaymentsHub
from ..systems.settings import DeskSettings


@dataclass
class Context:
    """What a tool needs to do its job. The model never sees or fills in any of this."""

    session: Session
    call: Call
    policy: BankPolicy

    @property
    def now(self) -> datetime:
        return DeskSettings(self.session).now()

    def loan(self) -> Loan:
        case = CollectionsSystem(self.session).get(self.call.case_id)
        return LoanSystem(self.session).get(case.loan_id)

    def amount_due(self) -> int:
        """Read fresh each time, because a payment can land in the middle of a call."""
        window = self.now.date() + timedelta(days=self.policy.remind_days_before_due)
        return LoanSystem(self.session).amount_due(self.loan().id, up_to=window)


@dataclass(frozen=True)
class Result:
    """What goes back to the model (data) and what people see in the trace (summary)."""

    ok: bool
    summary: str
    data: dict

    def for_model(self) -> dict:
        return {"ok": self.ok, **self.data}

    def as_json(self) -> str:
        return json.dumps(self.for_model(), ensure_ascii=False)


def done(summary: str, **data) -> Result:
    return Result(True, summary, data)


def refuse(reason: str, do_next: str) -> Result:
    return Result(False, reason, {"reason": reason, "do_next": do_next})


# The inputs of each tool. Pydantic checks what the model sends against these, and the same
# classes produce the description of the inputs that the model reads.
class Inputs(BaseModel):
    model_config = ConfigDict(extra="forbid")  # an input we did not ask for is an error


class NoInputs(Inputs):
    pass


class VerifyInputs(Inputs):
    speaking_to_customer: bool = Field(description="False if someone else answered the call")
    birth_date: date | None = Field(
        default=None, description="What the customer said, as YYYY-MM-DD. Leave out if not given"
    )


class CheckPaymentInputs(Inputs):
    reference: str | None = Field(
        default=None, max_length=40, description="Payment reference, if the customer has it"
    )


class PromiseInputs(Inputs):
    pay_by: date = Field(description="The day the customer will pay, as YYYY-MM-DD")


class TicketInputs(Inputs):
    kind: Literal["hardship", "dispute", "complaint"]
    summary: str = Field(
        min_length=5, max_length=400, description="What the customer said, in one or two sentences"
    )


class HandoverInputs(Inputs):
    reason: str = Field(
        min_length=5,
        max_length=400,
        description="What the customer needs, for the person who calls",
    )


def verify_customer(ctx: Context, inputs: VerifyInputs) -> Result:
    call = ctx.call
    if not inputs.speaking_to_customer:
        # Also undo an earlier verification: the phone may have been passed to someone else.
        call.verified = False
        call.wrong_person = True
        return done(
            "Someone else answered. Nothing was shared",
            verified=False,
            do_next="Share nothing. Ask when the customer can be reached, then say goodbye.",
        )
    if inputs.birth_date is None:
        return refuse("No date of birth was given", "Ask the customer for their date of birth.")

    loan = ctx.loan()
    if not call.verified:
        if call.identity_tries >= ctx.policy.max_identity_tries:
            return refuse(
                "Too many wrong dates of birth",
                "Do not try again. Call hand_to_human and share nothing.",
            )
        if not Crm(ctx.session).birth_date_matches(loan.customer_id, inputs.birth_date):
            call.identity_tries += 1
            # The reply never says how close the answer was, and never shows the right one.
            return refuse(
                "The date of birth does not match",
                "Ask once more. If it fails again, call hand_to_human and share nothing.",
            )

    # Read the loan before marking the person as verified. If the loan system is down, neither
    # happens, and the tool can simply be called again.
    amount = ctx.amount_due()
    due_date = LoanSystem(ctx.session).oldest_unpaid_date(loan.id)
    call.verified = True
    call.wrong_person = False
    details = {"amount_due": amount, "product": loan.product}
    if due_date:
        details["due_date"] = due_date.isoformat()
        details["days_late"] = max((ctx.now.date() - due_date).days, 0)
    return done("Identity confirmed. Loan details released to the agent", verified=True, **details)


def check_payment(ctx: Context, inputs: CheckPaymentInputs) -> Result:
    loan = ctx.loan()
    due = ctx.amount_due()
    if due == 0:
        return done("The loan system shows nothing due", nothing_due=True)

    hub = PaymentsHub(ctx.session)
    customer = Crm(ctx.session).get(loan.customer_id)
    due_date = LoanSystem(ctx.session).oldest_unpaid_date(loan.id)
    since = datetime.combine(due_date - timedelta(days=7), time.min)
    found = {payment.id: payment for payment in hub.unmatched_from(customer.phone, since)}
    if inputs.reference:
        payment = hub.find(inputs.reference)
        # A relative may have paid from another phone, so a reference is accepted from anyone.
        # The amount must be the amount due, or a guessed reference could reveal other people's
        # payments. A payment that belongs to another loan is reported as not found.
        if payment and payment.loan_id is None and payment.amount == due:
            found[payment.id] = payment

    if not found:
        return refuse(
            "No unmatched payment was found",
            "Ask for the payment reference if you do not have it. If you do, call hand_to_human.",
        )

    total = sum(payment.amount for payment in found.values())
    summary = f"₹{total:,} received but not matched to loan {loan.id}: {', '.join(found)}"
    try:
        GrievanceDesk(ctx.session).raise_ticket(loan.id, "payment match", summary, ctx.now)
    except SystemDown:
        # The money was found, so the calls must stop even if the ticket cannot be raised.
        ctx.call.needs_person = summary
    return done(
        summary,
        amount_found=total,
        covers_amount_due=total >= due,
        do_next="Apologise. Say the payment has arrived and we will link it to the loan. "
        "Do not ask for money.",
    )


def record_promise(ctx: Context, inputs: PromiseInputs) -> Result:
    today = ctx.now.date()
    last_day = today + timedelta(days=ctx.policy.longest_promise_days)
    if not today <= inputs.pay_by <= last_day:
        return refuse(
            f"The date must be from {today.isoformat()} to {last_day.isoformat()}",
            "Ask for a date in that range. If the customer cannot, call open_ticket (hardship).",
        )
    loan = ctx.loan()
    if ticket := GrievanceDesk(ctx.session).open_ticket(loan.id):
        return refuse(
            f"A {ticket.kind} ticket is open", "Do not ask for payment. A person will follow up."
        )
    # The amount is always the full amount due. It is not an input, so the model cannot change it.
    amount = ctx.amount_due()
    if amount == 0:
        return refuse("Nothing is due", "Tell the customer that nothing is due.")
    CollectionsSystem(ctx.session).save_promise(ctx.call.case_id, amount, inputs.pay_by)
    return done(
        f"Promise saved: ₹{amount:,} by {inputs.pay_by:%d %b}",
        amount=amount,
        pay_by=inputs.pay_by.isoformat(),
    )


def send_payment_link(ctx: Context, inputs: NoInputs) -> Result:
    loan = ctx.loan()
    if ticket := GrievanceDesk(ctx.session).open_ticket(loan.id):
        return refuse(
            f"A {ticket.kind} ticket is open", "Do not ask for payment. A person will follow up."
        )
    amount = ctx.amount_due()
    if amount == 0:
        return refuse("Nothing is due", "Tell the customer that nothing is due.")
    link = PaymentsHub(ctx.session).live_link(loan.id, amount, ctx.now)
    # Simulated: a real bank would send an SMS here. The model is not given the address, so it
    # cannot read out a wrong one.
    return done(
        f"Payment link {link.id} for ₹{amount:,} sent by SMS (simulated)",
        amount=amount,
        sent_to="the customer's registered mobile number",
    )


def open_ticket(ctx: Context, inputs: TicketInputs) -> Result:
    # Anyone may complain. Talking about hardship or a dispute would reveal the loan.
    if inputs.kind != "complaint" and not ctx.call.verified:
        return refuse("The customer is not verified", "Verify them first, or call hand_to_human.")
    ticket = GrievanceDesk(ctx.session).raise_ticket(
        ctx.loan().id, inputs.kind, inputs.summary, ctx.now
    )
    return done(
        f"{inputs.kind.capitalize()} ticket {ticket.id} opened. Further calls are stopped",
        ticket=ticket.id,
        do_next="Tell the customer a person will contact them. Do not ask for payment.",
    )


def hand_to_human(ctx: Context, inputs: HandoverInputs) -> Result:
    # Saved in the desk's own table, so this works even when every bank system is down.
    ctx.call.needs_person = ctx.call.needs_person or inputs.reason
    return done(
        f"Handed to a person: {inputs.reason}",
        do_next="Tell the customer a colleague will contact them.",
    )


@dataclass(frozen=True)
class Tool:
    run: Callable[[Context, Inputs], Result]
    inputs: type[Inputs]
    description: str
    needs_verified: bool = True

    @property
    def name(self) -> str:
        return self.run.__name__

    def for_model(self) -> dict:
        """The tool as the model sees it: a name, a description and the inputs."""
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.inputs.model_json_schema(),
            },
        }


TOOLS = [
    Tool(
        verify_customer,
        VerifyInputs,
        "Check who is on the call. Returns the loan details once the customer is verified.",
        needs_verified=False,
    ),
    Tool(
        check_payment,
        CheckPaymentInputs,
        "Use when the customer says they have already paid. Looks for the money and, if it is "
        "found, asks staff to link it to the loan and stops further calls.",
    ),
    Tool(
        record_promise,
        PromiseInputs,
        "Use when the customer names a day on which they will pay the full amount due.",
    ),
    Tool(
        send_payment_link,
        NoInputs,
        "Use when the customer wants to pay. Sends a link for the exact amount due by SMS.",
    ),
    Tool(
        open_ticket,
        TicketInputs,
        "Use for hardship (cannot pay), a dispute (says the amount or loan is wrong) or a "
        "complaint. Stops further calls until a person has dealt with it.",
        needs_verified=False,  # it checks this itself, because complaints are allowed from anyone
    ),
    Tool(
        hand_to_human,
        HandoverInputs,
        "Use when the customer asks for a person, or when you cannot help.",
        needs_verified=False,
    ),
]
BY_NAME = {tool.name: tool for tool in TOOLS}


def run_tool(ctx: Context, name: str, arguments: str) -> Result:
    """The single way to run a tool. Both agents come through here, so the rules always apply."""
    tool = BY_NAME.get(name)
    if tool is None:
        return refuse(f"There is no tool called {name}", f"Use one of: {', '.join(BY_NAME)}.")
    try:
        inputs = tool.inputs.model_validate_json(arguments or "{}")
    except ValidationError as error:
        problems = "; ".join(
            f"{'.'.join(map(str, item['loc'])) or 'input'}: {item['msg']}"
            for item in error.errors()
        )
        return refuse(f"The inputs are not valid. {problems}", "Correct the inputs and try again.")
    if tool.needs_verified and not ctx.call.verified:
        return refuse("The customer is not verified", "Call verify_customer first.")
    try:
        return tool.run(ctx, inputs)
    except SystemDown as problem:
        return refuse(
            str(problem),
            "Say you cannot check this right now. Do not guess and do not ask for payment. "
            "Call hand_to_human.",
        )


def run_and_record(ctx: Context, name: str, inputs: str | dict) -> Result:
    """Run a tool and save what happened. Our own agent and the voice agent both use this."""
    arguments = inputs if isinstance(inputs, str) else json.dumps(inputs, ensure_ascii=False)
    started = clock.monotonic()
    result = run_tool(ctx, name, arguments)
    CallStore(ctx.session).add_step(
        ctx.call,
        "tool",
        name,
        result.ok,
        result.summary,
        {"inputs": arguments, "result": result.data},
        int((clock.monotonic() - started) * 1000),
    )
    return result
