"""'Volver a buscar': look through the last N days of a mailbox again."""

from datetime import datetime, timedelta

from sqlmodel import select

from app.banks import TEMPLATES
from app.config import LIMA_TZ, get_settings
from app.db import utcnow
from app.ingest import sync
from app.ingest.runner import runner
from app.models import EmailAccount, TrackingRule, Transaction, User
from app.testing import fake_mail as fm
from tests.test_web import client, session  # noqa: F401  (fixtures)


def add_account(session, user_id=1, email="me@example.com", status="active", synced=None):
    account = EmailAccount(user_id=user_id, email=email, encrypted_token="x", status=status)
    session.add(account)
    session.commit()
    t = TEMPLATES["bcp_debit_purchase"]
    session.add(TrackingRule(user_id=user_id, email_account_id=account.id, template_id=t.id, source=t.source,
                             sender_address=t.sender_address, subject_pattern=t.subject_pattern,
                             parser_id=t.parser_id, last_synced_at=synced))
    session.commit()
    return account


def rule_of(session, account):
    session.expire_all()
    return session.exec(select(TrackingRule).where(TrackingRule.email_account_id == account.id)).one()


def test_rescan_goes_back_n_days_and_starts_a_sync(client, session):
    account = add_account(session, synced=utcnow())
    r = client.post(f"/accounts/{account.id}/rescan", data={"days": "30"}, follow_redirects=True)
    assert "Buscando de nuevo en me@example.com, últimos 30 días" in r.text
    # the sync goes back OVERLAP (2 days) before last_synced_at: 28 + 2 = 30 days
    went_back = utcnow() - rule_of(session, account).last_synced_at
    assert timedelta(days=27, hours=23) < went_back < timedelta(days=28, minutes=1)
    assert len(client.started) == 1


def test_rescan_never_moves_a_rule_forward(client, session):
    old = utcnow() - timedelta(days=60)
    account = add_account(session, synced=old)
    client.post(f"/accounts/{account.id}/rescan", data={"days": "7"})
    assert rule_of(session, account).last_synced_at == old


def test_rescan_finds_what_the_normal_sync_no_longer_reaches(client, session):
    """The outage case: an alert from 10 days ago that the last sync never read."""
    account = add_account(session, synced=utcnow())
    missed = fm.bcp_debit_purchase("m-missed", datetime.now(LIMA_TZ) - timedelta(days=10), "45.00",
                                   "IZI*TAMBO LARCO", "1111", "777001")
    mailbox = fm.FakeMailbox([missed])
    opener = lambda *_: mailbox  # noqa: E731

    sync.sync_all(session, get_settings(), mail_factory=opener)
    assert session.exec(select(Transaction)).all() == []  # outside the normal window (last 2 days)

    client.post(f"/accounts/{account.id}/rescan", data={"days": "30"})
    session.expire_all()
    sync.sync_all(session, get_settings(), mail_factory=opener)
    assert [t.amount_cents for t in session.exec(select(Transaction))] == [4500]

    # pressing it again doesn't save it twice
    client.post(f"/accounts/{account.id}/rescan", data={"days": "30"})
    session.expire_all()
    sync.sync_all(session, get_settings(), mail_factory=opener)
    assert len(session.exec(select(Transaction)).all()) == 1


def test_rescan_refuses_odd_days_other_peoples_accounts_and_expired_ones(client, session):
    session.add(User(id=2, email="other@example.com"))
    session.commit()
    mine = add_account(session, synced=utcnow())
    theirs = add_account(session, user_id=2, email="other@example.com", synced=utcnow())
    expired = add_account(session, email="old@example.com", status="needs_reauth", synced=utcnow())

    assert client.post(f"/accounts/{mine.id}/rescan", data={"days": "365"}).status_code == 400
    assert client.post(f"/accounts/{theirs.id}/rescan", data={"days": "30"}).status_code == 404
    r = client.post(f"/accounts/{expired.id}/rescan", data={"days": "30"}, follow_redirects=True)
    assert "Primero vuelve a conectar esta cuenta." in r.text
    assert client.started == []


def test_rescan_waits_while_a_sync_is_running(client, session):
    account = add_account(session, synced=utcnow())
    before = rule_of(session, account).last_synced_at
    with runner.paused():  # stands in for a sync holding the lock
        r = client.post(f"/accounts/{account.id}/rescan", data={"days": "30"}, follow_redirects=True)
    assert "Hay una sincronización en curso" in r.text
    assert rule_of(session, account).last_synced_at == before and client.started == []


def test_accounts_page_offers_it_only_for_connected_accounts(client, session):
    active = add_account(session, synced=utcnow())
    expired = add_account(session, email="old@example.com", status="needs_reauth")
    page = client.get("/accounts").text
    assert f'action="/accounts/{active.id}/rescan"' in page
    assert f'action="/accounts/{expired.id}/rescan"' not in page
