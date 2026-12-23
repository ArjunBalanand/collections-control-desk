"""The web pages. Run with: uv run uvicorn control_desk.app:app --reload"""

import os
from collections import Counter
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from . import seed, worklist
from .agent import loop, prompt
from .agent.model import Model, SarvamModel
from .bank_policy import BankPolicy
from .calls import Call, CallStore
from .db import Base, SessionLocal, engine
from .policy_gate import NextStep
from .systems.audit import AuditStore
from .systems.collections import CollectionsSystem
from .systems.crm import Customer
from .systems.loans import Loan
from .systems.outage import CAN_FAIL
from .systems.settings import DeskSettings

# One set of limits for the whole app.
POLICY = BankPolicy()
templates = Jinja2Templates(Path(__file__).parent / "templates")


# Runs once when the app starts: create any missing tables, and load the demo data if empty.
@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(engine)
    with SessionLocal.begin() as session:
        if not CollectionsSystem(session).cases():
            seed.fill(session)
    yield


app = FastAPI(title="Collections control desk", lifespan=lifespan)


def get_session():
    # Saves when the request succeeds, and undoes everything if it fails.
    with SessionLocal.begin() as session:
        yield session


def get_agent_session():
    # The agent saves after every step, so it needs a session that it can commit itself.
    with SessionLocal() as session:
        yield session


def get_model() -> Model:
    return SarvamModel()


# A page that asks for "session: Db" is handed a session by FastAPI.
# scope="function" saves the work before the reply is sent, so the next page sees it.
Db = Annotated[Session, Depends(get_session, scope="function")]
AgentDb = Annotated[Session, Depends(get_agent_session, scope="function")]


def page(request: Request, name: str, session: Session, **values):
    """Every page gets the desk settings, because the warnings at the top need them."""
    values |= {
        "settings": DeskSettings(session),
        "can_fail": CAN_FAIL,
        "has_key": bool(os.getenv("SARVAM_API_KEY")),
    }
    return templates.TemplateResponse(request, name, values)


def find_call(session: Session, call_id: str) -> Call:
    call = CallStore(session).get(call_id)
    if call is None:
        raise HTTPException(404, "No such call")
    return call


# The worklist. GET pages only read, with one exception: this page also closes abandoned calls.
@app.get("/")
def show_worklist(request: Request, session: Db):
    CallStore(session).close_abandoned()
    # All the thinking happens in worklist, facts and policy_gate. This file only shows it.
    rows = worklist.build(session, POLICY)
    counts = Counter(row.decision.next_step for row in rows)
    return page(
        request,
        "worklist.html",
        session,
        # Customers who may be called come first.
        rows=sorted(rows, key=lambda row: not row.decision.may_call),
        counts=[(step, counts[step]) for step in reversed(NextStep) if counts[step]],
    )


# One case. {case_id} in the address becomes the case_id value below.
@app.get("/cases/{case_id}")
def show_case(request: Request, case_id: str, session: Db):
    if CollectionsSystem(session).get(case_id) is None:
        raise HTTPException(404, "No such case")
    return page(
        request,
        "case.html",
        session,
        row=worklist.judge(session, case_id, POLICY),
        history=AuditStore(session).for_case(case_id),
        calls=CallStore(session).for_case(case_id),
    )


@app.post("/cases/{case_id}/call")
def start_call(case_id: str, session: Db):
    if CollectionsSystem(session).get(case_id) is None:
        raise HTTPException(404, "No such case")
    store = CallStore(session)
    call = store.active_for(case_id)
    if call is None:
        # Run the gate again now. The worklist may have been open on the screen for an hour.
        row = worklist.judge(session, case_id, POLICY)
        worklist.record(session, [row])
        if not row.decision.may_call:
            return RedirectResponse(f"/cases/{case_id}", status_code=303)
        name, language = row.facts.customer_name, row.facts.language
        greeting = prompt.fixed_line(prompt.GREETINGS, language).format(name=name)
        call = store.start(case_id, name, language, prompt.VERSION, greeting)
    return RedirectResponse(f"/calls/{call.id}", status_code=303)


def call_values(session: Session, call: Call) -> dict:
    store = CallStore(session)
    steps = store.steps(call)
    case = CollectionsSystem(session).get(call.case_id)
    loan = session.get(Loan, case.loan_id)
    return {
        "call": call,
        # Tool requests and results are in the history for the model. People see only the talking.
        "messages": [
            message
            for message in store.messages(call)
            if message["role"] in ("user", "assistant") and message["content"]
        ],
        "steps": steps,
        "rupees": sum(step.rupees for step in steps),
        # Read straight from the table, so the tester's notes still show when the CRM is "down".
        "customer": session.get(Customer, loan.customer_id),
    }


@app.get("/calls/{call_id}")
def show_call(request: Request, call_id: str, session: Db):
    return page(request, "call.html", session, **call_values(session, find_call(session, call_id)))


# Only the changing part of the call page. The browser asks for this while the agent is working.
@app.get("/calls/{call_id}/live")
def show_live_part(request: Request, call_id: str, session: Db):
    return page(
        request, "_live_call.html", session, **call_values(session, find_call(session, call_id))
    )


@app.post("/calls/{call_id}/say")
def say(
    request: Request,
    call_id: str,
    session: AgentDb,
    model: Annotated[Model, Depends(get_model)],
    text: Annotated[str, Form(min_length=1, max_length=1000)],
):
    call = find_call(session, call_id)
    if not CallStore(session).claim_turn(call):
        raise HTTPException(409, "The call has ended, or a reply is already on its way")
    loop.answer(session, call, text, model, POLICY)
    return page(request, "_live_call.html", session, **call_values(session, call))


@app.post("/calls/{call_id}/end")
def end_call(call_id: str, session: Db, dropped: Annotated[bool, Form()] = False):
    call = find_call(session, call_id)
    CallStore(session).finish(call, dropped=dropped)
    return RedirectResponse(f"/calls/{call_id}", status_code=303)


# POST pages change something, then send the browser back to the worklist.
# Status 303 means "now load that page", so a refresh does not repeat the change.
@app.post("/record")
def record_decisions(session: Db):
    worklist.record(session, worklist.build(session, POLICY))
    return RedirectResponse("/", status_code=303)


# Stop or resume all calling. The change itself goes in the audit store too.
@app.post("/kill-switch")
def set_kill_switch(session: Db, paused: Annotated[bool, Form()]):
    settings = DeskSettings(session)
    settings.pause_calling(paused)
    AuditStore(session).add(settings.now(), "kill switch", paused=paused)
    return RedirectResponse("/", status_code=303)


# Pretend it is another time of day, to show the contact-hours rule in a demo.
@app.post("/demo-time")
def set_demo_time(session: Db, time: Annotated[str, Form()] = ""):
    settings = DeskSettings(session)
    try:
        settings.set_demo_time(time)
    except ValueError:
        # 422 means "I understood the request, but the value is not valid".
        raise HTTPException(422, "Use a time such as 19:05")
    AuditStore(session).add(settings.now(), "demo time", time=time or "real")
    return RedirectResponse("/", status_code=303)


# Pretend that one system is down, to show what the desk does about it.
@app.post("/demo-failure")
def set_demo_failure(
    session: Db, system: Annotated[str, Form()] = "", back_to: Annotated[str, Form()] = ""
):
    if system and system not in CAN_FAIL:
        raise HTTPException(422, "No such system")
    settings = DeskSettings(session)
    settings.break_system(system)
    AuditStore(session).add(settings.now(), "demo failure", system=system or "none")
    # Go back to the call it was changed from. Checking it exists keeps the address on this site.
    call = CallStore(session).get(back_to)
    return RedirectResponse(f"/calls/{call.id}" if call else "/", status_code=303)


@app.post("/demo-reset")
def reset_demo(session: Db):
    seed.reset(session)
    return RedirectResponse("/", status_code=303)
