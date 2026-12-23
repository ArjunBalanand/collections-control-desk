"""Consent registry: may we phone this customer about their loan?"""

from sqlalchemy.orm import Mapped, Session, mapped_column

from ..db import Base


class ConsentRecord(Base):
    __tablename__ = "consent_record"
    customer_id: Mapped[str] = mapped_column(primary_key=True)
    voice_allowed: Mapped[bool]


class ConsentRegistry:
    def __init__(self, session: Session):
        self.session = session

    def voice_allowed(self, customer_id: str) -> bool | None:
        """True, False, or None when the registry has no record."""
        record = self.session.get(ConsentRecord, customer_id)
        return record.voice_allowed if record else None
