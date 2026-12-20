"""Microsoft sign-in (Hotmail, Outlook.com, Live, MSN) and read-only Outlook mail.

- Personal Microsoft accounts only (the `consumers` authority). Work and school
  accounts are left out on purpose: there the organization sets the `email` claim,
  so it isn't proof that the person owns that address, and the invite list
  (ALLOWED_EMAILS) trusts it.
- App sign-in asks only for openid / profile / email. No token is kept.
- Connecting a mailbox asks for Mail.Read (read-only; MSAL adds offline_access for
  the refresh token). The MSAL token cache, which holds the refresh token, is
  Fernet-encrypted (same key as Google tokens) in EmailAccount.encrypted_token.
- The flow state, PKCE verifier and nonce are kept in the signed session cookie
  between the redirect and the callback; MSAL checks all three.
"""

from __future__ import annotations

import json
import logging
import warnings
from dataclasses import dataclass

from app.auth.google import ConfigError, NotVerified, ReauthNeeded, ScopeNotGranted, _fernet
from app.config import Settings

log = logging.getLogger(__name__)

AUTHORITY = "https://login.microsoftonline.com/consumers"
CONSUMER_TENANT_ID = "9188040d-6c67-4c5b-b112-36a304b66dad"  # tid of every personal Microsoft account
CALLBACK_PATH = "/auth/microsoft/callback"
# Every URL below must be listed as a "Web" redirect URI in the Azure app registration.
WEB_REDIRECT_URI = f"http://localhost:8000{CALLBACK_PATH}"

MAIL_SCOPES = ["Mail.Read"]
LOGIN_SCOPES = ["email"]  # MSAL always adds openid, profile and offline_access


class MicrosoftError(RuntimeError):
    """Microsoft answered with an error code (never includes a token)."""


@dataclass(frozen=True)
class Identity:
    email: str  # lowercased
    first_name: str


def public_redirect_uri(public_url: str) -> str:
    return public_url.rstrip("/") + CALLBACK_PATH


def _app(settings: Settings, cache=None):
    import msal

    if not settings.microsoft_client_id or not settings.microsoft_client_secret:
        raise ConfigError("MICROSOFT_CLIENT_ID / MICROSOFT_CLIENT_SECRET are missing in .env. See README.md.")
    return msal.ConfidentialClientApplication(
        settings.microsoft_client_id,
        client_credential=settings.microsoft_client_secret,
        authority=AUTHORITY,
        token_cache=cache,
    )


def _start(settings: Settings, scopes: list[str], redirect_uri: str, login_hint: str | None) -> tuple[str, dict]:
    # The code comes back in the query string, not form_post: the session cookie is
    # SameSite=Lax, so a cross-site POST from Microsoft would arrive without it. PKCE,
    # state and nonce still protect the exchange. MSAL warns about this on every call.
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", message="response_mode='form_post'")
        flow = _app(settings).initiate_auth_code_flow(
            scopes, redirect_uri=redirect_uri, prompt="select_account", login_hint=login_hint or None
        )
    url = flow.pop("auth_uri")  # long; the session cookie only needs what the callback checks
    return url, flow


def _finish(app, flow: dict, params: dict) -> dict:
    try:
        result = app.acquire_token_by_auth_code_flow(flow, params)
    except ValueError as exc:  # state mismatch, or the nonce in the id token didn't match
        raise MicrosoftError("state") from exc
    if "error" in result:
        raise MicrosoftError(str(result.get("error")))
    return result


def identity_from_claims(claims: dict) -> Identity:
    """The person's email from the id token. Refuses anything but a personal account."""
    if claims.get("tid") != CONSUMER_TENANT_ID:
        raise NotVerified("not a personal Microsoft account")
    email = (claims.get("email") or "").strip().lower()
    if not email:  # personal accounts sign in with their email (or a phone number)
        username = (claims.get("preferred_username") or "").strip().lower()
        email = username if "@" in username else ""
    if not email:
        raise NotVerified("Microsoft did not give an email address")
    name = (claims.get("given_name") or claims.get("name") or "").strip()
    return Identity(email=email, first_name=name.split()[0] if name else "")


# --- App sign-in: who is using the app (email only) ---------------------------


def start_login(settings: Settings, redirect_uri: str) -> tuple[str, dict]:
    """Returns (Microsoft URL, flow to keep in the session)."""
    return _start(settings, LOGIN_SCOPES, redirect_uri, None)


def finish_login(settings: Settings, flow: dict, params: dict) -> Identity:
    result = _finish(_app(settings), flow, params)
    return identity_from_claims(result.get("id_token_claims") or {})


# --- Connecting an Outlook mailbox (read-only) ---------------------------------


def start_connect(settings: Settings, redirect_uri: str, login_hint: str | None = None) -> tuple[str, dict]:
    return _start(settings, MAIL_SCOPES + LOGIN_SCOPES, redirect_uri, login_hint)


def finish_connect(settings: Settings, flow: dict, params: dict) -> tuple[str, str, str]:
    """Returns (mailbox address, encrypted token cache, access token to check the mailbox now)."""
    import msal

    cache = msal.SerializableTokenCache()
    result = _finish(_app(settings, cache), flow, params)
    granted = {s.lower() for s in str(result.get("scope") or "").split()}
    if not any(s.endswith("mail.read") for s in granted):
        raise ScopeNotGranted("Mail.Read was not granted")
    if any(s.endswith(("mail.readwrite", "mail.send")) for s in granted):
        raise ConfigError(f"unexpected scopes granted: {sorted(granted)}")
    identity = identity_from_claims(result.get("id_token_claims") or {})
    return identity.email, encrypt_cache(settings, cache.serialize()), result["access_token"]


def encrypt_cache(settings: Settings, serialized: str) -> str:
    return _fernet(settings).encrypt(serialized.encode()).decode()


def _decrypt_cache(settings: Settings, token: str) -> str:
    from cryptography.fernet import InvalidToken

    try:
        return _fernet(settings).decrypt(token.encode()).decode()
    except InvalidToken as exc:
        raise ReauthNeeded("stored token can't be decrypted (TOKEN_ENCRYPTION_KEY changed?)") from exc


def access_token(settings: Settings, encrypted: str) -> tuple[str, str | None]:
    """A fresh Graph access token for a connected mailbox.

    Returns (access token, new encrypted cache or None if it didn't change). Microsoft
    rotates refresh tokens, so a changed cache must be saved. Raises ReauthNeeded when
    the sign-in expired or was revoked.
    """
    import msal

    cache = msal.SerializableTokenCache()
    try:
        cache.deserialize(_decrypt_cache(settings, encrypted))
    except json.JSONDecodeError as exc:
        raise ReauthNeeded("stored token is not a Microsoft token cache") from exc
    app = _app(settings, cache)
    accounts = app.get_accounts()
    if not accounts:
        raise ReauthNeeded("no Microsoft account in the stored token")
    result = app.acquire_token_silent(MAIL_SCOPES, account=accounts[0])
    if not result or "access_token" not in result:
        raise ReauthNeeded(str((result or {}).get("error") or "Microsoft sign-in expired"))
    return result["access_token"], (encrypt_cache(settings, cache.serialize()) if cache.has_state_changed else None)
