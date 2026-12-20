"""A person's data as a whole: download it, or delete all of it ("Eliminar mi cuenta").

Deleting removes everything the app keeps about the person: movements, the bank emails'
metadata, Gmail accounts (their encrypted tokens), tracking rules, merchant rules, budgets
and their own categories. The owner's row (user 1) is emptied instead of deleted, because
the app expects it to exist; signing in again starts from zero either way.
Shared data (default categories, exchange rates) is not touched.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Iterable
from dataclasses import dataclass

from sqlmodel import Session, delete, func, select

from app.categorize import categories_for
from app.config import LIMA_TZ
from app.models import (
    DEFAULT_USER_ID,
    Budget,
    Category,
    EmailAccount,
    EmailMessage,
    MerchantRule,
    TrackingRule,
    Transaction,
    User,
)
from app.web import strings


@dataclass
class UserData:
    transactions: int
    manual: int
    accounts: list[EmailAccount]
    rules: int  # "always categorize" rules


def user_data(session: Session, user_id: int) -> UserData:
    count = lambda *where: session.exec(select(func.count()).select_from(Transaction).where(*where)).one()  # noqa: E731
    return UserData(
        transactions=count(Transaction.user_id == user_id),
        manual=count(Transaction.user_id == user_id, Transaction.is_manual),
        accounts=list(session.exec(select(EmailAccount).where(EmailAccount.user_id == user_id)).all()),
        rules=session.exec(select(func.count()).select_from(MerchantRule).where(MerchantRule.user_id == user_id)).one(),
    )


def delete_user(session: Session, user: User) -> int:
    """Delete everything about this person. Returns how many movements were deleted.

    Revoke the Google tokens before calling this (they're deleted here).
    """
    uid = user.id
    account_ids = select(EmailAccount.id).where(EmailAccount.user_id == uid)
    deleted = session.exec(select(func.count()).select_from(Transaction).where(Transaction.user_id == uid)).one()
    session.exec(delete(Transaction).where(Transaction.user_id == uid))
    session.exec(delete(EmailMessage).where(EmailMessage.email_account_id.in_(account_ids)))
    session.exec(delete(TrackingRule).where(TrackingRule.user_id == uid))
    session.exec(delete(MerchantRule).where(MerchantRule.user_id == uid))
    session.exec(delete(Budget).where(Budget.user_id == uid))
    session.exec(delete(Category).where(Category.user_id == uid))
    session.exec(delete(EmailAccount).where(EmailAccount.user_id == uid))
    if uid == DEFAULT_USER_ID:
        user.email, user.display_name, user.own_names, user.budget_limits_view = None, "", None, None
        session.add(user)
    else:
        session.delete(user)
    session.commit()
    return deleted


CSV_HEADER = ["fecha", "hora", "comercio_o_persona", "monto", "moneda", "monto_en_soles", "tipo_de_cambio",
              "categoria", "tipo", "tarjeta_o_cuenta", "numero_de_operacion", "cuenta_como_gasto", "notas",
              "devuelto_en_soles", "devolucion_de"]


def _cell(value: object) -> str:
    """Text a spreadsheet won't run as a formula (merchant names come from emails)."""
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def export_csv(session: Session, user_id: int) -> str:
    from app.reports import counts_as_spending

    by_id = {c.id: c for c in categories_for(session, user_id)}
    txs: Iterable[Transaction] = session.exec(
        select(Transaction).where(Transaction.user_id == user_id).order_by(Transaction.occurred_at)
    ).all()
    txs = list(txs)
    # "devolucion_de": the expense an income pays back, as "<date> <merchant>"
    by_tx = {tx.id: tx for tx in txs}
    refund_of = {tx.refund_for_id: f"{by_tx[tx.refund_for_id].occurred_at.astimezone(LIMA_TZ):%Y-%m-%d} "
                                   f"{by_tx[tx.refund_for_id].merchant}"
                 for tx in txs if tx.refund_for_id in by_tx}
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(CSV_HEADER)
    for tx in txs:
        at = tx.occurred_at.astimezone(LIMA_TZ)
        category = by_id.get(tx.category_id)
        pen = tx.pen_amount
        writer.writerow([_cell(v) for v in (
            at.strftime("%Y-%m-%d"), at.strftime("%H:%M"), tx.merchant, f"{tx.amount:.2f}", tx.currency,
            f"{pen:.2f}" if pen is not None else "", tx.fx_rate or "",
            strings.category_name(category.name) if category else "", strings.type_name(tx.type),
            tx.instrument_label or tx.source, tx.operation_id or "",
            "sí" if counts_as_spending(tx, category) else "no", tx.notes or "",
            f"{tx.refunded:.2f}" if tx.refunded_cents else "", refund_of.get(tx.refund_for_id, ""),
        )])
    return "﻿" + out.getvalue()  # BOM so Excel reads the accents right
