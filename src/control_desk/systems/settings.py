"""Desk settings that must survive a restart: the kill switch and the demo clock."""

from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Mapped, Session, mapped_column

from ..db import Base

IST = timezone(timedelta(hours=5, minutes=30))


class Setting(Base):
    __tablename__ = "desk_setting"
    key: Mapped[str] = mapped_column(primary_key=True)
    value: Mapped[str]


class DeskSettings:
    def __init__(self, session: Session):
        self.session = session

    def _get(self, key: str) -> str | None:
        row = self.session.get(Setting, key)
        return row.value if row else None

    def _set(self, key: str, value: str) -> None:
        self.session.merge(Setting(key=key, value=value))

    @property
    def calling_paused(self) -> bool:
        return self._get("calling_paused") == "yes"

    def pause_calling(self, paused: bool) -> None:
        self._set("calling_paused", "yes" if paused else "no")

    @property
    def demo_time(self) -> str:
        """A pretend time of day such as "19:05", or "" to use the real one."""
        return self._get("demo_time") or ""

    def set_demo_time(self, value: str) -> None:
        if value:
            datetime.strptime(value, "%H:%M")  # raises ValueError if it is not a time
        self._set("demo_time", value)

    def now(self) -> datetime:
        """Indian time. Every time in the project is Indian time, stored without a zone."""
        now = datetime.now(IST).replace(tzinfo=None, microsecond=0)
        if self.demo_time:
            pretend = datetime.strptime(self.demo_time, "%H:%M")
            now = now.replace(hour=pretend.hour, minute=pretend.minute, second=0)
        return now
