"""Budget and forecast math (app/budget/forecast.py): plain numbers, no database."""

from datetime import date, datetime, timedelta
from decimal import Decimal as D

import pytest

from app.budget import forecast as f
from app.config import LIMA_TZ
from app.reports import lima_today

NOV = f.Period(date(2026, 11, 1), date(2026, 12, 1))  # 30 days


# --- periods ------------------------------------------------------------------


def test_period_from_the_first_is_the_calendar_month():
    p = f.period_containing(date(2026, 11, 21), 1)
    assert (p.start, p.end, p.days_total, p.last_day) == (date(2026, 11, 1), date(2026, 12, 1), 30, date(2026, 11, 30))


@pytest.mark.parametrize("today, start, end", [
    (date(2026, 11, 14), date(2026, 10, 15), date(2026, 11, 15)),  # the day before the start day: still last period
    (date(2026, 11, 15), date(2026, 11, 15), date(2026, 12, 15)),  # the start day itself opens the new period
    (date(2026, 11, 30), date(2026, 11, 15), date(2026, 12, 15)),
])
def test_period_edges_with_a_start_day(today, start, end):
    p = f.period_containing(today, 15)
    assert (p.start, p.end) == (start, end)
    assert p.start <= today < p.end


def test_period_crosses_the_new_year_both_ways():
    assert f.period_containing(date(2027, 1, 3), 15) == f.Period(date(2026, 12, 15), date(2027, 1, 15))
    assert f.period_containing(date(2026, 12, 20), 15) == f.Period(date(2026, 12, 15), date(2027, 1, 15))
    assert f.period_containing(date(2026, 12, 31), 1) == f.Period(date(2026, 12, 1), date(2027, 1, 1))


@pytest.mark.parametrize("month_start, days", [
    (date(2026, 2, 1), 28), (date(2028, 2, 1), 29), (date(2026, 4, 1), 30), (date(2026, 7, 1), 31),
])
def test_month_lengths(month_start, days):
    p = f.period_containing(month_start, 1)
    assert p.days_total == days
    assert f.period_containing(p.last_day, 1) == p  # the last day is still in it


def test_start_day_past_the_end_of_a_short_month_means_its_last_day():
    feb = f.period_containing(date(2026, 2, 28), 30)  # no Feb 30: the period starts on the 28th
    assert (feb.start, feb.end) == (date(2026, 2, 28), date(2026, 3, 30))
    jan = f.period_containing(date(2026, 2, 27), 30)
    assert (jan.start, jan.end) == (date(2026, 1, 30), date(2026, 2, 28))  # 29 days


def test_start_day_31_in_a_30_day_month():
    p = f.period_containing(date(2026, 4, 30), 31)  # April has no 31st: starts on the 30th
    assert (p.start, p.end) == (date(2026, 4, 30), date(2026, 5, 31))
    assert f.period_containing(date(2026, 4, 29), 31) == f.Period(date(2026, 3, 31), date(2026, 4, 30))


def test_periods_tile_the_year_without_gaps_or_overlaps():
    for start_day in (1, 15, 29, 30, 31):
        day, previous = date(2026, 1, 1), None
        while day < date(2027, 1, 1):
            p = f.period_containing(day, start_day)
            assert p.start <= day < p.end
            if previous is not None and p != previous:  # a new period begins exactly where the last one ended
                assert p.start == previous.end == day, (start_day, day)
            previous = p
            day += timedelta(days=1)


def test_bad_start_day():
    for bad in (0, 32, -1):
        with pytest.raises(ValueError):
            f.period_containing(date(2026, 11, 1), bad)


def test_days_elapsed_and_left_count_today_as_elapsed():
    assert (f.days_elapsed(NOV, date(2026, 11, 1)), f.days_left(NOV, date(2026, 11, 1))) == (1, 29)
    assert (f.days_elapsed(NOV, date(2026, 11, 21)), f.days_left(NOV, date(2026, 11, 21))) == (21, 9)
    assert (f.days_elapsed(NOV, date(2026, 11, 30)), f.days_left(NOV, date(2026, 11, 30))) == (30, 0)


def test_lima_days_decide_the_period():
    # 03:00 UTC on Dec 1 is still 22:00 on Nov 30 in Lima: the last day of the November budget.
    now = datetime.fromisoformat("2026-12-01T03:00:00+00:00")
    today = lima_today(now)
    assert today == date(2026, 11, 30)
    period = f.period_containing(today, 1)
    assert period == NOV and f.days_left(period, today) == 0
    # An hour after Lima midnight the new period has begun.
    assert f.period_containing(lima_today(datetime(2026, 12, 1, 0, 30, tzinfo=LIMA_TZ)), 1).start == date(2026, 12, 1)


# --- the numbers ----------------------------------------------------------------


def test_daily_average_and_projection():
    assert f.daily_average(D("1295"), 21) == D("61.67")
    assert f.projected_total(D("1295"), 21, 9) == D("1850.00")  # the design's "en camino" example
    assert f.projected_total(D("0"), 5, 25) == D("0.00")
    assert f.projected_total(D("100"), 1, 29) == D("3000.00")


def test_safe_daily_spend():
    assert f.safe_daily_spend(D("2500"), D("1295"), 9) == D("133.89")
    assert f.safe_daily_spend(D("2500"), D("2640"), 9) == D("0.00")  # over budget: nothing safe
    assert f.safe_daily_spend(D("2500"), D("2400"), 0) == D("100.00")  # last day: the whole remainder is today's


def test_limit_date_rounds_up_to_the_day_the_budget_runs_out():
    today = date(2026, 11, 21)
    assert f.limit_date(D("2500"), D("2030"), D("2030") / 21, today, NOV) == date(2026, 11, 26)
    # exactly 5 more days of 94 each use up the remaining 470
    assert f.limit_date(D("2500"), D("2030"), D("94"), today, NOV) == date(2026, 11, 26)
    assert f.limit_date(D("2500"), D("2030"), D("94.01"), today, NOV) == date(2026, 11, 26)
    assert f.limit_date(D("2500"), D("2030"), D("93.99"), today, NOV) == date(2026, 11, 27)


def test_limit_date_is_none_when_it_falls_after_the_period_or_nothing_is_spent():
    today = date(2026, 11, 21)
    assert f.limit_date(D("2500"), D("1295"), D("1295") / 21, today, NOV) is None
    assert f.limit_date(D("2500"), D("0"), D("0"), today, NOV) is None
    assert f.limit_date(D("2500"), D("2400"), D("1"), date(2026, 11, 30), NOV) is None
    assert f.limit_date(D("2500"), D("2490"), D("10"), date(2026, 11, 29), NOV) == date(2026, 11, 30)  # the last day counts


# --- the forecast ---------------------------------------------------------------


def test_on_track_matches_the_design_example():
    fc = f.forecast(D("2500"), D("1295"), NOV, date(2026, 11, 21))
    assert fc.status == f.ON_TRACK
    assert (fc.days_elapsed, fc.days_left, fc.days_total) == (21, 9, 30)
    assert fc.projected == D("1850.00") and fc.safe_daily == D("133.89")
    assert fc.limit_date is None and fc.days_before_end is None and fc.over_by == 0
    assert round(fc.pct_spent) == 52 and round(fc.pct_projected) == 74


def test_high_pace_reports_the_limit_date_and_days_before_the_end():
    fc = f.forecast(D("2500"), D("2030"), NOV, date(2026, 11, 21))
    assert fc.status == f.HIGH_PACE
    assert fc.projected == D("2900.00")
    assert fc.limit_date == date(2026, 11, 26) and fc.days_before_end == 4  # the design's "ritmo alto" example
    assert fc.safe_daily == D("52.22")


def test_projection_equal_to_the_budget_is_still_on_track():
    fc = f.forecast(D("3000"), D("2100"), NOV, date(2026, 11, 21))  # 100 a day * 30
    assert fc.projected == D("3000.00") and fc.status == f.ON_TRACK


def test_projection_a_cent_over_hits_the_limit_on_the_last_day():
    fc = f.forecast(D("2999.99"), D("2100"), NOV, date(2026, 11, 21))
    assert fc.status == f.HIGH_PACE and fc.limit_date == date(2026, 11, 30) and fc.days_before_end == 0


def test_over_budget():
    fc = f.forecast(D("2500"), D("2640"), NOV, date(2026, 11, 21))
    assert fc.status == f.OVER and fc.over_by == D("140") and fc.safe_daily == 0
    assert fc.limit_date is None  # not "will reach": it already did


def test_over_budget_wins_even_in_the_first_days():
    fc = f.forecast(D("500"), D("620"), NOV, date(2026, 11, 2))
    assert fc.status == f.OVER and fc.over_by == D("120")


def test_spending_exactly_the_budget():
    fc = f.forecast(D("2500"), D("2500"), NOV, date(2026, 11, 21))
    assert fc.status == f.AT_LIMIT and fc.over_by == 0 and fc.safe_daily == 0


def test_zero_spending_is_on_track_with_nothing_projected():
    fc = f.forecast(D("2500"), D("0"), NOV, date(2026, 11, 15))
    assert fc.status == f.ON_TRACK
    assert fc.projected == 0 and fc.daily_average == 0 and fc.limit_date is None
    assert fc.safe_daily == D("166.67")  # 2500 / 15 days left
    assert fc.pct_spent == 0


def test_no_projection_in_the_first_days():
    for day in (1, 2):
        fc = f.forecast(D("2500"), D("900"), NOV, date(2026, 11, day))
        assert fc.status == f.EARLY and fc.projected is None and fc.pct_projected is None
        assert fc.limit_date is None
    assert fc.safe_daily == D("57.14")  # (2500 - 900) / 28: it still says what can be spent per day
    # the third day is the first with a projection
    assert f.forecast(D("2500"), D("900"), NOV, date(2026, 11, 3)).status == f.HIGH_PACE


def test_first_day_of_a_period_with_a_start_day():
    p = f.period_containing(date(2026, 11, 15), 15)
    fc = f.forecast(D("1000"), D("0"), p, date(2026, 11, 15))
    assert (fc.days_elapsed, fc.days_left, fc.days_total) == (1, 29, 30) and fc.status == f.EARLY


def test_last_day_of_a_short_month():
    feb = f.period_containing(date(2026, 2, 28), 1)
    fc = f.forecast(D("1000"), D("700"), feb, date(2026, 2, 28))
    assert (fc.days_elapsed, fc.days_left, fc.days_total) == (28, 0, 28)
    assert fc.projected == D("700.00") and fc.status == f.ON_TRACK and fc.safe_daily == D("300.00")


def test_a_zero_budget_is_refused():
    for bad in (D("0"), D("-5")):
        with pytest.raises(ValueError):
            f.forecast(bad, D("10"), NOV, date(2026, 11, 21))


def test_cents_are_exact_decimals():
    fc = f.forecast(D("2500.50"), D("1295.10"), NOV, date(2026, 11, 21))
    assert isinstance(fc.projected, D) and fc.projected == D("1850.14")  # 1295.10 * 30 / 21


# --- per-category limits ---------------------------------------------------------


def test_limit_progress_levels():
    assert f.limit_progress(D("600"), D("412")).status == f.LIMIT_OK
    assert f.limit_progress(D("350"), D("279.99")).status == f.LIMIT_OK
    assert f.limit_progress(D("350"), D("280")).status == f.LIMIT_WARN  # 80% exactly
    assert f.limit_progress(D("350"), D("350")).status == f.LIMIT_WARN  # spent all, not over yet
    over = f.limit_progress(D("350"), D("420"))
    assert over.status == f.LIMIT_OVER and over.pct == 120.0 and over.left == D("-70")
    assert f.limit_progress(D("350"), D("0")).pct == 0
    with pytest.raises(ValueError):
        f.limit_progress(D("0"), D("1"))
