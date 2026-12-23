"""Lets the demo switch a system off, so we can see what the desk does when a bank system is down.

Every adapter calls require_up when it is opened. In a real deployment this file would go, and
SystemDown would be raised when the bank's API times out or returns an error.
"""

from sqlalchemy.orm import Session

from .settings import DeskSettings

MODEL = "Sarvam model"
CAN_FAIL = ["Loan system", "Payments hub", "CRM", "Consent registry", "Grievance desk", MODEL]


class SystemDown(Exception):
    def __init__(self, system: str):
        super().__init__(f"The {system} is not answering")
        self.system = system


def require_up(session: Session, system: str) -> None:
    if DeskSettings(session).broken_system == system:
        raise SystemDown(system)
