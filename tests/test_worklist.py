"""Runs the made-up bank through the real systems, gate and pages."""

import pytest

from control_desk import seed, worklist
from control_desk.bank_policy import BankPolicy
from control_desk.policy_gate import NextStep
from control_desk.systems.audit import AuditStore

EXPECTED = {
    "CASE01": NextStep.CALL,
    "CASE02": NextStep.MATCH_PAYMENT,
    "CASE03": NextStep.CALL,
    "CASE04": NextStep.WAIT,  # promise still open
    "CASE05": NextStep.HUMAN,  # dispute
    "CASE06": NextStep.HUMAN,  # bereavement
    "CASE07": NextStep.WAIT,  # called five times this week
    "CASE08": NextStep.HUMAN,  # asked not to be called
    "CASE09": NextStep.HUMAN,  # 43 days late
    "CASE10": NextStep.CALL,  # due in two days
    "CASE11": NextStep.HUMAN,  # no consent record
    "CASE12": NextStep.HUMAN,  # broke a promise
}


def test_each_made_up_customer_gets_the_expected_step(session_maker):
    with session_maker() as session:
        rows = worklist.build(session, BankPolicy())
    assert {row.facts.case_id: row.decision.next_step for row in rows} == EXPECTED


def test_recording_writes_one_reasoned_entry_per_case(page, session_maker):
    page.post("/record")
    with session_maker() as session:
        for case_id, step in EXPECTED.items():
            [entry] = AuditStore(session).for_case(case_id)
            assert entry.detail["next_step"] == step
            assert entry.detail["reason"]


def test_kill_switch_stops_every_call(page):
    assert 'class="step go">Call' in page.get("/").text
    text = page.post("/kill-switch", data={"paused": "true"}).text
    assert 'class="step go">Call' not in text
    assert "The kill switch is on" in text


def test_demo_time_after_hours_stops_every_call(page):
    text = page.post("/demo-time", data={"time": "19:05"}).text
    assert 'class="step go">Call' not in text


def test_bad_time_and_unknown_case_are_refused(page):
    assert page.post("/demo-time", data={"time": "late"}).status_code == 422
    assert page.get("/cases/NOPE").status_code == 404


def test_case_page_shows_the_unmatched_payment(page):
    assert (
        "₹4,850 from this customer has arrived but is not matched" in page.get("/cases/CASE02").text
    )


@pytest.mark.parametrize(
    "down, name, due",
    [
        ("Payments hub", True, True),
        ("Consent registry", True, True),
        ("Grievance desk", True, True),
        ("CRM", False, True),
        ("Loan system", False, False),  # the loan leads to the customer, so both are lost
    ],
)
def test_an_outage_stops_calls_but_hides_only_what_is_down(page, down, name, due):
    worklist_page = page.post("/demo-failure", data={"system": down}).text
    case_page = page.get("/cases/CASE02").text
    for text in (worklist_page, case_page):
        assert f"The {down} is not answering" in text
        assert ("Priya Nair" in text) == name
        assert ("₹4,850" in text) == due
    assert 'class="step go">Call' not in worklist_page
    assert "Start the call" not in case_page


def test_reset_can_run_twice(session_maker):
    with session_maker.begin() as session:
        seed.reset(session)
        seed.reset(session)
        assert len(worklist.build(session, BankPolicy())) == 12
