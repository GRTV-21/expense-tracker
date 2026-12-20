"""MIME decoding of Gmail API payloads, without touching the network."""

import base64

from app.ingest.gmail_client import GmailClient, sender_address
from app.parsers.registry import parse_email
from tests.conftest import load_fixture


def _b64(text: str, encoding: str = "utf-8") -> str:
    return base64.urlsafe_b64encode(text.encode(encoding)).decode().rstrip("=")


class _FakeRequest:
    def __init__(self, value):
        self._value = value

    def execute(self):
        return self._value


class _FakeMessages:
    def __init__(self, message):
        self._message = message

    def get(self, userId, id, format):
        return _FakeRequest(self._message)


def _client_for(message) -> GmailClient:
    client = GmailClient.__new__(GmailClient)  # skip building the real API client
    client._messages = _FakeMessages(message)
    return client


def test_multipart_alternative_prefers_html_and_parses():
    html = load_fixture("bcp_debit_purchase.html")
    message = {
        "internalDate": "1795056960000",
        "payload": {
            "mimeType": "multipart/alternative",
            "headers": [
                {"name": "From", "value": "Bank Alerts <Alerts@Bank.Example>"},
                {"name": "Subject", "value": "Consumo con tu tarjeta"},
            ],
            "parts": [
                {"mimeType": "text/plain", "body": {"data": _b64("plain version")}},
                {
                    "mimeType": "text/html",
                    "headers": [{"name": "Content-Type", "value": 'text/html; charset="iso-8859-1"'}],
                    "body": {"data": _b64(html.replace("&eacute;", "é"), "iso-8859-1")},
                },
            ],
        },
    }
    email = _client_for(message).get("m1")
    assert email.subject == "Consumo con tu tarjeta"
    assert sender_address(email.sender) == "alerts@bank.example"
    assert "Débito" in email.html  # decoded with the right charset
    assert email.text == "plain version"
    result = parse_email(email)
    assert result.status == "parsed"
    assert result.transaction.gmail_message_id == "m1"


def test_attached_html_file_is_not_treated_as_body():
    message = {
        "internalDate": "0",
        "payload": {
            "mimeType": "multipart/mixed",
            "headers": [],
            "parts": [
                {"mimeType": "text/plain", "body": {"data": _b64("body")}},
                {"mimeType": "text/html", "filename": "receipt.html", "body": {"data": _b64("<p>x</p>")}},
            ],
        },
    }
    email = _client_for(message).get("m2")
    assert email.html is None
    assert email.text == "body"
