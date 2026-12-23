"""Each test takes a case that may be called, changes one fact, and checks the answer."""

from dataclasses import replace
from datetime import date, datetime

import pytest

from control_desk.bank_policy import BankPolicy
from control_desk.facts import CaseFacts
from control_desk.policy_gate import NextStep, decide

POLICY = BankPolicy()
CALLABLE = CaseFacts(
    case_id="CASE01",
    loan_id="LN01",
    customer_name="Test Customer",
    language="Hindi",
    product="Personal loan",
    now=datetime(2027, 1, 5, 11, 0),
    calling_paused=False,
    amount_due=12_500,
    due_date=date(2026, 12, 30),
    days_late=6,
    unmatched_amount=0,
    unmatched_payments=(),
    open_ticket=None,
    waiting_for_person=None,
    care_flag=None,
    voice_allowed=True,
    attempts_today=0,
    attempts_this_week=0,
    promise_pay_by=None,
    remind_on=None,
    broke_promise=False,
)


def next_step(**changes) -> NextStep:
    return decide(replace(CALLABLE, **changes), POLICY).next_step


def test_a_clean_case_may_be_called():
    assert decide(CALLABLE, POLICY).may_call


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ({"amount_due": 0}, NextStep.NOTHING_DUE),
        ({"unmatched_amount": 12_500}, NextStep.MATCH_PAYMENT),
        ({"unmatched_amount": 100}, NextStep.MATCH_PAYMENT),
        ({"open_ticket": "dispute"}, NextStep.HUMAN),
        ({"open_ticket": "payment match"}, NextStep.MATCH_PAYMENT),
        ({"waiting_for_person": "wants a call"}, NextStep.HUMAN),
        ({"broke_promise": True}, NextStep.HUMAN),
        ({"care_flag": "bereavement"}, NextStep.HUMAN),
        ({"voice_allowed": False}, NextStep.HUMAN),
        ({"voice_allowed": None}, NextStep.HUMAN),
        ({"days_late": 31}, NextStep.HUMAN),
        ({"calling_paused": True}, NextStep.WAIT),
        ({"attempts_today": 2}, NextStep.WAIT),
        ({"attempts_this_week": 5}, NextStep.WAIT),
    ],
)
def test_one_problem_stops_the_call(change, expected):
    assert next_step(**change) is expected


@pytest.mark.parametrize(
    ("hour", "minute", "allowed"),
    [
        (7, 59, False),
        (8, 0, True),
        (18, 50, True),
        (18, 51, False),
        (19, 5, False),
    ],
)
def test_contact_hours(hour, minute, allowed):
    step = next_step(now=datetime(2027, 1, 5, hour, minute))
    assert step is (NextStep.CALL if allowed else NextStep.WAIT)


@pytest.mark.parametrize(
    ("pay_by", "expected"),
    [
        (date(2027, 1, 6), NextStep.WAIT),
        (date(2027, 1, 5), NextStep.WAIT),  # they still have the rest of today to pay
        (date(2027, 1, 4), NextStep.CALL),
    ],
)
def test_a_promise_is_respected_until_its_date_passes(pay_by, expected):
    assert next_step(promise_pay_by=pay_by) is expected


def test_strongest_reason_wins():
    # Money has arrived and it is also too late to call. The payment matters more.
    decision = decide(
        replace(CALLABLE, unmatched_amount=12_500, now=datetime(2027, 1, 5, 20, 0)), POLICY
    )
    assert decision.next_step is NextStep.MATCH_PAYMENT
    assert "not matched" in decision.main_reason
    assert sum(not check.passed for check in decision.checks) == 2
