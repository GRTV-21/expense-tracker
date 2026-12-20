"""Settings loaded from .env (never committed)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
LIMA_TZ = ZoneInfo("America/Lima")

load_dotenv(PROJECT_ROOT / ".env")


@dataclass(frozen=True)
class Settings:
    google_client_id: str
    google_client_secret: str
    token_encryption_key: str
    debug_keep_raw: bool
    own_account_names: tuple[str, ...]  # the owner's names as banks print them (seeds user 1)
    allowed_emails: tuple[str, ...]  # invite list: only these Google accounts can sign in; the first is the owner
    public_url: str  # e.g. https://my-laptop.tail1234.ts.net (empty = only http://localhost:8000)
    local_dir: Path  # git-ignored folder for the encrypted token
    private_fixtures_dir: Path  # git-ignored folder for real raw emails
    # Azure app registration for Hotmail / Outlook.com (empty = the Microsoft buttons explain what's missing)
    microsoft_client_id: str = ""
    microsoft_client_secret: str = ""


def get_settings() -> Settings:
    return Settings(
        google_client_id=os.getenv("GOOGLE_CLIENT_ID", "").strip(),
        google_client_secret=os.getenv("GOOGLE_CLIENT_SECRET", "").strip(),
        token_encryption_key=os.getenv("TOKEN_ENCRYPTION_KEY", "").strip(),
        debug_keep_raw=os.getenv("DEBUG_KEEP_RAW", "false").strip().lower() in {"1", "true", "yes"},
        own_account_names=tuple(
            name.strip() for name in os.getenv("OWN_ACCOUNT_NAMES", "").split(",") if name.strip()
        ),
        allowed_emails=tuple(
            e.strip().lower() for e in os.getenv("ALLOWED_EMAILS", "").split(",") if e.strip()
        ),
        public_url=os.getenv("PUBLIC_URL", "").strip().rstrip("/"),
        local_dir=PROJECT_ROOT / ".local",
        private_fixtures_dir=PROJECT_ROOT / "fixtures" / "private",
        microsoft_client_id=os.getenv("MICROSOFT_CLIENT_ID", "").strip(),
        microsoft_client_secret=os.getenv("MICROSOFT_CLIENT_SECRET", "").strip(),
    )
