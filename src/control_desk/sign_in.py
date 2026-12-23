"""One shared password for the demo, so that a public link does not mean public access.

A real desk would use the bank's own staff sign-in, with a name and a role for each person. This
is only enough to share a demo safely.
"""

import os
import secrets
from typing import Annotated

from fastapi import APIRouter, FastAPI, Form, Request
from fastapi.responses import RedirectResponse
from starlette.middleware.sessions import SessionMiddleware

from .web import templates

router = APIRouter()

# These are open. /voice/ is called by Sarvam and not by a person, so it checks its own token.
OPEN = ("/sign-in", "/static/", "/health", "/voice/")


def demo_password() -> str:
    return os.getenv("DEMO_PASSWORD", "")


def install(app: FastAPI) -> None:
    """Put the lock on every address except those in OPEN. New pages are locked by default."""
    # Render sets RENDER itself. Refusing to start is safer than going online without a lock.
    if os.getenv("RENDER") and not demo_password():
        raise RuntimeError("Set DEMO_PASSWORD before putting the desk online")

    @app.middleware("http")
    async def check(request: Request, call_next):
        # On your own laptop there is no password, so there is nothing to check.
        locked = demo_password() and not request.url.path.startswith(OPEN)
        if locked and not request.session.get("signed_in"):
            return RedirectResponse("/sign-in", status_code=303)
        return await call_next(request)

    # The cookie is signed with this secret, so nobody can write their own. Without one in the
    # environment, a new secret is made at each start, and people sign in again after a restart.
    # Added last, because the middleware added last runs first and "check" needs the session.
    app.add_middleware(
        SessionMiddleware,
        secret_key=os.getenv("SESSION_SECRET") or secrets.token_hex(32),
        https_only=bool(os.getenv("RENDER")),
    )
    app.include_router(router)


@router.get("/sign-in")
def show_sign_in(request: Request):
    return templates.TemplateResponse(request, "sign_in.html", {"wrong": False})


@router.post("/sign-in")
def sign_in(request: Request, password: Annotated[str, Form()] = ""):
    # compare_digest takes the same time whether the first or the last letter is wrong, so the
    # time to answer gives nothing away.
    if not secrets.compare_digest(password.encode(), demo_password().encode()):
        return templates.TemplateResponse(request, "sign_in.html", {"wrong": True}, status_code=401)
    request.session["signed_in"] = True
    return RedirectResponse("/", status_code=303)
