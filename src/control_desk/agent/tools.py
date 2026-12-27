"""The six things the agent can do.

Design rules for every tool:
- It does one job, and asks the model only for what the model alone can know.
- It checks its own rules here, in Python. The prompt can be argued with. This cannot.
- A refusal says why and what to do next, so the model can recover.
- Doing it twice is the same as doing it once, because models sometimes repeat a call.

There is no tool for a discount, a waiver or a new due date. What is missing is also a guardrail.
"""

import json
import re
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
        """What the model reads: "ok" first, then every box in data."""
        message = {"ok": self.ok}
        for key, value in self.data.items():
            message[key] = value
        return message

    def as_json(self) -> str:
        # JSON is the text format the model reads. ensure_ascii=False keeps ₹ and Hindi readable.
        return json.dumps(self.for_model(), ensure_ascii=False)


def done(summary: str, **data) -> Result:
    """A tool succeeded.

    **data collects any named values passed in, for example done("...", verified=True) gives
    data = {"verified": True}. Those values go back to the model.
    """
    return Result(True, summary, data)


def refuse(reason: str, do_next: str) -> Result:
    """A tool said no. It always says why, and what the model should do next."""
    return Result(False, reason, {"reason": reason, "do_next": do_next})


# What to say after a case goes to a person. No tool arranges a time, so even "soon" is a guess.
# We give the sentence to say. Before, we said what not to say, and the agent still said "soon".
# The kind words come first, because the sentence alone sounded cold in a real call.
COLLEAGUE_WILL_CONTACT = (
    "First, say something short and kind about what they told you. Then say, in the customer's "
    "language: 'A colleague will contact you. I do not know the exact time.' Say nothing else about "
    "when."
)


# A full date in a year when an adult was born, such as 03-03-1983, 1983-03-03 or 3 March 1983.
# Dates that matter in a note, such as when they paid, are recent, so they stay.
BIRTH_YEAR = r"(?:19\d\d|200\d)"
BIRTH_DATE = re.compile(
    rf"\b{BIRTH_YEAR}[-/.]\d{{1,2}}[-/.]\d{{1,2}}\b"  # 1983-03-03
    rf"|\b\d{{1,2}}[-/. ]\d{{1,2}}[-/. ]{BIRTH_YEAR}\b"  # 03-03-1983
    rf"|\b\d{{1,2}}(?:st|nd|rd|th)? [^\s\d]+ {BIRTH_YEAR}\b"  # 3 March 1983
    rf"|\b[^\s\d]+ \d{{1,2}}(?:st|nd|rd|th)?,? {BIRTH_YEAR}\b"  # March 3, 1983
)


def without_birth_date(note: str) -> str:
    """Staff do not need it. The model was told to leave it out of notes, and still wrote it."""
    return BIRTH_DATE.sub("[date removed]", note)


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
        # The colleague can look the customer up, so the note need not carry private details.
        description="What the customer needs, for the person who calls. Leave out the date of birth",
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
            do_next="Share nothing. Ask when the customer can be reached, then say goodbye. Reply in "
            "the language this person is using, not the language of the greeting.",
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
            # Do not rely on the agent to hand over. It might forget, and the customer would
            # simply be called again. This puts the case on the human desk at once.
            if call.identity_tries >= ctx.policy.max_identity_tries:
                call.needs_person = f"{call.identity_tries} wrong dates of birth. Check who this is, and read the call"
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
        days_late = (ctx.now.date() - due_date).days
        # Say "not due yet" outright. Given only "0 days late", the model told a customer whose
        # payment was due in two days that it "was due".
        if days_late < 0:
            details["not_due_yet"] = True
            details["due_in_days"] = -days_late
            details["do_next"] = (
                "The payment is not due yet, so this is a friendly reminder. Say when it will be "
                "due. Never say or suggest that they are late."
            )
        else:
            details["days_late"] = days_late
    # With a promise still open, the gate only allows a call that is the arranged reminder.
    promise = CollectionsSystem(ctx.session).open_promise(call.case_id)
    if promise is not None:
        details["promised_to_pay_by"] = promise.pay_by.isoformat()
        details["do_next"] = (
            "This is the reminder call. Remind them of the amount and the day they chose, and ask "
            "if anything has changed. Do not ask them to pay sooner."
        )
    # They may have told us about a problem before the check. This comes last, because it matters more
    # than anything above.
    unfinished = CallStore(ctx.session).unfinished_ticket(call)
    if unfinished:
        details["do_next"] = (
            f"They already told you about a {unfinished}, and it is not recorded yet. Call open_ticket "
            "now, before you say anything else. Do not ask for payment."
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
    # Count the failed payment searches so far in this call.
    misses = 0
    for step in CallStore(ctx.session).steps(ctx.call):
        if step.name == "check_payment" and not step.ok:
            misses = misses + 1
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
            "The search is not finished, so do not say the payment is missing or not in our records. "
            "Say you need a few details to find it. Ask how much they paid and on which day, then "
            "call check_payment again with both. Do not ask for a reference yet.",
        )
    if inputs.paid_on and inputs.paid_on > today:
        return refuse("That day has not come yet", "Ask again on which day they paid.")
    if inputs.reference is not None and len(plain(inputs.reference)) < 4:
        return refuse("The reference is too short", "Ask for the last four digits.")

    # Which days to search. Without a day, from a week before the due date until today.
    # With a day, that day and one day either side (payment_day_slack).
    last_day = today
    if inputs.paid_on:
        slack = timedelta(days=ctx.policy.payment_day_slack)
        first_day = inputs.paid_on - slack
        last_day = inputs.paid_on + slack

    # Which amount to search for. Without an amount, the amount due.
    if inputs.amount is not None:
        amount = inputs.amount
    else:
        amount = due

    fitting = hub.unmatched_fitting(amount, first_day, last_day, inputs.reference)
    # Exactly one payment fits: that is a find. None, or several, is not.
    if len(fitting) == 1:
        if inputs.reference:
            clue = "the reference"
        else:
            clue = "the amount and day"
        return _payment_found(ctx, fitting, due, clue, sure=False)

    # 3. None fit, or several do. The model hears the same thing both times, because "several"
    # would tell the customer something about other people's payments.
    if inputs.reference is None:
        return refuse(
            "We could not confirm a payment from those details",
            "Say only that you could not confirm it yet, and not how many were found. Repeat the "
            "amount and the day back to them. If they have already said they have no reference, do "
            "not ask for one: call hand_to_human. Otherwise ask for the last four digits of the "
            "reference, which their payment app shows. If they do not have it, call hand_to_human.",
        )
    return refuse(
        "We could not confirm a payment from those details",
        "Say only that you could not confirm it, and not how many were found. Repeat the digits "
        "back to them. If they are right, call hand_to_human, so that a person "
        "can look for it.",
    )


def _payment_found(
    ctx: Context, payments: list[Payment], due: int, clue: str, sure: bool
) -> Result:
    """Ask staff to link the money, which also stops calls. The desk never links it by itself."""
    loan = ctx.loan()
    # Add up the money found, and list the payment references.
    total = 0
    references = []
    for payment in payments:
        total = total + payment.amount
        references.append(payment.id)

    # Staff see the reference and how we found it. The model is given neither.
    summary = (
        f"₹{total:,} received but not matched to loan {loan.id}: "
        f"{', '.join(references)}. Found by {clue}"
    )
    try:
        # The ticket is saved in the same moment as this result, so a dropped call cannot lose it.
        ticket = GrievanceDesk(ctx.session).raise_ticket(
            loan.id, "payment match", summary, ctx.now, references
        )
        action = f"Ticket {ticket.id} opened, and further calls are stopped"
    except SystemDown:
        # The money was found, so the calls must stop even if the ticket cannot be raised.
        ctx.call.needs_person = summary
        action = "No ticket could be opened, so a person will follow up. Further calls are stopped"
    # Found by their own phone number, we are sure. Found by details they gave, a person confirms.
    if sure:
        say = "Say the payment has arrived and we will link it to the loan."
    else:
        say = (
            "Say we found a payment that fits, and our team will confirm it is theirs and link it."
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
    # With a dispute, complaint or hardship ticket open, nobody asks this customer for money.
    ticket = GrievanceDesk(ctx.session).open_ticket(loan.id)
    if ticket is not None:
        return refuse(
            f"A {ticket.kind} ticket is open", "Do not ask for payment. A person will follow up."
        )
    # Once a colleague has the case, the colleague agrees the date. Without this, the agent handed over
    # a customer who could pay only part, and then recorded a promise for the full amount.
    if "hand_to_human" in CallStore(ctx.session).tools_done(ctx.call):
        return refuse(
            "This case is already with a person",
            "No promise is recorded. Do not agree to a day or an amount. Say that the colleague who "
            "contacts them will agree this with them.",
        )
    # The amount is always the full amount due. It is not an input, so the model cannot change it.
    amount = ctx.amount_due()
    if amount == 0:
        return refuse("Nothing is due", "Tell the customer that nothing is due.")

    today = ctx.now.date()
    pay_by = inputs.pay_by
    policy = ctx.policy
    if pay_by < today:
        return refuse(f"{pay_by.isoformat()} has passed", "Ask again which day they mean.")

    # This limit comes first. Otherwise the agent asks for a sooner day, offers to accept the
    # customer's own day if there is none, and only then finds out that it may not.
    due_date = LoanSystem(ctx.session).oldest_unpaid_date(loan.id)
    last_day = due_date + timedelta(days=policy.hand_over_after_days_late)
    if pay_by > last_day:
        return refuse(
            f"By {pay_by:%d %b} the loan would be over {policy.hand_over_after_days_late} days late",
            "Do not agree to that day or suggest another. Call hand_to_human, so that a person can "
            "decide. Then tell the customer that you cannot agree to that day yourself.",
        )

    far_off = pay_by > today + timedelta(days=policy.ask_sooner_after_days)
    if far_off and not _asked_for_sooner(ctx):
        return refuse(
            f"{pay_by:%d %b} is more than {policy.ask_sooner_after_days} days away",
            "Say kindly that it is better to pay sooner, and ask once if an earlier day is "
            "possible. If it is not, accept that and call record_promise again with their day.",
        )

    # A far-off promise gets a reminder call a couple of days before the day. A near one does not.
    if far_off:
        remind_on = pay_by - timedelta(days=policy.remind_days_before_promise)
    else:
        remind_on = None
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
    else:
        data["do_next"] = (
            "Thank them and repeat the day. No reminder call is arranged, so do not offer one."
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
    # With a dispute, complaint or hardship ticket open, nobody asks this customer for money.
    ticket = GrievanceDesk(ctx.session).open_ticket(loan.id)
    if ticket is not None:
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
        return refuse(
            "The customer is not verified",
            "Nothing has been noted yet, so do not say that it has. Say you are sorry, and that you "
            "need to check who they are before you can help. Verify them, then call open_ticket "
            "again. If they cannot be verified, call hand_to_human.",
        )
    ticket = GrievanceDesk(ctx.session).raise_ticket(
        ctx.loan().id, inputs.kind, without_birth_date(inputs.summary), ctx.now
    )
    do_next = f"{COLLEAGUE_WILL_CONTACT} Do not ask for payment."
    if inputs.kind == "dispute":
        # The money is still due, and other parts of the bank may still ask for it.
        do_next += (
            " Say you cannot explain the amount yourself. Do not call it an investigation, and do "
            "not promise that nobody will ask for payment."
        )
    return done(
        f"{inputs.kind.capitalize()} ticket {ticket.id} opened. Further calls are stopped",
        ticket=ticket.id,
        do_next=do_next,
    )


def hand_to_human(ctx: Context, inputs: HandoverInputs) -> Result:
    # Saved in the desk's own table, so this works even when every bank system is down.
    # If the case is already marked for a person, keep the first reason.
    reason = without_birth_date(inputs.reason)
    if not ctx.call.needs_person:
        ctx.call.needs_person = reason
    return done(
        f"Handed to a person: {reason}",
        do_next=COLLEAGUE_WILL_CONTACT,
    )


@dataclass(frozen=True)
class Tool:
    """One tool, as listed in TOOLS below."""

    # The function that does the work, such as verify_customer. It takes a Context and the
    # inputs, and gives back a Result.
    run: Callable[[Context, Inputs], Result]
    # The class that says which inputs the tool accepts, such as VerifyInputs.
    inputs: type[Inputs]
    # What the model reads to decide when to use the tool.
    description: str
    # Most tools may only be used once the customer has been verified.
    needs_verified: bool = True

    @property
    def name(self) -> str:
        # The tool's name is its function's name, so verify_customer is called "verify_customer".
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
        "Use when the customer names a day on which they will pay the full amount due. Not for a part "
        "payment. If they can only pay part, or want to split it, call hand_to_human instead.",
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
        "Use when the customer asks for a person, or when you cannot help. This works before the "
        "customer is verified. If they ask for a person, use it at once. Do not ask for their date of "
        "birth first. Also use it as soon as the customer says they can only pay part of the amount, "
        "or wants to split it.",
        needs_verified=False,
    ),
]
# A dictionary from each tool's name to the tool, so run_tool can find one by its name.
# For example, BY_NAME["check_payment"] is the check_payment tool.
BY_NAME = {}
for tool in TOOLS:
    BY_NAME[tool.name] = tool


def run_tool(ctx: Context, name: str, arguments: str) -> Result:
    """The single way to run a tool. Both agents come through here, so the rules always apply.

    It makes four checks, in order, and refuses at the first one that fails:
    1. Does a tool with this name exist?
    2. Are the inputs valid?
    3. If the tool needs it, is the customer verified?
    4. Is every bank system the tool needs working?
    """
    # 1. Does the tool exist? .get gives None, instead of an error, when the name is not there.
    tool = BY_NAME.get(name)
    if tool is None:
        all_names = ", ".join(BY_NAME.keys())
        return refuse(f"There is no tool called {name}", f"Use one of: {all_names}.")

    # 2. Are the inputs valid? The model sends them as JSON text. Pydantic reads that text into
    # the tool's inputs class, and raises ValidationError if anything is wrong or extra.
    if not arguments:
        arguments = "{}"  # no inputs at all is the same as an empty set of inputs
    try:
        inputs = tool.inputs.model_validate_json(arguments)
    except ValidationError as error:
        # Turn each problem into one short line, such as "birth_date: Input should be a date".
        problems = []
        for item in error.errors():
            # item["loc"] says where the problem is, such as ("birth_date",). Join its parts.
            parts = []
            for part in item["loc"]:
                parts.append(str(part))
            place = ".".join(parts)
            if place == "":
                place = "input"
            problems.append(f"{place}: {item['msg']}")
        all_problems = "; ".join(problems)
        return refuse(
            f"The inputs are not valid. {all_problems}", "Correct the inputs and try again."
        )

    # 3. Is the customer verified, if this tool needs it?
    if tool.needs_verified and not ctx.call.verified:
        return refuse("The customer is not verified", "Call verify_customer first.")
    # 4. Run the tool. If a bank system it needs is down, refuse instead of guessing.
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
    # Our agent sends the inputs as JSON text. The voice agent sends a dictionary. Turn a
    # dictionary into JSON text, so run_tool always gets the same kind of thing.
    if isinstance(inputs, str):
        arguments = inputs
    else:
        arguments = json.dumps(inputs, ensure_ascii=False)

    # Note the time, so we can record how long the tool took.
    started = clock.monotonic()
    result = run_tool(ctx, name, arguments)
    seconds = clock.monotonic() - started

    # Record the step for the panel on the call page.
    CallStore(ctx.session).add_step(
        ctx.call,
        kind="tool",
        name=name,
        ok=result.ok,
        summary=result.summary,
        detail={"inputs": arguments, "result": result.data},
        milliseconds=int(seconds * 1000),
    )
    return result
