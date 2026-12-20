"""Budget service (what counts, Lima days, saving) and the Presupuesto screen / Inicio card."""

from datetime import datetime
from decimal import Decimal as D

import pytest
from sqlmodel import delete, select

from app.budget.service import build_budget_view, save_budgets
from app.categorize import category_id_by_name
from app.config import LIMA_TZ
from app.models import Budget, Transaction
from app.web import strings
from tests.test_web import client, seed, session, signed_in_as  # noqa: F401  (fixtures)

# Tests that use today's date (seed() adds transactions "now") must not hard-code the month.
THIS_MONTH_TITLE = f"Presupuesto de {strings._MONTHS_FULL[datetime.now(LIMA_TZ).month - 1]}"

# Saturday 2026-11-21, 10:00 Lima.
NOW = datetime(2026, 11, 21, 10, 0, tzinfo=LIMA_TZ)


def add(session, when, cents, category="Food & groceries", currency="PEN", **kw):
    tx = Transaction(user_id=kw.pop("user_id", 1), source="BCP", type=kw.pop("type", "debit_card_purchase"),
                     amount_cents=cents, currency=currency, merchant="X",
                     category_id=category_id_by_name(session, 1, category), occurred_at=when, **kw)
    session.add(tx)
    session.commit()
    return tx


def cat(session, name):
    return category_id_by_name(session, 1, name)


# --- service -------------------------------------------------------------------


def test_no_budget_means_no_view(session):
    assert build_budget_view(session, 1, NOW) is None


def test_spent_uses_the_dashboards_rules(session):
    save_budgets(session, 1, D("2500"), 1, {})
    add(session, datetime(2026, 11, 3, 12, 0, tzinfo=LIMA_TZ), 10000)  # counts
    add(session, datetime(2026, 11, 4, 12, 0, tzinfo=LIMA_TZ), 5000, type="p2p_transfer_out")  # a payment to a person counts
    add(session, datetime(2026, 11, 5, 12, 0, tzinfo=LIMA_TZ), 7000).is_excluded = True  # excluded
    add(session, datetime(2026, 11, 6, 12, 0, tzinfo=LIMA_TZ), 8000, type="own_account_transfer")
    add(session, datetime(2026, 11, 7, 12, 0, tzinfo=LIMA_TZ), 9000, type="p2p_transfer_in")
    add(session, datetime(2026, 11, 8, 12, 0, tzinfo=LIMA_TZ), 4000, type="refund")
    add(session, datetime(2026, 11, 9, 12, 0, tzinfo=LIMA_TZ), 3000, category="Own account transfers")
    view = build_budget_view(session, 1, NOW)
    session.commit()
    assert view.spent.pen == D("150.00") and view.forecast.spent == D("150.00")
    assert view.forecast.days_elapsed == 21


def test_usd_without_a_rate_is_left_out_and_reported(session):
    save_budgets(session, 1, D("2500"), 1, {})
    add(session, datetime(2026, 11, 3, 12, 0, tzinfo=LIMA_TZ), 40900, currency="USD")  # no rate yet
    add(session, datetime(2026, 11, 4, 12, 0, tzinfo=LIMA_TZ), 10000, currency="USD", fx_rate="3.5", pen_cents=35000)
    view = build_budget_view(session, 1, NOW)
    assert view.spent.pen == D("350.00") and view.spent.unconverted_usd == D("409.00")


def test_lima_midnight_decides_which_period_a_purchase_belongs_to(session):
    save_budgets(session, 1, D("1000"), 1, {})
    # 22:00 Lima on Nov 30 is already Dec 1 in UTC; it's still November's.
    add(session, datetime.fromisoformat("2026-12-01T03:00:00+00:00"), 10000)
    # 00:30 Lima on Dec 1 belongs to December, even though it's late on Nov 30 in UTC-minus-anything.
    add(session, datetime(2026, 12, 1, 0, 30, tzinfo=LIMA_TZ), 5000)
    nov = build_budget_view(session, 1, datetime(2026, 11, 30, 23, 0, tzinfo=LIMA_TZ))
    assert nov.spent.pen == D("100.00") and nov.forecast.days_left == 0
    dec = build_budget_view(session, 1, datetime(2026, 12, 1, 9, 0, tzinfo=LIMA_TZ))
    assert dec.spent.pen == D("50.00") and dec.forecast.days_elapsed == 1
    # "now" in UTC just after Lima's evening is still the same Lima day.
    late = build_budget_view(session, 1, datetime.fromisoformat("2026-12-01T04:00:00+00:00"))
    assert late.today.isoformat() == "2026-11-30" and late.spent.pen == D("100.00")


def test_custom_start_day_period(session):
    save_budgets(session, 1, D("1000"), 15, {})
    add(session, datetime(2026, 11, 14, 23, 59, tzinfo=LIMA_TZ), 9900)  # last period
    add(session, datetime(2026, 11, 15, 0, 0, tzinfo=LIMA_TZ), 2000)
    view = build_budget_view(session, 1, NOW)
    assert (view.period.start.isoformat(), view.period.end.isoformat()) == ("2026-11-15", "2026-12-15")
    assert view.spent.pen == D("20.00") and view.forecast.days_elapsed == 7
    assert "del 15 nov al 14 dic" in view.title


def test_category_lines_and_levels(session):
    food, rest = cat(session, "Food & groceries"), cat(session, "Restaurants & delivery")
    save_budgets(session, 1, None, 1, {food: D("600"), rest: D("350")})
    add(session, datetime(2026, 11, 3, 12, 0, tzinfo=LIMA_TZ), 41200, category="Food & groceries")
    add(session, datetime(2026, 11, 4, 12, 0, tzinfo=LIMA_TZ), 31800, category="Restaurants & delivery")
    view = build_budget_view(session, 1, NOW)
    assert view.forecast is None and view.total_limit is None and view.message == ""
    by_name = {line.category.name: line for line in view.lines}
    assert by_name["Food & groceries"].progress.status == "ok" and by_name["Food & groceries"].spent.pen == D("412")
    assert by_name["Restaurants & delivery"].progress.status == "warn"  # 318 of 350 = 91%


def test_save_replaces_the_budget_and_keeps_one_row_each(session):
    food = cat(session, "Food & groceries")
    save_budgets(session, 1, D("2500"), 1, {food: D("600")})
    save_budgets(session, 1, D("2600.50"), 15, {})  # the food limit is removed, the total edited in place
    rows = session.exec(select(Budget)).all()
    assert [(r.category_id, r.amount_cents, r.start_day) for r in rows] == [(None, 260050, 15)]
    save_budgets(session, 1, None, 1, {})  # nothing left
    assert session.exec(select(Budget)).first() is None


def test_budgets_are_per_person(session):
    other = db_second_user(session)
    save_budgets(session, other, D("100"), 1, {})
    assert build_budget_view(session, 1, NOW) is None


def db_second_user(session):
    from app.models import User

    user = User(email="other@example.com", display_name="Otra")
    session.add(user)
    session.commit()
    return user.id


# --- the screens ----------------------------------------------------------------


def test_budget_page_empty_state_points_to_the_settings(client, session):
    seed(session)
    page = client.get("/budget").text
    assert "Todavía no tienes un presupuesto" in page and 'href="/budget/settings"' in page
    assert 'name="total"' not in page  # the form lives on its own page
    form = client.get("/budget/settings").text
    assert 'name="total"' in form and 'name="start_day"' in form and "Agregar límite por categoría" in form
    assert "Un límite por categoría te avisa" in form
    assert "Borrar todo el presupuesto" not in form  # nothing to delete yet
    assert "Crea tu presupuesto para saber si vas bien" in client.get("/").text


def test_save_total_and_limits_then_card_on_inicio(client, session):
    seed(session)  # S/ 44 spent this month, today
    food = cat(session, "Food & groceries")
    r = client.post("/budget/settings", follow_redirects=True, data={
        "total": "2,500.00", "start_day": "1", "new_category": str(food), "new_limit": "600"})
    assert r.status_code == 200 and "Presupuesto guardado." in r.text
    assert THIS_MONTH_TITLE in r.text  # saving lands on the detail, not back on the form
    form = client.get("/budget/settings").text
    assert 'value="2500.00"' in form and f'name="limit_{food}"' in form and 'value="600.00"' in form
    rows = session.exec(select(Budget)).all()
    assert sorted((b.category_id, b.amount_cents) for b in rows if b.category_id) == [(food, 60000)]
    assert [b.amount_cents for b in rows if b.category_id is None] == [250000]

    home = client.get("/").text
    assert THIS_MONTH_TITLE in home and "S/ 44.00" in home and "de S/ 2,500.00" in home
    assert "Puedes gastar por día" in home and "Quedan" in home


def test_edit_and_remove_a_limit(client, session):
    seed(session)
    food, other = cat(session, "Food & groceries"), cat(session, "Transport")
    save_budgets(session, 1, D("2500"), 1, {food: D("600"), other: D("250")})
    client.post("/budget/settings", data={"total": "2500", "start_day": "15", f"limit_{food}": "700", f"limit_{other}": ""})
    session.expire_all()
    rows = {b.category_id: b for b in session.exec(select(Budget))}
    assert set(rows) == {None, food} and rows[food].amount_cents == 70000
    assert {b.start_day for b in rows.values()} == {15}  # the period start is shared


def test_blank_total_keeps_category_limits_and_inicio_says_so(client, session):
    seed(session)
    food = cat(session, "Food & groceries")
    client.post("/budget/settings", data={"total": "", "start_day": "1", "new_category": str(food), "new_limit": "600"})
    assert [b.category_id for b in session.exec(select(Budget))] == [food]
    home = client.get("/").text
    assert "Límites por categoría" in home and "pero no un monto total" in home
    assert "Supermercado y comida" in home  # the limit shows on Inicio even with no total
    detail = client.get("/budget").text
    assert "Ponlo en Configurar" in detail and "Supermercado y comida" in detail


def test_bad_values_show_the_form_again_with_what_was_typed(client, session):
    seed(session)
    r = client.post("/budget/settings", data={"total": "abc", "start_day": "1", "new_category": "", "new_limit": "50"})
    assert r.status_code == 400
    assert "Monto no válido. Escríbelo así: 2500.00" in r.text and 'value="abc"' in r.text
    assert "Elige la categoría de ese límite." in r.text and "Revisa lo marcado en rojo." in r.text
    assert 'aria-invalid="true"' in r.text
    assert session.exec(select(Budget)).first() is None  # nothing saved

    food = cat(session, "Food & groceries")
    r = client.post("/budget/settings", data={"total": "0", "start_day": "1", "new_category": str(food), "new_limit": ""})
    assert r.status_code == 400 and "Escribe el límite de esa categoría." in r.text
    r = client.post("/budget/settings", data={"total": "2500.123", "start_day": "1"})
    assert r.status_code == 400 and "Monto no válido" in r.text


def test_own_account_category_cannot_get_a_limit(client, session):
    seed(session)
    own = cat(session, "Own account transfers")
    r = client.post("/budget/settings", data={"total": "100", "start_day": "1", "new_category": str(own), "new_limit": "10"})
    assert r.status_code == 400  # not a spending category
    assert "Entre mis cuentas" not in client.get("/budget/settings").text  # not even offered in the list


def test_out_of_range_start_day_is_clamped(client, session):
    seed(session)
    client.post("/budget/settings", data={"total": "100", "start_day": "99"})
    assert session.exec(select(Budget)).one().start_day == 31


@pytest.mark.parametrize("today, spent_cents, expected", [
    # the design's three states, on day 21 of 30 with a budget of S/ 2,500
    (21, 129500, ["En camino", "~S/ 1,850 de S/ 2,500", "~S/ 134 por día", "Día 21 de 30",
                  "Proyección: S/ 1,850.00", "9 días"]),
    (21, 203000, ["Ritmo alto", "llegarás a tu límite el 26 de noviembre, 4 días antes de que termine el periodo.",
                  "Proyección: S/ 2,900.00", "S/ 52"]),
    (21, 264000, ["Excedido", "Te pasaste de tu presupuesto por S/ 140.00.", "S/ 0"]),
    (2, 10000, ["Recién empieza", "Aún es pronto para saber cómo terminará el mes.", "Aún sin proyección", "~S/ 86 por día"]),
    (30, 100000, ["En camino", "Último día", "Proyección: S/ 1,000.00"]),
])
def test_card_on_inicio_in_each_state(client, session, monkeypatch, today, spent_cents, expected):
    from datetime import date

    from app.budget import service

    seed(session)
    session.exec(delete(Transaction))  # only the purchase below counts
    session.commit()
    add(session, datetime(2026, 11, 1, 12, 0, tzinfo=LIMA_TZ), spent_cents)
    monkeypatch.setattr(service, "lima_today", lambda now=None: date(2026, 11, today))
    save_budgets(session, 1, D("2500"), 1, {})
    home = client.get("/").text
    for text in expected:
        assert text in home, text


def test_card_says_when_usd_is_waiting_for_a_rate(client, session):
    seed(session)
    add(session, datetime.now(LIMA_TZ), 40900, currency="USD")
    save_budgets(session, 1, D("2500"), 1, {})
    assert "Faltan convertir US$ 409.00" in client.get("/").text


def test_deleting_the_account_deletes_the_budget(client, session, monkeypatch):
    from app.web import routes

    monkeypatch.setattr(routes, "_revoke", lambda token: None)
    seed(session)
    save_budgets(session, 1, D("2500"), 1, {cat(session, "Food & groceries"): D("600")})
    client.post("/settings/delete", data={"confirm": "ELIMINAR"})
    session.expire_all()
    assert session.exec(select(Budget)).first() is None


# --- detail page, limits on Inicio, removing -------------------------------------


def test_detail_has_the_numbers_the_daily_bars_and_the_categories(client, session, monkeypatch):
    from datetime import date

    from app.budget import service

    seed(session)
    session.exec(delete(Transaction))
    session.commit()
    food, rest = cat(session, "Food & groceries"), cat(session, "Restaurants & delivery")
    add(session, datetime(2026, 11, 3, 12, 0, tzinfo=LIMA_TZ), 41200, category="Food & groceries")
    add(session, datetime(2026, 11, 5, 12, 0, tzinfo=LIMA_TZ), 31800, category="Restaurants & delivery")
    add(session, datetime(2026, 11, 9, 12, 0, tzinfo=LIMA_TZ), 19650, category="Transport")  # no limit
    monkeypatch.setattr(service, "lima_today", lambda now=None: date(2026, 11, 21))
    save_budgets(session, 1, D("2500"), 1, {food: D("600"), rest: D("350")})
    page = client.get("/budget").text
    assert "Presupuesto de noviembre" in page and "S/ 926.50" in page  # 412 + 318 + 196.50 spent
    assert "Del 1 nov al 30 nov" in page and "Promedio por día" in page and "Al cierre, a este ritmo" in page
    assert "Llegas al límite" in page and "No a este ritmo" in page
    assert page.count('class="bar ') == 30 and page.count(" future") >= 9
    assert "Límites por categoría" in page and "Te quedan S/ 188.00" in page  # food: 600 - 412
    assert "Sin límite" in page and "Transporte" in page and "S/ 196.50" in page
    assert 'href="/budget/settings"' in page
    # the card on Inicio also carries the limits, and a way to the detail
    home = client.get("/").text
    assert "Restaurantes y delivery" in home and "Supermercado y comida" in home and 'href="/budget"' in home


def test_detail_says_when_the_limit_is_reached_and_when_over(client, session, monkeypatch):
    from datetime import date

    from app.budget import service

    seed(session)
    session.exec(delete(Transaction))
    session.commit()
    add(session, datetime(2026, 11, 2, 12, 0, tzinfo=LIMA_TZ), 203000)
    monkeypatch.setattr(service, "lima_today", lambda now=None: date(2026, 11, 21))
    save_budgets(session, 1, D("2500"), 1, {})
    assert "26 de noviembre" in client.get("/budget").text  # high pace: the date it runs out
    save_budgets(session, 1, D("1000"), 1, {})
    over = client.get("/budget").text
    assert "Te pasaste por" in over and "Ya llegaste" in over


def test_remove_one_limit_and_keep_the_rest(client, session):
    seed(session)
    food, other = cat(session, "Food & groceries"), cat(session, "Transport")
    save_budgets(session, 1, D("2500"), 1, {food: D("600"), other: D("250")})
    form = client.get("/budget/settings").text
    assert f'formaction="/budget/limits/{food}/remove"' in form and "Borrar todo el presupuesto" in form
    r = client.post(f"/budget/limits/{food}/remove", follow_redirects=True)
    assert "Límite quitado." in r.text
    session.expire_all()
    assert {b.category_id for b in session.exec(select(Budget))} == {None, other}
    # removing one that isn't there is harmless
    assert client.post(f"/budget/limits/{food}/remove", follow_redirects=False).status_code == 303
    assert {b.category_id for b in session.exec(select(Budget))} == {None, other}


def test_remove_the_whole_budget(client, session):
    seed(session)
    save_budgets(session, 1, D("2500"), 1, {cat(session, "Food & groceries"): D("600")})
    r = client.post("/budget/remove", follow_redirects=True)
    assert "Presupuesto borrado." in r.text and "Todavía no tienes un presupuesto" in r.text
    session.expire_all()
    assert session.exec(select(Budget)).first() is None
    assert "Crea tu presupuesto" in client.get("/").text


def test_one_person_cannot_remove_anothers_limit(client, session):
    seed(session)
    food = cat(session, "Food & groceries")
    other = db_second_user(session)
    save_budgets(session, other, D("100"), 1, {food: D("50")})
    client.post(f"/budget/limits/{food}/remove")  # signed in as user 1, who has no such limit
    session.expire_all()
    assert len(session.exec(select(Budget).where(Budget.user_id == other)).all()) == 2


def test_service_exposes_days_and_unlimited_categories(session):
    save_budgets(session, 1, D("2500"), 1, {})
    add(session, datetime(2026, 11, 3, 12, 0, tzinfo=LIMA_TZ), 10000)
    add(session, datetime(2026, 11, 3, 18, 0, tzinfo=LIMA_TZ), 5000, category="Transport")
    view = build_budget_view(session, 1, NOW)
    assert len(view.days) == 30 and view.days[0].day.isoformat() == "2026-11-01"
    third = view.days[2]
    assert third.total == D("150.00") and third.height == 100.0 and not third.is_future
    assert view.days[20].is_today and view.days[21].is_future and view.tallest_day == D("150.00")
    assert [c.name for c, _ in view.unlimited] == ["Food & groceries", "Transport"]


# --- round two: panel or list, the X, "Otras categorías", the month's chart ------------------


def five_limits(session):
    names = ["Food & groceries", "Restaurants & delivery", "Transport", "Shopping & clothing", "Bills & services"]
    save_budgets(session, 1, D("2500"), 1, {cat(session, n): D("600") for n in names})
    return [cat(session, n) for n in names]


def test_detail_shows_the_limits_as_a_panel_by_default(client, session):
    seed(session)
    five_limits(session)
    page = client.get("/budget").text
    assert 'class="panel-grid"' in page and page.count('class="limit-card') == 5
    assert 'class="ring"' in page and "5 límites" in page
    assert "Cómo va el mes" in page and 'class="spend-chart' in page
    assert "Frente al ritmo ideal" in page and "Te queda" in page
    assert "Límite S/ 2,500" in page  # the chart labels the budget line


def test_the_sum_of_the_limits_is_not_shown_next_to_the_title(client, session):
    seed(session)
    five_limits(session)  # 5 x 600 = 3,000, more than the 2,500 total
    page = client.get("/budget").text
    assert "S/ 3,000.00" not in page
    assert "5 límites" in page


def test_setting_picks_panel_or_list_and_the_detail_follows(client, session):
    from app.models import User

    seed(session)
    ids = five_limits(session)
    data = {"total": "2500", "start_day": "1", "limits_view": "list", **{f"limit_{i}": "600" for i in ids}}
    client.post("/budget/settings", data=data)
    session.expire_all()
    assert session.get(User, 1).budget_limits_view == "list"
    page = client.get("/budget").text
    assert 'class="panel-grid"' not in page and page.count('class="limit-row"') >= 5 and "Te quedan" in page
    form = client.get("/budget/settings").text
    assert 'id="lv-list" value="list" checked' in form
    client.post("/budget/settings", data={**data, "limits_view": "panel"})
    session.expire_all()
    assert session.get(User, 1).budget_limits_view == "panel"
    assert 'class="panel-grid"' in client.get("/budget").text
    client.post("/budget/settings", data={**data, "limits_view": "nonsense"})
    session.expire_all()
    assert session.get(User, 1).budget_limits_view == "panel"  # anything unknown falls back


def test_the_x_on_presupuesto_removes_the_limit_and_stays_there(client, session):
    seed(session)
    ids = five_limits(session)
    page = client.get("/budget").text
    assert f'action="/budget/limits/{ids[0]}/remove"' in page and 'name="next" value="budget"' in page
    r = client.post(f"/budget/limits/{ids[0]}/remove", data={"next": "budget"}, follow_redirects=True)
    assert "Para ponerlo de nuevo, ve a Configurar." in r.text and THIS_MONTH_TITLE in r.text  # on the detail
    session.expire_all()
    assert ids[0] not in {b.category_id for b in session.exec(select(Budget))}
    # and it can be put back from Configurar
    assert f'<option value="{ids[0]}"' in client.get("/budget/settings").text
    # the Quitar in Configurar still stays in Configurar
    r = client.post(f"/budget/limits/{ids[1]}/remove", follow_redirects=False)
    assert r.headers["location"] == "/budget/settings"


def test_inicio_shows_two_limits_and_the_rest_as_otras(client, session):
    seed(session)
    five_limits(session)
    home = client.get("/").text
    card = home.split('class="card budget-card"')[1].split("</section>")[0]
    assert card.count('class="limit-row"') == 3 and "Otras 3 categorías" in card
    assert 'href="/budget"' in card


def test_inicio_shows_all_when_there_are_three_or_fewer(client, session):
    seed(session)
    ids = five_limits(session)
    for i in ids[3:]:
        client.post(f"/budget/limits/{i}/remove")
    card = client.get("/").text.split('class="card budget-card"')[1].split("</section>")[0]
    assert card.count('class="limit-row"') == 3 and "Otras" not in card


def test_home_limits_group_the_rest(session):
    save_budgets(session, 1, None, 1, {
        cat(session, "Food & groceries"): D("100"), cat(session, "Transport"): D("200"),
        cat(session, "Shopping & clothing"): D("300"), cat(session, "Bills & services"): D("400")})
    add(session, datetime(2026, 11, 3, 12, 0, tzinfo=LIMA_TZ), 9000, category="Food & groceries")  # 90%
    add(session, datetime(2026, 11, 3, 13, 0, tzinfo=LIMA_TZ), 10000, category="Transport")  # 50%
    add(session, datetime(2026, 11, 3, 14, 0, tzinfo=LIMA_TZ), 6000, category="Shopping & clothing")  # 20%
    view = build_budget_view(session, 1, NOW)
    shown, other = view.home_limits
    assert [line.category.name for line in shown] == ["Food & groceries", "Transport"]  # the closest to their limit
    assert other.n == 2 and other.spent == D("60.00") and other.limit == D("700.00")
    assert round(other.progress.pct, 1) == 8.6
    assert view.chart is None  # no total, no month chart
    assert all(line.chart.actual for line in view.lines)


def test_unlimited_categories_are_collapsed_and_link_to_configurar(client, session, monkeypatch):
    from datetime import date

    from app.budget import service

    monkeypatch.setattr(service, "lima_today", lambda now=None: date(2026, 11, 21))
    seed(session)
    session.exec(delete(Transaction))
    session.commit()
    add(session, datetime(2026, 11, 3, 12, 0, tzinfo=LIMA_TZ), 10000, category="Transport")
    save_budgets(session, 1, D("2500"), 1, {cat(session, "Food & groceries"): D("600")})
    page = client.get("/budget").text
    assert '<details class="card unlimited">' in page and "<details class=\"card unlimited\" open" not in page
    assert "1 categorías con gasto" in page and "Poner un límite" in page


def test_early_in_the_month_the_tiles_say_there_is_no_data_yet(client, session, monkeypatch):
    from datetime import date

    from app.budget import service

    seed(session)
    monkeypatch.setattr(service, "lima_today", lambda now=None: date(2026, 11, 2))
    save_budgets(session, 1, D("2500"), 1, {})
    page = client.get("/budget").text
    assert "Aún sin datos" in page and "Faltan unos días para proyectar" in page
    assert "A este ritmo" not in page.split("Cómo va el mes")[1].split("legend")[1][:200]  # no projection line in the legend


def test_removing_the_view_choice_is_cleared_with_the_account(client, session, monkeypatch):
    from app.models import User
    from app.web import routes

    monkeypatch.setattr(routes, "_revoke", lambda token: None)
    seed(session)
    user = session.get(User, 1)
    user.budget_limits_view = "list"
    session.add(user)
    session.commit()
    client.post("/settings/delete", data={"confirm": "ELIMINAR"})
    session.expire_all()
    assert session.get(User, 1).budget_limits_view is None
