"""The quick-entry endpoint and the field on the "Agregar gasto" form."""

from datetime import timedelta

from sqlmodel import select

from app.categorize import category_id_by_name, merchant_key
from app.main import app
from app.models import MerchantRule, Transaction
from app.reports import lima_today
from tests.test_web import client, session  # noqa: F401  (fixtures)


def quick(client, text):
    r = client.post("/transactions/quick-parse", data={"text": text})
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/json")
    return r.json()


def test_form_has_the_quick_field_hidden_until_javascript_runs(client):
    html = client.get("/transactions/new").text
    assert 'id="quick" hidden' in html and 'id="quick-text"' in html and 'id="mic" type="button" hidden' in html
    assert "data-quick=" in html and "Dilo con tus palabras" in html
    assert "/transactions/quick-parse" in html
    assert 'name="amount"' in html and 'name="merchant"' in html  # the form below is unchanged


def test_phrase_is_read_into_the_forms_fields(client, session):
    r = quick(client, "Ayer gasté 25 soles en menú, pagué en efectivo")
    yesterday = lima_today() - timedelta(days=1)
    assert r["amount"] == "25.00" and r["currency"] == "PEN"
    assert r["merchant"] == "Menú" and r["method"] == "Efectivo"
    assert r["category_id"] == category_id_by_name(session, 1, "Restaurants & delivery")
    assert r["category_label"] == "Restaurantes y delivery"
    assert r["when"] == f"{yesterday:%Y-%m-%d}T12:00"
    assert r["when_key"] == f"{yesterday:%Y-%m-%d}"  # only the day was said
    assert r["when_label"] == "Ayer" and r["notes"] == []


def test_reading_a_phrase_saves_nothing(client, session):
    quick(client, "Ayer gasté 25 soles en menú, pagué en efectivo")
    assert session.exec(select(Transaction)).first() is None


def test_a_said_time_is_part_of_the_key_and_label(client):
    r = quick(client, "ayer a las 8 am 5 soles en pan")
    assert r["when_key"].endswith("T08:00") and r["when_label"] == "Ayer 8:00 a. m."


def test_unsaid_pieces_are_null(client):
    r = quick(client, "taxi")
    assert r["merchant"] == "Taxi" and r["category_label"] == "Transporte"
    assert r["amount"] is None and r["currency"] is None and r["method"] is None and r["when"] is None
    assert r["when_key"] is None and r["when_label"] is None
    empty = quick(client, "")
    assert all(v in (None, []) for v in empty.values())


def test_the_persons_always_categorize_rule_beats_the_built_in_one(client, session):
    entertainment = category_id_by_name(session, 1, "Entertainment")
    session.add(MerchantRule(user_id=1, pattern=merchant_key("Menú"), merchant_clean="Menú", category_id=entertainment))
    session.commit()
    r = quick(client, "25 soles en menú")
    assert r["category_id"] == entertainment and r["category_label"] == "Entretenimiento"


def test_warnings_come_back_in_spanish(client):
    r = quick(client, "10 soles de taxi y 5 soles de propina")
    assert r["amount"] == "10.00" and "más de un monto" in r["notes"][0]
    r = quick(client, "gasté 1.234 en pan")
    assert r["amount"] is None and "25.50" in r["notes"][0]


def test_usd_phrase(client):
    r = quick(client, "compré 10 dólares en Steam con tarjeta")
    assert (r["amount"], r["currency"], r["merchant"], r["method"]) == ("10.00", "USD", "Steam", "Tarjeta")


def test_long_text_is_cut_not_rejected(client):
    assert quick(client, "gasté 5 soles en pan " + "x" * 5000)["amount"] == "5.00"


def test_it_needs_a_signed_in_person(client):
    app.dependency_overrides.clear()
    r = client.post("/transactions/quick-parse", data={"text": "5 soles en pan"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login"


def test_the_endpoint_does_not_cache(client):
    r = client.post("/transactions/quick-parse", data={"text": "5 soles en pan"})
    assert r.headers["cache-control"] == "no-store"


# --- the reordered form, the optional detail and money received -------------------------------------


def test_form_order_amount_then_date_then_category_then_payment_then_detail(client):
    html = client.get("/transactions/new").text
    form = html.split('id="add-form"')[1]
    marks = ['name="kind"', 'name="currency"', 'name="amount"', 'name="when"', 'name="category_id"',
             'name="method"', 'name="merchant"', 'id="save-btn"']
    positions = [form.index(m) for m in marks]
    assert positions == sorted(positions)
    assert "Forma de pago" in form and "Detalles (opcional)" in form and "¿Cómo pagaste?" not in form
    assert "<select id=\"category\" name=\"category_id\">" in form  # the category is a drop-down
    assert 'name="merchant" maxlength="100" placeholder="Ej.: menú, taxi, bodega"' in form
    assert 'name="merchant" required' not in form


def test_detail_is_optional_and_falls_back_to_the_category(client, session):
    r = client.post("/transactions/manual", follow_redirects=False, data={
        "amount": "12", "currency": "PEN", "merchant": "", "when": "2026-11-20T13:00",
        "category_id": category_id_by_name(session, 1, "Transport"), "method": "Efectivo"})
    assert r.status_code == 303
    tx = session.exec(select(Transaction).where(Transaction.is_manual)).one()
    assert tx.merchant == "Transporte" and tx.type == "manual"


def test_income_is_saved_listed_with_a_plus_and_not_counted_as_spending(client, session):
    from app.reports import counts_as_spending

    r = client.post("/transactions/manual", follow_redirects=True, data={
        "kind": "income", "amount": "200", "currency": "PEN", "merchant": "", "when": "2026-11-20T13:00",
        "category_id": category_id_by_name(session, 1, "Transport"), "method": "Yape / Plin"})
    assert r.status_code == 200 and "Ingreso agregado." in r.text
    tx = session.exec(select(Transaction).where(Transaction.is_manual)).one()
    assert (tx.type, tx.merchant, tx.amount_cents, tx.instrument_label) == ("p2p_transfer_in", "Ingreso", 20000, "Yape / Plin")
    assert tx.category_id == category_id_by_name(session, 1, "Other")  # income has no category: it isn't spending
    assert not counts_as_spending(tx, None)
    assert "+ S/ 200.00" in r.text and "Ingreso</span>" in r.text
    only = client.get("/transactions?month=2026-11&f=income").text
    assert "+ S/ 200.00" in only and "Ingresos" in only
    spent = client.get("/transactions?month=2026-11&f=purchases").text
    assert "+ S/ 200.00" not in spent


def test_income_with_a_detail_and_a_bad_amount_keeps_the_kind(client, session):
    r = client.post("/transactions/manual", data={"kind": "income", "amount": "abc", "merchant": "Tío", "when": "2026-11-20T13:00"})
    assert r.status_code == 400
    assert 'value="income" id="kind-income" checked' in r.text and "Agregar ingreso" in r.text
    assert session.exec(select(Transaction).where(Transaction.is_manual)).first() is None


def test_phrase_about_money_received_sets_the_kind(client):
    r = quick(client, "me pagaron 200 soles de mi tío con yape")
    assert (r["kind"], r["amount"], r["merchant"], r["method"]) == ("income", "200.00", "Tío", "Yape / Plin")
    assert quick(client, "gasté 20 soles en pan")["kind"] is None


def test_gasto_ingreso_are_tabs_and_currency_is_one_button(client):
    form = client.get("/transactions/new").text.split('id="add-form"')[1]
    head = form.split('class="banner error"')[0]
    assert 'class="kind-tabs"' in head and 'name="kind" value="expense" id="kind-expense" checked' in head
    assert ">Gasto</label>" in head and ">Ingreso</label>" in head  # two tabs, like the other money apps
    assert "<select" not in head
    assert 'class="segmented"' not in form  # no more double switch
    assert 'id="symbol"' in form and 'id="cur-hint"' in form and "Cambiar a dólares" in form
    assert 'name="currency" value="PEN" id="cur-pen"' in form and 'name="currency" value="USD" id="cur-usd"' in form


def test_date_has_chips_a_time_and_a_hidden_real_field(client):
    form = client.get("/transactions/new").text.split('id="add-form"')[1]
    for label in ("Hoy", "Ayer", "Anteayer", "Otra fecha"):
        assert f">{label}</button>" in form
    assert 'id="when-time"' in form and 'id="when-date"' in form
    assert 'type="datetime-local" id="when" name="when"' in form and "hidden" in form.split('id="when" name="when"')[1][:200]
    assert 'data-today="20' in form  # the server's Lima "today", for counting back days


def test_category_is_one_grid_over_the_real_select_and_the_trial_pickers_are_gone(client):
    form = client.get("/transactions/new").text.split('id="add-form"')[1]
    assert '<select id="category" name="category_id">' in form  # the real field (and the no-JavaScript one)
    assert 'id="cat-alt"' in form and "pick-grid" in form and "cat-tile" in form
    for gone in ("Probar", "Cuadrícula 2", "try-cat", "pick-row", "cat-sheet", "data-short"):
        assert gone not in form, gone


def test_quick_entry_is_a_mic_and_a_question_mark_beside_the_amount(client):
    form = client.get("/transactions/new").text.split('id="add-form"')[1]
    row = form.split('class="amount-entry"')[1].split("</div>")[0]  # the row with the amount
    assert 'id="mic"' in row and 'id="quick-help"' in row and row.index('name="amount"') < row.index('id="mic"') < row.index('id="quick-help"')
    assert "quick-title" not in form and "Escríbelo o dícelo" not in form  # no heading or help text on the page
    assert 'id="quick-tip"' in form and "ayer gasté 25 soles en menú, pagué en efectivo" in form.split('id="quick-tip"')[1][:300]
    # the phrase box exists but is closed until the mic is tapped, and it sits under the amount row
    assert 'class="quick" id="quick" hidden' in form
    assert form.index('id="mic"') < form.index('id="quick-text"') < form.index('id="cur-hint"')
    assert 'class="card quick"' not in form  # the old big card is gone


def test_stylesheet_link_changes_when_the_file_changes(client):
    import re
    from pathlib import Path

    html = client.get("/transactions/new").text
    m = re.search(r'/static/style\.css\?v=(\d+)', html)
    assert m, "the stylesheet link must carry a version"
    css = Path(__file__).resolve().parent.parent / "app" / "web" / "static" / "style.css"
    assert int(m.group(1)) == int(css.stat().st_mtime)
