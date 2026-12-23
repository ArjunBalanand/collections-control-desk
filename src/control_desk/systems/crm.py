"""CRM: who the customer is, how to reach them, and anything staff should be careful about."""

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


# The adapter for this system.
class Crm:
    def __init__(self, session: Session):
        require_up(session, "CRM")
        self.session = session

    def get(self, customer_id: str) -> Customer | None:
        return self.session.get(Customer, customer_id)

    def birth_date_matches(self, customer_id: str, birth_date: date) -> bool:
        """Answers yes or no, so the real birth date never leaves the CRM."""
        customer = self.get(customer_id)
        return customer is not None and customer.birth_date == birth_date
