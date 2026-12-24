"""Step 2, the policy gate: may we call this customer right now?

This file has no AI in it and reads no database. It takes the fact sheet and the bank's settings,
and gives the same answer every time. Every rule runs, so the page can show all the reasons.

How to read this file:
- NextStep is the list of possible answers, strongest first.
- Check is the result of one rule. Decision is the final answer, with every Check behind it.
- decide() runs the twelve rules and picks the answer.
- Each rule is a small function whose name starts with "_". It takes the facts, and gives back
  one Check: its name, whether it passed, the reason, where the rule comes from, and what
  should happen if it failed.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

from .bank_policy import BankPolicy
from .facts import CaseFacts


# A fixed list of outcomes. A typing mistake such as NextStep.CAL fails at once,
# whereas the plain text "Cal" would pass unnoticed.
class NextStep(StrEnum):
    """What happens to the case. When several rules fail, the one highest in this list wins."""

    CHECK_FAILED = "Could not check"
    NOTHING_DUE = "Nothing due"
    MATCH_PAYMENT = "Match payment"
    HUMAN = "Human desk"
    WAIT = "Wait"
    CALL = "Call"


# The result of one rule. It carries its own explanation, so the page and the audit store
# show the same reason.
@dataclass(frozen=True)
class Check:
    rule: str  # the rule's name, as staff see it
    passed: bool  # True if the rule is happy
    reason: str  # one sentence saying why
    source: str  # where the rule comes from, such as "RBI 454Y(4)"
    if_failed: NextStep  # what should happen to the case if this rule failed


# The final answer, with every check behind it.
@dataclass(frozen=True)
class Decision:
    next_step: NextStep
    checks: list[Check]

    # @property lets other code write decision.may_call, without brackets, as if it were a box.
    @property
    def may_call(self) -> bool:
        return self.next_step is NextStep.CALL

    @property
    def main_reason(self) -> str:
        # Several rules may have failed. Show the one that decided the next step.
        for check in self.checks:
            if not check.passed and check.if_failed is self.next_step:
                return check.reason
        return "Every rule passed"


# The heart of the project: facts in, decision out. It changes nothing and calls nothing.
def decide(facts: CaseFacts, policy: BankPolicy) -> Decision:
    # Run every rule and keep every result. To add a rule, write a function and list it here.
    checks = [
        _something_due(facts, policy),
        _no_unmatched_payment(facts),
        _no_open_ticket(facts),
        _not_with_a_person(facts),
        _no_care_flag(facts),
        _voice_allowed(facts),
        _early_stage(facts, policy),
        _calling_on(facts),
        _no_broken_promise(facts),
        _no_open_promise(facts),
        _within_hours(facts, policy),
        _not_too_often(facts, policy),
    ]

    # Collect what the failed rules asked for. A set keeps each next step only once, so three
    # rules all asking for "Human desk" put it in the set one time.
    failed = set()
    for check in checks:
        if not check.passed:
            failed.add(check.if_failed)

    # Walk down NextStep from the top, the strongest outcome first. The first one that a failed
    # rule asked for wins. If no rule failed, nothing is found and the answer stays Call.
    next_step = NextStep.CALL
    for step in NextStep:
        if step in failed:
            next_step = step
            break

    return Decision(next_step, checks)


# Rule 1. Nobody should get a payment call when nothing is owed.
def _something_due(facts: CaseFacts, policy: BankPolicy) -> Check:
    passed = facts.amount_due > 0
    if passed:
        # :, writes the number with commas, so 18200 shows as 18,200.
        reason = f"₹{facts.amount_due:,} is due"
    else:
        reason = f"Nothing is due in the next {policy.remind_days_before_due} days"
    return Check("Something is due", passed, reason, "Loan system", NextStep.NOTHING_DUE)


# Rule 2. The customer may have paid already without the loan system knowing.
def _no_unmatched_payment(facts: CaseFacts) -> Check:
    # Any unmatched money stops the call, even a part payment. A person checks it first.
    passed = facts.unmatched_amount == 0
    if passed:
        reason = "No unmatched payment found"
    else:
        reason = f"₹{facts.unmatched_amount:,} from this customer has arrived but is not matched"
    return Check("No payment waiting", passed, reason, "Payments hub", NextStep.MATCH_PAYMENT)


# Rule 3. A person is already handling a dispute, complaint or hardship case.
def _no_open_ticket(facts: CaseFacts) -> Check:
    passed = facts.open_ticket is None
    if passed:
        reason = "No open ticket"
    else:
        reason = f"A {facts.open_ticket} ticket is open"

    # A payment match goes to the payments team. Everything else goes to the human desk.
    if facts.open_ticket == "payment match":
        if_failed = NextStep.MATCH_PAYMENT
    else:
        if_failed = NextStep.HUMAN
    return Check("No open ticket", passed, reason, "Bank policy", if_failed)


# Rule 4. On an earlier call, the agent passed this case to a person who has not finished.
def _not_with_a_person(facts: CaseFacts) -> Check:
    passed = facts.waiting_for_person is None
    if passed:
        reason = "Nobody else is handling it"
    else:
        reason = f"With a person: {facts.waiting_for_person}"
    return Check("Not with a person", passed, reason, "Bank policy", NextStep.HUMAN)


# Rule 5. RBI names bereavement, medical emergencies and similar occasions.
def _no_care_flag(facts: CaseFacts) -> Check:
    passed = facts.care_flag is None
    if passed:
        reason = "No care flag"
    else:
        reason = f"The CRM shows: {facts.care_flag}"
    return Check("Suitable occasion", passed, reason, "RBI 454Y(6)", NextStep.HUMAN)


# Rule 6. The customer has agreed to be called.
def _voice_allowed(facts: CaseFacts) -> Check:
    # voice_allowed has three possible values: True (yes), False (no) or None (no record).
    # A missing record fails too. If we do not know, we do not call.
    passed = facts.voice_allowed is True
    if facts.voice_allowed is True:
        reason = "The customer accepts calls"
    elif facts.voice_allowed is False:
        reason = "The customer asked not to be called"
    else:
        reason = "The registry has no consent record"
    return Check("Calls allowed", passed, reason, "Bank policy", NextStep.HUMAN)


# Rule 7. Later cases need a specialist, and are outside this project.
def _early_stage(facts: CaseFacts, policy: BankPolicy) -> Check:
    passed = facts.days_late <= policy.hand_over_after_days_late
    if facts.days_late < 0:
        # A negative number of days late means the due date has not arrived yet.
        reason = f"Due in {-facts.days_late} days"
    else:
        reason = f"{facts.days_late} days late (limit {policy.hand_over_after_days_late})"
    return Check("Early stage", passed, reason, "Bank policy", NextStep.HUMAN)


# Rule 8. The kill switch. One click must be able to stop everything.
def _calling_on(facts: CaseFacts) -> Check:
    passed = not facts.calling_paused
    if passed:
        reason = "Calling is on"
    else:
        reason = "The kill switch is on"
    return Check("Calling is on", passed, reason, "RBI AI guidance", NextStep.WAIT)


# Rule 9. After one broken promise a person takes over. DECISIONS.md gives the reason.
def _no_broken_promise(facts: CaseFacts) -> Check:
    passed = not facts.broke_promise
    if passed:
        reason = "No broken promise"
    else:
        reason = "The customer missed a promised date"
    return Check("No broken promise", passed, reason, "Bank policy", NextStep.HUMAN)


# Rule 10. If they said Friday, do not chase them on Wednesday. The one exception is a reminder
# call that was arranged with them.
def _no_open_promise(facts: CaseFacts) -> Check:
    today = facts.now.date()
    pay_by = facts.promise_pay_by  # the day they promised to pay by, or None
    remind_on = facts.remind_on  # the day of the arranged reminder call, or None

    # Is today a day for the reminder call we arranged? Only if there is one, its day has come,
    # and the promised day has not yet arrived.
    reminder_is_due = False
    if remind_on is not None and pay_by is not None:
        reminder_day_has_come = remind_on <= today
        before_promised_day = today < pay_by
        reminder_is_due = reminder_day_has_come and before_promised_day

    if pay_by is None:
        # No promise at all.
        passed = True
        reason = "No open promise"
    elif pay_by < today:
        # The promised day is over. "<" and not "<=": the customer has until the end of that day.
        passed = True
        reason = f"The promise for {pay_by:%d %b} has passed"
    elif reminder_is_due:
        # The reminder call we arranged with them is due.
        passed = True
        reason = f"A reminder is due before the promise for {pay_by:%d %b}"
    else:
        # The promise is still open, and no reminder is due: wait.
        passed = False
        reason = f"The customer promised to pay by {pay_by:%d %b}"
        if remind_on is not None and today < remind_on:
            reason = reason + f". Reminder call on {remind_on:%d %b}"
    return Check("No open promise", passed, reason, "Bank policy", NextStep.WAIT)


# Rule 11. The call must start and finish inside the permitted hours.
def _within_hours(facts: CaseFacts, policy: BankPolicy) -> Check:
    # The last moment a call may start is 10 minutes before closing: 18:50.
    # Python cannot subtract minutes from a time alone, so attach today's date first.
    closes = datetime.combine(facts.now.date(), policy.contact_closes)
    last_start = (closes - timedelta(minutes=policy.longest_call_minutes)).time()

    now = facts.now.time()
    passed = now >= policy.contact_opens and now <= last_start
    reason = (
        f"It is {facts.now:%H:%M}. Calls may start from {policy.contact_opens:%H:%M} "
        f"to {last_start:%H:%M}, to finish by {policy.contact_closes:%H:%M}"
    )
    return Check("Within contact hours", passed, reason, "RBI 454Y(4)", NextStep.WAIT)


# Rule 12. Two limits, one for the day and one for the week. Both must hold.
def _not_too_often(facts: CaseFacts, policy: BankPolicy) -> Check:
    under_daily_limit = facts.attempts_today < policy.max_attempts_per_day
    under_weekly_limit = facts.attempts_this_week < policy.max_attempts_per_week
    passed = under_daily_limit and under_weekly_limit
    reason = (
        f"{facts.attempts_today} of {policy.max_attempts_per_day} calls today, "
        f"{facts.attempts_this_week} of {policy.max_attempts_per_week} in seven days"
    )
    source = "RBI 454Z(4), number set by bank"
    return Check("Not called too often", passed, reason, source, NextStep.WAIT)


def could_not_check(problem: str) -> Decision:
    """The answer when a bank system is down. We cannot see every fact, so we do not call."""
    check = Check("Bank systems answering", False, problem, "Bank policy", NextStep.CHECK_FAILED)
    return Decision(NextStep.CHECK_FAILED, [check])
