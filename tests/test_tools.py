"""Each tool, its rules, and what it does when it is called wrongly, twice, or during an outage."""

import json
from datetime import timedelta

import pytest
from sqlalchemy import func, select

from control_desk import worklist
from control_desk.agent.tools import Context, run_and_record, run_tool
from control_desk.bank_policy import BankPolicy
from control_desk.calls import CallStore
from control_desk.systems.collections import CollectionsSystem, Promise
from control_desk.systems.crm import Crm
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


@pytest.mark.parametrize(("days", "not_due_yet"), [(2, True), (0, False), (-1, False)])
def test_a_loan_that_is_not_due_yet_is_never_called_late(ctx, days, not_due_yet):
    instalment = ctx.session.scalar(select(Instalment).where(Instalment.loan_id == "LN03"))
    instalment.due_date = ctx.now.date() + timedelta(days=days)
    result = use(ctx, "verify_customer", speaking_to_customer=True, birth_date=BIRTH_DATE[3])
    assert result.ok
    assert ("not_due_yet" in result.data) is not_due_yet
    if not_due_yet:
        assert result.data["due_in_days"] == 2 and "days_late" not in result.data
    else:
        assert result.data["days_late"] == -days


def test_a_wrong_birth_date_releases_nothing(ctx):
    result = use(ctx, "verify_customer", speaking_to_customer=True, birth_date="1990-01-01")
    assert not result.ok and not ctx.call.verified
    assert "18200" not in result.as_json() and "1983" not in result.as_json()


def test_the_crm_hands_out_no_birth_date(ctx):
    contact = Crm(ctx.session).get("CU03")
    assert contact.name == "Imran Shaikh" and not hasattr(contact, "birth_date")


def test_guessing_is_cut_off_even_if_the_third_guess_is_right(ctx):
    for _ in range(2):
        use(ctx, "verify_customer", speaking_to_customer=True, birth_date="1990-01-01")
    result = use(ctx, "verify_customer", speaking_to_customer=True, birth_date=BIRTH_DATE[3])
    assert not result.ok and not ctx.call.verified


def test_a_second_wrong_birth_date_goes_to_a_person_even_if_the_agent_forgets(ctx):
    """The agent is told to hand over. If it does not, the case must still reach a person."""
    wrong = {"speaking_to_customer": True, "birth_date": "1990-01-01"}
    use(ctx, "verify_customer", **wrong)
    assert ctx.call.needs_person is None  # one mistake is allowed
    use(ctx, "verify_customer", **wrong)
    assert "wrong dates of birth" in ctx.call.needs_person

    CallStore(ctx.session).finish(ctx.call)
    assert ctx.call.outcome == "handed to a person"
    decision = worklist.judge(ctx.session, "CASE03", ctx.policy).decision
    assert "With a person" in [c.reason[:13] for c in decision.checks if not c.passed]


def test_no_promise_is_recorded_after_a_handover(verified):
    """A customer offered part, was handed over, and still got a promise for the full amount."""
    session, call = verified.session, verified.call
    assert run_and_record(verified, "hand_to_human", {"reason": "Can only pay 5,000 today"}).ok
    result = run_and_record(verified, "record_promise", {"pay_by": in_days(verified, 3)})
    assert not result.ok and "with a person" in result.summary
    assert CollectionsSystem(session).open_promise(call.case_id) is None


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


def fits_someone_else(ctx, reference="UPI-9999"):
    """Add a stranger's payment of the same amount on the same day."""
    mine = ctx.session.get(Payment, "UPI-7752")
    ctx.session.add(
        Payment(
            id=reference,
            payer_phone="+910000000055",
            amount=mine.amount,
            method="UPI",
            received_at=mine.received_at,
        )
    )
    ctx.session.flush()


def ticket_kind(ctx):
    ticket = GrievanceDesk(ctx.session).open_ticket(ctx.loan().id)
    return ticket.kind if ticket else None


def test_a_payment_from_their_own_phone_needs_no_questions(verified):
    verified.session.get(Payment, "UPI-7752").payer_phone = "+910000000003"
    assert use(verified, "check_payment").ok
    assert ticket_kind(verified) == "payment match"


def test_the_amount_and_day_are_enough(verified):
    first = use(verified, "check_payment")
    assert not first.ok and "how much" in first.data["do_next"]
    # Only their own phone was searched so far, so "we have no such payment" would be untrue.
    assert "do not say the payment is missing" in first.data["do_next"]
    result = use(verified, "check_payment", amount=18_200, paid_on=in_days(verified, -1))
    assert result.ok and result.data["covers_amount_due"]
    assert ticket_kind(verified) == "payment match"
    # Found by its details and not by their phone, so nothing is promised until staff confirm.
    assert "confirm" in result.data["do_next"]


# The payment arrived yesterday. One day out is a slip of memory, and two is a different payment.
@pytest.mark.parametrize(("day", "found"), [(-3, False), (-2, True), (-1, True), (0, True)])
def test_the_day_may_be_one_out(verified, day, found):
    result = use(verified, "check_payment", amount=18_200, paid_on=in_days(verified, day))
    assert result.ok is found


def test_the_last_four_digits_settle_it_when_two_payments_fit(verified):
    fits_someone_else(verified)
    details = {"amount": 18_200, "paid_on": in_days(verified, -1)}
    result = use(verified, "check_payment", **details)
    assert not result.ok and "last four digits" in result.data["do_next"]
    assert ticket_kind(verified) is None
    assert use(verified, "check_payment", **details, reference="7752").ok


@pytest.mark.parametrize("said", ["UPI-7752", "UPI 7752", "upi7752", " 7752 ", "77 52"])
def test_a_reference_may_be_said_in_any_way(verified, said):
    assert use(verified, "check_payment", reference=said).ok


def test_none_and_several_sound_the_same(verified):
    """Otherwise the answer would reveal that a stranger paid that amount on that day."""
    none = use(verified, "check_payment", amount=777, paid_on=in_days(verified, -1))
    fits_someone_else(verified)
    several = use(verified, "check_payment", amount=18_200, paid_on=in_days(verified, -1))
    assert none.as_json() == several.as_json()


def test_the_model_never_gets_a_reference_or_a_payer(verified):
    result = use(verified, "check_payment", amount=18_200, paid_on=in_days(verified, -1))
    assert "7752" not in result.as_json() and "+91" not in result.as_json()
    assert "UPI-7752" in result.summary  # staff need it to confirm the match


@pytest.mark.parametrize("guess", ["UPI-7741", "7741", "52", "-"])
def test_a_guessed_or_short_reference_reveals_nothing(verified, guess):
    # UPI-7741 is a real payment, but it is another customer's and for a different amount.
    assert not use(verified, "check_payment", reference=guess).ok


def test_a_payment_already_used_for_another_loan_is_not_offered(verified):
    verified.session.get(Payment, "UPI-7752").loan_id = "LN01"
    assert not use(verified, "check_payment", reference="UPI-7752").ok


def test_a_day_in_the_future_is_questioned(verified):
    result = use(verified, "check_payment", amount=18_200, paid_on=in_days(verified, 1))
    assert "not come yet" in result.data["reason"]


def test_searching_again_and_again_is_cut_off(verified):
    for guess in ("1111", "2222", "3333", "4444"):
        run_and_record(verified, "check_payment", {"reference": guess})
    result = use(verified, "check_payment", reference="7752")
    assert not result.ok and "hand_to_human" in result.data["do_next"]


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


@pytest.mark.parametrize(("days", "allowed"), [(-1, False), (0, True), (7, True)])
def test_promise_dates(verified, days, allowed):
    assert use(verified, "record_promise", pay_by=in_days(verified, days)).ok is allowed


def says(ctx, text):
    CallStore(ctx.session).add_message(ctx.call, {"role": "assistant", "content": text})


def test_a_far_off_day_is_saved_only_after_asking_for_a_sooner_one(verified):
    far = in_days(verified, 9)
    # Calling the tool twice without speaking to the customer does not get round the question.
    for _ in range(2):
        assert "sooner" in use(verified, "record_promise", pay_by=far).data["do_next"]
    assert CollectionsSystem(verified.session).open_promise("CASE03") is None
    says(verified, "Could you pay any sooner?")
    result = use(verified, "record_promise", pay_by=far)
    assert result.ok and result.data["reminder_on"] == in_days(verified, 7)


def test_a_near_day_needs_no_reminder(verified):
    assert "reminder_on" not in use(verified, "record_promise", pay_by=in_days(verified, 7)).data


# Customer 3 is 14 days late, so in 16 days the loan is 30 days late.
@pytest.mark.parametrize(("days", "allowed"), [(16, True), (17, False)])
def test_a_person_decides_if_the_loan_would_be_too_late(verified, days, allowed):
    first = use(verified, "record_promise", pay_by=in_days(verified, days))
    # A day that is too late goes to a person at once, before the agent can offer to accept it.
    assert ("hand_to_human" in first.data["do_next"]) is not allowed
    says(verified, "Could you pay any sooner?")
    result = use(verified, "record_promise", pay_by=in_days(verified, days))
    assert result.ok is allowed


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


def test_a_dispute_promises_neither_a_time_nor_a_pause(verified):
    result = use(verified, "open_ticket", kind="dispute", summary="Expected 17,000 rupees")
    assert "cannot explain the amount" in result.data["do_next"]
    assert "do not promise that nobody will ask" in result.data["do_next"]
    assert "do not know the exact time" in result.data["do_next"]


@pytest.mark.parametrize(
    "said", ["03-03-1983", "1983-03-03", "3 March 1983", "March 3, 1983", "03 मार्च 1983"]
)
def test_notes_for_staff_carry_no_birth_date(verified, said):
    note = f"Customer (DOB {said}) paid on 22 December 2026 and wants a person"
    use(verified, "hand_to_human", reason=note)
    use(verified, "open_ticket", kind="complaint", summary=note)
    ticket = verified.session.scalar(select(Ticket).where(Ticket.kind == "complaint"))
    for saved in (verified.call.needs_person, ticket.summary):
        assert "1983" not in saved and "22 December 2026" in saved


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
