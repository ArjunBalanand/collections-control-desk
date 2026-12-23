"""Consent registry: may we phone this customer about their loan?"""

from sqlalchemy.orm import Mapped, Session, mapped_column

from ..db import Base
from .outage import require_up


# One row per customer who has answered. No row means we never asked or lost the answer.
class ConsentRecord(Base):
    __tablename__ = "consent_record"
    customer_id: Mapped[str] = mapped_column(primary_key=True)
    voice_allowed: Mapped[bool]


# The adapter for this system.
class ConsentRegistry:
    def __init__(self, session: Session):
        require_up(session, "Consent registry")
        self.session = session

    def voice_allowed(self, customer_id: str) -> bool | None:
        """True, False, or None when the registry has no record."""
        # Three answers, not two. "We do not know" must not look like "yes" to the policy gate.
        record = self.session.get(ConsentRecord, customer_id)
        return record.voice_allowed if record else None
