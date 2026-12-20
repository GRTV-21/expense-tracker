"""Phase 1 web app.

Run:  uvicorn app.main:app --port 8000
Then open http://localhost:8000
"""

from __future__ import annotations

import asyncio
import logging
import os
import secrets
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from app.config import get_settings
from app.db import init_db
from app.ingest.runner import runner
from app.web.auth import LoginRequired
from app.web.routes import router

log = logging.getLogger(__name__)

SYNC_INTERVAL_MINUTES = int(os.getenv("SYNC_INTERVAL_MINUTES", "20"))
FIRST_SYNC_DELAY_SECONDS = 5
SESSION_DAYS = 90  # how long a phone stays signed in


def session_secret() -> str:
    """Key that signs the session cookie. Kept in .local/ so sign-ins survive restarts."""
    if os.getenv("SESSION_SECRET"):
        return os.environ["SESSION_SECRET"]
    path = get_settings().local_dir / "session_secret"
    if not path.exists():
        path.parent.mkdir(exist_ok=True)
        path.write_text(secrets.token_urlsafe(48), encoding="utf-8")
    return path.read_text(encoding="utf-8").strip()


async def _sync_loop() -> None:
    """Check Gmail on start and then every SYNC_INTERVAL_MINUTES."""
    await asyncio.sleep(FIRST_SYNC_DELAY_SECONDS)
    while True:
        await asyncio.to_thread(runner.run)
        await asyncio.sleep(SYNC_INTERVAL_MINUTES * 60)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    task = asyncio.create_task(_sync_loop()) if SYNC_INTERVAL_MINUTES > 0 else None
    yield
    if task:
        task.cancel()


def create_app() -> FastAPI:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    app = FastAPI(title="Expense Tracker", lifespan=lifespan, docs_url=None, redoc_url=None)
    # Signed cookie with the user id (and the OAuth state during sign-in).
    # SESSION_HTTPS_ONLY=true (set it on a server reached only through HTTPS) adds the
    # Secure flag; it stays off by default because it would break http://localhost.
    app.add_middleware(
        SessionMiddleware, secret_key=session_secret(), max_age=SESSION_DAYS * 24 * 3600,
        same_site="lax",
        https_only=os.getenv("SESSION_HTTPS_ONLY", "false").strip().lower() in {"1", "true", "yes"},
    )

    @app.exception_handler(LoginRequired)
    async def _to_login(request: Request, exc: LoginRequired):
        return RedirectResponse("/login", status_code=303)

    app.mount("/static", StaticFiles(directory=Path(__file__).parent / "web" / "static"), name="static")
    app.include_router(router)
    return app


app = create_app()
