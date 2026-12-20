"""Phase 0 entry point: fetch recent bank emails, parse them, print a table, write a CSV.

Usage:
    python -m scripts.prototype_fetch                 # last 30 days
    python -m scripts.prototype_fetch --days 90
    python -m scripts.prototype_fetch --reauth        # force Google sign-in again
    python -m scripts.prototype_fetch --save-raw      # keep raw emails in fixtures/private/ (git-ignored)
"""

from __future__ import annotations

import argparse
import csv
import sys
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

from app.auth.google import ConfigError, get_credentials
from app.config import PROJECT_ROOT, get_settings
from app.ingest.gmail_client import GmailClient, sender_address
from app.normalize.money import format_money
from app.parsers.base import ParsedTransaction, RawEmail
from app.parsers.registry import parse_email

# Known bank senders, limited to the alert subjects we have parsers for (other emails
# from these senders are promotions or statements). Use --query to look wider, e.g.
# --query "from:notificacionesbcp.com.pe" to discover new BCP templates.
BANK_SENDERS = [
    "notificaciones@notificacionesbcp.com.pe",  # BCP
    "servicioalcliente@netinterbank.com.pe",  # Interbank (cards and Plin)
]
DEFAULT_QUERY = (
    f"from:({' OR '.join(BANK_SENDERS)}) "
    'subject:("realizaste un consumo" OR "Constancia de Pago Plin")'
)

TOTAL_GROUPS = {"business": "Purchases", "person": "Transfers to people", "self": "Own transfers (not spending)"}

CSV_FIELDS = [
    "occurred_at", "source", "type", "amount", "currency", "merchant", "merchant_raw",
    "category", "counterparty_type", "payment_processor", "instrument_label",
    "instrument_last4", "operation_id", "parser_id", "gmail_message_id",
]


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    settings = get_settings()

    try:
        creds = get_credentials(settings, force_reauth=args.reauth)
    except ConfigError as exc:
        print(f"Setup needed: {exc}", file=sys.stderr)
        return 2

    gmail = GmailClient(creds)
    query = f"{args.query or DEFAULT_QUERY} newer_than:{args.days}d"
    print(f"Connected to {gmail.account_email()}")
    print(f"Searching: {query}")

    ids = list(gmail.search(query))
    print(f"Found {len(ids)} matching emails. Reading them...\n")

    transactions: dict[tuple, ParsedTransaction] = {}
    duplicates = 0
    problems: list[tuple[RawEmail, str, str]] = []  # (email, status, detail)
    senders: Counter = Counter()

    for i, message_id in enumerate(ids, 1):
        email = gmail.get(message_id)
        if args.save_raw or settings.debug_keep_raw:
            _save_raw(settings.private_fixtures_dir, email)
        result = parse_email(email, own_names=settings.own_account_names)
        senders[(sender_address(email.sender), email.subject, result.parser_id or "-")] += 1

        if result.status == "parsed":
            tx = result.transaction
            if tx.dedupe_key in transactions:
                duplicates += 1
            else:
                transactions[tx.dedupe_key] = tx
        else:
            problems.append((email, result.status, result.error or "no parser matched"))
        print(f"\r  {i}/{len(ids)}", end="", flush=True)
    print("\n")

    rows = sorted(transactions.values(), key=lambda t: t.occurred_at)
    _print_table(rows)
    _print_totals(rows)
    if not settings.own_account_names:
        print("  Tip: set OWN_ACCOUNT_NAMES in .env so transfers to your own accounts aren't counted.")
    _print_senders(senders)
    _print_problems(problems)

    csv_path = Path(args.csv) if args.csv else PROJECT_ROOT / "transactions.csv"
    _write_csv(csv_path, rows)
    print(f"\n{len(rows)} transactions, {duplicates} duplicates skipped, {len(problems)} emails need review.")
    print(f"CSV written to {csv_path}")
    return 0


def _parse_args(argv):
    p = argparse.ArgumentParser(description="Phase 0: fetch and parse bank notification emails.")
    p.add_argument("--days", type=int, default=30, help="how many days back to search (default 30)")
    p.add_argument("--query", help="override the Gmail search query (without the date filter)")
    p.add_argument("--csv", help="output CSV path (default: transactions.csv)")
    p.add_argument("--reauth", action="store_true", help="sign in with Google again")
    p.add_argument("--save-raw", action="store_true",
                   help="save raw emails to fixtures/private/ (git-ignored, local only)")
    return p.parse_args(argv)


def _print_table(rows: list[ParsedTransaction]) -> None:
    header = f"{'Date (Lima)':<17} {'Source':<9} {'Type':<20} {'Amount':>12}  {'Merchant':<26} {'Card/account':<28} {'Op #':<10} Category"
    print(header)
    print("-" * len(header))
    for t in rows:
        print(
            f"{t.occurred_at:%Y-%m-%d %H:%M} {t.source:<9} {t.type[:20]:<20} "
            f"{format_money(t.amount, t.currency):>12}  {t.merchant[:26]:<26} "
            f"{(t.instrument_label or '')[:28]:<28} {(t.operation_id or ''):<10} {t.category}"
        )
    if not rows:
        print("(no transactions)")


def _print_totals(rows: list[ParsedTransaction]) -> None:
    totals: dict[tuple[str, str], Decimal] = defaultdict(Decimal)
    for t in rows:
        group = TOTAL_GROUPS.get(t.counterparty_type, "Purchases")
        totals[(group, t.currency)] += t.amount  # never mix PEN and USD
    if totals:
        print("\nTotals")
        order = list(TOTAL_GROUPS.values())
        for (group, currency), amount in sorted(totals.items(), key=lambda kv: (order.index(kv[0][0]), kv[0][1])):
            print(f"  {group:<29} {format_money(amount, currency):>14}")


def _print_senders(senders: Counter) -> None:
    # Shows which senders/subjects each parser handled; "-" means no parser yet.
    print("\nSenders and subjects seen")
    for (address, subject, parser_id), n in senders.most_common():
        print(f"  {n:>3} x  {address:<40} {subject[:50]:<50} -> {parser_id}")


def _print_problems(problems) -> None:
    if not problems:
        return
    print("\nEmails that need review (no body shown; rerun with --save-raw to inspect locally)")
    for email, status, detail in problems:
        print(f"  [{status}] {email.message_id}  {sender_address(email.sender)}  {email.subject[:50]!r}: {detail}")


def _write_csv(path: Path, rows: list[ParsedTransaction]) -> None:
    with path.open("w", newline="", encoding="utf-8-sig") as f:  # utf-8-sig so Excel shows accents
        writer = csv.DictWriter(f, fieldnames=CSV_FIELDS)
        writer.writeheader()
        for t in rows:
            row = {name: getattr(t, name) for name in CSV_FIELDS}
            row["occurred_at"] = t.occurred_at.isoformat()
            row["amount"] = f"{t.amount:.2f}"
            writer.writerow(row)


def _save_raw(folder: Path, email: RawEmail) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    if email.html:
        (folder / f"{email.message_id}.html").write_text(email.html, encoding="utf-8")
    if email.text:
        (folder / f"{email.message_id}.txt").write_text(email.text, encoding="utf-8")


if __name__ == "__main__":
    sys.exit(main())
