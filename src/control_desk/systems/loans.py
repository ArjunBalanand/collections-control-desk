"""Loan system: what is owed and since when."""

from datetime import date

from sqlalchemy import ForeignKey, func, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from ..db import Base


class Loan(Base):
    __tablename__ = "loans_loan"
    id: Mapped[str] = mapped_column(primary_key=True)
    customer_id: Mapped[str]
    product: Mapped[str]


class Instalment(Base):
    __tablename__ = "loans_instalment"
    id: Mapped[int] = mapped_column(primary_key=True)
    loan_id: Mapped[str] = mapped_column(ForeignKey("loans_loan.id"))
    due_date: Mapped[date]
    amount: Mapped[int]  # whole rupees
    paid: Mapped[int] = mapped_column(default=0)


class LoanSystem:
    def __init__(self, session: Session):
        self.session = session

    def get(self, loan_id: str) -> Loan | None:
        return self.session.get(Loan, loan_id)

    def amount_due(self, loan_id: str, up_to: date) -> int:
        """Unpaid rupees on every instalment due on or before a date."""
        unpaid = func.coalesce(func.sum(Instalment.amount - Instalment.paid), 0)
        query = select(unpaid).where(Instalment.loan_id == loan_id, Instalment.due_date <= up_to)
        return int(self.session.scalar(query))

    def oldest_unpaid_date(self, loan_id: str) -> date | None:
        query = select(func.min(Instalment.due_date)).where(
            Instalment.loan_id == loan_id, Instalment.paid < Instalment.amount
        )
        return self.session.scalar(query)
