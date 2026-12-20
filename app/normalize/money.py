"""Parse money strings like "S/ 1,234.50" or "US$ 12.00" into Decimal + currency.

Money is always Decimal, never float. Ambiguous numbers raise MoneyParseError
instead of being guessed (a parser must never silently guess an amount).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal


class MoneyParseError(ValueError):
    pass


@dataclass(frozen=True)
class Money:
    amount: Decimal
    currency: str  # "PEN" or "USD"


CENT = Decimal("0.01")

# Order matters: "US$" before "$", "S/." before "S/".
_MONEY_RE = re.compile(r"(US\$|USD|PEN|S/\.?|\$)\s*(\d[\d.,]*)", re.IGNORECASE)

_CURRENCIES = {"us$": "USD", "usd": "USD", "$": "USD", "pen": "PEN", "s/": "PEN", "s/.": "PEN"}


def _parse_number(raw: str) -> Decimal:
    s = raw.rstrip(".,")  # "S/ 4.00." at the end of a sentence

    if "," in s and "." in s:
        # Both separators: the last one is the decimal separator.
        dec, thou = (",", ".") if s.rfind(",") > s.rfind(".") else (".", ",")
        int_part, frac = s.rsplit(dec, 1)
        if not re.fullmatch(rf"\d{{1,3}}(\{thou}\d{{3}})*", int_part) or not re.fullmatch(r"\d{1,2}", frac):
            raise MoneyParseError(f"malformed number {raw!r}")
        return Decimal(int_part.replace(thou, "") + "." + frac)

    if "," in s:
        if re.fullmatch(r"\d{1,3}(,\d{3})+", s):  # 1,234 -> thousands (Peruvian style)
            return Decimal(s.replace(",", ""))
        if re.fullmatch(r"\d+,\d{1,2}", s):  # 23,90 -> decimal comma
            return Decimal(s.replace(",", "."))
        raise MoneyParseError(f"malformed number {raw!r}")

    if "." in s:
        if re.fullmatch(r"\d+\.\d{1,2}", s):  # 4.00
            return Decimal(s)
        if re.fullmatch(r"\d{1,3}(\.\d{3}){2,}", s):  # 1.234.567 -> thousands
            return Decimal(s.replace(".", ""))
        # "1.234" could be 1.234 or 1234: refuse to guess.
        raise MoneyParseError(f"ambiguous number {raw!r}")

    return Decimal(s)


def parse_number(raw: str) -> Decimal:
    """Just the number ("1,234.50" -> Decimal). Same rules as parse_money; raises MoneyParseError."""
    return _parse_number(raw)


def parse_money(text: str) -> Money:
    """Find the first currency+amount in text. Raises MoneyParseError if none or ambiguous."""
    m = _MONEY_RE.search((text or "").replace(" ", " "))
    if not m:
        raise MoneyParseError(f"no amount with a currency in {text!r}")
    currency = _CURRENCIES[m.group(1).lower()]
    amount = _parse_number(m.group(2)).quantize(CENT)
    return Money(amount=amount, currency=currency)


def format_money(amount: Decimal, currency: str) -> str:
    symbol = "S/" if currency == "PEN" else "US$"
    return f"{symbol} {amount:,.2f}"
