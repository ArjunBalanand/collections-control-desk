"""Payments hub: money the bank has received.

A payment with no loan_id is unmatched. The money arrived, but nobody has linked it to a loan yet.
"""

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Mapped, Session, mapped_column

from ..db import Base


# One row per payment received, whatever the method.
class Payment(Base):
    __tablename__ = "payments_payment"
    id: Mapped[str] = mapped_column(primary_key=True)
    # "str | None" means this may be empty. Empty is the case we care about: unmatched money.
    loan_id: Mapped[str | None]
    payer_phone: Mapped[str]
    amount: Mapped[int]
    method: Mapped[str]  # UPI, NACH or link
    received_at: Mapped[datetime]


# The adapter for this system.
class PaymentsHub:
    def __init__(self, session: Session):
        self.session = session

    def unmatched_from(self, phone: str, since: datetime) -> list[Payment]:
        """Unmatched money sent from this phone number. A person confirms the match later."""
        # Three conditions, and all must hold: not linked to a loan, from this phone, recent enough.
        query = select(Payment).where(
            Payment.loan_id.is_(None), Payment.payer_phone == phone, Payment.received_at >= since
        )
        return list(self.session.scalars(query.order_by(Payment.received_at)))
