"""App sign-in: invite list, the owner taking over user 1, and each person seeing only their data."""

from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import inspect, text
from sqlmodel import Session, select

from app import db
from app.categorize import category_id_by_name
from app.config import LIMA_TZ, get_settings
from app.ingest.runner import runner
from app.main import app
from app.models import Transaction, User
from app.web import routes
from app.web.auth import callback_url

OWNER, PARTNER = "owner@example.com", "partner@example.com"


@pytest.fixture
def client(monkeypatch):
    db.configure_engine("sqlite://")
    db.init_db()
    monkeypatch.setenv("ALLOWED_EMAILS", f"{OWNER}, {PARTNER.upper()}")
    monkeypatch.setenv("PUBLIC_URL", "")
    monkeypatch.setattr(runner, "start", lambda **kw: True)
    monkeypatch.setattr(routes, "start_login",
                        lambda settings, redirect_uri: ("https://accounts.google.com/o", "st8", "ver"))
    app.dependency_overrides.clear()
    return TestClient(app)


def sign_in(client, monkeypatch, email):
    monkeypatch.setattr(routes, "finish_login", lambda s, code, state, verifier, redirect_uri: (email, "Ana"))
    client.get("/login/start", follow_redirects=False)
    return client.get("/auth/google/callback?code=c&state=st8", follow_redirects=False)


def add_tx(user_id: int, merchant: str) -> int:
    with Session(db.get_engine()) as s:
        tx = Transaction(user_id=user_id, source="BCP", type="debit_card_purchase", amount_cents=500,
                         currency="PEN", merchant=merchant, occurred_at=datetime.now(LIMA_TZ),
                         category_id=category_id_by_name(s, user_id, "Other"))
        s.add(tx)
        s.commit()
        return tx.id


def test_pages_need_sign_in_but_app_files_dont(client):
    for path in ["/", "/transactions", "/accounts", "/transactions/new", "/review"]:
        r = client.get(path, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/login", path
    assert client.post("/sync", follow_redirects=False).headers["location"] == "/login"
    assert "Entrar con Google" in client.get("/login").text
    assert client.get("/static/manifest.webmanifest").status_code == 200
    sw = client.get("/sw.js")
    assert sw.status_code == 200 and "javascript" in sw.headers["content-type"]


def test_owner_takes_over_existing_data(client, monkeypatch):
    tx_id = add_tx(1, "Tambo")
    r = sign_in(client, monkeypatch, OWNER)
    assert r.headers["location"] == "/"
    with Session(db.get_engine()) as s:
        assert s.get(User, 1).email == OWNER
    assert client.get(f"/transactions/{tx_id}").status_code == 200


def test_partner_gets_own_user_and_cant_see_owner_data(client, monkeypatch):
    owner_tx = add_tx(1, "Tambo secreto")
    sign_in(client, monkeypatch, PARTNER)  # invited in upper case: still matches
    with Session(db.get_engine()) as s:
        partner = s.exec(select(User).where(User.email == PARTNER)).one()
        assert partner.id != 1
        assert s.get(User, 1).email is None  # the owner's data stays unclaimed
    assert client.get(f"/transactions/{owner_tx}").status_code == 404
    assert client.post(f"/transactions/{owner_tx}/exclude").status_code == 404
    assert "Tambo secreto" not in client.get("/transactions").text
    mine = add_tx(partner.id, "Panaderia")
    assert "Panaderia" in client.get("/transactions").text and client.get(f"/transactions/{mine}").status_code == 200


def test_not_invited_email_is_refused(client, monkeypatch):
    r = sign_in(client, monkeypatch, "stranger@example.com")
    assert r.headers["location"] == "/login"
    assert "no está invitada" in client.get("/login").text
    assert client.get("/", follow_redirects=False).headers["location"] == "/login"
    with Session(db.get_engine()) as s:
        assert s.exec(select(User).where(User.email == "stranger@example.com")).first() is None


def test_removing_from_invite_list_locks_out(client, monkeypatch):
    sign_in(client, monkeypatch, PARTNER)
    assert client.get("/accounts").status_code == 200
    monkeypatch.setenv("ALLOWED_EMAILS", OWNER)
    assert client.get("/accounts", follow_redirects=False).headers["location"] == "/login"


def test_state_mismatch_is_refused(client, monkeypatch):
    monkeypatch.setattr(routes, "finish_login", lambda *a: pytest.fail("must not be called"))
    client.get("/login/start", follow_redirects=False)
    r = client.get("/auth/google/callback?code=c&state=forged", follow_redirects=False)
    assert r.headers["location"] == "/login"


def test_logout(client, monkeypatch):
    sign_in(client, monkeypatch, OWNER)
    client.post("/logout")
    assert client.get("/", follow_redirects=False).headers["location"] == "/login"


class FakeRequest:
    def __init__(self, headers):
        self.headers = headers


def test_callback_url_follows_where_the_visitor_came_from(monkeypatch):
    monkeypatch.setenv("PUBLIC_URL", "https://laptop.example.ts.net/")
    settings = get_settings()
    local = "http://localhost:8000/auth/google/callback"
    public = "https://laptop.example.ts.net/auth/google/callback"
    assert callback_url(FakeRequest({"host": "localhost:8000"}), settings) == local
    assert callback_url(FakeRequest({"host": "127.0.0.1:8000"}), settings) == local
    assert callback_url(FakeRequest({"host": "laptop.example.ts.net"}), settings) == public
    # A tunnel that rewrites Host still adds forwarding headers.
    assert callback_url(FakeRequest({"host": "localhost:8000", "x-forwarded-for": "1.2.3.4"}), settings) == public
    monkeypatch.setenv("PUBLIC_URL", "")
    assert callback_url(FakeRequest({"host": "laptop.example.ts.net"}), get_settings()) == local


def test_init_db_adds_new_columns_to_an_old_database():
    engine = db.configure_engine("sqlite://")
    with engine.begin() as conn:  # the user table as it was before sign-in existed
        conn.execute(text('CREATE TABLE "user" (id INTEGER PRIMARY KEY, display_name VARCHAR NOT NULL, '
                          'timezone VARCHAR NOT NULL, created_at DATETIME NOT NULL)'))
        conn.execute(text("INSERT INTO \"user\" VALUES (1, '', 'America/Lima', '2026-11-01 00:00:00')"))
    db.init_db()
    columns = {c["name"] for c in inspect(engine).get_columns("user")}
    assert {"email", "own_names"} <= columns
    with Session(engine) as s:
        assert s.get(User, 1).email is None


def test_google_sign_in_tolerates_a_laptop_clock_a_few_seconds_behind(monkeypatch):
    """The real 'Invalid Value' error: the laptop was ~2 s behind Google, so a fresh token looked 'used too early'."""
    from google.oauth2 import id_token

    from app.auth import google

    class FakeFlow:
        credentials = type("C", (), {"id_token": "jwt"})()

        def fetch_token(self, code):
            pass

    seen = {}

    def verify(token, request, audience=None, clock_skew_in_seconds=0):
        seen["skew"] = clock_skew_in_seconds
        return {"email": "Ale@Example.com", "email_verified": True, "given_name": "Ale"}

    monkeypatch.setattr(google, "_web_flow", lambda *a, **kw: FakeFlow())
    monkeypatch.setattr(id_token, "verify_oauth2_token", verify)
    assert google.finish_login(get_settings(), "code", "st8", "ver", "http://x") == ("ale@example.com", "Ale")
    assert seen["skew"] >= 10
