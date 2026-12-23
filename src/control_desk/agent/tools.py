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
from ..follow_up import covers_up_to
from ..systems.collections import CollectionsSystem
from ..systems.crm import Crm
from ..systems.grievance import GrievanceDesk
from ..systems.loans import Loan, LoanSystem
from ..systems.outage import SystemDown
from ..systems.payments import Payment, PaymentsHub, plain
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
    amount: int | None = Field(
        default=None, gt=0, description="Rupees the customer says they paid. Leave out if not said"
    )
    paid_on: date | None = Field(
        default=None, description="The day they say they paid, as YYYY-MM-DD. Leave out if not said"
    )
    reference: str | None = Field(
        default=None,
        max_length=40,
        description="Last four digits of the payment reference, or all of it. Leave out if not said",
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
    # With a promise still open, the gate only allows a call that is the arranged reminder.
    if promise := CollectionsSystem(ctx.session).open_promise(call.case_id):
        details["promised_to_pay_by"] = promise.pay_by.isoformat()
        details["do_next"] = (
            "This is the reminder call. Remind them of the amount and the day they chose, and ask "
            "if anything has changed. Do not ask them to pay sooner."
        )
    return done("Identity confirmed. Loan details released to the agent", verified=True, **details)


def check_payment(ctx: Context, inputs: CheckPaymentInputs) -> Result:
    """Look for money that has arrived but is not linked to the loan.

    It starts with what the customer need not tell us, and asks for one more thing at a time:
    their phone number, then the amount and day, then the last four digits of the reference.
    """
    loan = ctx.loan()
    due = ctx.amount_due()
    if due == 0:
        return done("The loan system shows nothing due", nothing_due=True)

    # Without a limit, someone could keep guessing until a stranger's payment happened to fit.
    steps = CallStore(ctx.session).steps(ctx.call)
    misses = sum(step.name == "check_payment" and not step.ok for step in steps)
    if misses >= ctx.policy.max_payment_searches:
        return refuse("Too many searches in this call", "Do not search again. Call hand_to_human.")

    hub = PaymentsHub(ctx.session)
    today = ctx.now.date()
    due_date = LoanSystem(ctx.session).oldest_unpaid_date(loan.id)
    first_day = due_date - timedelta(days=7)

    # 1. Their own phone number. This is the strongest sign, and needs no question at all.
    customer = Crm(ctx.session).get(loan.customer_id)
    own = hub.unmatched_from(customer.phone, datetime.combine(first_day, time.min))
    if own:
        return _payment_found(ctx, own, due, "their phone number", sure=True)

    # 2. Someone else may have paid for them. Search on what the customer remembers.
    has_amount_and_day = inputs.amount is not None and inputs.paid_on is not None
    if not has_amount_and_day and inputs.reference is None:
        return refuse(
            "No payment from their own number was found",
            "Ask how much they paid and on which day, then call check_payment again with both. "
            "Do not ask for a reference yet.",
        )
    if inputs.paid_on and inputs.paid_on > today:
        return refuse("That day has not come yet", "Ask again on which day they paid.")
    if inputs.reference is not None and len(plain(inputs.reference)) < 4:
        return refuse("The reference is too short", "Ask for the last four digits.")

    last_day = today
    if inputs.paid_on:
        slack = timedelta(days=ctx.policy.payment_day_slack)
        first_day, last_day = inputs.paid_on - slack, inputs.paid_on + slack
    fitting = hub.unmatched_fitting(inputs.amount or due, first_day, last_day, inputs.reference)
    if len(fitting) == 1:
        clue = "the reference" if inputs.reference else "the amount and day"
        return _payment_found(ctx, fitting, due, clue, sure=False)

    # 3. None fit, or several do. The model hears the same thing both times, because "several"
    # would tell the customer something about other people's payments.
    if inputs.reference is None:
        return refuse(
            "Those details do not point to one payment",
            "Repeat the amount and the day back to them. If both are right, ask for the last four "
            "digits of the reference, which their payment app shows. If they do not have it, call "
            "hand_to_human.",
        )
    return refuse(
        "Those details do not point to one payment",
        "Repeat the digits back to them. If they are right, call hand_to_human, so that a person "
        "can look for it.",
    )


def _payment_found(
    ctx: Context, payments: list[Payment], due: int, clue: str, sure: bool
) -> Result:
    """Ask staff to link the money, which also stops calls. The desk never links it by itself."""
    loan = ctx.loan()
    total = sum(payment.amount for payment in payments)
    # Staff see the reference and how we found it. The model is given neither.
    summary = (
        f"₹{total:,} received but not matched to loan {loan.id}: "
        f"{', '.join(payment.id for payment in payments)}. Found by {clue}"
    )
    try:
        # The ticket is saved in the same moment as this result, so a dropped call cannot lose it.
        ticket = GrievanceDesk(ctx.session).raise_ticket(
            loan.id, "payment match", summary, ctx.now, [payment.id for payment in payments]
        )
        action = f"Ticket {ticket.id} opened, and further calls are stopped"
    except SystemDown:
        # The money was found, so the calls must stop even if the ticket cannot be raised.
        ctx.call.needs_person = summary
        action = "No ticket could be opened, so a person will follow up. Further calls are stopped"
    say = (
        "Say the payment has arrived and we will link it to the loan."
        if sure
        else "Say we found a payment that fits, and our team will confirm it is theirs and link it."
    )
    return done(
        f"{summary}. {action}",
        amount_found=total,
        covers_amount_due=total >= due,
        do_next=f"Apologise. {say} We will not call about it while they check. "
        "Do not ask for money.",
    )


def record_promise(ctx: Context, inputs: PromiseInputs) -> Result:
    """Save the day the customer will pay. A far-off day is allowed, but not without asking.

    More than a week away: ask once for a sooner day, then accept it and arrange a reminder call.
    So late that the loan would leave the early stage: a person decides.
    """
    loan = ctx.loan()
    if ticket := GrievanceDesk(ctx.session).open_ticket(loan.id):
        return refuse(
            f"A {ticket.kind} ticket is open", "Do not ask for payment. A person will follow up."
        )
    # The amount is always the full amount due. It is not an input, so the model cannot change it.
    amount = ctx.amount_due()
    if amount == 0:
        return refuse("Nothing is due", "Tell the customer that nothing is due.")

    today, pay_by, policy = ctx.now.date(), inputs.pay_by, ctx.policy
    if pay_by < today:
        return refuse(f"{pay_by.isoformat()} has passed", "Ask again which day they mean.")

    far_off = pay_by > today + timedelta(days=policy.ask_sooner_after_days)
    if far_off and not _asked_for_sooner(ctx):
        return refuse(
            f"{pay_by:%d %b} is more than {policy.ask_sooner_after_days} days away",
            "Say kindly that it is better to pay sooner, and ask once if an earlier day is "
            "possible. If it is not, accept that and call record_promise again with their day.",
        )
    due_date = LoanSystem(ctx.session).oldest_unpaid_date(loan.id)
    if pay_by > due_date + timedelta(days=policy.hand_over_after_days_late):
        return refuse(
            f"By {pay_by:%d %b} the loan would be over {policy.hand_over_after_days_late} days late",
            "Do not agree to that day. Call hand_to_human, so that a person can decide.",
        )

    remind_on = pay_by - timedelta(days=policy.remind_days_before_promise) if far_off else None
    CollectionsSystem(ctx.session).save_promise(
        ctx.call.case_id, amount, pay_by, covers_up_to(ctx.now, policy), remind_on
    )
    summary = f"Promise saved: ₹{amount:,} by {pay_by:%d %b}"
    data = {"amount": amount, "pay_by": pay_by.isoformat()}
    if remind_on:
        summary += f". Reminder call arranged for {remind_on:%d %b}"
        data["reminder_on"] = remind_on.isoformat()
        data["do_next"] = (
            "Thank them. Say we will call around the reminder day to remind them and to check if "
            "anything has changed. If they ask, the due date itself has not moved."
        )
    return done(summary, **data)


def _asked_for_sooner(ctx: Context) -> bool:
    """True if the agent has spoken since this tool first told it to ask for a sooner day.

    Without this, the model could call the tool twice in a row and never ask the customer.
    """
    spoken = CallStore(ctx.session).lines_spoken(ctx.call)
    if ctx.call.told_to_ask_sooner is None:
        ctx.call.told_to_ask_sooner = spoken
    return spoken > ctx.call.told_to_ask_sooner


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
        "Use as soon as the customer says they have already paid, even with no details. Looks for "
        "the money and, if it is found, asks staff to link it to the loan and stops further calls.",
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
