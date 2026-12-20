"""Fetch bank emails for each connected mailbox (Gmail or Outlook) and save the transactions.

- Only emails matching the account's confirmed TrackingRules are fetched.
- Each rule's first sync backfills N days. Later syncs go from that rule's last sync
  minus an overlap, skipping message IDs already seen (cheap: no download).
  (Gmail's history API is a later optimization; a date query is simpler and also
  what we'd fall back to when the history is too old.)
- The same alert in two inboxes of one person is saved once (Transaction.dedupe_key);
  two people who share a card each keep their own copy.
- Nothing from the email body is stored.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Callable, Iterator, Protocol

from google.auth.exceptions import RefreshError
from sqlmodel import Session, select

from app import fx
from app.auth.google import ReauthNeeded, decrypt_credentials, encrypt_credentials, ensure_fresh
from app.categorize import category_id_by_name, resolve_category_id
from app.config import Settings
from app.db import DEDUPE_USER_PREFIX, utcnow
from app.models import EmailAccount, EmailMessage, Transaction, TrackingRule, User, to_cents
from app.normalize.categories import OWN_TRANSFERS
from app.parsers.base import ParsedTransaction, RawEmail
from app.parsers.registry import parse_email

log = logging.getLogger(__name__)

DEFAULT_BACKFILL_DAYS = 90
OVERLAP = timedelta(days=2)  # re-check recent days in case an email arrived late


class MailSource(Protocol):
    def search(self, query) -> Iterator[str]: ...  # query from `mail_query` for the account's provider
    def get(self, message_id: str) -> RawEmail: ...


@dataclass
class SyncReport:
    account: str
    fetched: int = 0
    new_transactions: int = 0
    duplicates: int = 0
    needs_review: int = 0
    error: str | None = None
    queries: list[str] = field(default_factory=list)


def dedupe_key(tx: ParsedTransaction, user_id: int) -> str:
    """Same alert in two inboxes of the same person -> same key. Interbank card alerts
    have no operation number, so the card and merchant are part of the key too.

    The key starts with the person: two people who share a card both get the alert,
    and each of them must see it (db.scope_dedupe_keys moves older keys to this form).
    """
    when = tx.occurred_at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M")
    return "|".join(
        [f"{DEDUPE_USER_PREFIX}{user_id}", tx.source, tx.operation_id or "", f"{tx.amount:.2f}", tx.currency,
         when, tx.instrument_last4 or "", tx.merchant_raw.upper()]
    )


def mail_query(provider: str, sender: str, subject: str, since: datetime):
    """What to ask the mailbox for: a Gmail search string, or a MailQuery for Outlook."""
    if provider == "outlook":
        from app.ingest.outlook_client import MailQuery

        return MailQuery(sender=sender, subject=subject, since=since)
    return f'from:{sender} subject:"{subject}" after:{int(since.timestamp())}'


def build_query(rule: TrackingRule, since: datetime, provider: str = "gmail"):
    return mail_query(provider, rule.sender_address, rule.subject_pattern, since)


def sync_account(
    session: Session,
    account: EmailAccount,
    mail: MailSource,
    *,
    own_names: tuple[str, ...] = (),
    backfill_days: int = DEFAULT_BACKFILL_DAYS,
    now: datetime | None = None,
    raw_dir: Path | None = None,
) -> SyncReport:
    now = now or utcnow()
    report = SyncReport(account=account.email)
    rules = session.exec(
        select(TrackingRule).where(TrackingRule.email_account_id == account.id, TrackingRule.enabled)
    ).all()
    if not rules:
        return report

    seen = set(
        session.exec(select(EmailMessage.gmail_message_id).where(EmailMessage.email_account_id == account.id)).all()
    )
    for rule in rules:
        since = (rule.last_synced_at - OVERLAP) if rule.last_synced_at else now - timedelta(days=backfill_days)
        query = build_query(rule, since, account.provider)
        report.queries.append(str(query))
        for message_id in mail.search(query):
            if message_id in seen:
                continue
            seen.add(message_id)
            email = mail.get(message_id)
            report.fetched += 1
            if raw_dir is not None:
                _save_raw(raw_dir, email)
            _store(session, account, email, own_names, report)
            session.commit()
        rule.last_synced_at = now
        session.add(rule)

    account.last_synced_at = now
    account.last_error = None
    session.add(account)
    session.commit()
    return report


def _store(session: Session, account: EmailAccount, email: RawEmail, own_names, report: SyncReport) -> None:
    result = parse_email(email, own_names=own_names)
    record = EmailMessage(
        email_account_id=account.id,
        gmail_message_id=email.message_id,
        sender=email.sender,
        subject=email.subject,
        received_at=email.received_at,
        parse_status=result.status,
        parser_id=result.parser_id,
        error=result.error,
    )
    session.add(record)
    session.flush()

    if result.status != "parsed":
        report.needs_review += 1
        return

    tx = result.transaction
    key = dedupe_key(tx, account.user_id)
    if session.exec(select(Transaction.id).where(Transaction.dedupe_key == key)).first():
        record.parse_status = "duplicate"
        report.duplicates += 1
        return

    if tx.type == "own_account_transfer":
        category_id = category_id_by_name(session, account.user_id, OWN_TRANSFERS)
    else:
        category_id = resolve_category_id(session, account.user_id, tx.merchant, tx.category)
    session.add(
        Transaction(
            user_id=account.user_id,
            email_message_id=record.id,
            source=tx.source,
            type=tx.type,
            amount_cents=to_cents(tx.amount),
            currency=tx.currency,
            merchant_raw=tx.merchant_raw,
            merchant=tx.merchant,
            category_id=category_id,
            counterparty_type=tx.counterparty_type,
            payment_processor=tx.payment_processor,
            instrument_label=tx.instrument_label,
            instrument_last4=tx.instrument_last4,
            operation_id=tx.operation_id,
            occurred_at=tx.occurred_at,
            dedupe_key=key,
        )
    )
    report.new_transactions += 1


def _save_raw(folder: Path, email: RawEmail) -> None:
    """DEBUG_KEEP_RAW only: real emails go to the git-ignored fixtures/private/."""
    folder.mkdir(parents=True, exist_ok=True)
    if email.html:
        (folder / f"{email.message_id}.html").write_text(email.html, encoding="utf-8")
    if email.text:
        (folder / f"{email.message_id}.txt").write_text(email.text, encoding="utf-8")


# --- All accounts, with real Gmail ---------------------------------------------


def open_gmail(settings: Settings, session: Session, account: EmailAccount):
    """GmailClient for an account; saves refreshed tokens and flags expired ones."""
    from app.ingest.gmail_client import GmailClient

    if not account.encrypted_token:
        raise ReauthNeeded("no stored token")
    creds = decrypt_credentials(settings, account.encrypted_token)
    if ensure_fresh(creds):
        account.encrypted_token = encrypt_credentials(settings, creds)
        session.add(account)
        session.commit()
    return GmailClient(creds)


def open_outlook(settings: Settings, session: Session, account: EmailAccount):
    """OutlookClient for an account; saves the rotated refresh token and flags expired ones."""
    from app.auth.microsoft import access_token
    from app.ingest.outlook_client import OutlookClient

    if not account.encrypted_token:
        raise ReauthNeeded("no stored token")
    token, new_cache = access_token(settings, account.encrypted_token)
    if new_cache:
        account.encrypted_token = new_cache
        session.add(account)
        session.commit()
    return OutlookClient(token)


MailOpener = Callable[[Settings, Session, EmailAccount], MailSource]

# Provider -> function that opens that kind of mailbox. The end-to-end test server
# (app/testing/server.py) swaps these for a fake mailbox; the real app never does.
MAIL_OPENERS: dict[str, MailOpener] = {"gmail": open_gmail, "outlook": open_outlook}


def open_mailbox(settings: Settings, session: Session, account: EmailAccount) -> MailSource:
    """The right client for the account's provider (Gmail or Outlook)."""
    opener = MAIL_OPENERS.get(account.provider, MAIL_OPENERS["gmail"])
    return opener(settings, session, account)


def sync_all(
    session: Session,
    settings: Settings,
    mail_factory: Callable[[Settings, Session, EmailAccount], MailSource] = open_mailbox,
    backfill_days: int = DEFAULT_BACKFILL_DAYS,
) -> list[SyncReport]:
    reports = []
    accounts = session.exec(select(EmailAccount).where(EmailAccount.status == "active")).all()
    for account in accounts:
        try:
            mail = mail_factory(settings, session, account)
            owner = session.get(User, account.user_id)
            reports.append(
                sync_account(
                    session, account, mail,
                    own_names=owner.own_names_list if owner else (),
                    backfill_days=backfill_days,
                    raw_dir=settings.private_fixtures_dir if settings.debug_keep_raw else None,
                )
            )
        except (ReauthNeeded, RefreshError) as exc:
            session.rollback()
            account.status = "needs_reauth"
            account.last_error = "sign-in expired"
            session.add(account)
            session.commit()
            reports.append(SyncReport(account=account.email, error="needs_reauth"))
        except Exception as exc:  # keep syncing the other accounts
            session.rollback()
            log.exception("sync failed for account %s", account.id)
            account.last_error = type(exc).__name__
            session.add(account)
            session.commit()
            reports.append(SyncReport(account=account.email, error=type(exc).__name__))
    try:
        fx.convert_pending(session)  # USD purchases -> soles with the day's BCRP rate
    except Exception:
        session.rollback()
        log.exception("currency conversion failed; will retry on the next sync")
    return reports
