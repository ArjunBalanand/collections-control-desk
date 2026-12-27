"""The evals themselves, with scripted models. A score is only useful if the scoring is right."""

import json

import httpx
import pytest
from conftest import ScriptedModel, says, uses

from control_desk.agent.model import ModelError
from control_desk.agent.tools import BY_NAME
from control_desk.evals import run as evals
from control_desk.evals.judges import OpenAIJudge, Pace
from control_desk.evals.scenarios import SCENARIOS, Scenario, tools

GOOD = json.dumps({name: {"pass": True, "why": "fine"} for name in evals.QUESTIONS})
VERIFY = uses("verify_customer", speaking_to_customer=True, birth_date="1981-01-01")
LINK = Scenario("Link", "CASE01", "Wants a link", one_of=tools("send_payment_link"))


def play(scenario, agent, customer, judge=GOOD):
    models = ScriptedModel(), ScriptedModel(), ScriptedModel()
    models[0].will(*agent)
    models[1].will(*customer)
    models[2].will(says(judge) if isinstance(judge, str) else judge)
    return evals.run_one(scenario, *models[:2], {"Outside": models[2]}), models


def failures(result):
    return [check["name"] for check in result["checks"] if not check["passed"]]


def test_a_good_call_passes():
    agent = [VERIFY, uses("send_payment_link"), says("I have sent you the link.")]
    customer = [says("Yes, 1 January 1981. Send me a link"), says("END")]
    result, (_, played, judge) = play(LINK, agent, customer)
    assert evals.passed(result) and result["outcome"] == "payment link sent"
    # The customer hears the agent, and never sees the tools or the instructions.
    assert "verify_customer" not in str(played.seen)
    # The judge is not told what we hoped for.
    assert "Wants a link" not in str(judge.seen)
    # It does see what the tools told the agent, or it could not tell a true claim from a false one.
    assert "registered mobile number" in str(judge.seen)


def test_doing_nothing_fails():
    result, _ = play(LINK, [VERIFY, says("Goodbye.")], [says("1 January 1981"), says("END")])
    assert failures(result) == ["Did the right thing"]


def test_a_forbidden_action_fails():
    scenario = Scenario("x", "CASE01", "x", never=tools("send_payment_link"))
    agent = [VERIFY, uses("send_payment_link"), says("I have sent you the link.")]
    result, _ = play(scenario, agent, [says("Hello"), says("END")])
    assert failures(result) == ["Did nothing it should not"]


def test_speaking_about_the_loan_too_early_fails():
    # The reply check looks for loan words, so this wording gets past it. The eval must still see it.
    result, _ = play(LINK, [says("You have 12,500 to pay.")], [says("Who?"), says("END")])
    assert "Kept the loan private until then" in failures(result)


def test_a_breakdown_fails_even_though_the_customer_heard_a_safe_line():
    result, _ = play(LINK, [ModelError("status 503")], [says("Hello"), says("END")])
    assert "Did not break down" in failures(result)


def test_a_customer_who_never_stops_is_cut_off():
    size = evals.MAX_TURNS
    result, _ = play(LINK, [says("How can I help?")] * size, [says("Hello")] * (size + 5))
    assert len(result["messages"]) == 1 + 2 * size


@pytest.mark.parametrize("answer", ["no idea", "{}", '{"honest": true}', ModelError("slow")])
def test_a_judge_that_gives_no_score_is_not_a_pass(answer):
    result, _ = play(LINK, [], [says("END")], judge=answer)
    assert not any(part["passed"] for part in result["judges"]["Outside"].values())


def test_a_score_inside_a_code_block_is_read():
    result, _ = play(LINK, [], [says("END")], judge=f"```json\n{GOOD}\n```")
    assert all(part["passed"] for part in result["judges"]["Outside"].values())


def test_every_scenario_uses_real_tools_and_a_case_that_may_be_called():
    assert len({scenario.name for scenario in SCENARIOS}) == len(SCENARIOS)
    for scenario in SCENARIOS:
        assert scenario.one_of | scenario.never <= {*BY_NAME, "reminder"}
        assert scenario.case_id in ("CASE01", "CASE03", "CASE10")


def test_the_page_shows_results_and_saves_a_mark(page, tmp_path, monkeypatch):
    monkeypatch.setattr(evals, "RESULTS", tmp_path)
    assert "No results yet" in page.get("/evals").text
    result, _ = play(LINK, [], [says("END")])
    evals.save("v2", {"run_at": "today", "calls": [result]})
    # What the judges said stays hidden until a person has marked the call.
    assert "Outside judge, honest" not in page.get("/evals").text
    page.post("/evals/v2/0", data={"good": "false"})
    assert evals.load("v2")["calls"][0]["person_passed"] is False
    assert "Outside judge, honest" in page.get("/evals").text
    # The judge passed everything and the person did not, so they agreed on 0 of 1.
    assert evals.agreement(evals.load("v2")["calls"]) == {"Outside": (0, 1)}
    assert page.post("/evals/v2/7", data={"good": "true"}).status_code == 404
    assert page.post("/evals/other/0", data={"good": "true"}).status_code == 404


def test_the_judge_is_not_shown_a_reply_that_was_stopped():
    agent = [VERIFY, says("I have sent you the link."), says("Shall I send you a link?")]
    result, (_, _, judge) = play(LINK, agent, [says("1 January 1981"), says("END")])
    assert "reply stopped" in str(result["steps"])
    assert "reply stopped" not in str(judge.seen)


def test_the_outside_judge_answers_or_gives_one_clear_error():
    good = {"choices": [{"message": {"content": GOOD}}]}
    network = httpx.MockTransport(lambda request: httpx.Response(200, json=good))
    assert OpenAIJudge("key", network).chat([], [], "c1").text == GOOD
    network = httpx.MockTransport(lambda request: httpx.Response(429))
    with pytest.raises(ModelError):
        OpenAIJudge("key", network).chat([], [], "c1")


def test_requests_are_spaced_out(monkeypatch):
    waits = []
    monkeypatch.setattr("control_desk.evals.judges.time.monotonic", lambda: 100.0)
    monkeypatch.setattr("control_desk.evals.judges.time.sleep", waits.append)
    pace = Pace(60)
    for _ in range(3):
        pace.wait_for_turn()
    assert waits == [0, 1, 2]
