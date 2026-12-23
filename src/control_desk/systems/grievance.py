"""Grievance desk: disputes, complaints and hardship cases that a person is handling."""

from datetime import datetime
from uuid import uuid4

from sqlalchemy import JSON, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from ..db import Base
from .outage import require_up


# One row per issue. While it is open, the desk leaves the customer alone.
class Ticket(Base):
    __tablename__ = "grievance_ticket"
    id: Mapped[str] = mapped_column(primary_key=True)
    loan_id: Mapped[str]
    kind: Mapped[str]  # dispute, complaint, hardship or payment match
    summary: Mapped[str]
    opened_at: Mapped[datetime]
    # For a payment match: the payments that staff should look at.
    payments: Mapped[list] = mapped_column(JSON, default=list)
    closed: Mapped[bool] = mapped_column(default=False)


# The adapter for this system.
class GrievanceDesk:
    def __init__(self, session: Session):
        require_up(session, "Grievance desk")
        self.session = session

    def open_ticket(self, loan_id: str) -> Ticket | None:
        # Closed tickets do not stop calls, so only open ones are fetched.
        query = select(Ticket).where(Ticket.loan_id == loan_id, Ticket.closed.is_(False))
        return self.session.scalars(query.order_by(Ticket.opened_at)).first()

    def raise_ticket(
        self, loan_id: str, kind: str, summary: str, at: datetime, payments: list[str] = ()
    ) -> Ticket:
        """Open a ticket. If one of the same kind is already open, return that one instead."""
        query = select(Ticket).where(
            Ticket.loan_id == loan_id, Ticket.kind == kind, Ticket.closed.is_(False)
        )
        ticket = self.session.scalars(query).first()
        if ticket is None:
            ticket = Ticket(
                id=f"GR-{uuid4().hex[:6].upper()}",
                loan_id=loan_id,
                kind=kind,
                summary=summary,
                opened_at=at,
                payments=list(payments),
            )
            self.session.add(ticket)
            self.session.flush()
        return ticket
