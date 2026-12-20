"""The budget for one person right now: their saved limits plus this period's spending.

What counts toward a budget is exactly what the dashboard counts (`counts_as_spending`),
in soles. A USD purchase with no exchange rate yet isn't guessed: it stays out of the
numbers and is reported in `spent.unconverted_usd` so the screen can say so.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal

from sqlmodel import Session, select

from app.budget.charts import Chart, spending_chart
from app.budget.forecast import Forecast, LimitProgress, Period, forecast, limit_progress, period_containing
from app.categorize import categories_for
from app.config import LIMA_TZ
from app.models import Budget, Category, to_cents
from app.reports import Totals, counts_as_spending, lima_start, lima_today, transactions_between
from app.web import strings


@dataclass
class CategoryLine:
    category: Category
    limit: Decimal
    spent: Totals
    progress: LimitProgress
    chart: Chart  # its running total against the limit (the panel's sparkline)


@dataclass
class OtherLimits:
    """The limits that don't fit on Inicio, added up as one row."""

    n: int
    spent: Decimal
    limit: Decimal
    progress: LimitProgress


HOME_LIMITS = 3  # Inicio shows this many rows; with more limits, the last row is "Otras N categorías"


@dataclass
class DayBar:
    day: date
    total: Decimal
    height: float  # % of the tallest day
    is_today: bool
    is_future: bool


@dataclass
class BudgetView:
    today: date
    period: Period
    start_day: int
    total_limit: Decimal | None  # None: only category limits are set
    forecast: Forecast | None
    message: str
    spent: Totals  # everything that counts, this period
    lines: list[CategoryLine]  # one per category limit, in the order they were created
    unlimited: list[tuple[Category, Totals]]  # categories with spending but no limit, biggest first
    days: list[DayBar]  # every day of the period, for the daily bars
    tallest_day: Decimal  # the biggest day's spending (1 if none): the bars' scale
    chart: Chart | None  # the month's running total against the budget (needs a total)

    @property
    def whole_month(self) -> bool:
        return self.start_day == 1

    @property
    def title(self) -> str:
        """'Presupuesto de noviembre', or 'Presupuesto del 15 nov al 14 dic' for a custom start day."""
        if self.whole_month:
            return strings.T["budget_card_month"].format(month=strings.fmt_month(self.period.start).split()[0].lower())
        return strings.T["budget_card_range"].format(
            start=strings.fmt_day(self.period.start), end=strings.fmt_day(self.period.last_day))

    @property
    def lines_by_pressure(self) -> list[CategoryLine]:
        """The closest to (or furthest over) their limit first."""
        return sorted(self.lines, key=lambda line: line.progress.pct, reverse=True)

    @property
    def home_limits(self) -> tuple[list[CategoryLine], OtherLimits | None]:
        """What Inicio shows: every limit if there are few, else the two closest to their limit plus the rest as one row."""
        ordered = self.lines_by_pressure
        if len(ordered) <= HOME_LIMITS:
            return ordered, None
        shown, rest = ordered[: HOME_LIMITS - 1], ordered[HOME_LIMITS - 1:]
        spent = sum((line.spent.pen for line in rest), Decimal(0))
        limit = sum((line.limit for line in rest), Decimal(0))
        return shown, OtherLimits(len(rest), spent, limit, limit_progress(limit, spent))

    @property
    def limits_sum(self) -> Decimal:
        return sum((line.limit for line in self.lines), Decimal(0))


def user_budgets(session: Session, user_id: int) -> list[Budget]:
    return list(session.exec(select(Budget).where(Budget.user_id == user_id).order_by(Budget.id)).all())


def start_day_of(budgets: list[Budget]) -> int:
    """The shared period start: the total's if there is one, else any limit's (they're kept equal)."""
    total = next((b for b in budgets if b.category_id is None), None)
    return (total or budgets[0]).start_day if budgets else 1


def build_budget_view(session: Session, user_id: int, now: datetime | None = None) -> BudgetView | None:
    """None when the person hasn't set any budget."""
    budgets = user_budgets(session, user_id)
    if not budgets:
        return None
    today = lima_today(now)
    start_day = start_day_of(budgets)
    period = period_containing(today, start_day)

    by_id = {c.id: c for c in categories_for(session, user_id)}
    spent = Totals()
    per_category: dict[int | None, Totals] = defaultdict(Totals)
    per_day: dict[date, Decimal] = defaultdict(Decimal)
    per_category_day: dict[int | None, dict[date, Decimal]] = defaultdict(lambda: defaultdict(Decimal))
    for tx in transactions_between(session, user_id, lima_start(period.start), lima_start(period.end)):
        if counts_as_spending(tx, by_id.get(tx.category_id)):
            spent.add(tx)
            per_category[tx.category_id].add(tx)
            if tx.spent_pen is not None:
                day = tx.occurred_at.astimezone(LIMA_TZ).date()
                per_day[day] += tx.spent_pen
                per_category_day[tx.category_id][day] += tx.spent_pen

    total = next((b for b in budgets if b.category_id is None), None)
    fc = forecast(total.amount, spent.pen, period, today) if total else None
    lines = [
        CategoryLine(by_id[b.category_id], b.amount, per_category[b.category_id],
                     limit_progress(b.amount, per_category[b.category_id].pen),
                     spending_chart(per_category_day[b.category_id], period, today, b.amount,
                                    width=160, height=56, margin=(2, 2, 4, 4)))
        for b in budgets if b.category_id is not None and b.category_id in by_id
    ]
    limited = {line.category.id for line in lines}
    unlimited = sorted(
        ((c, per_category[c.id]) for c in by_id.values() if c.id not in limited and per_category[c.id].count),
        key=lambda item: item[1].pen, reverse=True,
    )
    first = [period.start + timedelta(days=i) for i in range(period.days_total)]
    tallest = max((per_day[d] for d in first), default=Decimal(0)) or Decimal(1)
    days = [DayBar(d, per_day[d], float(per_day[d] / tallest * 100), d == today, d > today) for d in first]
    return BudgetView(
        today=today, period=period, start_day=start_day,
        total_limit=total.amount if total else None, forecast=fc,
        message=strings.budget_message(fc, start_day == 1) if fc else "", spent=spent, lines=lines,
        unlimited=unlimited, days=days, tallest_day=tallest,
        chart=spending_chart(per_day, period, today, total.amount, fc.projected) if total else None,
    )


def save_budgets(session: Session, user_id: int, total: Decimal | None, start_day: int,
                 limits: dict[int, Decimal]) -> None:
    """Replace the person's budget: the total (or none) and exactly these category limits."""
    existing = user_budgets(session, user_id)
    by_category = {b.category_id: b for b in existing}
    wanted: dict[int | None, Decimal] = dict(limits)
    if total is not None:
        wanted[None] = total
    for category_id, row in by_category.items():
        if category_id not in wanted:
            session.delete(row)
    for category_id, amount in wanted.items():
        row = by_category.get(category_id) or Budget(user_id=user_id, category_id=category_id, amount_cents=0)
        row.amount_cents = to_cents(amount)
        row.start_day = start_day
        row.currency = "PEN"
        session.add(row)
    session.commit()


def remove_limit(session: Session, user_id: int, category_id: int) -> bool:
    """Drop one category's limit. True if there was one."""
    row = next((b for b in user_budgets(session, user_id) if b.category_id == category_id), None)
    if row is None:
        return False
    session.delete(row)
    session.commit()
    return True


def clear_budgets(session: Session, user_id: int) -> None:
    """Remove the whole budget: the total and every category limit."""
    for row in user_budgets(session, user_id):
        session.delete(row)
    session.commit()
