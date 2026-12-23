"""Payments hub: money the bank has received.

A payment with no loan_id is unmatched. The money arrived, but nobody has linked it to a loan yet.
"""

from datetime import date, datetime, time, timedelta
from uuid import uuid4

from sqlalchemy import select, update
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


def plain(reference: str) -> str:
    """Only letters and digits, in capitals, so "upi 7752" and "UPI-7752" are the same."""
    return "".join(letter for letter in reference if letter.isalnum()).upper()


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

    def unmatched_fitting(
        self, amount: int, first_day: date, last_day: date, reference: str | None = None
    ) -> list[Payment]:
        """Unmatched payments of this exact amount in these days, from any phone.

        The reference may be only its last few digits. These may be other people's payments, so
        whoever calls this must not tell a customer what is in the list.
        """
        query = select(Payment).where(
            Payment.loan_id.is_(None),
            Payment.amount == amount,
            Payment.received_at >= datetime.combine(first_day, time.min),
            Payment.received_at < datetime.combine(last_day + timedelta(days=1), time.min),
        )
        payments = self.session.scalars(query.order_by(Payment.received_at))
        if reference is None:
            return list(payments)
        return [payment for payment in payments if plain(payment.id).endswith(plain(reference))]

    def unmatched(self, references: list[str]) -> list[Payment]:
        """These payments, leaving out any that somebody has linked in the meantime."""
        query = select(Payment).where(Payment.id.in_(references), Payment.loan_id.is_(None))
        return list(self.session.scalars(query.order_by(Payment.received_at)))

    def link(self, reference: str, loan_id: str) -> bool:
        """Link a payment to a loan. False if someone else was quicker.

        The check and the change are one command, so two people cannot both link it.
        """
        command = (
            update(Payment)
            .where(Payment.id == reference, Payment.loan_id.is_(None))
            .values(loan_id=loan_id)
        )
        return self.session.execute(command).rowcount == 1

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
