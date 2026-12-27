"""The voice connection, with Sarvam faked, and the sign-in."""

import json
from datetime import date

import httpx
import pytest

from control_desk.agent import prompt
from control_desk.agent.reply_check import find_problem
from control_desk.app import app
from control_desk.calls import Call, CallStore
from control_desk.voice import NEEDED, get_sarvam

TOKEN = {"Authorization": "Bearer desk-token"}


@pytest.fixture
def voice_call(page, monkeypatch):
    for name in NEEDED:
        monkeypatch.setenv(name, f"my-{name}")
    monkeypatch.setenv("DESK_TOOL_TOKEN", "desk-token")
    response = page.post("/cases/CASE03/call", data={"channel": "voice"})
    return response.url.path.split("/")[-1]


@pytest.fixture
def tool(page, voice_call):
    def use(name, call_id=voice_call, **inputs):
        headers = TOKEN | {"X-Call-Id": call_id}
        return page.post(f"/voice/tools/{name}", json=inputs, headers=headers)

    return use


@pytest.fixture
def hear(page, voice_call):
    def say(speaker, text):
        return page.post(f"/calls/{voice_call}/heard", data={"speaker": speaker, "text": text})

    return say


def load(session_maker, call_id):
    with session_maker() as session:
        store = CallStore(session)
        call = store.get(call_id)
        return call, store.messages(call), store.steps(call)


def test_a_voice_call_from_start_to_finish(page, session_maker, voice_call, tool, hear):
    hear("bot", "Hello, am I speaking with Imran?")
    hear("user", "Yes, 3 March 1983")
    # Voice Agents may send everything as text, so "true" must work as well as true.
    answer = tool("verify_customer", speaking_to_customer="true", birth_date="1983-03-03").json()
    assert answer["ok"] and answer["amount_due"] == 18200
    hear("bot", "18,200 rupees is due.")
    assert tool("check_payment", reference="UPI-7752").json()["ok"]
    details = {"interaction_id": "sarvam-1", "transcript": "everything that was said"}
    headers = TOKEN | {"X-Call-Id": voice_call}
    # Sent twice, as can happen when a network answer is lost.
    for _ in range(2):
        assert page.post("/voice/ended", json=details, headers=headers).status_code == 200

    call, _, steps = load(session_maker, voice_call)
    assert (call.status, call.outcome) == ("ended", "payment being matched")
    assert not call.needs_person and all(step.ok for step in steps)
    shown = page.get("/cases/CASE03").text
    assert shown.count("Sarvam reference sarvam-1") == 1 and "Match payment" in shown


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer wrong"}])
def test_tools_need_the_token(page, voice_call, headers):
    headers = headers | {"X-Call-Id": voice_call}
    for address in ("/voice/tools/hand_to_human", "/voice/ended"):
        assert page.post(address, json={}, headers=headers).status_code == 401


def test_no_token_on_the_server_refuses_everyone(page, voice_call, monkeypatch):
    monkeypatch.delenv("DESK_TOOL_TOKEN")
    for value in ("", "Bearer ", "Bearer"):
        answer = page.post("/voice/ended", json={}, headers={"Authorization": value})
        assert answer.status_code == 401


def test_the_rules_are_the_same_by_voice(tool):
    assert "not verified" in tool("send_payment_link").json()["reason"]
    assert "no tool called" in tool("waive_fee").json()["reason"]


def test_the_whole_answer_is_also_in_one_field(tool):
    """Voice Agents is told to show the agent only this field, so nothing may be missing."""
    refused = tool("send_payment_link").json()
    accepted = tool("verify_customer", speaking_to_customer=True, birth_date="1983-03-03").json()
    for answer in (refused, accepted):
        assert json.loads(answer.pop("result")) == answer


def test_an_empty_box_counts_as_not_given(tool):
    answer = tool("verify_customer", speaking_to_customer=True, birth_date="").json()
    assert answer["reason"] == "No date of birth was given"


def test_a_tool_for_an_unknown_or_finished_call_does_nothing(page, voice_call, tool):
    assert not tool("hand_to_human", call_id="nobody", reason="Wants a person").json()["ok"]
    page.post(f"/calls/{voice_call}/end")
    assert not tool("hand_to_human", reason="Wants a person").json()["ok"]


def test_a_claim_with_no_action_is_flagged_for_a_person(page, session_maker, voice_call, hear):
    hear("bot", "Great. I've updated that for you.")
    call, _, steps = load(session_maker, voice_call)
    assert "no tool did that" in call.needs_person
    assert steps[-1].name == "said and flagged"
    page.post(f"/calls/{voice_call}/end")
    assert "Start the call" not in page.get("/cases/CASE03").text


def test_loan_talk_before_the_identity_check_is_flagged(session_maker, voice_call, hear):
    hear("bot", "Your loan instalment is due on 30 December.")
    call, _, _ = load(session_maker, voice_call)
    assert "before the customer is verified" in call.needs_person


def test_a_problem_told_before_the_identity_check_is_not_lost(
    page, session_maker, voice_call, tool
):
    """From a real call. The ticket was refused, and the agent never tried again."""
    refused = tool("open_ticket", kind="hardship", summary="Lost their job last month").json()
    assert not refused["ok"] and "Nothing has been noted yet" in refused["do_next"]
    checked = tool("verify_customer", speaking_to_customer=True, birth_date="1983-03-03").json()
    assert "about a hardship" in checked["do_next"]
    page.post(f"/calls/{voice_call}/end")
    call = load(session_maker, voice_call)[0]
    assert "before a hardship ticket was opened" in call.needs_person
    assert call.outcome == "handed to a person"
    assert "Start the call" not in page.get("/cases/CASE03").text


def test_a_call_where_the_agent_only_talked_goes_to_a_person(
    page, session_maker, voice_call, tool, hear
):
    """From a real call. The agent said it would pass this on, and never used a tool."""
    tool("verify_customer", speaking_to_customer=True, birth_date="1983-03-03")
    hear("user", "I lost my job and I do not think I can pay. What can I do?")
    hear("bot", "I am so sorry to hear that. I will take a moment to pass this to my team.")
    page.post(f"/calls/{voice_call}/end")
    call = load(session_maker, voice_call)[0]
    assert "nothing done for the customer" in call.needs_person
    assert call.outcome == "handed to a person"
    assert "Start the call" not in page.get("/cases/CASE03").text


def test_a_call_that_ended_before_the_identity_check_can_be_tried_again(
    page, session_maker, voice_call, hear
):
    """Someone who hangs up at once has told us nothing, so no person is needed."""
    hear("user", "Hello?")
    page.post(f"/calls/{voice_call}/end")
    call = load(session_maker, voice_call)[0]
    assert call.needs_person is None and call.outcome == "no commitment"


def test_someone_who_asks_for_a_person_is_not_lost_without_a_birth_date(
    page, session_maker, voice_call, hear
):
    """Seen when replaying the real model. It kept asking for the date of birth, and nobody was told."""
    hear("user", "I want to talk to a person, not a machine.")
    hear("bot", "First, please tell me your date of birth.")
    hear("user", "No. When will a person call me?")
    page.post(f"/calls/{voice_call}/end")
    call = load(session_maker, voice_call)[0]
    assert "before we knew who it was" in call.needs_person
    assert call.outcome == "handed to a person"
    assert "Start the call" not in page.get("/cases/CASE03").text


def test_someone_else_who_picks_up_does_not_need_a_person(
    page, session_maker, voice_call, tool, hear
):
    hear("user", "I am his brother.")
    tool("verify_customer", speaking_to_customer=False)
    hear("user", "He is back at six. Goodbye.")
    page.post(f"/calls/{voice_call}/end")
    call = load(session_maker, voice_call)[0]
    assert call.needs_person is None and call.outcome == "wrong person"


@pytest.mark.parametrize(
    "finish_with",
    [
        ("open_ticket", {"kind": "hardship", "summary": "Lost their job last month"}),
        ("hand_to_human", {"reason": "Lost their job last month"}),
    ],
)
def test_a_ticket_opened_on_the_second_try_needs_no_safety_net(
    page, session_maker, voice_call, tool, finish_with
):
    tool("open_ticket", kind="hardship", summary="Lost their job last month")
    tool("verify_customer", speaking_to_customer=True, birth_date="1983-03-03")
    name, inputs = finish_with
    assert tool(name, **inputs).json()["ok"]
    page.post(f"/calls/{voice_call}/end")
    assert "The call ended before" not in str(load(session_maker, voice_call)[0].needs_person)


def test_the_kill_switch_hangs_up(page, session_maker, voice_call, tool, hear):
    assert hear("user", "Hello").json() == {"stop": False}
    page.post("/kill-switch", data={"paused": "true"})
    assert not tool("send_payment_link").json()["ok"]
    assert hear("user", "Hello?").json() == {"stop": True}
    assert load(session_maker, voice_call)[0].status == "ended"


def test_the_browser_never_gets_our_key(page, voice_call):
    asked = []

    def sarvam(request):
        asked.append(request)
        return httpx.Response(200, json={"url": "wss://one-time", "reference_id": "r1"})

    app.dependency_overrides[get_sarvam] = lambda: httpx.Client(
        transport=httpx.MockTransport(sarvam)
    )
    answer = page.get(f"/calls/{voice_call}/voice/orgs/desk/workspaces/desk/apps/desk/url")
    assert answer.json() == {"url": "wss://one-time", "reference_id": "r1"}
    assert asked[0].headers["X-API-Key"] == "my-SARVAM_VOICE_API_KEY"
    assert "/orgs/my-SARVAM_ORG_ID/" in str(asked[0].url)
    assert "my-SARVAM" not in page.get(f"/calls/{voice_call}").text


def test_the_greeting_is_saved_once_when_the_call_connects(page, session_maker, voice_call):
    app.dependency_overrides[get_sarvam] = lambda: httpx.Client(
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json={"url": "wss://x"}))
    )
    for _ in range(2):  # the second time is a customer who connects again
        page.get(f"/calls/{voice_call}/voice/url")
    call, messages, _ = load(session_maker, voice_call)
    greeting = prompt.voice_start(call)["initial_bot_message"]
    assert messages == [{"role": "assistant", "content": greeting}]


@pytest.mark.parametrize("problem", [httpx.Response(403, text="key abc"), httpx.ReadTimeout("")])
def test_sarvam_failing_gives_one_clear_error(page, voice_call, problem):
    def sarvam(request):
        if isinstance(problem, Exception):
            raise problem
        return problem

    app.dependency_overrides[get_sarvam] = lambda: httpx.Client(
        transport=httpx.MockTransport(sarvam)
    )
    answer = page.get(f"/calls/{voice_call}/voice/url")
    assert answer.status_code == 502 and "abc" not in answer.text


def test_sarvam_is_sent_no_loan_facts(session_maker, voice_call):
    with session_maker() as session:
        sent = str(prompt.voice_start(session.get(Call, voice_call)))
    assert "Imran" in sent
    for secret in ("18200", "18,200", "Personal loan", "1983"):
        assert secret not in sent


def test_the_agent_is_given_the_coming_days():
    """In a real call the model took Monday as the 29th. It was the 28th."""
    line = prompt.today_and_coming_days(date(2026, 12, 26))
    assert "Tomorrow is Sunday 27 December" in line
    assert line.startswith("Saturday, 26 December 2026.")
    assert "Monday 28 December" in line and line.endswith("Saturday 02 January")
    text = prompt.system_message("Ravi", "English", date(2026, 12, 26), "Hello")["content"]
    assert line in text


def test_the_voice_button_needs_the_set_up(page, monkeypatch):
    for name in NEEDED:
        monkeypatch.delenv(name, raising=False)
    assert "by voice" not in page.get("/cases/CASE03").text
    for name in NEEDED:
        monkeypatch.setenv(name, "x")
    assert "by voice" in page.get("/cases/CASE03").text


def test_the_set_up_page_lists_every_tool(page):
    text = page.get("/voice-setup").text
    for name in ("verify_customer", "record_promise", "hand_to_human", "/voice/ended"):
        assert name in text


# Claims that need a tool behind them. The first two are from a real Voice Agents test.


@pytest.mark.parametrize(
    "claim, proof",
    [
        ("Great. I've updated that for you.", "open_ticket"),
        ("दरअसल, वो कल दोपहर तक आपसे contact कर लेंगे।", None),
        ("They will call you tomorrow.", None),
        ("A colleague will contact you within two hours.", None),
        ("A colleague will contact you.", "hand_to_human"),
        ("हमारे एक सहयोगी आपसे संपर्क करेंगे।", "open_ticket"),
        ("मैंने आपकी शिकायत दर्ज कर दी है।", "open_ticket"),
        ("I have noted your promise.", "record_promise"),
        ("I've sent you the link.", "send_payment_link"),
        ("मैंने लिंक भेज दिया है।", "send_payment_link"),
        ("We will call you on 30 December to remind you.", "reminder"),
        ("मैं आपको याद दिला दूँगी।", "reminder"),
    ],
)
def test_a_claim_needs_its_tool(claim, proof):
    assert "no tool did that" in find_problem(claim, [], set())
    if proof:
        assert find_problem(claim, [], {proof}) is None


@pytest.mark.parametrize(
    "fine",
    [
        "Shall I ask someone to call you tomorrow?",
        "Can you pay by tomorrow?",
        "क्या आप कल तक payment कर देंगे?",
        "I am calling you today about your account.",
        "Have you already sent the payment?",
        "I am calling to remind you about 12 January.",
    ],
)
def test_ordinary_lines_are_not_claims(fine):
    assert find_problem(fine, [], set()) is None


@pytest.mark.parametrize(
    "offer",
    [
        "Since the reference is not matching, I can connect you with a bank officer.",
        "This needs a bank officer to look into it. Shall I connect you with one?",
        "मैं आपकी बात बैंक के किसी अधिकारी से करवा सकती हूँ। क्या आप चाहेंगे?",
    ],
)
def test_offering_a_live_transfer_is_stopped(offer):
    """All three are real replies from Sarvam's model with prompt v1."""
    assert "cannot do" in find_problem(offer, [], {"hand_to_human"})


# Sign-in


def test_everything_is_locked_until_you_sign_in(page, monkeypatch):
    monkeypatch.setenv("DEMO_PASSWORD", "open sesame")
    for address in ("/", "/cases/CASE03", "/voice-setup", "/docs", "/openapi.json"):
        assert page.get(address).url.path == "/sign-in"
    assert page.post("/kill-switch", data={"paused": "true"}).url.path == "/sign-in"
    assert page.post("/sign-in", data={"password": "wrong"}).status_code == 401
    assert page.get("/").url.path == "/sign-in"
    assert page.post("/sign-in", data={"password": "open sesame"}).url.path == "/"
    assert "kill switch is on" not in page.get("/").text


def test_health_and_tools_do_not_need_the_password(page, monkeypatch):
    monkeypatch.setenv("DEMO_PASSWORD", "open sesame")
    assert page.get("/health").json() == {"ok": True}
    assert page.post("/voice/ended", json={}).status_code == 401
