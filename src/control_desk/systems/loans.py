"""Loan system: what is owed and since when."""

from datetime import date

from sqlalchemy import ForeignKey, func, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from ..db import Base
from .outage import require_up


# One row per loan. The loan points at a customer by id. The name and phone live in the CRM.
class Loan(Base):
    __tablename__ = "loans_loan"
    id: Mapped[str] = mapped_column(primary_key=True)
    customer_id: Mapped[str]
    product: Mapped[str]


# One row per monthly instalment (EMI). A late customer may have several unpaid rows.
class Instalment(Base):
    __tablename__ = "loans_instalment"
    id: Mapped[int] = mapped_column(primary_key=True)
    loan_id: Mapped[str] = mapped_column(ForeignKey("loans_loan.id"))
    due_date: Mapped[date]
    amount: Mapped[int]  # whole rupees
    # Kept next to amount so that a part payment is possible: 5,000 paid out of 12,500.
    paid: Mapped[int] = mapped_column(default=0)


# The adapter. Other files call these methods and never touch the tables directly.
# With a real bank, each method would call the core banking API and return the same thing.
class LoanSystem:
    def __init__(self, session: Session):
        require_up(session, "Loan system")
        self.session = session

    def get(self, loan_id: str) -> Loan | None:
        return self.session.get(Loan, loan_id)

    def amount_due(self, loan_id: str, up_to: date) -> int:
        """Unpaid rupees on every instalment due on or before a date."""
        # The database does the adding. coalesce turns "no rows" into 0 instead of nothing.
        unpaid = func.coalesce(func.sum(Instalment.amount - Instalment.paid), 0)
        query = select(unpaid).where(Instalment.loan_id == loan_id, Instalment.due_date <= up_to)
        return int(self.session.scalar(query))

    def receive(self, loan_id: str, amount: int) -> int:
        """Pay the oldest instalments first. Returns whatever is left over."""
        query = select(Instalment).where(Instalment.loan_id == loan_id)
        for instalment in self.session.scalars(query.order_by(Instalment.due_date)):
            part = min(amount, instalment.amount - instalment.paid)
            instalment.paid += part
            amount -= part
        self.session.flush()
        return amount

    def oldest_unpaid_date(self, loan_id: str) -> date | None:
        # The oldest instalment that is not fully paid. Banks count days late from this date.
        query = select(func.min(Instalment.due_date)).where(
            Instalment.loan_id == loan_id, Instalment.paid < Instalment.amount
        )
        return self.session.scalar(query)
