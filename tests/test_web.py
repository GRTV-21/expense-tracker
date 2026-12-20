from datetime import datetime, timedelta

import pytest
from fastapi import Depends, Request
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app import db
from app.categorize import category_id_by_name
from app.config import LIMA_TZ
from app.ingest.runner import runner
from app.main import app
from app.models import EmailAccount, EmailMessage, MerchantRule, TrackingRule, Transaction, User
from app.web import routes
from app.web.auth import maybe_user


def signed_in_as(user_id: int):
    """Skip the Google sign-in in tests: every request is made by this user."""

    def fake_maybe_user(request: Request, session: Session = Depends(db.get_session)) -> User:
        user = session.get(User, user_id)
        request.state.user = user
        return user

    return fake_maybe_user


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("PUBLIC_URL", "")  # don't depend on the local .env
    db.configure_engine("sqlite://")
    db.init_db()
    started = []
    monkeypatch.setattr(runner, "start", lambda **kw: started.append(kw) or True)
    with Session(db.get_engine()) as s:
        owner = s.get(User, 1)
        owner.email = "me@example.com"
        s.add(owner)
        s.commit()
    app.dependency_overrides[maybe_user] = signed_in_as(1)
    c = TestClient(app)  # no `with`: the background Gmail sync loop doesn't start
    c.started = started
    yield c
    app.dependency_overrides.clear()


@pytest.fixture
def session(client):
    with Session(db.get_engine()) as s:
        yield s


def seed(session):
    account = EmailAccount(user_id=1, email="me@example.com", encrypted_token="x")
    session.add(account)
    session.commit()
    now = datetime.now(LIMA_TZ)
    for merchant, cents, cat in [("Tambo", 400, "Convenience stores"), ("Benavides S", 1500, "Other"),
                                 ("Benavides S", 2500, "Other")]:
        session.add(Transaction(user_id=1, source="BCP", type="debit_card_purchase", amount_cents=cents,
                                currency="PEN", merchant=merchant, merchant_raw=merchant.upper(),
                                category_id=category_id_by_name(session, 1, cat), occurred_at=now,
                                instrument_label="BCP ****4321", instrument_last4="4321"))
    session.add(EmailMessage(email_account_id=account.id, gmail_message_id="bad1", sender="x@bank.pe",
                             subject="Nuevo formato", received_at=now, parse_status="unparsed"))
    session.commit()
    return account


def test_without_accounts_goes_to_connect_page(client):
    r = client.get("/", follow_redirects=True)
    assert r.status_code == 200
    assert "Conectar mi correo" in r.text


def test_dashboard_shows_totals_and_review_banner(client, session):
    seed(session)
    r = client.get("/")
    assert r.status_code == 200
    assert "S/ 44.00" in r.text  # this month
    assert "1 correo(s) del banco no se pudieron leer" in r.text
    assert "BCP ••4321" in r.text
    assert "Tiendas de conveniencia" in r.text


def test_recategorize_then_always_for_merchant(client, session):
    seed(session)
    tx = session.exec(select(Transaction).where(Transaction.amount_cents == 1500)).one()
    health = category_id_by_name(session, 1, "Health & pharmacy")

    r = client.post(f"/transactions/{tx.id}/category", data={"category_id": health}, follow_redirects=True)
    assert "¿Siempre categorizar <strong>Benavides S</strong> como <strong>Salud y farmacia</strong>?" in r.text

    r = client.post(f"/transactions/{tx.id}/always", data={"back_to": "/transactions"}, follow_redirects=True)
    assert "2 movimiento(s) de «Benavides S»" in r.text
    session.expire_all()
    assert {t.category_id for t in session.exec(select(Transaction).where(Transaction.merchant == "Benavides S"))} == {health}
    assert session.exec(select(MerchantRule)).one().pattern == "benavides s"


def test_exclude_and_manual_entry(client, session):
    seed(session)
    tx = session.exec(select(Transaction).where(Transaction.amount_cents == 2500)).one()
    client.post(f"/transactions/{tx.id}/exclude")
    other = category_id_by_name(session, 1, "Other")
    r = client.post("/transactions/manual", follow_redirects=True, data={
        "day": datetime.now(LIMA_TZ).date().isoformat(), "at": "13:30", "amount": "1,200.50",
        "currency": "PEN", "merchant": "Mercado", "category_id": other})
    assert "Gasto agregado" in r.text
    session.expire_all()
    manual = session.exec(select(Transaction).where(Transaction.is_manual)).one()
    assert manual.amount_cents == 120050
    assert manual.occurred_at.hour == 13
    r = client.get("/")
    assert "S/ 1,219.50" in r.text  # 4 + 15 + 1200.50; the excluded 25 doesn't count


def test_manual_entry_rejects_bad_amount(client, session):
    seed(session)
    r = client.post("/transactions/manual", follow_redirects=True, data={
        "day": "2026-11-20", "amount": "abc", "currency": "PEN", "merchant": "X",
        "category_id": category_id_by_name(session, 1, "Other")})
    assert "Monto no válido" in r.text
    assert session.exec(select(Transaction).where(Transaction.is_manual)).first() is None


def test_detail_shows_card_kind(client, session):
    seed(session)
    tx = session.exec(select(Transaction)).first()
    r = client.get(f"/transactions/{tx.id}")
    assert "Consumo con tarjeta de débito" in r.text
    assert "BCP ••4321" in r.text


def test_review_lists_unreadable_emails(client, session):
    seed(session)
    r = client.get("/review")
    assert "Nuevo formato" in r.text


def test_save_rules_and_start_import(client, session):
    account = seed(session)
    r = client.post(f"/accounts/{account.id}/rules", data={
        "template": ["bcp_debit_purchase", "plin_payment"],
        "track_bcp_debit_purchase": "yes", "track_plin_payment": "no", "backfill_days": "60"},
        follow_redirects=False)
    assert r.status_code == 303
    rules = session.exec(select(TrackingRule)).all()
    assert [r.template_id for r in rules] == ["bcp_debit_purchase"]
    assert client.started == [{"backfill_days": 60}]


def test_google_callback_adds_account(client, session, monkeypatch):
    calls = []

    def fake_start(settings, login_hint=None, redirect_uri=None):
        calls.append((login_hint, redirect_uri))
        return "https://accounts.google.com/x", "st8", "ver"

    monkeypatch.setattr(routes, "start_web_sign_in", fake_start)
    r = client.get("/auth/google/start", follow_redirects=False)
    assert r.headers["location"].startswith("https://accounts.google.com/")
    assert calls == [("me@example.com", "http://localhost:8000/auth/google/callback")]

    class FakeCreds:
        def to_json(self):
            return '{"token": "t"}'

    class FakeGmail:
        def __init__(self, creds): ...
        def account_email(self): return "Second@Example.com"

    monkeypatch.setattr(routes, "finish_web_sign_in", lambda s, code, state, verifier, redirect_uri: FakeCreds())
    monkeypatch.setattr("app.ingest.gmail_client.GmailClient", FakeGmail)
    monkeypatch.setattr(routes, "encrypt_credentials", lambda s, c: "encrypted")

    r = client.get("/auth/google/callback?code=abc&state=wrong", follow_redirects=False)
    assert r.headers["location"] == "/accounts"  # state mismatch is refused
    assert session.exec(select(EmailAccount)).first() is None

    client.get("/auth/google/start", follow_redirects=False)
    r = client.get("/auth/google/callback?code=abc&state=st8", follow_redirects=False)
    account = session.exec(select(EmailAccount)).one()
    assert account.email == "second@example.com"
    assert r.headers["location"] == f"/accounts/{account.id}/onboarding"


def test_disconnect_with_data_removes_everything(client, session, monkeypatch):
    monkeypatch.setattr(routes, "_revoke", lambda token: None)
    account = seed(session)
    client.post(f"/accounts/{account.id}/disconnect", data={"delete_data": "true"})
    session.expire_all()
    assert session.exec(select(EmailAccount)).first() is None
    assert session.exec(select(EmailMessage)).first() is None


def test_long_numbers_are_masked_in_samples():
    assert routes.mask_long_numbers("Tarjeta 4557881234564321") == "Tarjeta ************4321"
    assert routes.mask_long_numbers("Código 00112233") == "Código 00112233"


def test_samples_page_shows_real_email_next_to_parsed_result(client, session, monkeypatch):
    from app.banks import TEMPLATES
    from app.parsers.base import RawEmail
    from tests.conftest import load_fixture

    account = seed(session)
    t = TEMPLATES["bcp_debit_purchase"]
    found = RawEmail(message_id="s1", sender=t.sender_address, subject=t.subject_pattern,
                     received_at=datetime(2026, 11, 18, 20, 17, tzinfo=LIMA_TZ),
                     html=load_fixture("bcp_debit_purchase.html"))

    class FakeGmail:
        def search(self, query):
            return iter(["s1"] if "BCP" in query else [])

        def get(self, message_id):
            return found

    monkeypatch.setattr(routes, "open_mailbox", lambda settings, s, a: FakeGmail())
    r = client.get(f"/accounts/{account.id}/onboarding/samples?bank=BCP&bank=Plin+(Interbank)")
    assert r.status_code == 200
    assert "IZI*TAMBO DELCA*0010392" in r.text  # the email itself
    assert "S/ 4.00" in r.text and "Tambo" in r.text  # what we read from it
    assert 'name="track_bcp_debit_purchase" value="yes" checked' in r.text
    assert "No encontramos correos de este tipo" in r.text  # Plin: nothing found
    assert "************4321" in r.text and "4557" not in r.text


def test_new_expense_page_and_bad_amount_shows_the_form_again(client, session):
    seed(session)
    r = client.get("/transactions/new")
    assert r.status_code == 200 and 'name="amount"' in r.text and "autofocus" in r.text
    assert 'id="form-errors" role="alert" hidden' in r.text
    r = client.post("/transactions/manual", follow_redirects=False, data={
        "day": "2026-11-20", "amount": "abc", "currency": "USD", "merchant": "Taxi",
        "category_id": category_id_by_name(session, 1, "Transport")})
    assert r.status_code == 400
    assert "Monto no válido. Escríbelo así: 25.50" in r.text
    assert 'value="Taxi"' in r.text and 'value="abc"' in r.text  # what was typed is kept
    assert 'value="USD" id="cur-usd" tabindex="-1" checked' in r.text


def test_missing_fields_are_listed_and_marked(client, session):
    seed(session)
    r = client.post("/transactions/manual", data={"amount": "", "merchant": "  ", "when": "", "currency": "PEN"})
    assert r.status_code == 400
    assert "Te falta completar el monto y la fecha." in r.text  # the detail is optional
    assert "Escribe cuánto gastaste." in r.text and "Escribe en qué gastaste." not in r.text
    form = r.text.split('id="add-form"')[1].split("</form>")[0]
    assert form.count('aria-invalid="true"') == 2
    assert session.exec(select(Transaction).where(Transaction.is_manual)).first() is None


def test_own_names_are_saved_per_user(client, session):
    client.post("/settings/own-names", data={"own_names": " GUSTAVO R PEREZ ,, Gustavo Perez "})
    session.expire_all()
    assert session.get(User, 1).own_names_list == ("GUSTAVO R PEREZ", "Gustavo Perez")


def add_usd(session, cents=40900, rate="3.454", pen_cents=141269):
    tx = Transaction(user_id=1, source="Interbank", type="credit_card_purchase", amount_cents=cents,
                     currency="USD", merchant="Steam", merchant_raw="STEAM", occurred_at=datetime.now(LIMA_TZ),
                     category_id=category_id_by_name(session, 1, "Entertainment"), fx_rate=rate,
                     pen_cents=pen_cents, instrument_label="Interbank ****2222", instrument_last4="2222")
    session.add(tx)
    session.commit()
    return tx


def test_usd_purchase_shows_soles_with_dollars_in_parentheses(client, session):
    seed(session)
    tx = add_usd(session)
    for page in ["/", "/transactions"]:
        r = client.get(page)
        assert "S/ 1,412.69" in r.text and "(US$ 409.00)" in r.text, page
    assert "S/ 1,456.69" in client.get("/").text  # month total: 4 + 15 + 25 + 1,412.69, all in soles
    assert "TC 3.454" in client.get("/transactions").text
    detail = client.get(f"/transactions/{tx.id}").text
    assert "S/ 3.454 por dólar (BCRP)" in detail and "US$ 409.00" in detail


def test_manual_usd_entry_is_converted_with_the_days_rate(client, session):
    from datetime import date

    from app.models import ExchangeRate

    seed(session)
    session.add(ExchangeRate(day=date(2026, 11, 20), rate="3.454"))
    session.commit()
    client.post("/transactions/manual", data={
        "when": "2026-11-21T14:30", "amount": "40", "currency": "USD", "merchant": "Steam",
        "method": "Tarjeta", "category_id": category_id_by_name(session, 1, "Entertainment")})
    manual = session.exec(select(Transaction).where(Transaction.is_manual)).one()
    assert (manual.fx_rate, manual.pen_cents, manual.instrument_label) == ("3.454", 13816, "Tarjeta")
    assert manual.occurred_at.hour == 14 and manual.occurred_at.day == 21


def test_movements_filters_and_search(client, session):
    seed(session)
    session.add(Transaction(user_id=1, source="Interbank", type="p2p_transfer_out", amount_cents=2390,
                            currency="PEN", merchant="Diego Ficticio", counterparty_type="person",
                            occurred_at=datetime.now(LIMA_TZ), category_id=category_id_by_name(session, 1, "Other")))
    session.commit()
    people = client.get("/transactions?f=people").text
    assert "Diego Ficticio" in people and "Tambo" not in people
    found = client.get("/transactions?q=benav").text
    assert "Benavides S" in found and "Tambo" not in found and "Diego" not in found
    assert "Por revisar (1)" in client.get("/transactions").text


def test_movements_bank_buttons_filter_by_bank(client, session):
    seed(session)  # three BCP ****4321 purchases: S/ 4 + 15 + 25
    session.add(Transaction(user_id=1, source="Interbank", type="credit_card_purchase", amount_cents=3570,
                            currency="PEN", merchant="Plaza Norte", occurred_at=datetime.now(LIMA_TZ),
                            instrument_label="Interbank ****2468", instrument_last4="2468",
                            category_id=category_id_by_name(session, 1, "Other")))
    session.commit()
    page = client.get("/transactions").text
    assert "S/ 79.70" in page  # 44 + 35.70
    assert "/static/banks/interbank.svg" in page and "/static/banks/bcp.svg" in page  # logos on the buttons
    assert "4 movimientos" in page and "2 bancos o medios de pago" in page
    assert "Gastado en" not in page and "••2468" not in page.split('class="bank-strip"')[1].split("</nav>")[0]
    only_bcp = client.get("/transactions", params={"bank": "BCP", "f": "purchases"}).text
    assert "Tambo" in only_bcp and "Plaza Norte" not in only_bcp
    assert "S/ 44.00" in only_bcp and "3 movimientos" in only_bcp and "••4321" in only_bcp
    assert "55% de tu gasto del mes" in only_bcp
    assert "bank=BCP" in only_bcp  # the type chips keep the chosen bank
    unknown = client.get("/transactions", params={"bank": "Nope"}).text
    assert "Plaza Norte" in unknown and "Tambo" in unknown


def test_movements_month_switcher_and_not_counted_note(client, session):
    from app.reports import lima_today, month_start

    seed(session)
    tx = session.exec(select(Transaction).where(Transaction.amount_cents == 2500)).one()
    tx.is_excluded = True
    session.add(tx)
    session.commit()
    page = client.get("/transactions").text
    assert "1 movimiento no suma al gasto" in page and "f=excluded" in page
    assert 'aria-label="Mes anterior"' in page
    assert 'aria-label="Mes siguiente"' not in page  # no going into the future
    last = month_start(month_start(lima_today()) - timedelta(days=1))
    older = client.get("/transactions", params={"month": last.strftime("%Y-%m")}).text
    assert 'aria-label="Mes siguiente"' in older


def test_one_button_per_bank_and_its_cards_in_the_detail(client, session):
    seed(session)
    for last4, cents in (("2468", 1000), ("9876", 2390)):
        session.add(Transaction(user_id=1, source="Interbank", type="credit_card_purchase", amount_cents=cents,
                                currency="PEN", merchant="X", occurred_at=datetime.now(LIMA_TZ),
                                instrument_label=f"Interbank ****{last4}", instrument_last4=last4,
                                category_id=category_id_by_name(session, 1, "Other")))
    session.add(Transaction(user_id=1, source="Manual", type="manual", amount_cents=500, currency="PEN",
                            merchant="Menú", occurred_at=datetime.now(LIMA_TZ), instrument_label="Efectivo",
                            is_manual=True, category_id=category_id_by_name(session, 1, "Other")))
    session.commit()
    strip = client.get("/transactions").text.split('class="bank-strip"')[1].split("</nav>")[0]
    assert strip.count("<span>Interbank</span>") == 1 and "<span>BCP</span>" in strip and "<span>Efectivo</span>" in strip
    detail = client.get("/transactions", params={"bank": "Interbank"}).text
    assert "S/ 33.90" in detail and "2 movimientos" in detail
    assert "••9876" in detail and "S/ 23.90" in detail and "••2468" in detail  # one line per card
    assert routes.badge_for("Efectivo").icon == "cash" and routes.badge_for("Caja Arequipa").text == "CA"


def test_budget_page_and_new_expense_without_rate(client, session):
    seed(session)
    assert "Presupuesto" in client.get("/budget").text
    r = client.get("/transactions/new")  # BCRP unreachable in tests: the page still works
    assert "Se convertirá a soles" in r.text


# --- download my data / delete my account ---------------------------------------


def test_export_csv_has_every_movement_and_defuses_formulas(client, session):
    seed(session)
    session.add(Transaction(user_id=1, source="Manual", type="manual", amount_cents=990, currency="PEN",
                            merchant="=HYPERLINK(\"x\")", occurred_at=datetime(2026, 11, 20, 13, 5, tzinfo=LIMA_TZ),
                            is_manual=True, instrument_label="Efectivo",
                            category_id=category_id_by_name(session, 1, "Other")))
    session.commit()
    r = client.get("/settings/export.csv")
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    lines = r.content.decode("utf-8-sig").splitlines()
    assert lines[0].startswith("fecha,hora,comercio_o_persona,monto,moneda")
    assert len(lines) == 1 + 4
    assert any(line.startswith("2026-11-20,13:05,\"'=HYPERLINK") for line in lines)
    assert any("Tambo,4.00,PEN,4.00" in line and "BCP ****4321" in line for line in lines)


def _second_user(session):
    other = User(email="other@example.com", display_name="Otra")
    session.add(other)
    session.commit()
    account = EmailAccount(user_id=other.id, email="other@example.com", encrypted_token="y")
    session.add(account)
    session.commit()
    session.add(Transaction(user_id=other.id, source="BCP", type="debit_card_purchase", amount_cents=100,
                            currency="PEN", merchant="Suyo", occurred_at=datetime.now(LIMA_TZ)))
    session.add(EmailMessage(email_account_id=account.id, gmail_message_id="o1", sender="x@bank.pe",
                             subject="s", parse_status="parsed"))
    session.commit()
    return other.id


def test_delete_account_needs_the_word(client, session, monkeypatch):
    revoked = []
    monkeypatch.setattr(routes, "_revoke", revoked.append)
    seed(session)
    page = client.get("/settings/delete").text
    assert "3 movimientos" in page and "me@example.com" in page and "Eres quien administra la app" in page
    r = client.post("/settings/delete", data={"confirm": "borrar"})
    assert r.status_code == 400 and "Escribe ELIMINAR para confirmar." in r.text
    assert revoked == []
    assert session.exec(select(Transaction)).first() is not None


def test_delete_account_removes_only_my_data(client, session, monkeypatch):
    revoked = []
    monkeypatch.setattr(routes, "_revoke", revoked.append)
    seed(session)
    client.post("/transactions/1/category", data={"category_id": category_id_by_name(session, 1, "Transport")})
    client.post("/transactions/1/always")
    other = _second_user(session)
    app.dependency_overrides[maybe_user] = signed_in_as(other)

    r = client.post("/settings/delete", data={"confirm": " eliminar "}, follow_redirects=False)
    assert r.headers["location"] == "/login"
    assert revoked == ["y"]  # Google is told to drop the access
    session.expire_all()
    assert session.get(User, other) is None
    assert {t.user_id for t in session.exec(select(Transaction))} == {1}
    assert [a.email for a in session.exec(select(EmailAccount))] == ["me@example.com"]
    assert [m.gmail_message_id for m in session.exec(select(EmailMessage))] == ["bad1"]
    assert session.exec(select(MerchantRule)).one().user_id == 1  # the owner's rule stays


def test_owner_deleting_empties_user_one(client, session, monkeypatch):
    monkeypatch.setattr(routes, "_revoke", lambda token: None)
    seed(session)
    session.add(TrackingRule(user_id=1, email_account_id=1, template_id="bcp_debit_purchase", source="BCP",
                             sender_address="a", subject_pattern="b", parser_id="c"))
    session.commit()
    client.post("/settings/delete", data={"confirm": "ELIMINAR"})
    session.expire_all()
    owner = session.get(User, 1)
    assert owner is not None and owner.email is None and owner.own_names is None
    for table in (Transaction, EmailAccount, EmailMessage, TrackingRule, MerchantRule):
        assert session.exec(select(table)).first() is None, table


def test_delete_waits_for_a_running_sync(client, session, monkeypatch):
    monkeypatch.setattr(routes, "_revoke", lambda token: None)
    seed(session)
    with runner.paused():  # stands in for a sync holding the lock
        r = client.post("/settings/delete", data={"confirm": "ELIMINAR"}, follow_redirects=True)
    assert "sincronización en curso" in r.text
    assert session.exec(select(Transaction)).first() is not None


def test_settings_has_theme_export_and_delete(client, session):
    seed(session)
    page = client.get("/accounts").text
    assert 'id="theme-pick"' in page and "/settings/export.csv" in page and "/settings/delete" in page


def test_logo_is_used_when_a_file_exists_and_monogram_otherwise(tmp_path, monkeypatch):
    monkeypatch.setattr(routes, "BANK_LOGO_DIR", tmp_path)
    assert routes.badge_for("BCP").logo == "" and routes.badge_for("BCP").text == "BCP"
    (tmp_path / "bcp.png").write_bytes(b"x")
    (tmp_path / "yapeplin.svg").write_bytes(b"x")
    assert routes.badge_for("BCP").logo == "/static/banks/bcp.png"
    assert routes.badge_for("Yape / Plin").logo == "/static/banks/yapeplin.svg"  # icon kept as fallback
    assert routes.badge_for("Caja Arequipa").text == "CA"
