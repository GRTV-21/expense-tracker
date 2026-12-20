"""Spending totals for the dashboard. All "per day" math uses Lima time.

Totals are in soles. USD purchases count with the amount in soles saved when they
were converted (app/fx.py, the day's BCRP rate). A USD purchase that has no rate
yet isn't guessed: it's kept in `unconverted_usd` and shown apart.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from sqlmodel import Session, select

from app.config import LIMA_TZ
from app.models import Category, EmailAccount, EmailMessage, Transaction

# Money that isn't spending even if it leaves an account.
NOT_SPENDING_TYPES = {"own_account_transfer", "p2p_transfer_in", "refund", "reversal"}


def lima_today(now: datetime | None = None) -> date:
    return (now or datetime.now(LIMA_TZ)).astimezone(LIMA_TZ).date()


def lima_start(d: date) -> datetime:
    return datetime.combine(d, time.min, tzinfo=LIMA_TZ)


def month_start(d: date) -> date:
    return d.replace(day=1)


def next_month(d: date) -> date:
    return (d.replace(day=28) + timedelta(days=4)).replace(day=1)


def counts_as_spending(tx: Transaction, category: Category | None) -> bool:
    if tx.is_excluded or tx.type in NOT_SPENDING_TYPES:
        return False
    return category is None or category.is_spending


@dataclass
class Totals:
    pen: Decimal = Decimal("0")  # everything in soles, USD already converted
    usd: Decimal = Decimal("0")  # the USD part, in dollars (for reference)
    unconverted_usd: Decimal = Decimal("0")  # USD with no rate yet: NOT in `pen`
    count: int = 0

    def add(self, tx: Transaction) -> None:
        self.count += 1
        if tx.currency == "USD":
            self.usd += tx.amount
        in_soles = tx.spent_pen  # net of what friends paid back (app/refunds.py)
        if in_soles is None:
            self.unconverted_usd += tx.amount
        else:
            self.pen += in_soles


@dataclass
class DayBar:
    day: date
    total: Totals
    height: float  # % of the tallest day
    is_today: bool


@dataclass
class DayGroup:
    day: date
    total: Totals  # spending only
    items: list[Transaction]


@dataclass
class Dashboard:
    today: Totals
    week: Totals
    month: Totals
    bars: list[DayBar]
    daily_average: Decimal
    average_height: float  # % of the tallest day, for the dashed line
    by_category: list[tuple[str, Totals]]
    by_card: list[tuple[str, Totals]]
    recent: list[Transaction]
    needs_review: int


def transactions_between(session: Session, user_id: int, start: datetime, end: datetime) -> list[Transaction]:
    return list(
        session.exec(
            select(Transaction)
            .where(Transaction.user_id == user_id, Transaction.occurred_at >= start, Transaction.occurred_at < end)
            .order_by(Transaction.occurred_at.desc())
        ).all()
    )


def build_dashboard(session: Session, user_id: int, now: datetime | None = None, chart_days: int = 14) -> Dashboard:
    today = lima_today(now)
    week_start = today - timedelta(days=today.weekday())  # Monday
    m_start = month_start(today)
    chart_start = today - timedelta(days=chart_days - 1)
    start = min(m_start, week_start, chart_start)

    categories = {c.id: c for c in session.exec(select(Category)).all()}
    txs = transactions_between(session, user_id, lima_start(start), lima_start(today + timedelta(days=1)))

    t_today, t_week, t_month = Totals(), Totals(), Totals()
    daily: dict[date, Totals] = defaultdict(Totals)
    by_cat: dict[str, Totals] = defaultdict(Totals)
    by_card: dict[str, Totals] = defaultdict(Totals)

    for tx in txs:
        category = categories.get(tx.category_id)
        if not counts_as_spending(tx, category):
            continue
        day = tx.occurred_at.astimezone(LIMA_TZ).date()
        if day >= chart_start:
            daily[day].add(tx)
        if day == today:
            t_today.add(tx)
        if day >= week_start:
            t_week.add(tx)
        if day >= m_start:
            t_month.add(tx)
            by_cat[category.name if category else "Other"].add(tx)
            by_card[tx.instrument_label or tx.source].add(tx)

    days = [chart_start + timedelta(days=i) for i in range(chart_days)]
    tallest = max((daily[d].pen for d in days), default=Decimal("0")) or Decimal("1")
    average = (sum((daily[d].pen for d in days), Decimal("0")) / chart_days).quantize(Decimal("0.01"))
    bars = [DayBar(d, daily[d], float(daily[d].pen / tallest * 100), d == today) for d in days]

    def ranked(groups: dict[str, Totals]) -> list[tuple[str, Totals]]:
        return sorted(groups.items(), key=lambda kv: (kv[1].pen, kv[1].unconverted_usd), reverse=True)

    return Dashboard(
        today=t_today,
        week=t_week,
        month=t_month,
        bars=bars,
        daily_average=average,
        average_height=float(average / tallest * 100),
        by_category=ranked(by_cat),
        by_card=ranked(by_card),
        recent=txs[:5],
        needs_review=count_needs_review(session, user_id),
    )


def group_by_day(txs: list[Transaction], categories: dict[int, Category]) -> list[DayGroup]:
    """Newest day first; each day's total counts spending only."""
    groups: dict[date, DayGroup] = {}
    for tx in txs:
        day = tx.occurred_at.astimezone(LIMA_TZ).date()
        group = groups.setdefault(day, DayGroup(day, Totals(), []))
        group.items.append(tx)
        if counts_as_spending(tx, categories.get(tx.category_id)):
            group.total.add(tx)
    return sorted(groups.values(), key=lambda g: g.day, reverse=True)


def count_needs_review(session: Session, user_id: int) -> int:
    return len(session.exec(
        select(EmailMessage.id)
        .join(EmailAccount, EmailAccount.id == EmailMessage.email_account_id)
        .where(EmailAccount.user_id == user_id, EmailMessage.parse_status.in_(["error", "unparsed"]))
    ).all())
