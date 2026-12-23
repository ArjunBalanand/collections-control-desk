"""CRM: who the customer is, how to reach them, and anything staff should be careful about."""

from dataclasses import dataclass
from datetime import date

from sqlalchemy.orm import Mapped, Session, mapped_column

from ..db import Base
from .outage import require_up


# One row per customer. This is personal data, so only the CRM table holds it.
class Customer(Base):
    __tablename__ = "crm_customer"
    id: Mapped[str] = mapped_column(primary_key=True)
    name: Mapped[str]
    phone: Mapped[str]
    language: Mapped[str]
    birth_date: Mapped[date]  # used only to check who is on the line
    # Set by staff, for example "bereavement" or "medical emergency". Empty means nothing known.
    care_flag: Mapped[str | None]


# What the desk is given about a customer. It has no birth date, so no other code can leak one.
@dataclass(frozen=True)
class Contact:
    id: str
    name: str
    phone: str
    language: str
    care_flag: str | None


# The adapter for this system.
class Crm:
    def __init__(self, session: Session):
        require_up(session, "CRM")
        self.session = session

    def get(self, customer_id: str) -> Contact | None:
        row = self.session.get(Customer, customer_id)
        if row is None:
            return None
        return Contact(row.id, row.name, row.phone, row.language, row.care_flag)

    def birth_date_matches(self, customer_id: str, birth_date: date) -> bool:
        """Compare what the customer said with our record, and answer only yes or no.

        The desk never hands out the date on record. What the customer says is still in the
        transcript and the trace, so a real bank would mask it there.
        """
        customer = self.session.get(Customer, customer_id)
        return customer is not None and customer.birth_date == birth_date
