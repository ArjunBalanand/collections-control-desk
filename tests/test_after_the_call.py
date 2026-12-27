"""After the call: promises that are kept or broken, and the decisions people make."""

import json
from dataclasses import replace
from datetime import date, datetime, timedelta

import pytest
from conftest import says, uses
from test_policy_gate import CALLABLE

from control_desk import human_desk, worklist
from control_desk.agent.tools import Context, run_tool
from control_desk.bank_policy import BankPolicy
from control_desk.calls import CallStore
from control_desk.follow_up import new_status
from control_desk.systems.audit import AuditStore
from control_desk.systems.collections import CollectionsSystem, Promise
from control_desk.systems.grievance import GrievanceDesk
from control_desk.systems.loans import LoanSystem
from control_desk.systems.payments import Payment
from control_desk.systems.settings import DeskSettings

POLICY = BankPolicy()


# The rule for a promise to pay by 5 January, without a database


@pytest.mark.parametrize(
    ("day", "still_owed", "change", "expected"),
    [
        (5, 0, {}, "kept"),
        (5, 100, {}, "open"),  # the promised day is not over yet
        (6, 100, {}, "broken"),
        (6, 0, {}, "kept"),
        (6, 100, {"unmatched_amount": 100}, "open"),  # money came but is not linked yet
        (6, 100, {"open_ticket": "payment match"}, "open"),
    ],
)
def test_a_promise(day, still_owed, change, expected):
    promise = Promise(pay_by=date(2027, 1, 5))
    facts = replace(CALLABLE, now=datetime(2027, 1, day, 11), **change)
    assert new_status(promise, still_owed, facts) == expected


# The same through the pages. Case 4 has promised to pay in two days.


def step(session_maker, case_id):
    with session_maker() as session:
        return str(worklist.judge(session, case_id, POLICY).decision.next_step)


def history(session_maker, case_id):
    with session_maker() as session:
        return [entry.event for entry in AuditStore(session).for_case(case_id)]


def test_a_broken_promise_goes_to_a_person(page, session_maker):
    for _ in range(2):
        page.post("/demo-next-day")
    assert step(session_maker, "CASE04") == "Wait"  # they have until the end of the day
    page.post("/demo-next-day")
    assert step(session_maker, "CASE04") == "Human desk"
    page.post("/demo-next-day")
    assert history(session_maker, "CASE04").count("promise broken") == 1


def test_one_reminder_call_before_a_far_off_promise(page, session_maker):
    with session_maker.begin() as session:
        today = DeskSettings(session).now().date()
        CollectionsSystem(session).save_promise(
            "CASE01", 12_500, today + timedelta(days=9), today, today + timedelta(days=7)
        )
    for _ in range(6):
        page.post("/demo-next-day")
    assert step(session_maker, "CASE01") == "Wait"
    page.post("/demo-next-day")
    assert step(session_maker, "CASE01") == "Call"

    # The agent learns that this is the reminder, but only once it knows who is speaking.
    with session_maker.begin() as session:
        call = CallStore(session).start("CASE01", "Ravi Kumar", "Hindi", "v3", "Hello")
        who = {"speaking_to_customer": True, "birth_date": "1981-01-01"}
        result = run_tool(Context(session, call, POLICY), "verify_customer", json.dumps(who))
        assert "reminder call" in result.data["do_next"]
    assert step(session_maker, "CASE01") == "Wait"  # the reminder has been made
    page.post("/demo-next-day")
    assert step(session_maker, "CASE01") == "Wait"


def test_a_kept_promise_ends_the_case(page, session_maker):
    page.post("/cases/CASE04/demo-pay")
    assert step(session_maker, "CASE04") == "Nothing due"
    assert "promise kept" in history(session_maker, "CASE04")


def test_nothing_is_decided_about_a_promise_during_an_outage(page, session_maker):
    page.post("/demo-failure", data={"system": "Payments hub"})
    for _ in range(3):
        page.post("/demo-next-day")
    assert "promise broken" not in history(session_maker, "CASE04")
    page.post("/demo-failure", data={"system": ""})
    page.post("/demo-next-day")
    assert "promise broken" in history(session_maker, "CASE04")


# The human desk. Case 2 paid from their own phone. Case 5 has a dispute.


def decide(page, case_id, action, by="Asha", note="Checked the bank statement"):
    return page.post(f"/desk/{case_id}", data={"action": action, "by": by, "note": note})


def test_the_desk_lists_exactly_the_cases_that_need_a_person(session_maker):
    with session_maker() as session:
        listed = {item.row.case_id for item in human_desk.build(session, POLICY)}
    assert listed == {f"CASE{n:02}" for n in (2, 5, 6, 8, 9, 11, 12)}


def test_a_complaint_stays_on_the_desk_after_the_payment_is_linked(page, model, session_maker):
    """From a real call: "I paid, I have lost my job, and your last caller was rude"."""
    address = page.post("/cases/CASE03/call").url.path
    model.will(
        uses("verify_customer", speaking_to_customer=True, birth_date="1983-03-03"),
        uses("check_payment", reference="7752"),
        uses("open_ticket", kind="hardship", summary="Lost their job"),
        uses("open_ticket", kind="complaint", summary="The last caller was rude"),
        says("I am sorry to hear all of that."),
    )
    page.post(f"{address}/say", data={"text": "All three at once"})
    page.post(f"{address}/end")

    def card():
        with session_maker() as session:
            items = {item.row.case_id: item for item in human_desk.build(session, POLICY)}
            return items["CASE03"].ticket.kind if "CASE03" in items else None

    assert card() == "payment match"
    decide(page, "CASE03", "confirm")
    assert card() == "hardship"
    decide(page, "CASE03", "done")
    assert card() == "complaint"
    decide(page, "CASE03", "done")
    assert card() is None


def test_linking_a_payment_settles_the_loan_and_records_who_did_it(page, session_maker):
    assert "₹4,850" in page.get("/desk").text
    assert decide(page, "CASE02", "confirm").url.path == "/desk"
    assert step(session_maker, "CASE02") == "Nothing due"
    with session_maker() as session:
        assert session.get(Payment, "UPI-7741").loan_id == "LN02"
        assert LoanSystem(session).amount_due("LN02", date.max) == 0
        [entry] = AuditStore(session).for_case("CASE02")
        assert entry.detail["by"] == "Asha"
    # A second click, or a second person, changes nothing.
    assert decide(page, "CASE02", "confirm").status_code == 409


def test_a_payment_that_is_not_theirs_stays_with_a_person(page, session_maker):
    with session_maker.begin() as session:
        GrievanceDesk(session).raise_ticket(
            "LN03", "payment match", "Found by the amount", datetime.now(), ["UPI-7752"]
        )
    decide(page, "CASE03", "not theirs", note="The payer is another customer")
    assert step(session_maker, "CASE03") == "Human desk"
    with session_maker() as session:
        assert session.get(Payment, "UPI-7752").loan_id is None


def test_a_dispute_can_be_closed_and_calls_may_start_again(page, session_maker):
    decide(page, "CASE05", "done", note="Refunded the late fee")
    assert step(session_maker, "CASE05") == "Call"


@pytest.mark.parametrize(
    ("case_id", "action", "by", "note"),
    [
        ("CASE05", "done", " ", "Refunded the fee"),  # nobody's name
        ("CASE05", "done", "Asha", ""),  # no reason
        ("CASE05", "confirm", "Asha", "x"),  # there is no payment
        ("CASE06", "done", "Asha", "x"),  # a bereavement is not something to close
        ("CASE02", "not theirs", "Asha", "x"),  # it came from their own phone
    ],
)
def test_decisions_that_are_refused_change_nothing(page, session_maker, case_id, action, by, note):
    before = step(session_maker, case_id)
    assert decide(page, case_id, action, by, note).status_code == 409
    assert step(session_maker, case_id) == before
    assert "human decision" not in history(session_maker, case_id)


def test_a_half_finished_decision_is_undone(page, session_maker, monkeypatch):
    def fail(self, loan_id, amount):
        raise human_desk.NotAllowed("The loan system refused.")

    monkeypatch.setattr(LoanSystem, "receive", fail)
    assert decide(page, "CASE02", "confirm").status_code == 409
    with session_maker() as session:
        assert session.get(Payment, "UPI-7741").loan_id is None


def test_a_payment_pays_the_oldest_instalment_first(session_maker):
    with session_maker() as session:
        assert LoanSystem(session).receive("LN01", 13_000) == 500
        assert CollectionsSystem(session).get("CASE01")
        assert LoanSystem(session).oldest_unpaid_date("LN01") is None
