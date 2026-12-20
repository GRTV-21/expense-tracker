"""Parse the Spanish date/time strings found in Peruvian bank emails.

Supported shapes (any capitalization, accents optional):
    18 de noviembre de 2026 - 08:16 PM     (BCP)
    16 Nov 2026 01:41 AM                   (Plin)
    3 de setiembre de 2026 - 10:05 a. m.
    5 Dic 2026 23:59                       (24h)
    18/11/2026 20:16                       (numeric, day first)

All times are Lima local time. The result is always timezone-aware.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import datetime

from app.config import LIMA_TZ


class DateParseError(ValueError):
    pass


MONTHS = {
    "enero": 1, "ene": 1,
    "febrero": 2, "feb": 2,
    "marzo": 3, "mar": 3,
    "abril": 4, "abr": 4,
    "mayo": 5, "may": 5,
    "junio": 6, "jun": 6,
    "julio": 7, "jul": 7,
    "agosto": 8, "ago": 8,
    "setiembre": 9, "septiembre": 9, "set": 9, "sep": 9, "sept": 9,
    "octubre": 10, "oct": 10,
    "noviembre": 11, "nov": 11,
    "diciembre": 12, "dic": 12,
}

_TIME = r"(\d{1,2}):(\d{2})(?::(\d{2}))?\s*(am|pm)?"

# "18 de noviembre de 2026 - 08:16 pm" / "16 nov 2026 01:41 am"
_TEXT_DATE_RE = re.compile(
    r"(\d{1,2})\s+(?:de\s+)?([a-z]+)\.?\s+(?:del?\s+)?(\d{4})\s*(?:-|,|a\s+las)?\s*" + _TIME
)
# "18/11/2026 20:16"
_NUMERIC_DATE_RE = re.compile(r"(\d{1,2})/(\d{1,2})/(\d{4})\s*(?:-|,)?\s*" + _TIME)

# "p. m." / "p.m." / "pm" right after a time -> "pm"
_AMPM_RE = re.compile(r"(\d{1,2}:\d{2}(?::\d{2})?)\s*([ap])\.?\s*m\b\.?")


def _normalize(text: str) -> str:
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = re.sub(r"\s+", " ", text).strip().lower()
    return _AMPM_RE.sub(r"\1 \2m", text)


def _to_24h(hour: int, ampm: str | None) -> int:
    if ampm is None:
        if not 0 <= hour <= 23:
            raise DateParseError(f"invalid hour {hour}")
        return hour
    if not 1 <= hour <= 12:
        raise DateParseError(f"invalid 12-hour value {hour} {ampm}")
    if ampm == "am":
        return 0 if hour == 12 else hour
    return 12 if hour == 12 else hour + 12


def parse_spanish_datetime(text: str) -> datetime:
    """Return a Lima-aware datetime, or raise DateParseError. Never guesses."""
    norm = _normalize(text or "")

    if m := _TEXT_DATE_RE.search(norm):
        day, month_name, year, hour, minute, second, ampm = m.groups()
        month = MONTHS.get(month_name)
        if month is None:
            raise DateParseError(f"unknown month name {month_name!r}")
    elif m := _NUMERIC_DATE_RE.search(norm):
        day, month, year, hour, minute, second, ampm = m.groups()
        month = int(month)
    else:
        raise DateParseError(f"no recognizable date in {text!r}")

    try:
        return datetime(
            int(year), int(month), int(day),
            _to_24h(int(hour), ampm), int(minute), int(second or 0),
            tzinfo=LIMA_TZ,
        )
    except ValueError as exc:  # e.g. day 32
        raise DateParseError(f"invalid date in {text!r}: {exc}") from exc
