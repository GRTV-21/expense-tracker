"""Google OAuth (read-only Gmail).

- Phase 0: local script flow for one account, token in .local/gmail_token.enc.
- Phase 1: web flow (/auth/google/callback) for several accounts; each account's
  token is stored encrypted in the database.
- App sign-in: a separate web flow that only asks for the email address and name
  (no Gmail access, no stored token). It uses the same callback URL.
- Read-only scope only.
- The token is encrypted with Fernet (key in .env) and stored in .local/ (git-ignored).
- In Testing mode, Google expires refresh tokens after ~7 days. When that happens
  we just run the browser sign-in again.
"""

from __future__ import annotations

import json
import logging

from cryptography.fernet import Fernet, InvalidToken
from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow, InstalledAppFlow

from app.config import Settings

log = logging.getLogger(__name__)

SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]
LOGIN_SCOPES = [
    "openid",
    "https://www.googleapis.com/auth/userinfo.email",
    "https://www.googleapis.com/auth/userinfo.profile",  # first name for "Hola, <name>"
]
CLOCK_SKEW_SECONDS = 60  # tolerated difference between this computer's clock and Google's
LOCAL_REDIRECT_PORT = 8080  # must match "http://localhost:8080/" in the OAuth client
CALLBACK_PATH = "/auth/google/callback"
# Every URL below must be listed in the OAuth client's "Authorized redirect URIs".
WEB_REDIRECT_URI = f"http://localhost:8000{CALLBACK_PATH}"


def public_redirect_uri(public_url: str) -> str:
    return public_url.rstrip("/") + CALLBACK_PATH


class ConfigError(RuntimeError):
    pass


class ScopeNotGranted(RuntimeError):
    """The user unticked the Gmail permission on Google's consent screen."""


class NotVerified(RuntimeError):
    """Google didn't confirm the email address."""


class ReauthNeeded(RuntimeError):
    """The stored sign-in expired or was revoked (every ~7 days in Testing mode)."""


def _fernet(settings: Settings) -> Fernet:
    if not settings.token_encryption_key:
        raise ConfigError(
            "TOKEN_ENCRYPTION_KEY is missing in .env. Generate one with:\n"
            '  python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"'
        )
    try:
        return Fernet(settings.token_encryption_key.encode())
    except ValueError as exc:
        raise ConfigError("TOKEN_ENCRYPTION_KEY in .env is not a valid Fernet key.") from exc


def _token_path(settings: Settings):
    return settings.local_dir / "gmail_token.enc"


def _load(settings: Settings) -> Credentials | None:
    path = _token_path(settings)
    if not path.exists():
        return None
    try:
        data = _fernet(settings).decrypt(path.read_bytes())
    except InvalidToken:
        log.warning("Stored token can't be decrypted (key changed?). Signing in again.")
        return None
    return Credentials.from_authorized_user_info(json.loads(data), SCOPES)


def _save(settings: Settings, creds: Credentials) -> None:
    settings.local_dir.mkdir(exist_ok=True)
    _token_path(settings).write_bytes(_fernet(settings).encrypt(creds.to_json().encode()))


def _client_config(settings: Settings) -> dict:
    if not settings.google_client_id or not settings.google_client_secret:
        raise ConfigError("GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET are missing in .env. See README.md.")
    return {
        "web": {
            "client_id": settings.google_client_id,
            "client_secret": settings.google_client_secret,
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "redirect_uris": [f"http://localhost:{LOCAL_REDIRECT_PORT}/", WEB_REDIRECT_URI],
        }
    }


def _browser_sign_in(settings: Settings) -> Credentials:
    flow = InstalledAppFlow.from_client_config(_client_config(settings), SCOPES)
    print("Opening your browser to sign in with Google (read-only Gmail access)...")
    return flow.run_local_server(
        port=LOCAL_REDIRECT_PORT,
        access_type="offline",
        prompt="consent",  # always get a refresh token
        open_browser=True,
    )


def get_credentials(settings: Settings, force_reauth: bool = False) -> Credentials:
    _fernet(settings)  # fail early if the key is missing
    creds = None if force_reauth else _load(settings)

    if creds and creds.valid:
        return creds
    if creds and creds.refresh_token:
        try:
            creds.refresh(Request())
            _save(settings, creds)
            return creds
        except RefreshError:
            # Expected every ~7 days while the OAuth app is in Testing mode.
            print("Your Google sign-in expired (normal in Testing mode). Please sign in again.")

    creds = _browser_sign_in(settings)
    _save(settings, creds)
    return creds


def forget_credentials(settings: Settings) -> None:
    """Disconnect: delete the stored token."""
    _token_path(settings).unlink(missing_ok=True)


# --- Phase 1: web flow, one token per Gmail account ---------------------------


def encrypt_credentials(settings: Settings, creds: Credentials) -> str:
    return _fernet(settings).encrypt(creds.to_json().encode()).decode()


def decrypt_credentials(settings: Settings, token: str) -> Credentials:
    try:
        data = _fernet(settings).decrypt(token.encode())
    except InvalidToken as exc:
        raise ReauthNeeded("stored token can't be decrypted (TOKEN_ENCRYPTION_KEY changed?)") from exc
    return Credentials.from_authorized_user_info(json.loads(data), SCOPES)


def ensure_fresh(creds: Credentials) -> bool:
    """Refresh if needed. Returns True if the credentials changed (save them again)."""
    if creds.valid:
        return False
    if not creds.refresh_token:
        raise ReauthNeeded("no refresh token")
    try:
        creds.refresh(Request())
    except RefreshError as exc:
        raise ReauthNeeded("Google sign-in expired") from exc
    return True


def _web_flow(settings: Settings, redirect_uri: str, scopes=SCOPES, **kwargs) -> Flow:
    return Flow.from_client_config(_client_config(settings), scopes, redirect_uri=redirect_uri, **kwargs)


def start_web_sign_in(
    settings: Settings, login_hint: str | None = None, redirect_uri: str = WEB_REDIRECT_URI
) -> tuple[str, str, str]:
    """Connect a Gmail account. Returns (Google URL to send the browser to, state, PKCE code verifier)."""
    flow = _web_flow(settings, redirect_uri)
    extra = {"login_hint": login_hint} if login_hint else {}
    url, state = flow.authorization_url(
        access_type="offline",
        prompt="consent select_account",  # always get a refresh token; let the user pick the account
        include_granted_scopes="false",
        **extra,
    )
    return url, state, flow.code_verifier


def finish_web_sign_in(
    settings: Settings, code: str, state: str, code_verifier: str, redirect_uri: str = WEB_REDIRECT_URI
) -> Credentials:
    flow = _web_flow(settings, redirect_uri, state=state, code_verifier=code_verifier)
    flow.fetch_token(code=code)
    creds = flow.credentials
    granted = set(getattr(creds, "granted_scopes", None) or SCOPES)
    if not set(SCOPES) <= granted:
        raise ScopeNotGranted("Gmail read permission was not granted")
    if granted - set(SCOPES):
        raise ConfigError(f"unexpected scopes granted: {sorted(granted - set(SCOPES))}")
    return creds


# --- App sign-in: who is using the app (email only) ---------------------------


def start_login(settings: Settings, redirect_uri: str) -> tuple[str, str, str]:
    """Returns (Google URL, state, PKCE code verifier). Asks only for the email address."""
    flow = _web_flow(settings, redirect_uri, scopes=LOGIN_SCOPES)
    url, state = flow.authorization_url(prompt="select_account", include_granted_scopes="false")
    return url, state, flow.code_verifier


def finish_login(
    settings: Settings, code: str, state: str, code_verifier: str, redirect_uri: str
) -> tuple[str, str]:
    """Returns (verified lowercased email, first name or ""). No token is kept."""
    from google.oauth2 import id_token

    flow = _web_flow(settings, redirect_uri, scopes=LOGIN_SCOPES, state=state, code_verifier=code_verifier)
    flow.fetch_token(code=code)
    # A laptop clock a few seconds behind Google's made fresh tokens look "used too early"
    # (InvalidValue). A minute of tolerance is plenty; the token is still checked for audience,
    # signature and expiry.
    claims = id_token.verify_oauth2_token(
        flow.credentials.id_token, Request(), settings.google_client_id, clock_skew_in_seconds=CLOCK_SKEW_SECONDS
    )
    email = (claims.get("email") or "").strip().lower()
    if not email or not claims.get("email_verified"):
        raise NotVerified("Google did not confirm the email address")
    return email, (claims.get("given_name") or "").strip()
