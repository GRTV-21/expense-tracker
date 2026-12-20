"""Category lookup and the user's "always categorize <merchant> as <category>" rules.

Order (CLAUDE.md section 9): user MerchantRule -> built-in rules (already applied by the
parser through clean_merchant) -> "Other".
"""

from __future__ import annotations

from sqlmodel import Session, select

from app.models import Category, MerchantRule, Transaction
from app.normalize import categories as cat
from app.parsers.base import fold


def merchant_key(merchant: str) -> str:
    return " ".join(fold(merchant).split())


def categories_for(session: Session, user_id: int) -> list[Category]:
    return list(
        session.exec(
            select(Category).where((Category.user_id.is_(None)) | (Category.user_id == user_id)).order_by(Category.id)
        ).all()
    )


def category_id_by_name(session: Session, user_id: int, name: str) -> int:
    by_name = {c.name: c.id for c in categories_for(session, user_id)}
    return by_name.get(name) or by_name[cat.OTHER]


def user_rule_for(session: Session, user_id: int, merchant: str) -> MerchantRule | None:
    return session.exec(
        select(MerchantRule).where(MerchantRule.user_id == user_id, MerchantRule.pattern == merchant_key(merchant))
    ).first()


def resolve_category_id(session: Session, user_id: int, merchant: str, default_name: str) -> int:
    rule = user_rule_for(session, user_id, merchant)
    if rule:
        return rule.category_id
    return category_id_by_name(session, user_id, default_name)


def set_category(
    session: Session, tx: Transaction, category_id: int, always_for_merchant: bool = False
) -> int:
    """Recategorize one transaction, optionally saving a rule and applying it to the
    user's other transactions with the same merchant. Returns how many changed."""
    tx.category_id = category_id
    session.add(tx)
    changed = 1
    if always_for_merchant:
        key = merchant_key(tx.merchant)
        rule = user_rule_for(session, tx.user_id, tx.merchant)
        if rule is None:
            rule = MerchantRule(user_id=tx.user_id, pattern=key, merchant_clean=tx.merchant, category_id=category_id)
        rule.category_id = category_id
        session.add(rule)
        others = session.exec(
            select(Transaction).where(Transaction.user_id == tx.user_id, Transaction.id != tx.id)
        ).all()
        for other in others:
            if merchant_key(other.merchant) == key and other.category_id != category_id:
                other.category_id = category_id
                session.add(other)
                changed += 1
    session.commit()
    return changed
