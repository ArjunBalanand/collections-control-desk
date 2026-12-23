"""What happens after the call: was the promise kept?

A bank would run this once each morning. In the demo, "Move to the next day" runs it.

There are only three answers for an open promise:
    the money came           -> kept
    the day passed, no money -> broken, and the policy gate then sends the case to a person
    anything else            -> still open, so look again tomorrow

No AI is used. Whether money arrived is a fact, not an opinion.
"""

from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from .bank_policy import BankPolicy
from .facts import CaseFacts, gather
from .systems.audit import AuditStore
from .systems.collections import CollectionsSystem, Promise
from .systems.loans import LoanSystem
from .systems.outage import SystemDown


def new_status(promise: Promise, still_owed: int, facts: CaseFacts) -> str:
    """The rule itself. It only looks at facts, so it can be tested without a bank."""
    if still_owed == 0:
        return "kept"
    if facts.now.date() <= promise.pay_by:
        return "open"  # they have until the end of the promised day
    if facts.unmatched_amount or facts.open_ticket == "payment match":
        return "open"  # money may have arrived, so do not call them a promise breaker yet
    return "broken"


def check(session: Session, case_id: str, policy: BankPolicy) -> str | None:
    """Look at one case. Returns the new status, or None if nothing changed."""
    collections = CollectionsSystem(session)
    promise = collections.open_promise(case_id)
    if promise is None:
        return None
    facts = gather(session, case_id, policy)
    # Only the instalments that the promise was about. Next month's does not make it broken.
    still_owed = LoanSystem(session).amount_due(facts.loan_id, up_to=promise.covers_up_to)
    status = new_status(promise, still_owed, facts)
    if status == "open":
        return None
    promise.status = status
    AuditStore(session).add(
        facts.now,
        f"promise {status}",
        case_id,
        summary=f"Promised ₹{promise.amount:,} by {promise.pay_by:%d %b}. "
        + ("The money came" if status == "kept" else f"₹{still_owed:,} is still unpaid"),
    )
    session.flush()
    return status


def run(session: Session, policy: BankPolicy) -> None:
    """The morning job. Running it twice changes nothing the second time."""
    for case in CollectionsSystem(session).cases():
        try:
            check(session, case.id, policy)
        except SystemDown:
            # We cannot see whether they paid, so we decide nothing. The next run looks again.
            continue


def covers_up_to(now: datetime, policy: BankPolicy):
    """A promise is about everything due by this day. It matches what the gate counts as due."""
    return now.date() + timedelta(days=policy.remind_days_before_due)
