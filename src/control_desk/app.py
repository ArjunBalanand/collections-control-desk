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

POLICY = BankPolicy()
templates = Jinja2Templates(Path(__file__).parent / "templates")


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


Db = Annotated[Session, Depends(get_session, scope="function")]


@app.get("/")
def show_worklist(request: Request, session: Db):
    rows = worklist.build(session, POLICY)
    counts = Counter(row.decision.next_step for row in rows)
    return templates.TemplateResponse(
        request,
        "worklist.html",
        {
            "rows": sorted(rows, key=lambda row: not row.decision.may_call),
            "counts": [(step, counts[step]) for step in reversed(NextStep)],
            "settings": DeskSettings(session),
        },
    )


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


@app.post("/record")
def record_decisions(session: Db):
    worklist.record(session, worklist.build(session, POLICY))
    return RedirectResponse("/", status_code=303)


@app.post("/kill-switch")
def set_kill_switch(session: Db, paused: Annotated[bool, Form()]):
    settings = DeskSettings(session)
    settings.pause_calling(paused)
    AuditStore(session).add(settings.now(), "kill switch", paused=paused)
    return RedirectResponse("/", status_code=303)


@app.post("/demo-time")
def set_demo_time(session: Db, time: Annotated[str, Form()] = ""):
    settings = DeskSettings(session)
    try:
        settings.set_demo_time(time)
    except ValueError:
        raise HTTPException(422, "Use a time such as 19:05")
    AuditStore(session).add(settings.now(), "demo time", time=time or "real")
    return RedirectResponse("/", status_code=303)
