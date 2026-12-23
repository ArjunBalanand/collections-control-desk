"""CRM: who the customer is, how to reach them, and anything staff should be careful about."""

from sqlalchemy.orm import Mapped, Session, mapped_column

from ..db import Base


# One row per customer. This is personal data, so only the CRM table holds it.
class Customer(Base):
    __tablename__ = "crm_customer"
    id: Mapped[str] = mapped_column(primary_key=True)
    name: Mapped[str]
    phone: Mapped[str]
    language: Mapped[str]
    # Set by staff, for example "bereavement" or "medical emergency". Empty means nothing known.
    care_flag: Mapped[str | None]


# The adapter for this system.
class Crm:
    def __init__(self, session: Session):
        self.session = session

    def get(self, customer_id: str) -> Customer | None:
        return self.session.get(Customer, customer_id)
