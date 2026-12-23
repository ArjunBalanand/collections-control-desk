"""Audit store: what the desk did and why. The adapter can add and read, never change or delete."""

from datetime import datetime

from sqlalchemy import JSON, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from ..db import Base


class AuditEntry(Base):
    __tablename__ = "audit_entry"
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime]
    case_id: Mapped[str | None]
    event: Mapped[str]
    detail: Mapped[dict] = mapped_column(JSON)


class AuditStore:
    def __init__(self, session: Session):
        self.session = session

    def add(self, at: datetime, event: str, case_id: str | None = None, **detail) -> None:
        self.session.add(AuditEntry(at=at, case_id=case_id, event=event, detail=detail))

    def for_case(self, case_id: str) -> list[AuditEntry]:
        query = select(AuditEntry).where(AuditEntry.case_id == case_id)
        return list(self.session.scalars(query.order_by(AuditEntry.id.desc())))
