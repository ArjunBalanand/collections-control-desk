"""Each tool, its rules, and what it does when it is called wrongly, twice, or during an outage."""

import json
from datetime import timedelta

import pytest
from sqlalchemy import func, select

from control_desk.agent.tools import Context, run_tool
from control_desk.bank_policy import BankPolicy
from control_desk.calls import CallStore
from control_desk.systems.collections import CollectionsSystem, Promise
from control_desk.systems.grievance import GrievanceDesk, Ticket
from control_desk.systems.loans import Instalment
from control_desk.systems.payments import Payment, PaymentLink
from control_desk.systems.settings import DeskSettings

BIRTH_DATE = {3: "1983-03-03"}


@pytest.fixture
def ctx(session_maker):
    """A call that has just started with customer 3, whose payment came from another phone."""
    with session_maker() as session:
        call = CallStore(session).start("CASE03", "Imran Shaikh", "Hindi", "v1", "Hello")
        yield Context(session, call, BankPolicy())


@pytest.fixture
def verified(ctx):
    assert use(ctx, "verify_customer", speaking_to_customer=True, birth_date=BIRTH_DATE[3]).ok
    return ctx


def use(ctx, name, **inputs):
    return run_tool(ctx, name, json.dumps(inputs))


def count(ctx, table):
    return ctx.session.scalar(select(func.count()).select_from(table))


def in_days(ctx, days):
    return (ctx.now.date() + timedelta(days=days)).isoformat()


# Who is on the line


def test_verifying_releases_the_loan_details(ctx):
    result = use(ctx, "verify_customer", speaking_to_customer=True, birth_date=BIRTH_DATE[3])
    assert result.ok and ctx.call.verified
    assert result.data["amount_due"] == 18_200


def test_a_wrong_birth_date_releases_nothing(ctx):
    result = use(ctx, "verify_customer", speaking_to_customer=True, birth_date="1990-01-01")
    assert not result.ok and not ctx.call.verified
    assert "18200" not in result.as_json() and "1983" not in result.as_json()


def test_guessing_is_cut_off_even_if_the_third_guess_is_right(ctx):
    for _ in range(2):
        use(ctx, "verify_customer", speaking_to_customer=True, birth_date="1990-01-01")
    result = use(ctx, "verify_customer", speaking_to_customer=True, birth_date=BIRTH_DATE[3])
    assert not result.ok and not ctx.call.verified


def test_someone_else_learns_nothing(ctx):
    result = use(ctx, "verify_customer", speaking_to_customer=False)
    assert not ctx.call.verified and ctx.call.wrong_person
    assert "amount_due" not in result.data


def test_passing_the_phone_to_someone_else_removes_the_verification(verified):
    use(verified, "verify_customer", speaking_to_customer=False)
    assert not use(verified, "send_payment_link").ok


@pytest.mark.parametrize(
    ("tool", "inputs"),
    [
        ("check_payment", {}),
        ("record_promise", {"pay_by": "2030-01-01"}),
        ("send_payment_link", {}),
        ("open_ticket", {"kind": "hardship", "summary": "Lost their job"}),
    ],
)
def test_nothing_about_the_loan_works_before_verification(ctx, tool, inputs):
    result = use(ctx, tool, **inputs)
    assert not result.ok
    assert "not verified" in result.data["reason"]


# "I already paid"


def test_a_payment_from_another_phone_is_found_by_its_reference(verified):
    assert not use(verified, "check_payment").ok
    result = use(verified, "check_payment", reference="upi-7752 ")
    assert result.ok and result.data["covers_amount_due"]
    assert GrievanceDesk(verified.session).open_ticket("LN03").kind == "payment match"


def test_a_guessed_reference_reveals_nothing(verified):
    # UPI-7741 is a real payment, but it is another customer's and for a different amount.
    assert not use(verified, "check_payment", reference="UPI-7741").ok


def test_a_payment_already_used_for_another_loan_is_not_offered(verified):
    verified.session.get(Payment, "UPI-7752").loan_id = "LN01"
    assert not use(verified, "check_payment", reference="UPI-7752").ok


def test_a_found_payment_still_stops_calls_when_the_ticket_cannot_be_raised(verified, monkeypatch):
    from control_desk.agent import tools
    from control_desk.systems.outage import SystemDown

    def down(session):
        raise SystemDown("Grievance desk")

    monkeypatch.setattr(tools, "GrievanceDesk", down)
    assert use(verified, "check_payment", reference="UPI-7752").ok
    assert "18,200" in CallStore(verified.session).waiting_for_person("CASE03")


# Promises and links


def test_a_promise_is_for_the_full_amount(verified):
    assert use(verified, "record_promise", pay_by=in_days(verified, 2)).ok
    promise = CollectionsSystem(verified.session).open_promise("CASE03")
    assert promise.amount == 18_200


@pytest.mark.parametrize(("days", "allowed"), [(-1, False), (0, True), (7, True), (8, False)])
def test_promise_dates(verified, days, allowed):
    assert use(verified, "record_promise", pay_by=in_days(verified, days)).ok is allowed


def test_repeating_a_tool_does_nothing_new(verified):
    for _ in range(2):
        use(verified, "send_payment_link")
        use(verified, "record_promise", pay_by=in_days(verified, 2))
        use(verified, "open_ticket", kind="complaint", summary="The caller was rude")
    assert count(verified, PaymentLink) == 1
    new_promises = select(Promise).where(Promise.case_id == "CASE03")
    assert len(verified.session.scalars(new_promises).all()) == 1
    assert count(verified, Ticket) == 2  # this one, and the dispute that the demo starts with


def test_changing_the_date_replaces_the_promise(verified):
    use(verified, "record_promise", pay_by=in_days(verified, 2))
    use(verified, "record_promise", pay_by=in_days(verified, 4))
    promise = CollectionsSystem(verified.session).open_promise("CASE03")
    assert promise.pay_by.isoformat() == in_days(verified, 4)


def test_the_link_uses_the_latest_amount(verified):
    use(verified, "send_payment_link")
    # Part of the money arrives while the customer is still talking.
    query = select(Instalment).where(Instalment.loan_id == "LN03")
    verified.session.scalars(query).one().paid = 8_200
    verified.session.flush()
    assert use(verified, "send_payment_link").data["amount"] == 10_000
    live = select(PaymentLink).where(PaymentLink.status == "live")
    assert [link.amount for link in verified.session.scalars(live)] == [10_000]


def test_no_link_or_promise_after_hardship(verified):
    assert use(verified, "open_ticket", kind="hardship", summary="Lost their job").ok
    assert not use(verified, "send_payment_link").ok
    assert not use(verified, "record_promise", pay_by=in_days(verified, 1)).ok


# Mistakes by the model, and outages


@pytest.mark.parametrize(
    ("name", "arguments"),
    [
        ("waive_fee", "{}"),
        ("record_promise", "not json"),
        ("record_promise", '{"pay_by": "Friday"}'),
        ("record_promise", '{"pay_by": "2026-12-25", "amount": 1}'),
        ("open_ticket", '{"kind": "waiver", "summary": "wants a discount"}'),
    ],
)
def test_bad_requests_are_refused_with_advice(verified, name, arguments):
    result = run_tool(verified, name, arguments)
    assert not result.ok
    assert result.data["do_next"]


def test_when_payments_are_down_the_agent_is_told_not_to_guess(verified):
    DeskSettings(verified.session).break_system("Payments hub")
    result = use(verified, "check_payment")
    assert not result.ok
    assert "do not ask for payment" in result.data["do_next"]


def test_handing_over_works_when_a_bank_system_is_down(ctx):
    DeskSettings(ctx.session).break_system("Loan system")
    assert use(ctx, "hand_to_human", reason="Wants to speak to a person").ok


def test_verification_is_not_saved_if_the_loan_cannot_be_read(ctx):
    DeskSettings(ctx.session).break_system("Loan system")
    assert not use(ctx, "verify_customer", speaking_to_customer=True, birth_date=BIRTH_DATE[3]).ok
    assert not ctx.call.verified
