"""Step 2, the policy gate: may we call this customer right now?

This file has no AI in it and reads no database. It takes the fact sheet and the bank's settings,
and gives the same answer every time. Every rule runs, so the page can show all the reasons.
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
    rule: str
    passed: bool
    reason: str
    source: str
    if_failed: NextStep


# The final answer, with every check behind it.
@dataclass(frozen=True)
class Decision:
    next_step: NextStep
    checks: list[Check]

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
    # The set of next steps asked for by the rules that failed.
    failed = {check.if_failed for check in checks if not check.passed}
    # NextStep lists the strongest outcome first, so the first one that failed wins.
    next_step = next((step for step in NextStep if step in failed), NextStep.CALL)
    return Decision(next_step, checks)


# Rule 1. Nobody should get a payment call when nothing is owed.
def _something_due(facts: CaseFacts, policy: BankPolicy) -> Check:
    passed = facts.amount_due > 0
    reason = (
        f"₹{facts.amount_due:,} is due"
        if passed
        else f"Nothing is due in the next {policy.remind_days_before_due} days"
    )
    return Check("Something is due", passed, reason, "Loan system", NextStep.NOTHING_DUE)


# Rule 2. The customer may have paid already without the loan system knowing.
def _no_unmatched_payment(facts: CaseFacts) -> Check:
    # Any unmatched money stops the call, even a part payment. A person checks it first.
    passed = facts.unmatched_amount == 0
    reason = (
        "No unmatched payment found"
        if passed
        else f"₹{facts.unmatched_amount:,} from this customer has arrived but is not matched"
    )
    return Check("No payment waiting", passed, reason, "Payments hub", NextStep.MATCH_PAYMENT)


# Rule 3. A person is already handling a dispute, complaint or hardship case.
def _no_open_ticket(facts: CaseFacts) -> Check:
    passed = facts.open_ticket is None
    reason = "No open ticket" if passed else f"A {facts.open_ticket} ticket is open"
    # A payment match goes to the payments team. Everything else goes to the human desk.
    is_match = facts.open_ticket == "payment match"
    if_failed = NextStep.MATCH_PAYMENT if is_match else NextStep.HUMAN
    return Check("No open ticket", passed, reason, "Bank policy", if_failed)


# Rule 4. On an earlier call, the agent passed this case to a person who has not finished.
def _not_with_a_person(facts: CaseFacts) -> Check:
    passed = facts.waiting_for_person is None
    reason = (
        "Nobody else is handling it" if passed else f"With a person: {facts.waiting_for_person}"
    )
    return Check("Not with a person", passed, reason, "Bank policy", NextStep.HUMAN)


# Rule 5. RBI names bereavement, medical emergencies and similar occasions.
def _no_care_flag(facts: CaseFacts) -> Check:
    passed = facts.care_flag is None
    reason = "No care flag" if passed else f"The CRM shows: {facts.care_flag}"
    return Check("Suitable occasion", passed, reason, "RBI 454Y(6)", NextStep.HUMAN)


# Rule 6. The customer has agreed to be called.
def _voice_allowed(facts: CaseFacts) -> Check:
    # A missing record fails too. If we do not know, we do not call.
    reasons = {
        True: "The customer accepts calls",
        False: "The customer asked not to be called",
        None: "The registry has no consent record",
    }
    passed = facts.voice_allowed is True
    reason = reasons[facts.voice_allowed]
    return Check("Calls allowed", passed, reason, "Bank policy", NextStep.HUMAN)


# Rule 7. Later cases need a specialist, and are outside this project.
def _early_stage(facts: CaseFacts, policy: BankPolicy) -> Check:
    passed = facts.days_late <= policy.hand_over_after_days_late
    if facts.days_late < 0:
        reason = f"Due in {-facts.days_late} days"
    else:
        reason = f"{facts.days_late} days late (limit {policy.hand_over_after_days_late})"
    return Check("Early stage", passed, reason, "Bank policy", NextStep.HUMAN)


# Rule 8. The kill switch. One click must be able to stop everything.
def _calling_on(facts: CaseFacts) -> Check:
    passed = not facts.calling_paused
    reason = "Calling is on" if passed else "The kill switch is on"
    return Check("Calling is on", passed, reason, "RBI AI guidance", NextStep.WAIT)


# Rule 9. After one broken promise a person takes over. DECISIONS.md gives the reason.
def _no_broken_promise(facts: CaseFacts) -> Check:
    passed = not facts.broke_promise
    reason = "No broken promise" if passed else "The customer missed a promised date"
    return Check("No broken promise", passed, reason, "Bank policy", NextStep.HUMAN)


# Rule 10. If they said Friday, do not chase them on Wednesday. The one exception is a reminder
# call that was arranged with them.
def _no_open_promise(facts: CaseFacts) -> Check:
    today, pay_by, remind_on = facts.now.date(), facts.promise_pay_by, facts.remind_on
    if pay_by is None:
        passed, reason = True, "No open promise"
    elif pay_by < today:  # not "<=": the customer has until the end of the promised day
        passed, reason = True, f"The promise for {pay_by:%d %b} has passed"
    elif remind_on and remind_on <= today < pay_by:
        passed, reason = True, f"A reminder is due before the promise for {pay_by:%d %b}"
    else:
        passed, reason = False, f"The customer promised to pay by {pay_by:%d %b}"
        if remind_on and today < remind_on:
            reason += f". Reminder call on {remind_on:%d %b}"
    return Check("No open promise", passed, reason, "Bank policy", NextStep.WAIT)


# Rule 11. The call must start and finish inside the permitted hours.
def _within_hours(facts: CaseFacts, policy: BankPolicy) -> Check:
    # Python cannot subtract minutes from a time alone, so attach today's date first.
    closes = datetime.combine(facts.now.date(), policy.contact_closes)
    last_start = (closes - timedelta(minutes=policy.longest_call_minutes)).time()
    passed = policy.contact_opens <= facts.now.time() <= last_start
    reason = (
        f"It is {facts.now:%H:%M}. Calls may start from {policy.contact_opens:%H:%M} "
        f"to {last_start:%H:%M}, to finish by {policy.contact_closes:%H:%M}"
    )
    return Check("Within contact hours", passed, reason, "RBI 454Y(4)", NextStep.WAIT)


# Rule 12. Two limits, one for the day and one for the week. Both must hold.
def _not_too_often(facts: CaseFacts, policy: BankPolicy) -> Check:
    passed = (
        facts.attempts_today < policy.max_attempts_per_day
        and facts.attempts_this_week < policy.max_attempts_per_week
    )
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
