"""Geometry of the budget charts (app/budget/charts.py): numbers in, SVG strings out."""

from datetime import date
from decimal import Decimal as D

from app.budget import forecast as f
from app.budget.charts import running_totals, spending_chart

NOV = f.Period(date(2026, 11, 1), date(2026, 12, 1))


def pts(text: str) -> list[tuple[float, float]]:
    return [tuple(float(n) for n in p.split(",")) for p in text.split()]


def test_running_totals_accumulate_through_today_only():
    per_day = {date(2026, 11, 2): D("10"), date(2026, 11, 3): D("5"), date(2026, 11, 20): D("99")}
    assert running_totals(per_day, NOV, date(2026, 11, 4)) == [D("0"), D("10"), D("15"), D("15")]
    assert len(running_totals({}, NOV, date(2026, 11, 30))) == 30
    assert len(running_totals({}, NOV, date(2026, 12, 15))) == 30  # never past the period
    assert running_totals({}, NOV, date(2026, 11, 1)) == [D("0")]


def test_chart_climbs_and_ends_at_today():
    per_day = {date(2026, 11, 2): D("100"), date(2026, 11, 4): D("200")}
    c = spending_chart(per_day, NOV, date(2026, 11, 5), D("1000"), projected=D("1500"))
    actual = pts(c.actual)
    assert len(actual) == 1 + 5  # the start plus one point per day through the 5th
    assert [y for _, y in actual] == sorted((y for _, y in actual), reverse=True)  # money only goes up (y goes down)
    assert [x for x, _ in actual] == sorted(x for x, _ in actual)
    assert (c.today_x, c.today_y) == (round(actual[-1][0], 1), round(actual[-1][1], 1))
    assert c.left <= actual[0][0] < actual[-1][0] < c.right
    assert actual[0][1] == c.bottom  # starts at zero, on the baseline


def test_limit_line_ideal_pace_and_projection():
    c = spending_chart({date(2026, 11, 2): D("100")}, NOV, date(2026, 11, 10), D("1000"), projected=D("1500"))
    ideal = pts(c.ideal)
    assert ideal[0] == (c.left, c.bottom) and ideal[1][0] == c.right and abs(ideal[1][1] - c.limit_y) < 0.1
    proj = pts(c.projection)
    assert proj[0] == (c.today_x, c.today_y) and proj[1][0] == c.right
    assert proj[1][1] < c.limit_y  # projected 1500 is above the 1000 limit line (smaller y)
    assert c.top <= proj[1][1] and c.limit_y < c.bottom  # and still inside the chart


def test_projection_missing_when_unknown_or_the_period_is_over():
    assert spending_chart({}, NOV, date(2026, 11, 10), D("1000"), projected=None).projection == ""
    assert spending_chart({}, NOV, date(2026, 11, 30), D("1000"), projected=D("900")).projection == ""  # nothing left to project
    assert spending_chart({}, NOV, date(2026, 11, 10), D("1000"), with_ideal=False).ideal == ""


def test_scale_makes_room_for_whatever_is_highest():
    over = spending_chart({date(2026, 11, 2): D("1800")}, NOV, date(2026, 11, 3), D("1000"))
    assert over.max_value >= D("1800")
    assert over.limit_y > over.top  # the limit line is below the top edge
    assert over.today_y >= over.top
    empty = spending_chart({}, NOV, date(2026, 11, 3), D("1000"))
    assert empty.actual and empty.today_y == empty.bottom  # nothing spent: flat on the baseline


def test_zero_everything_does_not_divide_by_zero():
    c = spending_chart({}, NOV, date(2026, 11, 3), D("0.01"))
    assert c.max_value > 0 and c.actual


def test_pace_against_the_ideal():
    fc = f.forecast(D("2500"), D("1295"), NOV, date(2026, 11, 21))
    assert fc.ideal_spent == D("1750.00") and fc.pace_diff == D("-455.00")  # 2500 * 21 / 30
    high = f.forecast(D("2500"), D("2030"), NOV, date(2026, 11, 21))
    assert high.pace_diff == D("280.00")
    even = f.forecast(D("3000"), D("2100"), NOV, date(2026, 11, 21))
    assert even.ideal_spent == D("2100.00") and even.pace_diff == D("0.00")
