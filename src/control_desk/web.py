"""What the page files share: database sessions, the page layout and finding a call.

app.py, voice.py and sign_in.py all import this file, and it imports none of them.
"""

import os
from pathlib import Path
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from .bank_policy import BankPolicy
from .calls import Call, CallStore
from .db import SessionLocal
from .systems.collections import CollectionsSystem
from .systems.crm import Customer
from .systems.loans import Loan
from .systems.outage import CAN_FAIL
from .systems.settings import DeskSettings

# One set of limits for the whole app.
POLICY = BankPolicy()
templates = Jinja2Templates(Path(__file__).parent / "templates")
# Show Hindi as Hindi in the "details" boxes. Without this, each letter appears as a code.
templates.env.policies["json.dumps_kwargs"] = {"ensure_ascii": False, "sort_keys": True}


def get_session():
    # Saves when the request succeeds, and undoes everything if it fails.
    with SessionLocal.begin() as session:
        yield session


def get_agent_session():
    # The agent saves after every step, so it needs a session that it can commit itself.
    with SessionLocal() as session:
        yield session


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
    # no-store: the browser must not show a saved copy, because the decision may have changed.
    return templates.TemplateResponse(request, name, values, headers={"Cache-Control": "no-store"})


def find_call(session: Session, call_id: str) -> Call:
    call = CallStore(session).get(call_id)
    if call is None:
        raise HTTPException(404, "No such call")
    return call


def call_values(session: Session, call: Call) -> dict:
    """Everything the call page shows."""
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
        # Demo only: the tester plays the customer, so the page shows them the birth date. Reading
        # the table directly also keeps the note visible when the CRM is "down".
        "customer": session.get(Customer, loan.customer_id),
    }
