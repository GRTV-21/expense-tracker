"""Refunds: money received linked to the expense it pays back (app/refunds.py)."""

from datetime import datetime, time, timedelta

from sqlmodel import select

from app import refunds
from app.categorize import category_id_by_name
from app.config import LIMA_TZ
from app.main import app
from app.models import Transaction, User
from app.reports import Totals, group_by_day, lima_today
from app.web.auth import maybe_user
from tests.test_web import client, session, signed_in_as  # noqa: F401  (fixtures)

DINNER_DAY = lima_today() - timedelta(days=3)
DINNER_AT = datetime.combine(DINNER_DAY, time(21, 0), tzinfo=LIMA_TZ)
PAID_AT = DINNER_AT + timedelta(days=2)


def expense(session, cents=40000, merchant="Cusco Imperial", at=DINNER_AT, user_id=1, **kw):
    tx = Transaction(user_id=user_id, source="BCP", type="debit_card_purchase", amount_cents=cents, currency="PEN",
                     merchant=merchant, merchant_raw=merchant.upper(), occurred_at=at,
                     category_id=category_id_by_name(session, user_id, "Restaurants & delivery"),
                     instrument_label="BCP ****4321", instrument_last4="4321", **kw)
    session.add(tx)
    session.commit()
    return tx


def income(session, cents=10000, merchant="Juan", at=PAID_AT, user_id=1, **kw):
    tx = Transaction(user_id=user_id, source="Manual", type="p2p_transfer_in", amount_cents=cents, currency="PEN",
                     merchant=merchant, occurred_at=at, is_manual=True, instrument_label="Yape / Plin",
                     category_id=category_id_by_name(session, user_id, "Other"), **kw)
    session.add(tx)
    session.commit()
    return tx


# --- the rules -------------------------------------------------------------------


def test_a_linked_income_lowers_the_expense_on_the_expenses_day(client, session):
    dinner = expense(session)
    juan, ana = income(session, 10000, "Juan"), income(session, 15000, "Ana")
    refunds.link(session, juan, dinner)
    refunds.link(session, ana, dinner)
    session.refresh(dinner)
    assert dinner.refunded_cents == 25000 and str(dinner.spent_pen) == "150.00"
    groups = group_by_day([juan, ana, dinner], {})
    by_day = {g.day: g.total.pen for g in groups}
    assert str(by_day[DINNER_DAY]) == "150.00"  # the dinner's day shows what it really cost
    assert str(by_day[PAID_AT.date()]) == "0"  # the income's own day isn't touched
    refunds.unlink(session, juan)
    session.refresh(dinner)
    assert dinner.refunded_cents == 15000


def test_you_cant_get_back_more_than_you_paid(client, session):
    dinner = expense(session, 40000)
    refunds.link(session, income(session, 30000), dinner)
    too_much = income(session, 15000, "Ana")
    try:
        refunds.link(session, too_much, dinner)
    except refunds.LinkError as exc:
        assert "S/ 100.00" in str(exc)
    else:
        raise AssertionError("expected LinkError")
    session.refresh(too_much)
    assert too_much.refund_for_id is None


def test_only_income_to_spending(client, session):
    dinner = expense(session)
    other = expense(session, 1000, "Tambo")
    for bad_income, target in ((other, dinner), (income(session), expense(session, 500, "x", is_excluded=True))):
        try:
            refunds.link(session, bad_income, target)
        except refunds.LinkError:
            pass
        else:
            raise AssertionError("expected LinkError")


def test_moving_an_income_to_another_expense_updates_both(client, session):
    a, b = expense(session, 40000, "A"), expense(session, 20000, "B")
    juan = income(session)
    refunds.link(session, juan, a)
    refunds.link(session, juan, b)
    session.refresh(a), session.refresh(b)
    assert (a.refunded_cents, b.refunded_cents) == (None, 10000)


# --- Agregar ingreso -------------------------------------------------------------


def test_linkable_lists_the_days_spending_only(client, session):
    dinner = expense(session)
    expense(session, 900, "Ayer", at=DINNER_AT - timedelta(days=1))
    income(session, at=DINNER_AT)
    r = client.get(f"/transactions/linkable?day={DINNER_DAY.isoformat()}")
    assert r.headers["cache-control"] == "no-store"
    rows = r.json()["expenses"]
    assert [(e["id"], e["merchant"], e["amount"], e["left_cents"]) for e in rows] == [
        (dinner.id, "Cusco Imperial", "S/ 400.00", 40000)]
    assert client.get("/transactions/linkable?day=nope").json() == {"expenses": []}
    future = (lima_today() + timedelta(days=1)).isoformat()
    assert client.get(f"/transactions/linkable?day={future}").json() == {"expenses": []}


def test_adding_an_income_can_link_it(client, session):
    dinner = expense(session)
    form = client.get("/transactions/new").text
    assert 'id="refund-section" hidden' in form and "¿Es una devolución?" in form
    r = client.post("/transactions/manual", follow_redirects=True, data={
        "kind": "income", "amount": "100", "currency": "PEN", "merchant": "Juan",
        "when": PAID_AT.strftime("%Y-%m-%dT%H:%M"), "method": "Yape / Plin",
        "refund_for_id": dinner.id, "refund_day": DINNER_DAY.isoformat()})
    assert r.status_code == 200 and "Ingreso agregado." in r.text
    juan = session.exec(select(Transaction).where(Transaction.merchant == "Juan")).one()
    session.refresh(dinner)
    assert juan.refund_for_id == dinner.id and dinner.refunded_cents == 10000
    assert "+ S/ 100.00" in r.text  # still listed as money received
    assert "Devolución de Cusco Imperial" in r.text  # with what it pays back


def test_adding_an_income_without_a_link_still_works(client, session):
    r = client.post("/transactions/manual", follow_redirects=False, data={
        "kind": "income", "amount": "100", "when": PAID_AT.strftime("%Y-%m-%dT%H:%M"), "refund_for_id": ""})
    assert r.status_code == 303
    assert session.exec(select(Transaction)).one().refund_for_id is None


def test_adding_too_big_a_refund_shows_the_form_again_and_saves_nothing(client, session):
    dinner = expense(session, 5000)
    r = client.post("/transactions/manual", data={
        "kind": "income", "amount": "100", "when": PAID_AT.strftime("%Y-%m-%dT%H:%M"),
        "refund_for_id": dinner.id, "refund_day": DINNER_DAY.isoformat()})
    assert r.status_code == 400
    assert "Te devolverían más de lo que pagaste" in r.text
    assert f'name="refund_for_id" value="{dinner.id}" checked' in r.text  # the choice is kept
    assert session.exec(select(Transaction).where(Transaction.type == "p2p_transfer_in")).first() is None


# --- detail: from the income and from the expense ---------------------------------


def test_income_detail_picks_a_day_and_links(client, session):
    dinner = expense(session)
    juan = income(session)
    page = client.get(f"/transactions/{juan.id}?day={DINNER_DAY.isoformat()}").text
    assert "¿Es una devolución?" in page and "Cusco Imperial" in page and "por devolver" not in page
    r = client.post(f"/transactions/{juan.id}/link", data={"expense_id": dinner.id}, follow_redirects=True)
    assert "quedó unido a Cusco Imperial" in r.text
    assert "Es la devolución de" in r.text and "Tu parte" in r.text and "S/ 300.00" in r.text
    r = client.post(f"/transactions/{juan.id}/unlink", follow_redirects=True)
    assert "Se quitó la unión" in r.text
    session.refresh(dinner)
    assert dinner.refunded_cents is None


def test_expense_detail_links_loose_incomes_all_or_nothing(client, session):
    dinner = expense(session, 40000)
    juan, ana, big = income(session, 10000, "Juan"), income(session, 15000, "Ana"), income(session, 30000, "Primo")
    page = client.get(f"/transactions/{dinner.id}").text
    assert "Unir un ingreso" in page and "Juan" in page and "Primo" in page
    r = client.post(f"/transactions/{dinner.id}/refunds", data={"income_ids": [ana.id, big.id]},
                    follow_redirects=True)  # 150 + 300 > 400
    assert "Te devolverían más de lo que pagaste" in r.text
    session.refresh(ana)
    assert ana.refund_for_id is None  # nothing was linked
    r = client.post(f"/transactions/{dinner.id}/refunds", data={"income_ids": [juan.id, ana.id]},
                    follow_redirects=True)
    assert "Se unieron 2 ingresos a este gasto." in r.text
    assert "Devoluciones" in r.text and "S/ 150.00" in r.text  # your share
    r = client.post(f"/transactions/{juan.id}/unlink", data={"back_to": "expense"}, follow_redirects=False)
    assert r.headers["location"] == f"/transactions/{dinner.id}"


def test_someone_elses_movements_cant_be_linked(client, session):
    other = User(email="other@example.com")
    session.add(other)
    session.commit()
    theirs = expense(session, user_id=other.id)
    mine = income(session)
    assert client.post(f"/transactions/{mine.id}/link", data={"expense_id": theirs.id}).status_code == 404
    app.dependency_overrides[maybe_user] = signed_in_as(other.id)
    assert client.get(f"/transactions/linkable?day={DINNER_DAY.isoformat()}").json()["expenses"][0]["id"] == theirs.id
    app.dependency_overrides[maybe_user] = signed_in_as(1)
    assert client.get(f"/transactions/linkable?day={DINNER_DAY.isoformat()}").json() == {"expenses": []}


# --- lists, exclusion, deletion ---------------------------------------------------


def test_movimientos_shows_the_links_and_counts_net(client, session):
    dinner = expense(session, 40000)
    juan = income(session, 10000, at=DINNER_AT + timedelta(hours=1))
    refunds.link(session, juan, dinner)
    month = DINNER_DAY.strftime("%Y-%m")
    page = client.get(f"/transactions?month={month}").text
    assert "Devolución de Cusco Imperial" in page and "Te devolvieron S/ 100.00" in page
    assert "S/ 300.00" in page  # the month and the day count the dinner net
    assert "no suma al gasto" not in page  # a linked refund isn't "left out"
    excluded = client.get(f"/transactions?month={month}&f=excluded").text
    assert "Devolución de Cusco Imperial" not in excluded


def test_excluding_or_deleting_a_refund_gives_the_expense_back(client, session):
    dinner = expense(session, 40000)
    juan = income(session, 10000)
    refunds.link(session, juan, dinner)
    client.post(f"/transactions/{juan.id}/exclude")
    session.refresh(dinner)
    assert dinner.refunded_cents is None
    client.post(f"/transactions/{juan.id}/exclude")
    session.refresh(dinner)
    assert dinner.refunded_cents == 10000
    juan_id, dinner_id = juan.id, dinner.id
    client.post(f"/transactions/{juan_id}/delete")
    session.expire_all()
    assert session.get(Transaction, juan_id) is None and session.get(Transaction, dinner_id).refunded_cents is None


def test_deleting_a_manual_expense_frees_its_refunds(client, session):
    dinner = expense(session, 40000, is_manual=True)
    juan = income(session)
    refunds.link(session, juan, dinner)
    juan_id, dinner_id = juan.id, dinner.id
    assert client.post(f"/transactions/{dinner_id}/delete").status_code in (200, 303)
    session.expire_all()
    assert session.get(Transaction, dinner_id) is None
    assert session.get(Transaction, juan_id).refund_for_id is None


def test_budget_and_export_use_the_net_amount(client, session, monkeypatch):
    from decimal import Decimal

    from app.budget.service import build_budget_view, save_budgets
    from app.web import routes

    today_noon = datetime.combine(lima_today(), time(12, 0), tzinfo=LIMA_TZ)
    dinner = expense(session, 40000, at=today_noon)
    refunds.link(session, income(session, 10000, at=today_noon), dinner)
    save_budgets(session, 1, Decimal("1000"), 1, {})
    assert str(build_budget_view(session, 1).spent.pen) == "300.00"
    csv = client.get("/settings/export.csv").content.decode("utf-8-sig").splitlines()
    assert csv[0].endswith(",devuelto_en_soles,devolucion_de")
    assert any("Cusco Imperial" in line and line.endswith(",100.00,") for line in csv)
    assert any(line.startswith(f"{lima_today():%Y-%m-%d},12:00,Juan") and line.endswith(
        f",{lima_today():%Y-%m-%d} Cusco Imperial") for line in csv)
    # deleting the account with links in place works (one bulk delete)
    monkeypatch.setattr(routes, "_revoke", lambda token: None)
    client.post("/settings/delete", data={"confirm": "ELIMINAR"})
    session.expire_all()
    assert session.exec(select(Transaction)).first() is None
