"""Who is using the app.

- People sign in with Google or a personal Microsoft account (email only). Only
  emails in ALLOWED_EMAILS get in, whichever button they use,
  and removing someone from that list locks them out on their next request.
- The first email in ALLOWED_EMAILS is the owner and takes over user 1, which holds
  the data imported before sign-in existed.
- The signed session cookie only holds the user id.
"""

from __future__ import annotations

from urllib.parse import urlsplit

from fastapi import Depends, Request
from sqlmodel import Session, select

from app.auth.google import CALLBACK_PATH
from app.config import Settings, get_settings
from app.db import get_session
from app.models import DEFAULT_USER_ID, User

LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


class LoginRequired(Exception):
    """Raised by `current_user`; main.py turns it into a redirect to /login."""


def is_allowed(settings: Settings, email: str | None) -> bool:
    return bool(email) and email.lower() in settings.allowed_emails


def maybe_user(request: Request, session: Session = Depends(get_session)) -> User | None:
    """The signed-in, still-invited user, or None."""
    uid = request.session.get("uid")
    user = session.get(User, uid) if isinstance(uid, int) else None
    if user is None or not is_allowed(get_settings(), user.email):
        request.session.pop("uid", None)
        return None
    request.state.user = user
    return user


def current_user(user: User | None = Depends(maybe_user)) -> User:
    if user is None:
        raise LoginRequired()
    return user


def sign_in(request: Request, user: User) -> None:
    request.session.clear()
    request.session["uid"] = user.id


def user_for_email(session: Session, settings: Settings, email: str) -> User:
    """Find or create the user for an allowed email (call `is_allowed` first)."""
    email = email.lower()
    user = session.exec(select(User).where(User.email == email)).first()
    if user is None:
        owner = session.get(User, DEFAULT_USER_ID)
        if settings.allowed_emails and email == settings.allowed_emails[0] and owner and not owner.email:
            user = owner  # the owner claims the data from before sign-in existed
        else:
            user = User(display_name=email.split("@")[0])
        user.email = email
        session.add(user)
        session.commit()
        session.refresh(user)
    return user


def callback_url(request: Request, settings: Settings, path: str = CALLBACK_PATH) -> str:
    """Google (or Microsoft) sends the browser back to the same address it came from.

    On the laptop that's http://localhost:8000; through the tunnel it's PUBLIC_URL.
    Both must be registered in Google Cloud (and in Azure for /auth/microsoft/callback).
    Tunnels add X-Forwarded-* headers.
    """
    host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or "").split(",")[0]
    hostname = urlsplit("//" + host.strip()).hostname or ""
    via_tunnel = bool(request.headers.get("x-forwarded-for")) or request.headers.get("x-forwarded-proto") == "https"
    if settings.public_url and (via_tunnel or hostname not in LOCAL_HOSTS):
        return settings.public_url.rstrip("/") + path
    return f"http://localhost:8000{path}"
