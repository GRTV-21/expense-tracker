"""Thin wrapper over the Gmail API: search messages and decode them into RawEmail."""

from __future__ import annotations

import base64
import re
from datetime import datetime
from email.utils import parseaddr
from typing import Iterator

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

from app.config import LIMA_TZ
from app.parsers.base import RawEmail


class GmailClient:
    def __init__(self, creds: Credentials):
        self._service = build("gmail", "v1", credentials=creds, cache_discovery=False)
        self._messages = self._service.users().messages()

    def account_email(self) -> str:
        return self._service.users().getProfile(userId="me").execute()["emailAddress"]

    def search(self, query: str) -> Iterator[str]:
        """Yield message IDs for a Gmail search query, following pagination."""
        page_token = None
        while True:
            resp = self._messages.list(userId="me", q=query, pageToken=page_token, maxResults=500).execute()
            for m in resp.get("messages", []):
                yield m["id"]
            page_token = resp.get("nextPageToken")
            if not page_token:
                return

    def get(self, message_id: str) -> RawEmail:
        msg = self._messages.get(userId="me", id=message_id, format="full").execute()
        payload = msg.get("payload", {})
        headers = {h["name"].lower(): h["value"] for h in payload.get("headers", [])}
        html, text = self._collect_bodies(message_id, payload)
        received_at = datetime.fromtimestamp(int(msg["internalDate"]) / 1000, tz=LIMA_TZ)
        return RawEmail(
            message_id=message_id,
            sender=headers.get("from", ""),
            subject=headers.get("subject", ""),
            received_at=received_at,
            html=html,
            text=text,
        )

    # --- MIME decoding -------------------------------------------------------

    def _collect_bodies(self, message_id: str, part: dict) -> tuple[str | None, str | None]:
        html_parts: list[str] = []
        text_parts: list[str] = []
        stack = [part]
        while stack:
            p = stack.pop()
            if p.get("parts"):
                stack.extend(reversed(p["parts"]))
                continue
            mime = p.get("mimeType", "")
            if mime not in ("text/html", "text/plain"):
                continue
            if p.get("filename"):  # an attached .html/.txt file, not the body
                continue
            content = self._decode_part(message_id, p)
            (html_parts if mime == "text/html" else text_parts).append(content)
        return ("\n".join(html_parts) or None, "\n".join(text_parts) or None)

    def _decode_part(self, message_id: str, part: dict) -> str:
        body = part.get("body", {})
        data = body.get("data")
        if data is None and body.get("attachmentId"):  # large bodies come separately
            data = (
                self._messages.attachments()
                .get(userId="me", messageId=message_id, id=body["attachmentId"])
                .execute()
                .get("data")
            )
        if not data:
            return ""
        raw = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))
        return raw.decode(_charset(part), errors="replace")


def _charset(part: dict) -> str:
    for h in part.get("headers", []):
        if h["name"].lower() == "content-type":
            if m := re.search(r'charset="?([\w.-]+)"?', h["value"], re.IGNORECASE):
                return m.group(1)
    return "utf-8"


def sender_address(sender_header: str) -> str:
    """'Bank Alerts <alerts@bank.example>' -> 'alerts@bank.example'."""
    return parseaddr(sender_header)[1].lower()
