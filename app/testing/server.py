"""The app as end-to-end tests see it: synthetic people, a fake mailbox, no Google.

Run (Playwright's conftest starts it for you):
    uvicorn app.testing.server:app --port 8765

What's different from `app.main`:
- Its own throwaway SQLite database in a temp folder (never .local/expense_tracker.db).
- Every Gmail/Outlook inbox is the fake mailbox in fake_mail.py; the BCRP is offline.
- Test-only routes, answered only to requests from this same machine:
    GET  /__e2e__/login/<ana|bruno|carla|diego|elena>   sign in as that person
    POST /__e2e__/reset                                   rebuild the five people from scratch
- The real `.env` is ignored for anything that matters (invites, tunnel, secrets).

The production server runs `app.main:app`, which never imports this module.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

# Settings first: app modules read them when imported (and .env never overrides these).
_DATA_DIR = Path(os.getenv("E2E_DATA_DIR") or tempfile.mkdtemp(prefix="expense-e2e-"))
_DATA_DIR.mkdir(parents=True, exist_ok=True)
os.environ.update({
    "DATABASE_URL": f"sqlite:///{(_DATA_DIR / 'e2e.db').as_posix()}",
    "PUBLIC_URL": "",
    "SESSION_HTTPS_ONLY": "false",
    "SESSION_SECRET": "e2e-only-not-a-secret",
    "SYNC_INTERVAL_MINUTES": "0",  # syncs happen on reset and with the "Sync now" button
    "DEBUG_KEEP_RAW": "false",
    "OWN_ACCOUNT_NAMES": "",
    "GOOGLE_CLIENT_ID": "", "GOOGLE_CLIENT_SECRET": "",
    "MICROSOFT_CLIENT_ID": "", "MICROSOFT_CLIENT_SECRET": "",
    "TOKEN_ENCRYPTION_KEY": "",
})

from datetime import datetime  # noqa: E402

from fastapi import APIRouter, HTTPException, Request  # noqa: E402
from fastapi.responses import PlainTextResponse, RedirectResponse  # noqa: E402
from sqlmodel import Session, SQLModel, select  # noqa: E402

from app import db, fx  # noqa: E402
from app.auth.google import ReauthNeeded  # noqa: E402
from app.config import LIMA_TZ, get_settings  # noqa: E402
from app.ingest import sync  # noqa: E402
from app.ingest.runner import SyncState, runner  # noqa: E402
from app.models import User  # noqa: E402
from app.testing import personas  # noqa: E402
from app.testing.fake_mail import FakeMailbox  # noqa: E402
from app.web.auth import LOCAL_HOSTS, sign_in  # noqa: E402

os.environ["ALLOWED_EMAILS"] = ",".join(personas.ALLOWED_EMAILS)

# --- fake mailboxes and no network ---------------------------------------------------

MAILBOXES: dict[str, list] = {}


def fake_opener(settings, session, account):
    if account.status != "active":
        raise ReauthNeeded("expired (synthetic)")
    return FakeMailbox(MAILBOXES.get(account.email, []))


def _bcrp_offline(start, end):
    raise fx.requests.ConnectionError("the BCRP is offline in end-to-end tests")


sync.MAIL_OPENERS["gmail"] = sync.MAIL_OPENERS["outlook"] = fake_opener
fx.download = _bcrp_offline


def reset_world() -> None:
    """Empty the database and rebuild the five people, importing their alerts with the real sync."""
    if not runner._lock.acquire(timeout=30):  # let a sync started by the previous test finish
        raise RuntimeError("a sync is still running")
    try:
        engine = db.get_engine()
        SQLModel.metadata.drop_all(engine)
        db.init_db()
        now = datetime.now(LIMA_TZ)
        MAILBOXES.clear()
        MAILBOXES.update(personas.mailboxes(now))
        with Session(engine) as session:
            personas.seed_people(session, now.date())
            sync.sync_all(session, get_settings())
        runner.state = SyncState()
        fx._last_failure = 0.0
    finally:
        runner._lock.release()


# --- test-only routes ----------------------------------------------------------------

router = APIRouter(prefix="/__e2e__", include_in_schema=False)


def _local_only(request: Request) -> None:
    if (request.client.host if request.client else "") not in LOCAL_HOSTS:
        raise HTTPException(404)


@router.get("/login/{key}")
def e2e_login(key: str, request: Request):
    _local_only(request)
    persona = personas.BY_KEY.get(key)
    if persona is None:
        raise HTTPException(404)
    with Session(db.get_engine()) as session:
        user = session.exec(select(User).where(User.email == persona.email)).first()
        if user is None:
            raise HTTPException(404)
        sign_in(request, user)
    return RedirectResponse("/", status_code=303)


@router.post("/reset")
def e2e_reset(request: Request):
    _local_only(request)
    reset_world()
    return PlainTextResponse("ok")


@router.get("/health")
def e2e_health():
    return PlainTextResponse("ok")


from app.main import app  # noqa: E402  (after the settings above)

app.include_router(router)
db.configure_engine()
reset_world()
