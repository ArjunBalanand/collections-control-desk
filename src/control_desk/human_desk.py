"""The screen for the human team: every case that needs a person, and what they decided.

The agent can find a payment, but only a person can link it to a loan. Linking money on a wrong
guess is hard to undo, and someone must be answerable for it. So each decision needs a name, and
the name goes in the audit store.
"""

from dataclasses import dataclass

from sqlalchemy.orm import Session

from . import follow_up, worklist
from .bank_policy import BankPolicy
from .calls import CallStore
from .facts import CaseFacts, gather
from .policy_gate import NextStep
from .systems.audit import AuditStore
from .systems.grievance import GrievanceDesk, Ticket
from .systems.loans import LoanSystem
from .systems.payments import Payment, PaymentsHub

MATCH = "payment match"


class NotAllowed(Exception):
    """The decision cannot be saved. The message says why, in words for the person."""


@dataclass(frozen=True)
class Item:
    """One card on the screen."""

    row: worklist.Row
    ticket: Ticket | None
    payments: list[Payment]  # to confirm, if there are any

    @property
    def can_be_closed(self) -> bool:
        """Some reasons are lasting facts, such as a bereavement. There is nothing to close."""
        other_ticket = self.ticket is not None and self.ticket.kind != MATCH
        return other_ticket or self.row.facts.waiting_for_person is not None


def build(session: Session, policy: BankPolicy) -> list[Item]:
    # The policy gate already decides who needs a person. The screen adds one thing, below.
    wanted = (NextStep.HUMAN, NextStep.MATCH_PAYMENT)
    items = []
    for row in worklist.build(session, policy):
        # Paying the loan does not settle a complaint or a job loss. Without this, linking a payment
        # hid the customer's other tickets, after we had told them that a colleague would call.
        still_owed_an_answer = row.decision.next_step is NextStep.NOTHING_DUE and (
            row.facts.open_ticket is not None or row.facts.waiting_for_person is not None
        )
        if row.decision.next_step in wanted or still_owed_an_answer:
            ticket = GrievanceDesk(session).open_ticket(row.facts.loan_id)
            items.append(Item(row, ticket, _payments_to_confirm(session, row.facts, ticket)))
    return items


def _payments_to_confirm(
    session: Session, facts: CaseFacts, ticket: Ticket | None
) -> list[Payment]:
    if ticket and ticket.kind != MATCH:
        return []  # a dispute or hardship comes first
    # Either the agent found them during a call, or they came from the customer's own phone.
    references = ticket.payments if ticket else facts.unmatched_payments
    return PaymentsHub(session).unmatched(references)


def decide(
    session: Session, case_id: str, action: str, by: str, note: str, policy: BankPolicy
) -> None:
    """Carry out what a person decided. If it raises, the caller must undo everything."""
    by, note = by.strip(), note.strip()
    if not by:
        raise NotAllowed("Enter your name, so we know who decided.")
    if action != "confirm" and not note:
        raise NotAllowed("Say what you found or did.")

    # Read everything again now. Someone else may have dealt with it since the page was opened.
    facts = gather(session, case_id, policy)
    ticket = GrievanceDesk(session).open_ticket(facts.loan_id)
    is_match = ticket is not None and ticket.kind == MATCH

    if action == "confirm":
        what = _link(session, facts.loan_id, _payments_to_confirm(session, facts, ticket))
        if ticket:
            ticket.closed = True
    elif action == "not theirs" and is_match:
        # The customer still believes they paid. It stays with a person, so the AI cannot call
        # and ask for the money again.
        ticket.kind = "dispute"
        ticket.summary = f"Says they paid, but the payment we found is not theirs. {note}"
        what = "The payment is not theirs. A person will contact the customer"
    elif action == "done" and (facts.waiting_for_person or (ticket and not is_match)):
        if ticket and not is_match:
            ticket.closed = True
        CallStore(session).person_is_done(case_id)
        what = "Dealt with"
    else:
        raise NotAllowed("Someone has already dealt with this.")

    session.flush()
    summary = f"{what}. Decided by {by}" + (f": {note}" if note else "")
    AuditStore(session).add(facts.now, "human decision", case_id, summary=summary, by=by, note=note)
    if action == "confirm":
        follow_up.check(session, case_id, policy)  # a promise may just have been kept


def _link(session: Session, loan_id: str, payments: list[Payment]) -> str:
    hub = PaymentsHub(session)
    total = sum(payment.amount for payment in payments)
    if not payments or not all(hub.link(payment.id, loan_id) for payment in payments):
        raise NotAllowed("Someone has already linked this payment.")
    left_over = LoanSystem(session).receive(loan_id, total)
    what = f"₹{total:,} linked to loan {loan_id}"
    return f"{what}. ₹{left_over:,} is more than was owed" if left_over else what
