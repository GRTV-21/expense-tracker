from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlmodel import Session, select

from app import db
from app.banks import TEMPLATES
from app.categorize import category_id_by_name, set_category
from app.ingest.sync import build_query, sync_account, sync_all
from app.models import Category, EmailAccount, EmailMessage, Transaction, TrackingRule
from app.parsers.base import RawEmail
from tests.conftest import load_fixture

NOW = datetime(2026, 11, 23, 12, 0, tzinfo=UTC)


class FakeGmail:
    def __init__(self, emails: dict[str, RawEmail]):
        self.emails = emails
        self.queries: list[str] = []
        self.downloaded: list[str] = []

    def search(self, query):
        self.queries.append(query)
        for mid, email in self.emails.items():
            if f'subject:"{email.subject}"' in query:
                yield mid

    def get(self, message_id):
        self.downloaded.append(message_id)
        return self.emails[message_id]


def email(mid: str, template_id: str, html: str) -> RawEmail:
    t = TEMPLATES[template_id]
    return RawEmail(message_id=mid, sender=t.sender_address, subject=t.subject_pattern,
                    received_at=NOW, html=html)


@pytest.fixture
def session():
    db.configure_engine("sqlite://")
    db.init_db()
    with Session(db.get_engine()) as s:
        yield s


def add_account(session, address="me@example.com", templates=("bcp_debit_purchase", "plin_payment")):
    account = EmailAccount(user_id=1, email=address, encrypted_token="x")
    session.add(account)
    session.commit()
    for tid in templates:
        t = TEMPLATES[tid]
        session.add(TrackingRule(user_id=1, email_account_id=account.id, template_id=tid, source=t.source,
                                 sender_address=t.sender_address, subject_pattern=t.subject_pattern,
                                 parser_id=t.parser_id))
    session.commit()
    return account


def sample_inbox():
    return FakeGmail({
        "m1": email("m1", "bcp_debit_purchase", load_fixture("bcp_debit_purchase.html")),
        "m2": email("m2", "plin_payment", load_fixture("plin_payment.html")),
    })


def test_sync_saves_transactions(session):
    account = add_account(session)
    report = sync_account(session, account, sample_inbox(), now=NOW)

    assert report.new_transactions == 2 and report.needs_review == 0
    txs = session.exec(select(Transaction).order_by(Transaction.occurred_at)).all()
    assert [t.source for t in txs] == ["Interbank", "BCP"]
    bcp = txs[1]
    assert bcp.amount == Decimal("4.00")
    assert bcp.amount_cents == 400
    assert bcp.merchant == "Tambo"
    assert bcp.instrument_label == "BCP ****4321"
    assert session.get(Category, bcp.category_id).name == "Convenience stores"
    # Datetimes come back timezone-aware in Lima time.
    assert bcp.occurred_at.isoformat() == "2026-11-18T20:16:00-05:00"
    assert account.last_synced_at == NOW


def test_first_sync_backfills_then_continues_from_last_sync(session):
    account = add_account(session, templates=("bcp_debit_purchase",))
    gmail = sample_inbox()
    sync_account(session, account, gmail, now=NOW, backfill_days=30)
    assert f"after:{int((NOW - timedelta(days=30)).timestamp())}" in gmail.queries[0]

    later = NOW + timedelta(hours=1)
    sync_account(session, account, gmail, now=later)
    assert f"after:{int((NOW - timedelta(days=2)).timestamp())}" in gmail.queries[-1]
    assert gmail.downloaded == ["m1"]  # already-seen messages aren't downloaded again


def test_same_alert_in_two_inboxes_is_saved_once(session):
    a = add_account(session, "a@example.com")
    b = add_account(session, "b@example.com")
    sync_account(session, a, sample_inbox(), now=NOW)
    report = sync_account(session, b, sample_inbox(), now=NOW)

    assert report.duplicates == 2 and report.new_transactions == 0
    assert len(session.exec(select(Transaction)).all()) == 2
    statuses = session.exec(select(EmailMessage.parse_status).where(EmailMessage.email_account_id == b.id)).all()
    assert statuses == ["duplicate", "duplicate"]


def test_two_people_sharing_a_card_each_keep_the_alert(session):
    from app.models import User

    session.add(User(id=2, email="partner@example.com"))
    session.commit()
    mine = add_account(session, "me@example.com")
    theirs = add_account(session, "partner@example.com")
    theirs.user_id = 2
    session.add(theirs)
    session.commit()

    sync_account(session, mine, sample_inbox(), now=NOW)
    report = sync_account(session, theirs, sample_inbox(), now=NOW)

    assert report.new_transactions == 2 and report.duplicates == 0
    by_user = sorted((t.user_id, t.source) for t in session.exec(select(Transaction)))
    assert by_user == [(1, "BCP"), (1, "Interbank"), (2, "BCP"), (2, "Interbank")]


def test_old_global_keys_get_their_owner_once(session):
    from sqlalchemy import text

    from app.db import scope_dedupe_keys

    add_account(session)
    sync_account(session, session.exec(select(EmailAccount)).one(), sample_inbox(), now=NOW)
    # A database from before the fix: keys without the person.
    session.exec(text("""UPDATE "transaction" SET dedupe_key = substr(dedupe_key, length('user:1|') + 1)"""))
    session.commit()
    assert scope_dedupe_keys(db.get_engine()) == 2
    assert scope_dedupe_keys(db.get_engine()) == 0  # already done: nothing changes
    session.expire_all()
    keys = session.exec(select(Transaction.dedupe_key)).all()
    assert all(k.startswith("user:1|BCP|") or k.startswith("user:1|Interbank|") for k in keys)
    # and the same alert in another inbox of the same person is still a duplicate
    report = sync_account(session, add_account(session, "other@example.com"), sample_inbox(), now=NOW)
    assert report.duplicates == 2 and report.new_transactions == 0


def test_unreadable_email_is_flagged_not_guessed(session):
    account = add_account(session, templates=("bcp_debit_purchase",))
    broken = email("m9", "bcp_debit_purchase", "<p>Realizaste un consumo con tu Tarjeta de Débito BCP</p>")
    report = sync_account(session, account, FakeGmail({"m9": broken}), now=NOW)

    assert report.needs_review == 1 and report.new_transactions == 0
    record = session.exec(select(EmailMessage)).one()
    assert record.parse_status == "error"
    assert "Realizaste" not in (record.error or "")  # no body text in the stored error


def test_no_rules_means_no_fetching(session):
    account = add_account(session, templates=())
    gmail = sample_inbox()
    sync_account(session, account, gmail, now=NOW)
    assert gmail.queries == []


def test_own_transfer_goes_to_own_transfers_category(session):
    account = add_account(session, templates=("plin_payment",))
    sync_account(session, account, sample_inbox(), now=NOW, own_names=("Maria Ficticia Lopez",))
    tx = session.exec(select(Transaction)).one()
    assert tx.type == "own_account_transfer"
    assert session.get(Category, tx.category_id).name == "Own account transfers"


def test_merchant_rule_applies_to_old_and_new_transactions(session):
    account = add_account(session, templates=("bcp_debit_purchase",))
    sync_account(session, account, sample_inbox(), now=NOW)
    tx = session.exec(select(Transaction)).one()
    food = category_id_by_name(session, 1, "Food & groceries")

    set_category(session, tx, food, always_for_merchant=True)

    # A new account receiving another Tambo purchase gets the user's category.
    other = add_account(session, "b@example.com", templates=("bcp_debit_purchase",))
    html = load_fixture("bcp_debit_purchase.html").replace("4.00", "7.50")
    sync_account(session, other, FakeGmail({"n1": email("n1", "bcp_debit_purchase", html)}), now=NOW)
    cats = {t.amount: t.category_id for t in session.exec(select(Transaction)).all()}
    assert cats == {Decimal("4.00"): food, Decimal("7.50"): food}


def test_expired_token_marks_account_for_reconnect(session):
    from app.auth.google import ReauthNeeded
    from app.config import get_settings

    account = add_account(session)

    def expired(*_):
        raise ReauthNeeded("expired")

    reports = sync_all(session, get_settings(), mail_factory=expired)
    assert reports[0].error == "needs_reauth"
    session.refresh(account)
    assert account.status == "needs_reauth"


def test_build_query():
    rule = TrackingRule(user_id=1, email_account_id=1, template_id="x", source="BCP",
                        sender_address="a@b.pe", subject_pattern="Hola", parser_id="p")
    since = datetime(2026, 11, 1, tzinfo=UTC)
    assert build_query(rule, since) == f'from:a@b.pe subject:"Hola" after:{int(since.timestamp())}'


def test_bank_added_later_gets_its_history(session):
    account = add_account(session, templates=("bcp_debit_purchase",))
    gmail = sample_inbox()
    sync_account(session, account, gmail, now=NOW, backfill_days=30)

    t = TEMPLATES["plin_payment"]
    session.add(TrackingRule(user_id=1, email_account_id=account.id, template_id=t.id, source=t.source,
                             sender_address=t.sender_address, subject_pattern=t.subject_pattern,
                             parser_id=t.parser_id))
    session.commit()
    later = NOW + timedelta(days=5)
    sync_account(session, account, gmail, now=later, backfill_days=30)
    plin_query = gmail.queries[-1]
    assert "Plin" in plin_query and f"after:{int((later - timedelta(days=30)).timestamp())}" in plin_query
    assert len(session.exec(select(Transaction)).all()) == 2


def test_sync_all_uses_each_users_own_names(session):
    from app.config import get_settings
    from app.models import User

    # Person 2 sends a Plin to "Maria Ficticia Lopez". That's the owner's name, not hers:
    # for her it's a real payment to someone else.
    session.get(User, 1).own_names = "Maria Ficticia Lopez"
    session.add(User(id=2, email="two@example.com", own_names="Ana Otra"))
    session.commit()
    account = add_account(session, "two@example.com", templates=("plin_payment",))
    account.user_id = 2
    session.add(account)
    session.commit()

    sync_all(session, get_settings(), mail_factory=lambda *_: sample_inbox())
    tx = session.exec(select(Transaction)).one()
    assert tx.user_id == 2 and tx.type == "p2p_transfer_out"
