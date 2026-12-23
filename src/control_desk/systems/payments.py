"""Payments hub: money the bank has received.

A payment with no loan_id is unmatched. The money arrived, but nobody has linked it to a loan yet.
"""

from datetime import datetime
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Mapped, Session, mapped_column

from ..db import Base
from .outage import require_up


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


# One row per payment link. A link is "live" until it is paid or cancelled.
class PaymentLink(Base):
    __tablename__ = "payments_link"
    id: Mapped[str] = mapped_column(primary_key=True)
    loan_id: Mapped[str]
    amount: Mapped[int]
    created_at: Mapped[datetime]
    status: Mapped[str] = mapped_column(default="live")  # live, paid or cancelled


# The adapter for this system.
class PaymentsHub:
    def __init__(self, session: Session):
        require_up(session, "Payments hub")
        self.session = session

    def unmatched_from(self, phone: str, since: datetime) -> list[Payment]:
        """Unmatched money sent from this phone number. A person confirms the match later."""
        # Three conditions, and all must hold: not linked to a loan, from this phone, recent enough.
        query = select(Payment).where(
            Payment.loan_id.is_(None), Payment.payer_phone == phone, Payment.received_at >= since
        )
        return list(self.session.scalars(query.order_by(Payment.received_at)))

    def find(self, reference: str) -> Payment | None:
        """Look up one payment by its reference, ignoring spaces and small letters."""
        return self.session.get(Payment, "".join(reference.split()).upper())

    def live_link(self, loan_id: str, amount: int, at: datetime) -> PaymentLink:
        """Return the live link for this amount, or make one. Asking twice never makes two."""
        query = select(PaymentLink).where(
            PaymentLink.loan_id == loan_id, PaymentLink.status == "live"
        )
        for link in self.session.scalars(query):
            if link.amount == amount:
                return link
            # The amount due has changed, so the old link must not be paid.
            link.status = "cancelled"
        link = PaymentLink(id=uuid4().hex[:8], loan_id=loan_id, amount=amount, created_at=at)
        self.session.add(link)
        self.session.flush()
        return link
