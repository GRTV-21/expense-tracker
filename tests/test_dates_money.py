from datetime import datetime
from decimal import Decimal

import pytest

from app.config import LIMA_TZ
from app.normalize.dates import DateParseError, parse_spanish_datetime
from app.normalize.money import MoneyParseError, parse_money


# --- Dates -------------------------------------------------------------------

@pytest.mark.parametrize(
    "text, expected",
    [
        # BCP format
        ("18 de noviembre de 2026 - 08:16 PM", datetime(2026, 11, 18, 20, 16)),
        # Plin format
        ("16 Nov 2026 01:41 AM", datetime(2026, 11, 16, 1, 41)),
        # Peruvian "setiembre" and standard "septiembre"
        ("3 de setiembre de 2026 - 10:05 AM", datetime(2026, 9, 3, 10, 5)),
        ("3 de septiembre de 2026 - 10:05 AM", datetime(2026, 9, 3, 10, 5)),
        ("3 Set 2026 10:05 AM", datetime(2026, 9, 3, 10, 5)),
        ("3 Sep 2026 10:05 AM", datetime(2026, 9, 3, 10, 5)),
        # Capitalization and "p. m." / "a. m."
        ("01 DE ENERO DE 2026 - 12:30 p. m.", datetime(2026, 1, 1, 12, 30)),
        ("01 ene 2026 12:30 a.m.", datetime(2026, 1, 1, 0, 30)),
        # 24h, no AM/PM
        ("5 Dic 2026 23:59", datetime(2026, 12, 5, 23, 59)),
        # Numeric dd/mm/yyyy
        ("18/11/2026 20:16", datetime(2026, 11, 18, 20, 16)),
        # Every abbreviation
        ("1 Feb 2026 10:00", datetime(2026, 2, 1, 10, 0)),
        ("1 Mar 2026 10:00", datetime(2026, 3, 1, 10, 0)),
        ("1 Abr 2026 10:00", datetime(2026, 4, 1, 10, 0)),
        ("1 May 2026 10:00", datetime(2026, 5, 1, 10, 0)),
        ("1 Jun 2026 10:00", datetime(2026, 6, 1, 10, 0)),
        ("1 Jul 2026 10:00", datetime(2026, 7, 1, 10, 0)),
        ("1 Ago 2026 10:00", datetime(2026, 8, 1, 10, 0)),
        ("1 Oct 2026 10:00", datetime(2026, 10, 1, 10, 0)),
    ],
)
def test_parse_spanish_datetime(text, expected):
    result = parse_spanish_datetime(text)
    assert result == expected.replace(tzinfo=LIMA_TZ)
    assert result.utcoffset().total_seconds() == -5 * 3600


@pytest.mark.parametrize(
    "text",
    ["", "ayer por la tarde", "32 de noviembre de 2026 - 08:16 PM", "18 de brumario de 2026 - 08:16 PM",
     "18 Nov 2026 13:16 PM"],
)
def test_parse_spanish_datetime_rejects_garbage(text):
    with pytest.raises(DateParseError):
        parse_spanish_datetime(text)


# --- Money -------------------------------------------------------------------

@pytest.mark.parametrize(
    "text, amount, currency",
    [
        ("S/ 4.00", "4.00", "PEN"),
        ("S/4.00", "4.00", "PEN"),
        ("S/. 4.00", "4.00", "PEN"),
        ("S/ 4.00", "4.00", "PEN"),  # non-breaking space
        ("S/ 1,234.50", "1234.50", "PEN"),
        ("S/ 1.234,50", "1234.50", "PEN"),  # European style, just in case
        ("S/ 12,345,678.90", "12345678.90", "PEN"),
        ("S/ 1,234", "1234.00", "PEN"),
        ("S/ 23.9", "23.90", "PEN"),
        ("S/ 23,90", "23.90", "PEN"),
        ("US$ 12.00", "12.00", "USD"),
        ("$ 12.00", "12.00", "USD"),
        ("USD 12.00", "12.00", "USD"),
        ("PEN 7.50", "7.50", "PEN"),
        ("Total del consumo S/ 4.00", "4.00", "PEN"),
    ],
)
def test_parse_money(text, amount, currency):
    money = parse_money(text)
    assert money.amount == Decimal(amount)
    assert isinstance(money.amount, Decimal)
    assert money.currency == currency


@pytest.mark.parametrize(
    "text",
    [
        "",
        "4.00",  # no currency: never guess
        "S/ ",
        "S/ 1.234",  # ambiguous: 1.234 soles or 1234 soles?
        "S/ 1,2,3",
    ],
)
def test_parse_money_rejects_ambiguous(text):
    with pytest.raises(MoneyParseError):
        parse_money(text)
