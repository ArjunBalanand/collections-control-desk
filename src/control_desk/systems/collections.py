"""Collections system: the case, each contact attempt, and each promise to pay."""

from datetime import date, datetime

from sqlalchemy import ForeignKey, func, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from ..db import Base


# One row per loan being followed up. Attempts and promises hang off the case.
class Case(Base):
    __tablename__ = "collections_case"
    id: Mapped[str] = mapped_column(primary_key=True)
    loan_id: Mapped[str]


# One row per call attempt, answered or not. The "not too often" rule counts these rows.
class Attempt(Base):
    __tablename__ = "collections_attempt"
    id: Mapped[int] = mapped_column(primary_key=True)
    case_id: Mapped[str] = mapped_column(ForeignKey("collections_case.id"))
    at: Mapped[datetime]
    result: Mapped[str]


# One row per promise. Old promises stay, so we can see that a customer broke one before.
class Promise(Base):
    __tablename__ = "collections_promise"
    id: Mapped[int] = mapped_column(primary_key=True)
    case_id: Mapped[str] = mapped_column(ForeignKey("collections_case.id"))
    amount: Mapped[int]
    pay_by: Mapped[date]
    covers_up_to: Mapped[date]  # it is about the instalments due up to this day
    remind_on: Mapped[date | None]  # call to remind them from this day. Empty means no reminder
    status: Mapped[str] = mapped_column(default="open")  # open, kept, broken or replaced


# The adapter for this system.
class CollectionsSystem:
    def __init__(self, session: Session):
        self.session = session

    def cases(self) -> list[Case]:
        return list(self.session.scalars(select(Case).order_by(Case.id)))

    def get(self, case_id: str) -> Case | None:
        return self.session.get(Case, case_id)

    def attempts_between(self, case_id: str, start: datetime, end: datetime) -> int:
        # Counted from the rows each time. A stored counter could drift away from the truth.
        query = select(func.count(Attempt.id)).where(
            Attempt.case_id == case_id, Attempt.at >= start, Attempt.at <= end
        )
        return self.session.scalar(query)

    def open_promise(self, case_id: str) -> Promise | None:
        # If there is ever more than one open promise, use the one with the latest date.
        query = select(Promise).where(Promise.case_id == case_id, Promise.status == "open")
        return self.session.scalars(query.order_by(Promise.pay_by.desc())).first()

    def has_broken_promise(self, case_id: str, today: date) -> bool:
        """True if a promised day has gone by. A promise still marked open counts too."""
        late_or_broken = (Promise.status == "broken") | (
            (Promise.status == "open") & (Promise.pay_by < today)
        )
        query = select(Promise.id).where(Promise.case_id == case_id, late_or_broken)
        return self.session.scalars(query).first() is not None

    def add_attempt(self, case_id: str, at: datetime) -> Attempt:
        attempt = Attempt(case_id=case_id, at=at, result="in progress")
        self.session.add(attempt)
        self.session.flush()  # flush sends it to the database now, which gives it an id
        return attempt

    def set_attempt_result(self, attempt_id: int, result: str) -> None:
        self.session.get(Attempt, attempt_id).result = result

    def save_promise(
        self, case_id: str, amount: int, pay_by: date, covers_up_to: date, remind_on: date | None
    ) -> Promise:
        """Save a promise. The same promise twice is kept once, and a new date replaces the old."""
        current = self.open_promise(case_id)
        if current and (current.amount, current.pay_by) == (amount, pay_by):
            return current
        if current:
            current.status = "replaced"
        promise = Promise(
            case_id=case_id,
            amount=amount,
            pay_by=pay_by,
            covers_up_to=covers_up_to,
            remind_on=remind_on,
        )
        self.session.add(promise)
        self.session.flush()
        return promise
