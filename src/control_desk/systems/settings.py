"""Desk settings that must survive a restart: the kill switch and the demo controls."""

from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Mapped, Session, mapped_column

from ..db import Base

# India is 5 hours 30 minutes ahead of UTC all year. The server may be in another country.
IST = timezone(timedelta(hours=5, minutes=30))


# Kept in the database and not in a variable, so a restart cannot quietly turn calling back on.
class Setting(Base):
    __tablename__ = "desk_setting"
    key: Mapped[str] = mapped_column(primary_key=True)
    value: Mapped[str]


class DeskSettings:
    def __init__(self, session: Session):
        self.session = session

    # A leading underscore means: for use inside this class only.
    def _get(self, key: str) -> str | None:
        row = self.session.get(Setting, key)
        return row.value if row else None

    def _set(self, key: str, value: str) -> None:
        # merge updates the row if the key exists and adds it if not.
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
        # Check the text is a real time before saving it. A bad value would break every page.
        if value:
            datetime.strptime(value, "%H:%M")  # raises ValueError if it is not a time
        self._set("demo_time", value)

    @property
    def demo_days(self) -> int:
        """How many days ahead the demo is pretending to be."""
        return int(self._get("demo_days") or 0)

    def move_to_next_day(self) -> None:
        self._set("demo_days", str(self.demo_days + 1))

    @property
    def broken_system(self) -> str:
        """The system the demo is pretending is down, or "" when all are up."""
        return self._get("broken_system") or ""

    def break_system(self, name: str) -> None:
        self._set("broken_system", name)

    def now(self) -> datetime:
        """Indian time. Every time in the project is Indian time, stored without a zone."""
        # Take the real Indian time, then drop the zone and the fraction of a second.
        now = datetime.now(IST).replace(tzinfo=None, microsecond=0)
        now += timedelta(days=self.demo_days)
        if self.demo_time:
            pretend = datetime.strptime(self.demo_time, "%H:%M")
            now = now.replace(hour=pretend.hour, minute=pretend.minute, second=0)
        return now
