"""The web pages. Run with: uv run uvicorn control_desk.app:app --reload"""

import os
from collections import Counter
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

from . import follow_up, human_desk, seed, sign_in, voice, worklist
from .agent import loop, prompt
from .agent.model import Model, SarvamModel
from .calls import CallStore
from .db import Base, SessionLocal, engine
from .evals import run as evals
from .policy_gate import NextStep
from .systems.audit import AuditStore
from .systems.collections import CollectionsSystem
from .systems.loans import LoanSystem
from .systems.outage import CAN_FAIL, SystemDown
from .systems.settings import DeskSettings
from .web import POLICY, AgentDb, Db, call_values, find_call, page


# Runs once when the app starts: create any missing tables, and load the demo data if empty.
@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(engine)
    with SessionLocal.begin() as session:
        if not CollectionsSystem(session).cases():
            seed.fill(session)
    yield


app = FastAPI(title="Collections control desk", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"))
app.include_router(voice.router)
sign_in.install(app)


# The host asks this to see whether the app is up. It says nothing about the desk.
@app.get("/health")
def health():
    return {"ok": True}


def get_model() -> Model:
    return SarvamModel()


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
        voice_ready=voice.is_ready(),
    )


@app.post("/cases/{case_id}/call")
def start_call(
    case_id: str, session: Db, channel: Annotated[Literal["text", "voice"], Form()] = "text"
):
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
        # In a voice call the greeting is saved once it has been spoken.
        greeting = prompt.greeting(name, language) if channel == "text" else None
        call = store.start(case_id, name, language, prompt.VERSION, greeting, channel)
    return RedirectResponse(f"/calls/{call.id}", status_code=303)


@app.get("/calls/{call_id}")
def show_call(request: Request, call_id: str, session: Db):
    call = find_call(session, call_id)
    return page(
        request,
        "call.html",
        session,
        **call_values(session, call),
        voice_start=prompt.voice_start(call) if call.channel == "voice" else None,
    )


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
    if call.channel != "text" or not CallStore(session).claim_turn(call):
        raise HTTPException(409, "The call has ended, or a reply is already on its way")
    loop.answer(session, call, text, model, POLICY)
    return page(request, "_live_call.html", session, **call_values(session, call))


@app.post("/calls/{call_id}/end")
def end_call(call_id: str, session: Db, dropped: Annotated[bool, Form()] = False):
    call = find_call(session, call_id)
    CallStore(session).finish(call, dropped=dropped)
    return RedirectResponse(f"/calls/{call_id}", status_code=303)


# The human team's screen.
def desk_page(request: Request, session: Db, problem: str = "", status_code: int = 200):
    shown = page(
        request,
        "human_desk.html",
        session,
        items=human_desk.build(session, POLICY),
        # Remembered in the sign-in cookie, so nobody types their name twice.
        staff_name=request.session.get("name", ""),
        problem=problem,
    )
    shown.status_code = status_code
    return shown


@app.get("/desk")
def show_desk(request: Request, session: Db):
    return desk_page(request, session)


@app.post("/desk/{case_id}")
def save_decision(
    request: Request,
    case_id: str,
    session: Db,
    action: Annotated[Literal["confirm", "not theirs", "done"], Form()],
    by: Annotated[str, Form(max_length=80)] = "",
    note: Annotated[str, Form(max_length=500)] = "",
):
    if CollectionsSystem(session).get(case_id) is None:
        raise HTTPException(404, "No such case")
    request.session["name"] = by.strip()
    try:
        # begin_nested undoes a half-finished decision, so money is never linked but not counted.
        with session.begin_nested():
            human_desk.decide(session, case_id, action, by, note, POLICY)
    except (human_desk.NotAllowed, SystemDown) as problem:
        return desk_page(request, session, str(problem), 409)
    return RedirectResponse("/desk", status_code=303)


# The evals page: how the agent did with each pretend customer.
@app.get("/evals")
def show_evals(request: Request, session: Db, version: str = ""):
    versions = evals.versions()
    # Only a name from the list is ever opened, so the address cannot be used to read other files.
    chosen = version if version in versions else versions[-1] if versions else None
    results = evals.load(chosen) if chosen else None
    return page(
        request,
        "evals.html",
        session,
        versions=versions,
        chosen=chosen,
        results=results,
        verdicts=[evals.passed(call) for call in results["calls"]] if results else [],
        agreement=evals.agreement(results["calls"]) if results else {},
        # Online, the file would be lost at the next restart. So marks are made on your own laptop.
        can_mark=not os.getenv("RENDER"),
    )


# What a person thought of the call. If a judge often says otherwise, it cannot be trusted.
@app.post("/evals/{version}/{number}")
def mark_call(version: str, number: int, good: Annotated[bool, Form()]):
    if os.getenv("RENDER") or version not in evals.versions():
        raise HTTPException(404, "Marks are saved only on your own laptop")
    results = evals.load(version)
    if not 0 <= number < len(results["calls"]):
        raise HTTPException(404, "No such call")
    results["calls"][number]["person_passed"] = good
    evals.save(version, results)
    return RedirectResponse(f"/evals?version={version}#call-{number}", status_code=303)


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


# Pretend that a day has passed, and do what the bank would do each morning.
@app.post("/demo-next-day")
def next_day(session: Db):
    settings = DeskSettings(session)
    settings.move_to_next_day()
    AuditStore(session).add(settings.now(), "demo day", days=settings.demo_days)
    follow_up.run(session, POLICY)
    return RedirectResponse("/", status_code=303)


# Pretend that the customer used the payment link. The loan system hears about it at once.
@app.post("/cases/{case_id}/demo-pay")
def pretend_payment(case_id: str, session: Db):
    if CollectionsSystem(session).get(case_id) is None:
        raise HTTPException(404, "No such case")
    facts = worklist.judge(session, case_id, POLICY).facts
    if facts and facts.amount_due:
        LoanSystem(session).receive(facts.loan_id, facts.amount_due)
        AuditStore(session).add(
            facts.now, "payment received", case_id, summary=f"₹{facts.amount_due:,} (simulated)"
        )
        follow_up.check(session, case_id, POLICY)
    return RedirectResponse(f"/cases/{case_id}", status_code=303)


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
