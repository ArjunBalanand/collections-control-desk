"""Step 1, gather facts: read every system once and put the answers on one sheet."""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from sqlalchemy.orm import Session

from .bank_policy import BankPolicy
from .calls import CallStore
from .systems.collections import CollectionsSystem
from .systems.consent import ConsentRegistry
from .systems.crm import Crm
from .systems.grievance import GrievanceDesk
from .systems.loans import LoanSystem
from .systems.outage import SystemDown
from .systems.payments import PaymentsHub
from .systems.settings import DeskSettings


@dataclass(frozen=True)
class CaseFacts:
    """Everything the policy gate is allowed to know. It never reads a system itself."""

    case_id: str
    loan_id: str
    customer_name: str
    language: str
    product: str
    now: datetime
    calling_paused: bool
    amount_due: int
    due_date: date | None
    days_late: int  # negative means the due date has not arrived
    unmatched_amount: int
    unmatched_payments: tuple[str, ...]  # their references
    open_ticket: str | None
    waiting_for_person: str | None  # the reason, when an agent has handed the case over
    care_flag: str | None
    voice_allowed: bool | None  # None means the registry has no record
    attempts_today: int
    attempts_this_week: int
    promise_pay_by: date | None
    remind_on: date | None  # None means no reminder call is waiting to be made
    broke_promise: bool


@dataclass(frozen=True)
class Shown:
    """The few facts that staff see on every page. None means the system that knows is down.

    This is only for showing. The policy gate never sees it, so it can never lead to a call.
    """

    customer_name: str | None = None
    language: str | None = None
    product: str | None = None
    loan_id: str | None = None
    amount_due: int | None = None
    days_late: int | None = None


class MissingRecord(Exception):
    """A bank system has no record for a case, so the desk cannot judge it."""


def gather(session: Session, case_id: str, policy: BankPolicy) -> CaseFacts:
    # Open the adapters we use more than once.
    settings = DeskSettings(session)
    collections = CollectionsSystem(session)
    loans = LoanSystem(session)
    # Ask for the time once. If each rule asked separately, two rules could see different times.
    now = settings.now()
    today = now.date()
    start_of_today = datetime.combine(today, time.min)

    # Follow the chain: case -> loan -> customer. If a link is missing, stop with an error.
    # A guess here could mean calling the wrong person.
    case = collections.get(case_id)
    if case is None:
        raise MissingRecord(f"no case {case_id}")
    loan = loans.get(case.loan_id)
    if loan is None:
        raise MissingRecord(f"no loan {case.loan_id}")
    customer = Crm(session).get(loan.customer_id)
    if customer is None:
        raise MissingRecord(f"no customer {loan.customer_id}")

    # Now collect the money facts.
    due_date = loans.oldest_unpaid_date(loan.id)
    # Include an instalment due in the next few days, so that reminders are possible.
    reminder_window = today + timedelta(days=policy.remind_days_before_due)
    # Look for unmatched money from a week before the due date, in case the customer paid early.
    since = datetime.combine((due_date or today) - timedelta(days=7), time.min)
    unmatched = PaymentsHub(session).unmatched_from(customer.phone, since)
    # Collect what staff are already doing for this customer.
    ticket = GrievanceDesk(session).open_ticket(loan.id)
    promise = collections.open_promise(case_id)
    # One reminder per promise. Any call since that day was the reminder, even if it was cut short.
    remind_on = promise.remind_on if promise else None
    if remind_on and collections.attempts_between(
        case_id, datetime.combine(remind_on, time.min), now
    ):
        remind_on = None

    # Fill in the sheet. From here on, no code needs to look at a bank system to judge the case.
    return CaseFacts(
        case_id=case.id,
        loan_id=loan.id,
        customer_name=customer.name,
        language=customer.language,
        product=loan.product,
        now=now,
        calling_paused=settings.calling_paused,
        amount_due=loans.amount_due(loan.id, up_to=reminder_window),
        due_date=due_date,
        # Subtracting two dates gives a gap in time, and .days turns it into a whole number.
        days_late=(today - due_date).days if due_date else 0,
        unmatched_amount=sum(payment.amount for payment in unmatched),
        unmatched_payments=tuple(payment.id for payment in unmatched),
        open_ticket=ticket.kind if ticket else None,
        waiting_for_person=CallStore(session).waiting_for_person(case_id),
        care_flag=customer.care_flag,
        voice_allowed=ConsentRegistry(session).voice_allowed(customer.id),
        attempts_today=collections.attempts_between(case_id, start_of_today, now),
        # Six days back plus today makes seven days.
        attempts_this_week=collections.attempts_between(
            case_id, start_of_today - timedelta(days=6), now
        ),
        promise_pay_by=promise.pay_by if promise else None,
        remind_on=remind_on,
        broke_promise=collections.has_broken_promise(case_id, today),
    )


def still_known(session: Session, case_id: str, policy: BankPolicy) -> Shown:
    """Used when gather failed because a bank system is down. Reads what the others still know.

    If the loan system is down, the name is missing too, because the loan leads to the customer.
    """
    today = DeskSettings(session).now().date()
    case = CollectionsSystem(session).get(case_id)
    try:
        loans = LoanSystem(session)
    except SystemDown:
        return Shown()
    loan = loans.get(case.loan_id) if case else None
    if loan is None:
        return Shown()
    due_date = loans.oldest_unpaid_date(loan.id)
    try:
        customer = Crm(session).get(loan.customer_id)
    except SystemDown:
        customer = None
    return Shown(
        customer_name=customer.name if customer else None,
        language=customer.language if customer else None,
        product=loan.product,
        loan_id=loan.id,
        amount_due=loans.amount_due(
            loan.id, up_to=today + timedelta(days=policy.remind_days_before_due)
        ),
        days_late=(today - due_date).days if due_date else 0,
    )
