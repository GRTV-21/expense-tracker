"""Budget and forecast math (CLAUDE.md section 10).

Pure functions: no database, no clock. The caller says what "today" is (a Lima date) and
how much was spent (in soles), so every rule here can be tested with plain numbers.

Decisions (2026-11-26):
- A period runs from `start_day` of one month up to (not including) `start_day` of the next.
  A start day past the end of a short month (30 in February) means that month's last day.
- `days_elapsed` counts today (it's a partial day, but its spending is already in `spent`).
  `days_left` is the days after today: elapsed + left = the period's length.
- The pace isn't projected during the first `MIN_DAYS_FOR_PACE` days: one big purchase on
  day 1 would predict an absurd month. Spent-versus-budget is still reported.
- `safe_daily_spend` divides what's left over the days after today; on the last day there
  are none, so the whole remainder is what today can still take.
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal

MIN_DAYS_FOR_PACE = 3
WARN_AT = Decimal("0.8")  # a category limit turns amber at 80%

ZERO = Decimal("0")
CENT = Decimal("0.01")

# Forecast.status
EARLY = "early"  # too soon to project
ON_TRACK = "on_track"
HIGH_PACE = "high_pace"  # will hit the limit before the period ends
AT_LIMIT = "at_limit"  # spent exactly the budget
OVER = "over"  # spent more than the budget


def _money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def _clamped(year: int, month: int, day: int) -> date:
    return date(year, month, min(day, calendar.monthrange(year, month)[1]))


@dataclass(frozen=True)
class Period:
    start: date
    end: date  # exclusive: the first day of the next period

    @property
    def days_total(self) -> int:
        return (self.end - self.start).days

    @property
    def last_day(self) -> date:
        return self.end - timedelta(days=1)


def period_containing(today: date, start_day: int = 1) -> Period:
    """The budget period that `today` falls in."""
    if not 1 <= start_day <= 31:
        raise ValueError(f"start_day must be 1-31, got {start_day}")
    this_month = _clamped(today.year, today.month, start_day)
    prev_year, prev_month = (today.year, today.month - 1) if today.month > 1 else (today.year - 1, 12)
    next_year, next_month = (today.year, today.month + 1) if today.month < 12 else (today.year + 1, 1)
    if today >= this_month:
        return Period(this_month, _clamped(next_year, next_month, start_day))
    return Period(_clamped(prev_year, prev_month, start_day), this_month)


def days_elapsed(period: Period, today: date) -> int:
    """Days of the period gone, today included (1 on the first day)."""
    return min(max((today - period.start).days + 1, 1), period.days_total)


def days_left(period: Period, today: date) -> int:
    """Days after today (0 on the last day)."""
    return period.days_total - days_elapsed(period, today)


def daily_average(spent: Decimal, elapsed: int) -> Decimal:
    return _money(spent / max(elapsed, 1))


def projected_total(spent: Decimal, elapsed: int, left: int) -> Decimal:
    """What the period ends at if the rest of it is spent at the average so far."""
    return _money(spent + spent * left / max(elapsed, 1))


def safe_daily_spend(budget: Decimal, spent: Decimal, left: int) -> Decimal:
    """What can be spent per day for the rest of the period and still end within budget."""
    return _money(max(budget - spent, ZERO) / max(left, 1))


def limit_date(budget: Decimal, spent: Decimal, average: Decimal, today: date, period: Period) -> date | None:
    """The day `spent` reaches `budget` at the average pace, or None if that's after the period
    ends (or nothing is being spent). If the budget is already used up, it's today."""
    if spent >= budget:
        return today
    if average <= 0:
        return None
    days = int(((budget - spent) / average).to_integral_value(rounding=ROUND_CEILING))
    reached = today + timedelta(days=days)
    return reached if reached <= period.last_day else None


@dataclass(frozen=True)
class Forecast:
    status: str
    budget: Decimal
    spent: Decimal
    over_by: Decimal  # 0 unless spent is above the budget
    days_elapsed: int
    days_left: int
    days_total: int
    daily_average: Decimal
    safe_daily: Decimal
    projected: Decimal | None  # None while it's too early to project
    limit_date: date | None  # only when the pace will reach the limit inside the period
    days_before_end: int | None  # days between limit_date and the period's last day

    @property
    def ideal_spent(self) -> Decimal:
        """What an even spend would have reached by today."""
        return _money(self.budget * self.days_elapsed / self.days_total)

    @property
    def pace_diff(self) -> Decimal:
        """Spent minus the ideal: positive means ahead of (above) the even pace."""
        return _money(self.spent - self.ideal_spent)

    @property
    def pct_spent(self) -> float:
        return float(self.spent / self.budget * 100)

    @property
    def pct_projected(self) -> float | None:
        return None if self.projected is None else float(self.projected / self.budget * 100)


def forecast(budget: Decimal, spent: Decimal, period: Period, today: date) -> Forecast:
    """Everything the budget card shows. `spent` is the period's spending so far, in soles."""
    if budget <= 0:
        raise ValueError("budget must be positive")
    elapsed, left = days_elapsed(period, today), days_left(period, today)
    average = daily_average(spent, elapsed)
    projected = None if elapsed < MIN_DAYS_FOR_PACE else projected_total(spent, elapsed, left)
    reached = None
    if spent > budget:
        status = OVER
    elif spent == budget:
        status = AT_LIMIT
    elif projected is None:
        status = EARLY
    elif projected > budget:
        status = HIGH_PACE
        reached = limit_date(budget, spent, spent / elapsed, today, period)  # unrounded average
    else:
        status = ON_TRACK
    return Forecast(
        status=status, budget=budget, spent=spent, over_by=max(spent - budget, ZERO),
        days_elapsed=elapsed, days_left=left, days_total=period.days_total,
        daily_average=average, safe_daily=safe_daily_spend(budget, spent, left),
        projected=projected, limit_date=reached,
        days_before_end=None if reached is None else (period.last_day - reached).days,
    )


# --- per-category limits ("sobres") ----------------------------------------------

LIMIT_OK = "ok"
LIMIT_WARN = "warn"
LIMIT_OVER = "over"


@dataclass(frozen=True)
class LimitProgress:
    status: str
    pct: float  # of the limit, uncapped (120.0 when 20% over)
    left: Decimal  # negative when over


def limit_progress(limit: Decimal, spent: Decimal) -> LimitProgress:
    if limit <= 0:
        raise ValueError("limit must be positive")
    if spent > limit:
        status = LIMIT_OVER
    elif spent >= limit * WARN_AT:
        status = LIMIT_WARN
    else:
        status = LIMIT_OK
    return LimitProgress(status, float(spent / limit * 100), limit - spent)
