"""Spot transfers to the user's own accounts (e.g. Plin from Interbank to their own Yape).

Those aren't spending: the money is still the user's. Counting them would double-count
whatever is later bought from the other account (CLAUDE.md sections 7 and 11).

The user's names come from OWN_ACCOUNT_NAMES in .env, written the way banks print
them ("Maria F Lopez G"). Matching is exact after ignoring case, accents, dots and
extra spaces, so a different person with a similar name is never excluded by mistake.
"""

from __future__ import annotations

import re
from dataclasses import replace

from app.normalize.categories import OWN_TRANSFERS
from app.parsers.base import ParsedTransaction, fold


def normalize_name(name: str) -> str:
    return re.sub(r"\s+", " ", fold(name).replace(".", " ")).strip()


def is_own_name(name: str, own_names: tuple[str, ...]) -> bool:
    target = normalize_name(name)
    return bool(target) and any(target == normalize_name(own) for own in own_names if own.strip())


def mark_own_transfer(tx: ParsedTransaction, own_names: tuple[str, ...]) -> ParsedTransaction:
    if tx.counterparty_type == "person" and is_own_name(tx.merchant, own_names):
        return replace(tx, type="own_account_transfer", category=OWN_TRANSFERS, counterparty_type="self")
    return tx
