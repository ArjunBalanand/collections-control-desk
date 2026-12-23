"""Grievance desk: disputes, complaints and hardship cases that a person is handling."""

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Mapped, Session, mapped_column

from ..db import Base


class Ticket(Base):
    __tablename__ = "grievance_ticket"
    id: Mapped[str] = mapped_column(primary_key=True)
    loan_id: Mapped[str]
    kind: Mapped[str]  # dispute, complaint or hardship
    opened_at: Mapped[datetime]
    closed: Mapped[bool] = mapped_column(default=False)


class GrievanceDesk:
    def __init__(self, session: Session):
        self.session = session

    def open_ticket(self, loan_id: str) -> Ticket | None:
        query = select(Ticket).where(Ticket.loan_id == loan_id, Ticket.closed.is_(False))
        return self.session.scalars(query.order_by(Ticket.opened_at)).first()
