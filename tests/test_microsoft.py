"""Hotmail / Outlook.com: Microsoft sign-in, connecting a mailbox, and reading it through Graph."""

from dataclasses import replace
from datetime import datetime, timedelta

import pytest
from cryptography.fernet import Fernet
from fastapi import Depends, Request
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app import db
from app.auth import microsoft
from app.auth.google import NotVerified, ReauthNeeded, ScopeNotGranted
from app.banks import TEMPLATES
from app.config import LIMA_TZ, get_settings
from app.ingest import outlook_client
from app.ingest.outlook_client import MailQuery, OutlookClient, subject_matches
from app.ingest.runner import runner
from app.ingest.sync import open_mailbox, sync_account
from app.main import app
from app.models import EmailAccount, TrackingRule, Transaction, User
from app.parsers.base import RawEmail
from app.web import routes
from app.web.auth import callback_url, maybe_user
from tests.conftest import load_fixture

PERSONAL = {"tid": microsoft.CONSUMER_TENANT_ID, "email": "Ale@Hotmail.com", "name": "Alexandra Pérez"}


# --- who the person is -------------------------------------------------------------


def test_personal_account_gives_email_and_first_name():
    who = microsoft.identity_from_claims(PERSONAL)
    assert (who.email, who.first_name) == ("ale@hotmail.com", "Alexandra")


def test_sign_in_name_is_used_when_there_is_no_email_claim():
    claims = {"tid": microsoft.CONSUMER_TENANT_ID, "preferred_username": "ale@outlook.es"}
    assert microsoft.identity_from_claims(claims).email == "ale@outlook.es"


@pytest.mark.parametrize("claims", [
    {**PERSONAL, "tid": "72f988bf-86f1-41af-91ab-2d7cd011db47"},  # a work/school tenant sets its own emails
    {"tid": microsoft.CONSUMER_TENANT_ID, "preferred_username": "+51999888777"},  # phone-only account
    {"email": "ale@hotmail.com"},  # no tenant at all
])
def test_anything_but_a_personal_account_with_an_email_is_refused(claims):
    with pytest.raises(NotVerified):
        microsoft.identity_from_claims(claims)


# --- reading Outlook through Graph -------------------------------------------------------


class FakeResponse:
    def __init__(self, status=200, data=None):
        self.status_code, self._data = status, data or {}

    def json(self):
        return self._data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class FakeHttp:
    """Answers Graph URLs in order and remembers what was asked."""

    def __init__(self, *responses):
        self.headers, self.calls, self._responses = {}, [], list(responses)

    def get(self, url, params=None, timeout=None):
        self.calls.append((url, params))
        return self._responses.pop(0)


def test_subject_match_ignores_case_and_accents():
    assert subject_matches("Gustavo, REALIZASTE un consumo con tu Tarjeta  Interbank",
                           "realizaste un consumo con tu Tarjeta Interbank")
    assert subject_matches("Realizaste un consumo con tu Tarjeta de Debito BCP",
                           "Realizaste un consumo con tu Tarjeta de Débito BCP")
    assert not subject_matches("Tu estado de cuenta BCP", "Realizaste un consumo")


def test_search_filters_by_sender_and_date_and_checks_the_subject_here():
    http = FakeHttp(
        FakeResponse(data={"value": [{"id": "a", "subject": "Constancia de Pago Plin"},
                                     {"id": "b", "subject": "Promociones Interbank"}],
                           "@odata.nextLink": "https://graph.microsoft.com/v1.0/me/messages?$skip=50"}),
        FakeResponse(data={"value": [{"id": "c", "subject": "constancia de pago plin"}]}),
    )
    client = OutlookClient("token", http=http)
    since = datetime(2026, 11, 1, tzinfo=LIMA_TZ)
    ids = list(client.search(MailQuery("o'neil@netinterbank.com.pe", "Constancia de Pago Plin", since)))
    assert ids == ["a", "c"]
    first_url, first_params = http.calls[0]
    assert first_url.endswith("/me/messages")
    assert first_params["$filter"] == ("receivedDateTime ge 2026-11-01T05:00:00Z and "
                                       "from/emailAddress/address eq 'o''neil@netinterbank.com.pe'")
    assert http.calls[1] == ("https://graph.microsoft.com/v1.0/me/messages?$skip=50", None)  # next page as given
    assert http.headers["Authorization"] == "Bearer token"
    assert 'IdType="ImmutableId"' in http.headers["Prefer"]


def test_get_builds_the_email_the_parsers_read():
    html = load_fixture("bcp_debit_purchase.html")
    http = FakeHttp(FakeResponse(data={
        "id": "AAk/x=", "subject": TEMPLATES["bcp_debit_purchase"].subject_pattern,
        "from": {"emailAddress": {"name": "BCP Notificaciones", "address": "notificaciones@notificacionesbcp.com.pe"}},
        "receivedDateTime": "2026-11-19T01:17:00Z", "body": {"contentType": "html", "content": html}}))
    email = OutlookClient("t", http=http).get("AAk/x=")
    assert http.calls[0][0].endswith("/me/messages/AAk%2Fx%3D")  # ids are escaped in the URL
    assert email.sender == "BCP Notificaciones <notificaciones@notificacionesbcp.com.pe>"
    assert email.received_at == datetime(2026, 11, 18, 20, 17, tzinfo=LIMA_TZ)
    assert email.html == html and email.text is None


def test_refused_token_means_reconnect_and_no_mailbox_is_detected():
    with pytest.raises(ReauthNeeded):
        list(OutlookClient("t", http=FakeHttp(FakeResponse(401))).search(
            MailQuery("x@bank.pe", "x", datetime.now(LIMA_TZ))))
    assert OutlookClient("t", http=FakeHttp(FakeResponse(404))).has_mailbox() is False
    assert OutlookClient("t", http=FakeHttp(FakeResponse(200, {"id": "inbox"}))).has_mailbox() is True


# --- stored access: encrypted MSAL cache, refreshed silently ---------------------------------


@pytest.fixture
def settings():
    return replace(get_settings(), token_encryption_key=Fernet.generate_key().decode(),
                   microsoft_client_id="client", microsoft_client_secret="secret")


class FakeMsalApp:
    def __init__(self, cache, result, accounts=({"username": "ale@hotmail.com"},)):
        self.cache, self.result, self.accounts = cache, result, list(accounts)

    def get_accounts(self):
        return self.accounts

    def acquire_token_silent(self, scopes, account):
        assert scopes == ["Mail.Read"]
        self.cache.has_state_changed = True  # Microsoft rotated the refresh token
        return self.result


def test_access_token_saves_the_rotated_cache(settings, monkeypatch):
    monkeypatch.setattr(microsoft, "_app", lambda s, cache=None: FakeMsalApp(cache, {"access_token": "AT"}))
    stored = microsoft.encrypt_cache(settings, "{}")
    assert "{}" not in stored  # encrypted at rest
    token, new_cache = microsoft.access_token(settings, stored)
    assert token == "AT" and new_cache and new_cache != stored


@pytest.mark.parametrize("result, accounts", [
    ({"error": "invalid_grant"}, [{"username": "a"}]),  # expired or revoked
    (None, [{"username": "a"}]),
    ({"access_token": "AT"}, []),  # nothing in the cache
])
def test_expired_microsoft_access_means_reconnect(settings, monkeypatch, result, accounts):
    monkeypatch.setattr(microsoft, "_app", lambda s, cache=None: FakeMsalApp(cache, result, accounts))
    with pytest.raises(ReauthNeeded):
        microsoft.access_token(settings, microsoft.encrypt_cache(settings, "{}"))


def test_a_google_token_is_not_read_as_a_microsoft_one(settings):
    with pytest.raises(ReauthNeeded):
        microsoft.access_token(settings, "not-even-encrypted")


# --- web: sign in and connect ------------------------------------------------------------------


@pytest.fixture
def anon(monkeypatch):
    db.configure_engine("sqlite://")
    db.init_db()
    monkeypatch.setenv("ALLOWED_EMAILS", "owner@gmail.com, ale@hotmail.com")
    monkeypatch.setenv("PUBLIC_URL", "")
    monkeypatch.setattr(runner, "start", lambda **kw: True)
    monkeypatch.setattr(microsoft, "start_login",
                        lambda s, redirect_uri: ("https://login.microsoftonline.com/x", {"state": "st8"}))
    app.dependency_overrides.clear()
    return TestClient(app)


def ms_login(client, monkeypatch, who=None, error=None):
    def finish(s, flow, params):
        assert flow == {"state": "st8"} and params["code"] == "c"
        if error:
            raise error
        return who

    monkeypatch.setattr(microsoft, "finish_login", finish)
    r = client.get("/login/microsoft", follow_redirects=False)
    assert r.headers["location"].startswith("https://login.microsoftonline.com/")
    return client.get("/auth/microsoft/callback?code=c&state=st8", follow_redirects=False)


def test_login_page_offers_google_and_microsoft(anon):
    page = anon.get("/login").text
    assert "Entrar con Google" in page and "Entrar con Microsoft" in page and 'href="/login/microsoft"' in page


def test_invited_hotmail_signs_in_with_microsoft(anon, monkeypatch):
    r = ms_login(anon, monkeypatch, microsoft.Identity("ale@hotmail.com", "Alexandra"))
    assert r.headers["location"] == "/"
    with Session(db.get_engine()) as s:
        user = s.exec(select(User).where(User.email == "ale@hotmail.com")).one()
        assert user.id != 1 and user.display_name == "Alexandra"


def test_not_invited_or_work_accounts_stay_out(anon, monkeypatch):
    r = ms_login(anon, monkeypatch, microsoft.Identity("stranger@outlook.com", ""))
    assert r.headers["location"] == "/login"
    assert "no está invitada" in anon.get("/login").text
    r = ms_login(anon, monkeypatch, error=NotVerified("work account"))
    assert r.headers["location"] == "/login"
    assert "solo se aceptan cuentas personales" in anon.get("/login").text


def test_microsoft_error_or_wrong_state_is_refused(anon, monkeypatch):
    anon.get("/login/microsoft", follow_redirects=False)
    r = anon.get("/auth/microsoft/callback?error=access_denied&error_description=secret+trace", follow_redirects=False)
    page = anon.get("/login").text
    assert r.headers["location"] == "/login" and "access_denied" in page and "secret trace" not in page
    anon.get("/login/microsoft", follow_redirects=False)
    r = anon.get("/auth/microsoft/callback?code=c&state=other", follow_redirects=False)
    assert "no coincide" in anon.get("/login").text
    assert anon.get("/", follow_redirects=False).headers["location"] == "/login"  # still signed out


def test_callback_url_for_microsoft_follows_the_tunnel(monkeypatch):
    monkeypatch.setenv("PUBLIC_URL", "https://laptop.ts.net")

    class Req:
        headers = {"host": "laptop.ts.net", "x-forwarded-for": "1.2.3.4"}

    assert callback_url(Req(), get_settings(), microsoft.CALLBACK_PATH) == "https://laptop.ts.net/auth/microsoft/callback"
    Req.headers = {"host": "localhost:8000"}
    assert callback_url(Req(), get_settings(), microsoft.CALLBACK_PATH) == "http://localhost:8000/auth/microsoft/callback"


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("PUBLIC_URL", "")
    db.configure_engine("sqlite://")
    db.init_db()
    monkeypatch.setattr(runner, "start", lambda **kw: True)
    with Session(db.get_engine()) as s:
        owner = s.get(User, 1)
        owner.email = "ale@hotmail.com"
        s.add(owner)
        s.commit()

    def signed_in(request: Request, session: Session = Depends(db.get_session)) -> User:
        user = session.get(User, 1)
        request.state.user = user
        return user

    app.dependency_overrides[maybe_user] = signed_in
    yield TestClient(app)
    app.dependency_overrides.clear()


def connect(client, monkeypatch, address="ale@hotmail.com", has_mailbox=True, error=None):
    hints = []

    def start(s, redirect_uri, login_hint=None):
        hints.append((login_hint, redirect_uri))
        return "https://login.microsoftonline.com/x", {"state": "st8"}

    def finish(s, flow, params):
        if error:
            raise error
        return address, "ENCRYPTED", "AT"

    monkeypatch.setattr(microsoft, "start_connect", start)
    monkeypatch.setattr(microsoft, "finish_connect", finish)
    monkeypatch.setattr(OutlookClient, "has_mailbox", lambda self: has_mailbox)
    client.get("/auth/microsoft/start", follow_redirects=False)
    r = client.get("/auth/microsoft/callback?code=c&state=st8", follow_redirects=False)
    return r, hints


def test_hotmail_user_sees_outlook_first_on_the_connect_page(client):
    page = client.get("/accounts").text
    assert page.index("Conectar Outlook o Hotmail") < page.index("Conectar Gmail")


def test_connecting_outlook_saves_the_mailbox_and_goes_to_onboarding(client, monkeypatch):
    r, hints = connect(client, monkeypatch)
    assert hints == [(None, "http://localhost:8000/auth/microsoft/callback")]
    with Session(db.get_engine()) as s:
        account = s.exec(select(EmailAccount)).one()
        assert (account.email, account.provider, account.encrypted_token) == ("ale@hotmail.com", "outlook", "ENCRYPTED")
    assert r.headers["location"] == f"/accounts/{account.id}/onboarding"
    page = client.get("/accounts").text
    assert "Outlook · " in page


@pytest.mark.parametrize("kwargs, message", [
    ({"has_mailbox": False}, "no tiene un buzón de Outlook"),
    ({"error": ScopeNotGranted("no")}, "acepta el permiso para leer tu correo"),
    ({"error": microsoft.MicrosoftError("invalid_grant")}, "No se pudo conectar con Microsoft: invalid_grant"),
])
def test_connecting_outlook_can_fail_with_a_clear_message(client, monkeypatch, kwargs, message):
    r, _ = connect(client, monkeypatch, **kwargs)
    assert r.headers["location"] == "/accounts"
    with Session(db.get_engine()) as s:
        assert s.exec(select(EmailAccount)).first() is None
    assert message in client.get("/accounts").text


def test_same_address_already_connected_as_gmail_is_not_overwritten(client, monkeypatch):
    with Session(db.get_engine()) as s:
        s.add(EmailAccount(user_id=1, email="ale@gmail.com", provider="gmail", encrypted_token="google"))
        s.commit()
    connect(client, monkeypatch, address="ale@gmail.com")
    with Session(db.get_engine()) as s:
        account = s.exec(select(EmailAccount)).one()
        assert (account.provider, account.encrypted_token) == ("gmail", "google")
    assert "ya está conectado como Gmail" in client.get("/accounts").text


def test_outlook_reconnect_link_and_disconnect_without_google_revoke(client, monkeypatch):
    with Session(db.get_engine()) as s:
        account = EmailAccount(user_id=1, email="ale@hotmail.com", provider="outlook",
                               encrypted_token="x", status="needs_reauth")
        s.add(account)
        s.commit()
        account_id = account.id
    page = client.get("/accounts").text
    assert 'href="/auth/microsoft/start?hint=ale%40hotmail.com"' in page
    assert "90 días" in page
    revoked = []
    monkeypatch.setattr(routes, "_revoke", revoked.append)
    r = client.post(f"/accounts/{account_id}/disconnect", follow_redirects=True)
    assert revoked == []  # Google's revoke URL never sees a Microsoft token
    assert "account.live.com/consent/Manage" in r.text


def test_samples_page_searches_outlook_with_a_mail_query(client, monkeypatch):
    with Session(db.get_engine()) as s:
        account = EmailAccount(user_id=1, email="ale@hotmail.com", provider="outlook", encrypted_token="x")
        s.add(account)
        s.commit()
        account_id = account.id
    t = TEMPLATES["bcp_debit_purchase"]
    found = RawEmail(message_id="s1", sender=t.sender_address, subject=t.subject_pattern,
                     received_at=datetime(2026, 11, 18, 20, 17, tzinfo=LIMA_TZ), html=load_fixture("bcp_debit_purchase.html"))
    queries = []

    class FakeOutlook:
        def search(self, query):
            queries.append(query)
            return iter(["s1"] if query.sender == t.sender_address else [])

        def get(self, message_id):
            return found

    monkeypatch.setattr(routes, "open_mailbox", lambda settings, s, a: FakeOutlook())
    r = client.get(f"/accounts/{account_id}/onboarding/samples?bank=BCP")
    assert r.status_code == 200 and "IZI*TAMBO DELCA*0010392" in r.text
    assert isinstance(queries[0], MailQuery) and queries[0].subject == t.subject_pattern
    assert timedelta(days=89) < datetime.now(LIMA_TZ) - queries[0].since < timedelta(days=91)


# --- sync ------------------------------------------------------------------------------------


def test_sync_reads_an_outlook_mailbox_like_gmail(client):
    t = TEMPLATES["bcp_debit_purchase"]
    with Session(db.get_engine()) as s:
        account = EmailAccount(user_id=1, email="ale@hotmail.com", provider="outlook", encrypted_token="x")
        s.add(account)
        s.commit()
        s.add(TrackingRule(user_id=1, email_account_id=account.id, template_id=t.id, source=t.source,
                           sender_address=t.sender_address, subject_pattern=t.subject_pattern, parser_id=t.parser_id))
        s.commit()
        email = RawEmail(message_id="m1", sender=f"BCP <{t.sender_address}>", subject=t.subject_pattern,
                         received_at=datetime(2026, 11, 18, 20, 17, tzinfo=LIMA_TZ),
                         html=load_fixture("bcp_debit_purchase.html"))

        class FakeOutlook:
            queries = []

            def search(self, query):
                self.queries.append(query)
                return iter(["m1"])

            def get(self, message_id):
                return email

        mail = FakeOutlook()
        report = sync_account(s, account, mail, backfill_days=30)
        assert report.new_transactions == 1 and report.queries[0].startswith(f"from:{t.sender_address}")
        assert isinstance(mail.queries[0], MailQuery)
        assert s.exec(select(Transaction)).one().amount_cents == 400


def test_open_mailbox_picks_the_client_for_the_provider(monkeypatch, settings):
    monkeypatch.setattr(microsoft, "access_token", lambda s, token: ("AT", "ROTATED"))
    db.configure_engine("sqlite://")
    db.init_db()
    with Session(db.get_engine()) as s:
        account = EmailAccount(user_id=1, email="ale@hotmail.com", provider="outlook", encrypted_token="old")
        s.add(account)
        s.commit()
        mail = open_mailbox(settings, s, account)
        assert isinstance(mail, outlook_client.OutlookClient)
        assert s.get(EmailAccount, account.id).encrypted_token == "ROTATED"
