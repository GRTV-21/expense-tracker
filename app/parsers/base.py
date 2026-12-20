"""Parser interface and shared helpers.

Emails are turned into a list of text lines (one per HTML block element), then
fields are found by their Spanish labels. This handles both layouts we've seen:
    label and value in two table columns   (BCP)
    label on one line, value on the next   (Plin)
    "Label      value" on the same line    (plain-text emails)
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from functools import cached_property
from typing import Protocol

from bs4 import BeautifulSoup, Comment


class ParseError(Exception):
    """The email matched a parser but a required field was missing or inconsistent.

    Messages must never include the email body or full account numbers.
    """


@dataclass
class RawEmail:
    message_id: str
    sender: str
    subject: str
    received_at: datetime | None
    html: str | None = None
    text: str | None = None

    @cached_property
    def lines(self) -> list[str]:
        if self.html:
            lines = html_to_lines(self.html)
            if lines:
                return lines
        return text_to_lines(self.text or "")

    @cached_property
    def plain(self) -> str:
        return "\n".join(self.lines)

    @cached_property
    def folded(self) -> str:
        """Lowercase, accent-free text for keyword checks in matches()."""
        return fold(self.plain)


@dataclass(frozen=True)
class ParsedTransaction:
    source: str
    type: str
    amount: Decimal
    currency: str
    merchant_raw: str
    merchant: str
    category: str
    occurred_at: datetime  # timezone-aware, Lima
    parser_id: str
    counterparty_type: str  # "business" or "person"
    instrument_label: str | None = None  # e.g. "BCP ****4321", never a full number
    instrument_last4: str | None = None
    operation_id: str | None = None
    payment_processor: str | None = None
    gmail_message_id: str | None = field(default=None, compare=False)

    @property
    def dedupe_key(self) -> tuple:
        """Same alert in two inboxes -> same key (CLAUDE.md section 8)."""
        return (self.source, self.operation_id, self.amount, self.occurred_at)


class BankParser(Protocol):
    id: str
    source: str

    def matches(self, msg: RawEmail) -> bool: ...

    def parse(self, msg: RawEmail) -> ParsedTransaction:
        """Return a transaction or raise ParseError. Never guess."""
        ...


# --- Text helpers ------------------------------------------------------------

_BLOCK_TAGS = [
    "p", "div", "td", "th", "tr", "table", "li", "ul", "ol",
    "h1", "h2", "h3", "h4", "h5", "h6", "section", "article", "header", "footer", "center",
]
_WS = re.compile(r"\s+")


def fold(text: str) -> str:
    """Lowercase and strip accents, one output char per input char.

    Keeping the length lets us slice the original string using positions found
    in the folded one.
    """
    text = unicodedata.normalize("NFC", text)
    return "".join(unicodedata.normalize("NFKD", c)[0].lower()[:1] or c for c in text)


def _clean_line(line: str) -> str:
    return unicodedata.normalize("NFC", _WS.sub(" ", line.replace(" ", " ")).strip())


def html_to_lines(html: str) -> list[str]:
    soup = BeautifulSoup(html, "lxml")
    for tag in soup(["script", "style", "head", "title"]):
        tag.decompose()
    for node in soup.find_all(string=True):
        if isinstance(node, Comment):
            node.extract()
        else:
            # Source formatting whitespace is not a line break in HTML.
            node.replace_with(_WS.sub(" ", str(node)))
    for br in soup.find_all("br"):
        br.replace_with("\n")
    for tag in soup.find_all(_BLOCK_TAGS):
        if tag.parent is not None:
            tag.insert_before("\n")
            tag.insert_after("\n")
    return text_to_lines(soup.get_text())


def text_to_lines(text: str) -> list[str]:
    return [line for line in (_clean_line(raw) for raw in text.splitlines()) if line]


def find_value(lines: list[str], label: str) -> str | None:
    """Value for a label: rest of the same line, or the next line if the label stands alone."""
    key = fold(_clean_line(label)).rstrip(":")
    for i, line in enumerate(lines):
        folded = fold(line)
        if folded.rstrip(": ") == key:
            return lines[i + 1] if i + 1 < len(lines) else None
        for sep in (" ", ":"):
            if folded.startswith(key + sep):
                value = line[len(key) + 1:].strip(" :")
                return value or None
    return None


def require(value: str | None, label: str) -> str:
    if not value:
        raise ParseError(f"missing field {label!r}")
    return value


def last4(value: str | None) -> str | None:
    """Last 4 digits of a (masked) card/account number. Nothing more is ever kept."""
    if not value:
        return None
    m = re.search(r"(\d{4})\D*$", value)
    return m.group(1) if m else None


def make_instrument_label(source: str, card_last4: str | None) -> str:
    """Short label: bank + last 4 digits ('BCP ****4321'). The card/account kind lives in `type`."""
    return f"{source} ****{card_last4}" if card_last4 else source
