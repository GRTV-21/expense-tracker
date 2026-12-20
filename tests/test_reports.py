from datetime import datetime
from decimal import Decimal

import pytest
from sqlmodel import Session

from app import db
from app.categorize import category_id_by_name
from app.config import LIMA_TZ
from app.models import Transaction
from app.reports import build_dashboard

# Sunday 2026-11-22, 22:00 Lima = Monday 03:00 UTC. "Today" must be the 22nd.
NOW = datetime(2026, 11, 22, 22, 0, tzinfo=LIMA_TZ)


@pytest.fixture
def session():
    db.configure_engine("sqlite://")
    db.init_db()
    with Session(db.get_engine()) as s:
        yield s


def add(session, when, cents, currency="PEN", category="Food & groceries", **kw):
    tx = Transaction(user_id=1, source="BCP", type=kw.pop("type", "debit_card_purchase"), amount_cents=cents,
                     currency=currency, merchant="X", category_id=category_id_by_name(session, 1, category),
                     occurred_at=when, instrument_label=kw.pop("label", "BCP ****1111"), **kw)
    session.add(tx)
    session.commit()
    return tx


def test_periods_use_lima_time(session):
    add(session, datetime(2026, 11, 22, 21, 30, tzinfo=LIMA_TZ), 1000)  # today (late evening Lima)
    add(session, datetime(2026, 11, 16, 0, 5, tzinfo=LIMA_TZ), 500)  # this week (Monday 16th)
    add(session, datetime(2026, 11, 15, 23, 59, tzinfo=LIMA_TZ), 200)  # last week (Sunday), this month
    add(session, datetime(2026, 10, 31, 23, 59, tzinfo=LIMA_TZ), 9900)  # last month

    d = build_dashboard(session, 1, now=NOW)
    assert d.today.pen == Decimal("10.00")
    assert d.week.pen == Decimal("15.00")
    assert d.month.pen == Decimal("17.00")
    assert d.bars[-1].day.isoformat() == "2026-11-22" and d.bars[-1].is_today
    assert d.bars[-1].total.pen == Decimal("10.00")


def test_totals_are_in_soles_with_usd_converted(session):
    add(session, datetime(2026, 11, 20, 10, 0, tzinfo=LIMA_TZ), 4000)
    add(session, datetime(2026, 11, 20, 11, 0, tzinfo=LIMA_TZ), 1200, currency="USD",
        fx_rate="3.454", pen_cents=4145)  # US$ 12.00 at 3.454 = S/ 41.45
    d = build_dashboard(session, 1, now=NOW)
    assert d.month.pen == Decimal("81.45")
    assert d.month.usd == Decimal("12.00")
    assert d.month.unconverted_usd == 0


def test_usd_without_a_rate_is_not_guessed(session):
    add(session, datetime(2026, 11, 20, 10, 0, tzinfo=LIMA_TZ), 4000)
    add(session, datetime(2026, 11, 20, 11, 0, tzinfo=LIMA_TZ), 1200, currency="USD")  # no rate yet
    d = build_dashboard(session, 1, now=NOW)
    assert d.month.pen == Decimal("40.00")
    assert d.month.unconverted_usd == Decimal("12.00")
    assert d.month.count == 2


def test_excluded_and_own_transfers_dont_count(session):
    add(session, datetime(2026, 11, 20, 10, 0, tzinfo=LIMA_TZ), 4000)
    add(session, datetime(2026, 11, 20, 10, 0, tzinfo=LIMA_TZ), 5000, is_excluded=True)
    add(session, datetime(2026, 11, 20, 10, 0, tzinfo=LIMA_TZ), 7000, category="Own account transfers",
        type="own_account_transfer")
    d = build_dashboard(session, 1, now=NOW)
    assert d.month.pen == Decimal("40.00")
    assert d.month.count == 1


def test_breakdowns_by_category_and_card(session):
    add(session, datetime(2026, 11, 20, 10, 0, tzinfo=LIMA_TZ), 4000, category="Transport", label="Interbank ****2222")
    add(session, datetime(2026, 11, 21, 10, 0, tzinfo=LIMA_TZ), 1000)
    d = build_dashboard(session, 1, now=NOW)
    assert [(name, t.pen) for name, t in d.by_category] == [("Transport", Decimal("40.00")),
                                                           ("Food & groceries", Decimal("10.00"))]
    assert [name for name, _ in d.by_card] == ["Interbank ****2222", "BCP ****1111"]
