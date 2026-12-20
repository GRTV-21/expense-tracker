"""USD -> PEN with the BCRP daily rate."""

from datetime import date, datetime
from decimal import Decimal

import pytest
from sqlmodel import Session, select

from app import db, fx
from app.config import LIMA_TZ
from app.models import ExchangeRate, Transaction

BCRP_SAMPLE = {
    "config": {"title": "Tipo de cambio"},
    "periods": [
        {"name": "19.Nov.26", "values": ["3.44128571428571"]},
        {"name": "20.Nov.26", "values": ["3.45442857142857"]},
        {"name": "23.Nov.26", "values": ["n.d."]},
        {"name": "02.Set.26", "values": ["3.5"]},
    ],
}


@pytest.fixture
def session():
    db.configure_engine("sqlite://")
    db.init_db()
    with Session(db.get_engine()) as s:
        yield s


def usd_tx(session, when: datetime, cents: int) -> Transaction:
    tx = Transaction(user_id=1, source="Interbank", type="credit_card_purchase", amount_cents=cents,
                     currency="USD", merchant="Steam", occurred_at=when)
    session.add(tx)
    session.commit()
    return tx


def test_parse_bcrp_skips_unpublished_days_and_reads_spanish_months():
    assert fx.parse_bcrp(BCRP_SAMPLE) == {
        date(2026, 11, 19): Decimal("3.441"),
        date(2026, 11, 20): Decimal("3.454"),
        date(2026, 9, 2): Decimal("3.500"),
    }


def test_weekend_purchase_uses_the_last_published_rate(session, monkeypatch):
    calls = []
    monkeypatch.setattr(fx, "download", lambda start, end: calls.append((start, end)) or fx.parse_bcrp(BCRP_SAMPLE))
    # Sunday 22 Nov: no rate that day, Friday 20's is used.
    assert fx.rate_for(session, date(2026, 11, 22)) == Decimal("3.454")
    assert fx.rate_for(session, date(2026, 11, 19)) == Decimal("3.441")
    assert len(calls) == 1  # the second one came from the database


def test_convert_pending_saves_rate_and_soles_once(session, monkeypatch):
    monkeypatch.setattr(fx, "download", lambda start, end: fx.parse_bcrp(BCRP_SAMPLE))
    tx = usd_tx(session, datetime(2026, 11, 21, 15, 0, tzinfo=LIMA_TZ), 40900)  # US$ 409.00 on Saturday
    assert fx.convert_pending(session) == 1
    session.refresh(tx)
    assert tx.fx_rate == "3.454"
    assert tx.pen_cents == 141269  # 409.00 * 3.454 = 1,412.686 -> S/ 1,412.69
    assert tx.pen_amount == Decimal("1412.69")

    # Saved once: a later, different rate doesn't change it.
    session.get(ExchangeRate, date(2026, 11, 20)).rate = "9.999"
    session.commit()
    assert fx.convert_pending(session) == 0
    session.refresh(tx)
    assert tx.pen_cents == 141269


def test_bcrp_down_leaves_purchase_unconverted_and_waits_before_retrying(session, monkeypatch):
    calls = []

    def down(start, end):
        calls.append(1)
        raise fx.requests.ConnectionError("down")

    monkeypatch.setattr(fx, "download", down)
    tx = usd_tx(session, datetime(2026, 11, 21, 15, 0, tzinfo=LIMA_TZ), 1000)
    assert fx.convert_pending(session) == 0
    assert fx.convert_pending(session) == 0
    session.refresh(tx)
    assert tx.pen_cents is None and tx.fx_rate is None
    assert len(calls) == 1  # no hammering while it's down
    assert session.exec(select(ExchangeRate)).first() is None
