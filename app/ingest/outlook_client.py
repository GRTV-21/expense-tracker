"""Thin wrapper over Microsoft Graph mail (read-only): find bank emails and turn them into RawEmail.

Graph can't search by sender, subject words and date in one call, so the filter asks
Graph for the sender and date, and the subject phrase is checked here (ignoring case
and accents, like Gmail's subject:"..." search).
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Iterator
from urllib.parse import quote

import requests

from app.auth.google import ReauthNeeded
from app.config import LIMA_TZ
from app.parsers.base import RawEmail

GRAPH = "https://graph.microsoft.com/v1.0"
PAGE_SIZE = 50
TIMEOUT = 30


@dataclass(frozen=True)
class MailQuery:
    """Which bank emails to fetch from an Outlook mailbox."""

    sender: str
    subject: str
    since: datetime

    def __str__(self) -> str:  # for the sync report, like a Gmail query
        return f'from:{self.sender} subject:"{self.subject}" since:{self.since.astimezone(UTC):%Y-%m-%dT%H:%M:%SZ}'


def fold(text: str) -> str:
    """Lowercase, no accents, single spaces: 'Débito  BCP' -> 'debito bcp'."""
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(c for c in text if not unicodedata.combining(c))
    return " ".join(text.lower().split())


def subject_matches(subject: str, pattern: str) -> bool:
    return fold(pattern) in fold(subject)


def _odata_string(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


class OutlookClient:
    def __init__(self, access_token: str, http: requests.Session | None = None):
        self._http = http or requests.Session()
        self._http.headers.update({
            "Authorization": f"Bearer {access_token}",
            # HTML bodies (the parsers read HTML), and IDs that don't change when a message is moved.
            "Prefer": 'outlook.body-content-type="html", IdType="ImmutableId"',
        })

    def _get(self, url: str, params: dict | None = None) -> dict:
        resp = self._http.get(url, params=params, timeout=TIMEOUT)
        if resp.status_code == 401:
            raise ReauthNeeded("Microsoft refused the access token")
        resp.raise_for_status()
        return resp.json()

    def has_mailbox(self) -> bool:
        """False for a Microsoft account without an Outlook.com mailbox (e.g. one made with a Gmail address)."""
        resp = self._http.get(f"{GRAPH}/me/mailFolders/inbox", params={"$select": "id"}, timeout=TIMEOUT)
        if resp.status_code in (401, 404):  # MailboxNotEnabledForRESTAPI / ResourceNotFound
            return False
        resp.raise_for_status()
        return True

    def search(self, query: MailQuery) -> Iterator[str]:
        """Yield message IDs from that sender since that time whose subject has the phrase."""
        since = query.since.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        params = {
            "$filter": f"receivedDateTime ge {since} and from/emailAddress/address eq {_odata_string(query.sender)}",
            "$select": "id,subject",
            "$top": str(PAGE_SIZE),
        }
        url: str | None = f"{GRAPH}/me/messages"
        while url:
            data = self._get(url, params)
            for m in data.get("value", []):
                if subject_matches(m.get("subject") or "", query.subject):
                    yield m["id"]
            url, params = data.get("@odata.nextLink"), None  # the next link already has the query

    def get(self, message_id: str) -> RawEmail:
        m = self._get(
            f"{GRAPH}/me/messages/{quote(message_id, safe='')}",
            {"$select": "id,subject,from,receivedDateTime,body"},
        )
        sender = (m.get("from") or {}).get("emailAddress") or {}
        name, address = sender.get("name") or "", sender.get("address") or ""
        body = m.get("body") or {}
        content = body.get("content") or ""
        is_html = (body.get("contentType") or "").lower() == "html"
        received = m.get("receivedDateTime")
        return RawEmail(
            message_id=message_id,
            sender=f"{name} <{address}>" if name else address,
            subject=m.get("subject") or "",
            received_at=datetime.fromisoformat(received.replace("Z", "+00:00")).astimezone(LIMA_TZ) if received else None,
            html=content if is_html else None,
            text=None if is_html else content,
        )
