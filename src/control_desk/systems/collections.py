"""Collections system: the case, each contact attempt, and each promise to pay."""

from datetime import date, datetime

from sqlalchemy import ForeignKey, func, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from ..db import Base


class Case(Base):
    __tablename__ = "collections_case"
    id: Mapped[str] = mapped_column(primary_key=True)
    loan_id: Mapped[str]


class Attempt(Base):
    __tablename__ = "collections_attempt"
    id: Mapped[int] = mapped_column(primary_key=True)
    case_id: Mapped[str] = mapped_column(ForeignKey("collections_case.id"))
    at: Mapped[datetime]
    result: Mapped[str]


class Promise(Base):
    __tablename__ = "collections_promise"
    id: Mapped[int] = mapped_column(primary_key=True)
    case_id: Mapped[str] = mapped_column(ForeignKey("collections_case.id"))
    amount: Mapped[int]
    pay_by: Mapped[date]
    status: Mapped[str] = mapped_column(default="open")  # open, kept or broken


class CollectionsSystem:
    def __init__(self, session: Session):
        self.session = session

    def cases(self) -> list[Case]:
        return list(self.session.scalars(select(Case).order_by(Case.id)))

    def get(self, case_id: str) -> Case | None:
        return self.session.get(Case, case_id)

    def attempts_between(self, case_id: str, start: datetime, end: datetime) -> int:
        query = select(func.count(Attempt.id)).where(
            Attempt.case_id == case_id, Attempt.at >= start, Attempt.at <= end
        )
        return self.session.scalar(query)

    def open_promise(self, case_id: str) -> Promise | None:
        query = select(Promise).where(Promise.case_id == case_id, Promise.status == "open")
        return self.session.scalars(query.order_by(Promise.pay_by.desc())).first()
