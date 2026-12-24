"""The numbers a bank would set. Change them here, not inside the rules.

Every limit the desk uses lives in this one file. The rules in policy_gate.py and the tools in
agent/tools.py read their numbers from here, so changing a limit never means editing a rule.

"RBI" means the value comes from the Commercial Banks - Responsible Business Conduct
Fourth Amendment Directions, 2026 (RBI/2026-27/223), in force from 1 January 2027.
"Bank" means it is our own choice, which a real bank would replace with its own.
"""

from dataclasses import dataclass
from datetime import time


# A dataclass is a class that is mostly a form with named boxes. Each line below is one box:
# its name, its kind of value (time or int, a whole number), and the value it starts with.
#
# frozen=True means nothing can change these numbers while the app is running.
# To change a limit, edit this file, so the change is reviewed and shows in the Git history.
#
# Other files make one with BankPolicy() and read a box with, for example, policy.contact_opens.
@dataclass(frozen=True)
class BankPolicy:
    # --- When we may call ---

    # RBI, paragraph 454Y(4): customers may be contacted from 08:00...
    contact_opens: time = time(8, 0)
    # ...until 19:00.
    contact_closes: time = time(19, 0)
    # Bank: a call must be able to finish before closing time, so the last call may start
    # 10 minutes before 19:00, at 18:50.
    longest_call_minutes: int = 10

    # --- How often we may call ---

    # Bank: RBI bars excessive calling (454Z) but gives no number, so these are our choices.
    max_attempts_per_day: int = 2
    max_attempts_per_week: int = 5

    # --- Promises to pay ---

    # Bank: if the customer offers a day more than 7 days away, the agent asks once whether a
    # sooner day is possible. If it is not, their day is accepted.
    ask_sooner_after_days: int = 7
    # Bank: such a far-off promise gets a reminder call 2 days before the promised day.
    remind_days_before_promise: int = 2

    # --- Checks during a call ---

    # Bank: how many wrong birth dates are allowed before a person takes over.
    max_identity_tries: int = 2
    # Bank: after this many failed payment searches in one call, a person looks for the money.
    max_payment_searches: int = 4
    # Bank: when searching for a payment by its day, also look 1 day either side. People
    # misremember the day, and some payments land a day late.
    payment_day_slack: int = 1

    # --- Which cases this desk handles ---

    # Bank: an instalment due within the next 3 days counts as due, so reminders are possible.
    remind_days_before_due: int = 3
    # Bank: cases more than 30 days late go to a specialist team, not to this desk.
    hand_over_after_days_late: int = 30
