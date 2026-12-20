"""USD -> PEN conversion with the BCRP's daily rate.

- Source: Banco Central de Reserva del Perú, series PD04638PD, "TC Interbancario
  (S/ por US$) - Venta". Free, official, no key, with history.
- The BCRP publishes business days only (and today's rate at the end of the day),
  so a purchase uses the latest rate published on or before its date.
- Each USD purchase stores the rate it used and its amount in soles. That's saved
  once and never recalculated, so past totals don't move.
- If the BCRP can't be reached, the purchase stays unconverted and is retried on
  the next sync. Totals never guess.
"""

from __future__ import annotations

import logging
import time as clock
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

import requests
from sqlmodel import Session, select

from app.config import LIMA_TZ
from app.models import ExchangeRate, Transaction

log = logging.getLogger(__name__)

BCRP_URL = "https://estadisticas.bcrp.gob.pe/estadisticas/series/api/PD04638PD/json/{start}/{end}"
LOOKBACK_DAYS = 10  # long weekends and holidays
RETRY_AFTER_SECONDS = 600  # after a failed download, don't try again for a while
RATE_DECIMALS = Decimal("0.001")  # the BCRP shows 3 decimals

_MONTHS = {
    "ene": 1, "jan": 1, "feb": 2, "mar": 3, "abr": 4, "apr": 4, "may": 5, "jun": 6, "jul": 7,
    "ago": 8, "aug": 8, "set": 9, "sep": 9, "oct": 10, "nov": 11, "dic": 12, "dec": 12,
}
_last_failure = 0.0


def parse_bcrp(payload: dict) -> dict[date, Decimal]:
    """{"periods": [{"name": "20.Nov.26", "values": ["3.4544"]}, ...]} -> {date: rate}."""
    rates = {}
    for period in payload.get("periods", []):
        try:
            day_s, month_s, year_s = period["name"].split(".")
            day = date(2000 + int(year_s), _MONTHS[month_s.lower()[:3]], int(day_s))
            rate = Decimal(period["values"][0]).quantize(RATE_DECIMALS, ROUND_HALF_UP)
        except (KeyError, ValueError, IndexError, InvalidOperation):
            continue  # "n.d." (not published yet) or a format we don't know
        if rate > 0:
            rates[day] = rate
    return rates


def download(start: date, end: date) -> dict[date, Decimal]:
    response = requests.get(BCRP_URL.format(start=start.isoformat(), end=end.isoformat()), timeout=15)
    response.raise_for_status()
    return parse_bcrp(response.json())


def _stored(session: Session, day: date) -> ExchangeRate | None:
    return session.exec(
        select(ExchangeRate)
        .where(ExchangeRate.day <= day, ExchangeRate.day >= day - timedelta(days=LOOKBACK_DAYS))
        .order_by(ExchangeRate.day.desc())
    ).first()


def fetch_range(session: Session, start: date, end: date) -> bool:
    """Download and store the rates for [start - lookback, end]. False if the BCRP failed."""
    global _last_failure
    if _last_failure and clock.monotonic() - _last_failure < RETRY_AFTER_SECONDS:
        return False
    try:
        rates = download(start - timedelta(days=LOOKBACK_DAYS), end)
    except (requests.RequestException, ValueError) as exc:
        _last_failure = clock.monotonic()
        log.warning("couldn't get exchange rates from the BCRP: %s", type(exc).__name__)
        return False
    for day, rate in rates.items():
        row = session.get(ExchangeRate, day) or ExchangeRate(day=day, rate=str(rate))
        row.rate = str(rate)
        session.add(row)
    session.commit()
    return True


def rate_for(session: Session, day: date, *, download_missing: bool = True) -> Decimal | None:
    """The rate for a purchase on `day`: the latest one published on or before it."""
    row = _stored(session, day)
    if row is None and download_missing and fetch_range(session, day, day):
        row = _stored(session, day)
    return Decimal(row.rate) if row else None


def to_pen_cents(amount_cents: int, rate: Decimal) -> int:
    return int((Decimal(amount_cents) * rate).quantize(Decimal("1"), ROUND_HALF_UP))


def apply_rate(tx: Transaction, rate: Decimal) -> None:
    tx.fx_rate = str(rate)
    tx.pen_cents = to_pen_cents(tx.amount_cents, rate)


def convert_pending(session: Session, today: date | None = None) -> int:
    """Convert every USD transaction that has no rate yet. Returns how many were converted."""
    pending = session.exec(
        select(Transaction).where(Transaction.currency == "USD", Transaction.pen_cents.is_(None))
    ).all()
    if not pending:
        return 0
    days = [tx.occurred_at.astimezone(LIMA_TZ).date() for tx in pending]
    if any(_stored(session, d) is None for d in days):
        fetch_range(session, min(days), max(days))
    converted = 0
    for tx, day in zip(pending, days):
        row = _stored(session, day)
        if row is None:
            continue
        apply_rate(tx, Decimal(row.rate))
        session.add(tx)
        converted += 1
    session.commit()
    return converted
