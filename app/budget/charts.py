"""Geometry for the budget charts (inline SVG). Pure: numbers in, strings out.

One kind of chart serves both uses: the month's total (with the ideal pace and the projection) and a
category's small sparkline (with its limit line). It plots the running total of spending, day by day,
against the limit.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from app.budget.forecast import Period

HEADROOM = Decimal("1.1")  # the top of the chart is 10% above its highest point


@dataclass(frozen=True)
class Chart:
    width: int
    height: int
    left: float
    right: float
    top: float
    bottom: float  # the baseline's y
    actual: str  # polyline points: the running total up to today
    area: str  # polygon points under it
    ideal: str  # polyline points: an even spend from 0 to the limit ("" if not asked for)
    projection: str  # polyline points: from today to the projected end ("" if none)
    limit_y: float
    today_x: float
    today_y: float
    max_value: Decimal  # what the top edge stands for


def _pt(x: float, y: float) -> str:
    return f"{x:.1f},{y:.1f}"


def running_totals(per_day: Mapping[date, Decimal], period: Period, today: date) -> list[Decimal]:
    """The running total at the end of each day from the period's start through today (or its last day)."""
    last = min(today, period.last_day)
    totals: list[Decimal] = []
    running = Decimal(0)
    day = period.start
    while day <= last:
        running += per_day.get(day, Decimal(0))
        totals.append(running)
        day += timedelta(days=1)
    return totals


def spending_chart(
    per_day: Mapping[date, Decimal], period: Period, today: date, limit: Decimal,
    projected: Decimal | None = None, with_ideal: bool = True,
    width: int = 340, height: int = 150, margin: tuple[float, float, float, float] = (6, 8, 18, 18),
) -> Chart:
    """`margin` is (left, right, top, bottom): room for the limit label and the day labels."""
    left, right_margin, top, bottom_margin = margin
    right, baseline = width - right_margin, height - bottom_margin
    plot_w, plot_h = right - left, baseline - top
    days = period.days_total
    totals = running_totals(per_day, period, today)
    peak = max([limit, projected or Decimal(0), *totals]) * HEADROOM or Decimal(1)

    def y(value: Decimal) -> float:
        return baseline - float(value / peak) * plot_h

    def x(day_index: int) -> float:  # the end of day `day_index` (0-based)
        return left + plot_w * (day_index + 1) / days

    points = [(left, y(Decimal(0)))] + [(x(i), y(v)) for i, v in enumerate(totals)]
    today_x, today_y = points[-1]
    area = points + [(today_x, baseline), (left, baseline)]
    projection = ""
    if projected is not None and len(totals) < days:
        projection = f"{_pt(today_x, today_y)} {_pt(right, y(projected))}"
    return Chart(
        width=width, height=height, left=left, right=right, top=top, bottom=baseline,
        actual=" ".join(_pt(*p) for p in points), area=" ".join(_pt(*p) for p in area),
        ideal=f"{_pt(left, y(Decimal(0)))} {_pt(right, y(limit))}" if with_ideal else "",
        projection=projection, limit_y=round(y(limit), 1), today_x=round(today_x, 1), today_y=round(today_y, 1),
        max_value=peak,
    )
