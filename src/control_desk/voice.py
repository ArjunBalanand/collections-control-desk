"""Connects the desk to Sarvam Voice Agents, which holds the spoken conversation.

    browser  --(1) may I start? -->  desk  --(adds our key)-->  Sarvam
    browser  <========== (2) sound, both ways ==========>  Sarvam
    Sarvam   --(3) run this tool -->  desk  (the same six tools, with the same rules)
    browser  --(4) this was said -->  desk  (saved and checked)
    Sarvam   --(5) the call ended -->  desk

Sarvam listens, thinks and speaks. The desk decides who may be called and what may be done.

One thing is weaker than in our own text agent. There, a reply is checked before it is sent. Here
the words are already spoken when we read them, so a bad line can be caught but not stopped. That
is why nothing important depends on the reply check: the tools hold the rules.
"""

import os
import secrets
from typing import Annotated

import httpx
from fastapi import APIRouter, Body, Depends, Form, Header, HTTPException, Request
from fastapi.responses import JSONResponse

from .agent import prompt
from .agent.loop import must_stop
from .agent.reply_check import find_problem
from .agent.tools import TOOLS, Context, Result, refuse, run_and_record
from .calls import Call, CallStore
from .systems.audit import AuditStore
from .systems.settings import DeskSettings
from .web import POLICY, Db, find_call, page

SARVAM = "https://apps.sarvam.ai/api/app-runtime"
# All four are needed before the voice button appears.
NEEDED = ("SARVAM_VOICE_API_KEY", "SARVAM_ORG_ID", "SARVAM_WORKSPACE_ID", "SARVAM_VOICE_AGENT_ID")

router = APIRouter()


def is_ready() -> bool:
    return all(os.getenv(name) for name in NEEDED)


def check_token(authorization: Annotated[str, Header()] = "") -> None:
    """Only Sarvam may use these addresses. It sends the token we saved in its settings."""
    token = os.getenv("DESK_TOOL_TOKEN", "")
    # With no token set, everything is refused. An empty token must never match an empty header.
    if not token or not secrets.compare_digest(authorization.encode(), f"Bearer {token}".encode()):
        raise HTTPException(401, "Wrong or missing token")


def get_sarvam():
    with httpx.Client(timeout=15) as client:
        yield client


# (1) The browser needs a one-time address to connect to. We fetch it, so that our key stays on
# the server. Sarvam's browser code builds the path itself; we ignore it and use our own ids.
@router.get("/calls/{call_id}/voice/{path:path}")
def connect(
    call_id: str, path: str, session: Db, sarvam: Annotated[httpx.Client, Depends(get_sarvam)]
):
    call = find_call(session, call_id)
    if call.channel != "voice" or call.status != "active":
        raise HTTPException(409, "This call is not open for voice")
    if reason := must_stop(session, POLICY):
        raise HTTPException(409, reason)
    if not is_ready():
        raise HTTPException(503, "Voice is not set up yet")
    org, workspace, agent = (os.environ[name] for name in NEEDED[1:])
    try:
        answer = sarvam.get(
            f"{SARVAM}/orgs/{org}/workspaces/{workspace}/apps/{agent}/url",
            params={"interaction_type": "call"},
            headers={"X-API-Key": os.environ["SARVAM_VOICE_API_KEY"]},
        )
        answer.raise_for_status()
        address = answer.json()
    except httpx.HTTPStatusError as error:
        # The number helps us find the cause. The body stays out, in case it repeats a secret.
        raise HTTPException(502, f"Sarvam refused the call ({error.response.status_code})")
    except (httpx.HTTPError, ValueError):
        raise HTTPException(502, "Sarvam did not answer")
    _save_greeting(CallStore(session), call)
    return address


def _save_greeting(store: CallStore, call: Call) -> None:
    """Sarvam does not send the greeting back to us, so we save the one we asked it to play.

    It tells the customer that this is an AI and the call is recorded, so the record needs it.
    Connecting a second time must not save it twice.
    """
    if not store.messages(call):
        greeting = prompt.voice_start(call)["initial_bot_message"]
        store.add_message(call, {"role": "assistant", "content": greeting})


# (3) Sarvam asks us to run a tool. The rules are the same ones our own agent meets.
@router.post("/voice/tools/{name}", dependencies=[Depends(check_token)])
def use_tool(
    name: str,
    session: Db,
    inputs: Annotated[dict | None, Body()] = None,
    x_call_id: Annotated[str, Header()] = "",
):
    # Voice Agents may send an empty box for something the customer did not say. Leave those out,
    # so the tool sees "not given" and not a wrong value.
    inputs = {key: value for key, value in (inputs or {}).items() if value not in ("", None)}
    result = _use_tool(session, x_call_id, name, inputs)
    # A refusal is a normal answer with status 200. The model must read the reason, and an error
    # status could make Voice Agents play its own error line instead.
    #
    # Voice Agents shows the model only the fields we name in its settings, and each tool returns
    # different ones. So the whole answer also goes in one field, "result", and that is the only
    # one to name. In our first real call no field was named, and the agent made up an amount.
    answer = result.for_model()
    answer["result"] = result.as_json()
    return JSONResponse(answer)


def _use_tool(session, call_id: str, name: str, inputs: dict) -> Result:
    store = CallStore(session)
    call = store.lock(call_id)
    if call is None or call.channel != "voice" or call.status != "active":
        return refuse("This call is not open on the desk", "Apologise and say goodbye.")
    if reason := must_stop(session, POLICY):
        _stop(store, call, reason)
        return refuse(reason, "Apologise, say goodbye and end the call.")
    result = run_and_record(Context(session, call, POLICY), name, inputs)
    # Kept in the history as well, so the check below knows which amounts are true.
    store.add_message(call, {"role": "tool", "tool_call_id": name, "content": result.as_json()})
    return result


# (4) The browser sends each line as it is heard. "stop" tells it to hang up.
@router.post("/calls/{call_id}/heard")
def heard(
    call_id: str,
    session: Db,
    speaker: Annotated[str, Form(pattern="^(user|bot)$")],
    text: Annotated[str, Form(min_length=1, max_length=4000)],
):
    call = find_call(session, call_id)
    if call.channel != "voice" or call.status != "active":
        return {"stop": True}
    store = CallStore(session)
    if speaker == "bot":
        _check_spoken(store, call, text)
    role = "user" if speaker == "user" else "assistant"
    store.add_message(call, {"role": role, "content": text})
    if reason := must_stop(session, POLICY):
        _stop(store, call, reason)
        return {"stop": True}
    return {"stop": False}


def _check_spoken(store: CallStore, call: Call, text: str) -> None:
    """The same check as for text. It is too late to stop the line, so a person follows up."""
    if problem := find_problem(text, store.messages(call), store.tools_done(call), call.verified):
        store.add_step(
            call, "guardrail", "said and flagged", False, problem, {"spoken_reply": text}
        )
        call.needs_person = call.needs_person or f"Check what the voice agent said. {problem}"


def _stop(store: CallStore, call: Call, reason: str) -> None:
    store.add_step(call, "guardrail", "call stopped", False, reason)
    store.finish(call)


# (5) Sarvam says the call is over. This works even if the customer closed the browser.
@router.post("/voice/ended", dependencies=[Depends(check_token)])
def ended(
    session: Db,
    details: Annotated[dict | None, Body()] = None,
    x_call_id: Annotated[str, Header()] = "",
):
    store = CallStore(session)
    call = store.lock(x_call_id)
    if call is None or call.channel != "voice":
        raise HTTPException(404, "No such call")
    details = details or {}
    store.finish(call)
    # Sent twice, it is saved once.
    if not call.sarvam_id:
        call.sarvam_id = str(details.get("interaction_id") or "not given")
        AuditStore(session).add(
            DeskSettings(session).now(),
            "voice call closed",
            call.case_id,
            call_id=call.id,
            summary=f"Sarvam reference {call.sarvam_id}",
            transcript=details.get("transcript"),
        )
    return {"ok": True}


# What to enter in Voice Agents. It is made from the same tools and prompt as our own agent, so
# the two cannot drift apart without anyone noticing.
@router.get("/voice-setup")
def show_setup(request: Request, session: Db):
    base = str(request.base_url).rstrip("/")
    return page(
        request,
        "voice_setup.html",
        session,
        greetings=prompt.GREETINGS,
        instructions=prompt.voice_instructions(),
        variables=prompt.VOICE_VARIABLES,
        tools=[(tool, _curl(base, tool)) for tool in TOOLS],
        ended=f"{base}/voice/ended",
        ready=is_ready(),
        missing=[name for name in (*NEEDED, "DESK_TOOL_TOKEN") if not os.getenv(name)],
        on_this_laptop=request.url.hostname in ("127.0.0.1", "localhost"),
    )


def _curl(base: str, tool) -> str:
    fields = tool.inputs.model_json_schema().get("properties", {})
    body = ", ".join(f'"{name}": "{{{{{name}}}}}"' for name in fields)
    return (
        f"curl -X POST '{base}/voice/tools/{tool.name}' "
        "-H 'Content-Type: application/json' -H 'X-Call-Id: {{call_id}}' "
        f"-d '{{{body}}}'"
    )
