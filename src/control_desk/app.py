"""The web pages. Run with: uv run uvicorn control_desk.app:app --reload"""

from collections import Counter
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from . import seed, worklist
from .bank_policy import BankPolicy
from .db import Base, SessionLocal, engine
from .policy_gate import NextStep
from .systems.audit import AuditStore
from .systems.collections import CollectionsSystem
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


# A page that asks for "session: Db" is handed a session by FastAPI.
# scope="function" saves the work before the reply is sent, so the next page sees it.
Db = Annotated[Session, Depends(get_session, scope="function")]


# The worklist. GET pages only read. They never change data.
@app.get("/")
def show_worklist(request: Request, session: Db):
    # All the thinking happens in worklist, facts and policy_gate. This file only shows it.
    rows = worklist.build(session, POLICY)
    counts = Counter(row.decision.next_step for row in rows)
    return templates.TemplateResponse(
        request,
        "worklist.html",
        {
            # Customers who may be called come first.
            "rows": sorted(rows, key=lambda row: not row.decision.may_call),
            "counts": [(step, counts[step]) for step in reversed(NextStep)],
            "settings": DeskSettings(session),
        },
    )


# One case. {case_id} in the address becomes the case_id value below.
@app.get("/cases/{case_id}")
def show_case(request: Request, case_id: str, session: Db):
    if CollectionsSystem(session).get(case_id) is None:
        raise HTTPException(404, "No such case")
    return templates.TemplateResponse(
        request,
        "case.html",
        {
            "row": worklist.judge(session, case_id, POLICY),
            "history": AuditStore(session).for_case(case_id),
            "settings": DeskSettings(session),
        },
    )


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
