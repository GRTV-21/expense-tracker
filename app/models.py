"""Database tables (CLAUDE.md section 7).

Money is stored as integer cents, never as float. Datetimes are timezone-aware
(stored as UTC, read back in Lima time). Only the last 4 digits of any card or
account number are ever stored. Email bodies are never stored.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Column, UniqueConstraint
from sqlmodel import Field, Session, SQLModel, select

from app.db import UTCDateTime, utcnow
from app.normalize import categories as cat

DEFAULT_USER_ID = 1  # the owner: the first email in ALLOWED_EMAILS takes over this user


def _dt(nullable: bool = True):
    return Field(default=None, sa_column=Column(UTCDateTime(), nullable=nullable))


class User(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    email: str | None = Field(default=None, unique=True, index=True)  # Google sign-in, lowercased
    display_name: str = ""
    # The person's own names as banks print them, comma-separated. Transfers to these
    # names (e.g. Plin to their own Yape) are not spending.
    own_names: str | None = None
    # How Presupuesto shows the category limits: "panel" (rings and charts, the default) or "list" (plain bars).
    budget_limits_view: str | None = None
    timezone: str = "America/Lima"
    created_at: datetime = Field(default_factory=utcnow, sa_column=Column(UTCDateTime(), nullable=False))

    @property
    def own_names_list(self) -> tuple[str, ...]:
        return tuple(n.strip() for n in (self.own_names or "").split(",") if n.strip())


class EmailAccount(SQLModel, table=True):
    __table_args__ = (UniqueConstraint("user_id", "email"),)

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    email: str
    provider: str = "gmail"
    encrypted_token: str | None = None  # Fernet-encrypted OAuth credentials JSON
    status: str = "active"  # active | needs_reauth | disconnected
    last_synced_at: datetime | None = _dt()
    last_error: str | None = None  # short message, never an email body or token
    created_at: datetime = Field(default_factory=utcnow, sa_column=Column(UTCDateTime(), nullable=False))


class TrackingRule(SQLModel, table=True):
    """A bank email template the user confirmed from a real sample (onboarding)."""

    __table_args__ = (UniqueConstraint("email_account_id", "template_id"),)

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    email_account_id: int = Field(foreign_key="emailaccount.id", index=True)
    template_id: str  # key in app.banks.TEMPLATES
    source: str
    sender_address: str
    subject_pattern: str
    parser_id: str
    confirmed_at: datetime = Field(default_factory=utcnow, sa_column=Column(UTCDateTime(), nullable=False))
    enabled: bool = True
    # Each rule tracks its own sync, so a bank added later still gets its history backfilled.
    last_synced_at: datetime | None = _dt()


class EmailMessage(SQLModel, table=True):
    """One bank email we looked at. Only metadata: no body is stored."""

    __table_args__ = (UniqueConstraint("email_account_id", "gmail_message_id"),)

    id: int | None = Field(default=None, primary_key=True)
    email_account_id: int = Field(foreign_key="emailaccount.id", index=True)
    gmail_message_id: str
    sender: str
    subject: str
    received_at: datetime | None = _dt()
    parse_status: str  # parsed | duplicate | unparsed | error | ignored
    parser_id: str | None = None
    error: str | None = None  # parser message; never contains the body


class Category(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    user_id: int | None = Field(default=None, foreign_key="user.id")  # NULL = built-in
    name: str  # stable English key; the UI translates it
    icon: str = ""
    parent_id: int | None = Field(default=None, foreign_key="category.id")
    is_spending: bool = True  # False for own-account transfers


class Transaction(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    email_message_id: int | None = Field(default=None, foreign_key="emailmessage.id")
    source: str
    type: str
    amount_cents: int  # always positive; the type says the direction
    currency: str  # PEN | USD
    merchant_raw: str = ""
    merchant: str
    category_id: int | None = Field(default=None, foreign_key="category.id", index=True)
    counterparty_type: str = "business"  # business | person | self
    payment_processor: str | None = None
    instrument_label: str | None = None  # "BCP ****4321"
    instrument_last4: str | None = None
    operation_id: str | None = None
    occurred_at: datetime = Field(sa_column=Column(UTCDateTime(), nullable=False, index=True))
    # USD only: the day's BCRP rate used and the amount in soles. Saved once, never recalculated.
    fx_rate: str | None = None  # "3.454" soles per dollar
    pen_cents: int | None = None
    is_manual: bool = False
    is_excluded: bool = False
    notes: str | None = None
    # Money received that pays back part of an expense (a friend's share of a dinner): the
    # expense it belongs to. The income still shows as "+ S/ 100" on its own day; the expense
    # counts net of it (app/refunds.py).
    refund_for_id: int | None = Field(default=None, foreign_key="transaction.id", index=True)
    # On an expense: soles paid back by the incomes linked to it. A saved sum, kept in step by
    # app/refunds.refresh() whenever a link, an income's exclusion or a deletion changes it.
    refunded_cents: int | None = None
    # Same alert in two inboxes -> same key. NULL for manual entries.
    dedupe_key: str | None = Field(default=None, unique=True)
    created_at: datetime = Field(default_factory=utcnow, sa_column=Column(UTCDateTime(), nullable=False))

    @property
    def amount(self) -> Decimal:
        return (Decimal(self.amount_cents) / 100).quantize(Decimal("0.01"))

    @property
    def pen_amount(self) -> Decimal | None:
        """The amount in soles: PEN as is, USD converted. None while a USD rate is missing."""
        if self.currency == "PEN":
            return self.amount
        if self.pen_cents is None:
            return None
        return (Decimal(self.pen_cents) / 100).quantize(Decimal("0.01"))

    @property
    def soles_cents(self) -> int | None:
        """The amount in soles, in cents. None while a USD rate is missing."""
        return self.amount_cents if self.currency == "PEN" else self.pen_cents

    @property
    def refunded(self) -> Decimal:
        return (Decimal(self.refunded_cents or 0) / 100).quantize(Decimal("0.01"))

    @property
    def spent_pen(self) -> Decimal | None:
        """What an expense really cost, in soles: its amount minus what was paid back."""
        cents = self.soles_cents
        if cents is None:
            return None
        return (Decimal(max(cents - (self.refunded_cents or 0), 0)) / 100).quantize(Decimal("0.01"))


class ExchangeRate(SQLModel, table=True):
    """BCRP interbank USD->PEN rate (sell), one row per business day it was published."""

    day: date = Field(primary_key=True)
    rate: str  # "3.454"
    source: str = "BCRP PD04638PD"


class MerchantRule(SQLModel, table=True):
    """'Always categorize <merchant> as <category>'. Checked before the built-in rules."""

    __table_args__ = (UniqueConstraint("user_id", "pattern"),)

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    pattern: str  # clean merchant name, compared ignoring case and accents
    merchant_clean: str | None = None
    category_id: int = Field(foreign_key="category.id")


class Budget(SQLModel, table=True):
    """A monthly spending cap in soles: the total (`category_id` NULL) or one category's limit.

    The period is shared by all of a person's rows (`start_day`, kept equal on every save).
    At most one row per (user, category); the app enforces it for the total, because a
    UNIQUE constraint treats NULLs as different on SQLite.
    """

    __table_args__ = (UniqueConstraint("user_id", "category_id"),)

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    category_id: int | None = Field(default=None, foreign_key="category.id")
    period: str = "monthly"
    amount_cents: int
    currency: str = "PEN"
    start_day: int = 1  # 1-31; a day past the end of a short month means that month's last day

    @property
    def amount(self) -> Decimal:
        return (Decimal(self.amount_cents) / 100).quantize(Decimal("0.01"))


def to_cents(amount: Decimal) -> int:
    cents = amount * 100
    if cents != cents.to_integral_value():
        raise ValueError(f"amount has more than 2 decimals: {amount}")
    return int(cents)


def seed_defaults(session: Session, owner_names: tuple[str, ...] = ()) -> None:
    owner = session.get(User, DEFAULT_USER_ID)
    if owner is None:
        owner = User(id=DEFAULT_USER_ID, display_name="")
    if owner.own_names is None and owner_names:  # from OWN_ACCOUNT_NAMES, once
        owner.own_names = ", ".join(owner_names)
    session.add(owner)
    existing = set(session.exec(select(Category.name).where(Category.user_id.is_(None))).all())
    for name in cat.DEFAULT_CATEGORIES:
        if name not in existing:
            session.add(Category(name=name))
    if cat.OWN_TRANSFERS not in existing:
        session.add(Category(name=cat.OWN_TRANSFERS, is_spending=False))
    session.commit()
