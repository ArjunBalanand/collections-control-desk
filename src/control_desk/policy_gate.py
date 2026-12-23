"""Step 2, the policy gate: may we call this customer right now?

This file has no AI in it and reads no database. It takes the fact sheet and the bank's settings,
and gives the same answer every time. Every rule runs, so the page can show all the reasons.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

from .bank_policy import BankPolicy
from .facts import CaseFacts


class NextStep(StrEnum):
    """What happens to the case. When several rules fail, the one highest in this list wins."""

    NOTHING_DUE = "Nothing due"
    MATCH_PAYMENT = "Match payment"
    HUMAN = "Human desk"
    WAIT = "Wait"
    CALL = "Call"


@dataclass(frozen=True)
class Check:
    rule: str
    passed: bool
    reason: str
    source: str
    if_failed: NextStep


@dataclass(frozen=True)
class Decision:
    next_step: NextStep
    checks: list[Check]

    @property
    def may_call(self) -> bool:
        return self.next_step is NextStep.CALL

    @property
    def main_reason(self) -> str:
        for check in self.checks:
            if not check.passed and check.if_failed is self.next_step:
                return check.reason
        return "Every rule passed"


def decide(facts: CaseFacts, policy: BankPolicy) -> Decision:
    checks = [
        _something_due(facts, policy),
        _no_unmatched_payment(facts),
        _no_open_ticket(facts),
        _no_care_flag(facts),
        _voice_allowed(facts),
        _early_stage(facts, policy),
        _calling_on(facts),
        _no_open_promise(facts),
        _within_hours(facts, policy),
        _not_too_often(facts, policy),
    ]
    failed = {check.if_failed for check in checks if not check.passed}
    # NextStep lists the strongest outcome first, so the first one that failed wins.
    next_step = next((step for step in NextStep if step in failed), NextStep.CALL)
    return Decision(next_step, checks)


def _something_due(facts: CaseFacts, policy: BankPolicy) -> Check:
    passed = facts.amount_due > 0
    reason = (
        f"₹{facts.amount_due:,} is due"
        if passed
        else f"Nothing is due in the next {policy.remind_days_before_due} days"
    )
    return Check("Something is due", passed, reason, "Loan system", NextStep.NOTHING_DUE)


def _no_unmatched_payment(facts: CaseFacts) -> Check:
    # Any unmatched money stops the call, even a part payment. A person checks it first.
    passed = facts.unmatched_amount == 0
    reason = (
        "No unmatched payment found"
        if passed
        else f"₹{facts.unmatched_amount:,} from this customer has arrived but is not matched"
    )
    return Check("No payment waiting", passed, reason, "Payments hub", NextStep.MATCH_PAYMENT)


def _no_open_ticket(facts: CaseFacts) -> Check:
    passed = facts.open_ticket is None
    reason = "No open ticket" if passed else f"A {facts.open_ticket} ticket is open"
    return Check("No open ticket", passed, reason, "Bank policy", NextStep.HUMAN)


def _no_care_flag(facts: CaseFacts) -> Check:
    passed = facts.care_flag is None
    reason = "No care flag" if passed else f"The CRM shows: {facts.care_flag}"
    return Check("Suitable occasion", passed, reason, "RBI 454Y(6)", NextStep.HUMAN)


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


def _early_stage(facts: CaseFacts, policy: BankPolicy) -> Check:
    passed = facts.days_late <= policy.hand_over_after_days_late
    if facts.days_late < 0:
        reason = f"Due in {-facts.days_late} days"
    else:
        reason = f"{facts.days_late} days late (limit {policy.hand_over_after_days_late})"
    return Check("Early stage", passed, reason, "Bank policy", NextStep.HUMAN)


def _calling_on(facts: CaseFacts) -> Check:
    passed = not facts.calling_paused
    reason = "Calling is on" if passed else "The kill switch is on"
    return Check("Calling is on", passed, reason, "RBI AI guidance", NextStep.WAIT)


def _no_open_promise(facts: CaseFacts) -> Check:
    passed = facts.promise_pay_by is None or facts.promise_pay_by < facts.now.date()
    if facts.promise_pay_by is None:
        reason = "No open promise"
    elif passed:
        reason = f"The promise for {facts.promise_pay_by:%d %b} has passed"
    else:
        reason = f"The customer promised to pay by {facts.promise_pay_by:%d %b}"
    return Check("No open promise", passed, reason, "Bank policy", NextStep.WAIT)


def _within_hours(facts: CaseFacts, policy: BankPolicy) -> Check:
    closes = datetime.combine(facts.now.date(), policy.contact_closes)
    last_start = (closes - timedelta(minutes=policy.longest_call_minutes)).time()
    passed = policy.contact_opens <= facts.now.time() <= last_start
    reason = (
        f"It is {facts.now:%H:%M}. Calls may start from {policy.contact_opens:%H:%M} "
        f"to {last_start:%H:%M}, to finish by {policy.contact_closes:%H:%M}"
    )
    return Check("Within contact hours", passed, reason, "RBI 454Y(4)", NextStep.WAIT)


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
