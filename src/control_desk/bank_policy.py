"""The numbers a bank would set. Change them here, not inside the rules.

"RBI" means the value comes from the Commercial Banks - Responsible Business Conduct
Fourth Amendment Directions, 2026 (RBI/2026-27/223), in force from 1 January 2027.
"Bank" means it is our own choice, which a real bank would replace with its own.
"""

from dataclasses import dataclass
from datetime import time


# frozen=True means nothing can change these numbers while the app is running.
# To change a limit, edit this file, so the change is reviewed and shows in the Git history.
@dataclass(frozen=True)
class BankPolicy:
    contact_opens: time = time(8, 0)  # RBI, paragraph 454Y(4)
    contact_closes: time = time(19, 0)  # RBI, paragraph 454Y(4)
    longest_call_minutes: int = 10  # Bank: a call must be able to finish before closing time
    max_attempts_per_day: int = 2  # Bank: RBI bars excessive calling but we found no number
    max_attempts_per_week: int = 5  # Bank
    ask_sooner_after_days: int = 7  # Bank: for a later day than this, ask once for a sooner one
    remind_days_before_promise: int = 2  # Bank: only a promise that far away gets a reminder call
    max_identity_tries: int = 2  # Bank: wrong birth dates allowed before a person takes over
    max_payment_searches: int = 4  # Bank: after this many misses in a call, a person looks for it
    payment_day_slack: int = (
        1  # Bank: people misremember the day, and some payments land a day late
    )
    remind_days_before_due: int = 3  # Bank
    hand_over_after_days_late: int = 30  # Bank: older cases go to a specialist team
