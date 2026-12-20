"""Money received that pays back part of an expense ("devoluciones").

Someone pays S/ 400 for a group dinner and friends send their share later. Each of those
incomes can be linked to the dinner. Then:

- the income still shows as "+ S/ 100" on the day it arrived (it's good to see who paid back);
- the dinner counts as spending net of it (S/ 400 - 300 = S/ 100), on the dinner's own day
  and in the dinner's category, so totals, charts and the budget show what it really cost;
- linking is optional, can be done when adding the income or later from either side, and
  undone at any time.

Rules: only money received (`p2p_transfer_in`) can be a refund, only of something that counts
as spending, both with an amount in soles, and what's paid back on an expense can't add up to
more than the expense. The sum is saved on the expense (`refunded_cents`) and recomputed here
whenever it can change.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from sqlmodel import Session, select

from app.categorize import categories_for
from app.config import LIMA_TZ
from app.models import Transaction
from app.normalize.money import format_money
from app.reports import counts_as_spending, lima_start
from app.web.strings import T

INCOME = "p2p_transfer_in"
FREE_INCOMES_SHOWN = 30


class LinkError(ValueError):
    """Why a link can't be made; the message is shown to the person."""


def is_income(tx: Transaction) -> bool:
    return tx.type == INCOME


def soles(cents: int) -> str:
    return format_money(Decimal(cents) / 100, "PEN")


def refunds_of(session: Session, expense: Transaction) -> list[Transaction]:
    if expense.id is None:
        return []
    return list(session.exec(
        select(Transaction).where(Transaction.refund_for_id == expense.id).order_by(Transaction.occurred_at)
    ).all())


def refresh(session: Session, expense_id: int | None) -> None:
    """Recompute what was paid back on an expense (not committed)."""
    if expense_id is None:
        return
    expense = session.get(Transaction, expense_id)
    if expense is None:
        return
    total = sum((tx.soles_cents or 0) for tx in refunds_of(session, expense) if not tx.is_excluded)
    expense.refunded_cents = total or None
    session.add(expense)


def _paid_back_by_others(session: Session, expense: Transaction, income: Transaction) -> int:
    return sum((tx.soles_cents or 0) for tx in refunds_of(session, expense)
               if not tx.is_excluded and tx.id != income.id)


def can_be_refunded(session: Session, expense: Transaction) -> bool:
    categories = {c.id: c for c in categories_for(session, expense.user_id)}
    return counts_as_spending(expense, categories.get(expense.category_id)) and expense.soles_cents is not None


def check(session: Session, income: Transaction, expense: Transaction) -> None:
    """Raise LinkError if `income` can't pay back `expense`. `income` may not be saved yet."""
    if income.user_id != expense.user_id or not is_income(income):
        raise LinkError(T["refund_err_not_income"])
    if not can_be_refunded(session, expense):
        raise LinkError(T["refund_err_not_spending"])
    if income.soles_cents is None:
        raise LinkError(T["refund_err_no_rate"])
    left = expense.soles_cents - _paid_back_by_others(session, expense, income)
    if income.soles_cents > left:
        raise LinkError(T["refund_err_too_much"].format(merchant=expense.merchant, left=soles(max(left, 0))))


def link(session: Session, income: Transaction, expense: Transaction) -> None:
    """Make `income` a refund of `expense` (moving it if it was linked elsewhere). Commits."""
    check(session, income, expense)
    old = income.refund_for_id
    income.refund_for_id = expense.id
    session.add(income)
    session.flush()
    refresh(session, expense.id)
    if old and old != expense.id:
        refresh(session, old)
    session.commit()


def unlink(session: Session, income: Transaction) -> None:
    """The income stops being a refund. Commits."""
    old = income.refund_for_id
    income.refund_for_id = None
    session.add(income)
    session.flush()
    refresh(session, old)
    session.commit()


def before_delete(session: Session, tx: Transaction) -> None:
    """Undo the links of a movement about to be deleted (not committed)."""
    for income in refunds_of(session, tx):
        income.refund_for_id = None
        session.add(income)
    if tx.refund_for_id:
        old = tx.refund_for_id
        tx.refund_for_id = None
        session.add(tx)
        session.flush()
        refresh(session, old)


def expenses_on(session: Session, user_id: int, day: date) -> list[Transaction]:
    """The expenses of one Lima day that can still be paid back, earliest first."""
    txs = session.exec(
        select(Transaction)
        .where(Transaction.user_id == user_id, Transaction.occurred_at >= lima_start(day),
               Transaction.occurred_at < lima_start(day + timedelta(days=1)))
        .order_by(Transaction.occurred_at)
    ).all()
    categories = {c.id: c for c in categories_for(session, user_id)}
    return [tx for tx in txs
            if counts_as_spending(tx, categories.get(tx.category_id)) and tx.soles_cents is not None]


def free_incomes(session: Session, user_id: int) -> list[Transaction]:
    """Recent money received that isn't a refund of anything yet, newest first."""
    return list(session.exec(
        select(Transaction)
        .where(Transaction.user_id == user_id, Transaction.type == INCOME, Transaction.refund_for_id.is_(None),
               Transaction.is_excluded.is_(False))
        .order_by(Transaction.occurred_at.desc())
        .limit(FREE_INCOMES_SHOWN)
    ).all())


def left_to_pay_back(expense: Transaction) -> int:
    return max((expense.soles_cents or 0) - (expense.refunded_cents or 0), 0)


def link_notes(session: Session, txs: list[Transaction]) -> dict[int, str]:
    """The small line under a movement in lists: what it's linked to."""
    targets_ids = {tx.refund_for_id for tx in txs if tx.refund_for_id}
    targets = {t.id: t for t in session.exec(select(Transaction).where(Transaction.id.in_(targets_ids))).all()} \
        if targets_ids else {}
    notes: dict[int, str] = {}
    for tx in txs:
        if tx.refund_for_id and tx.refund_for_id in targets:
            notes[tx.id] = T["refund_note_income"].format(merchant=targets[tx.refund_for_id].merchant)
        elif tx.refunded_cents:
            notes[tx.id] = T["refund_note_expense"].format(amount=soles(tx.refunded_cents))
    return notes


def local_day(tx: Transaction) -> date:
    return tx.occurred_at.astimezone(LIMA_TZ).date()
