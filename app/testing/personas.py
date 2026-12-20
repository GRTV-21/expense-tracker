"""Five synthetic people for end-to-end tests, each covering different cases.

Their bank alerts are built relative to "now" (Lima time) and served by the fake
mailbox, then imported by the real sync, so what the browser shows comes from the
same code path as a real Gmail account. Everything is made up: names, cards,
operation numbers.

    ana    BCP debit, normal month. Two inboxes get the same alert (must be saved once),
           a Plin paid with the debit card, and one email the parser can't read.
    bruno  Interbank card + Plin. A Plin to his own Yape (not spending) and one to a person.
    carla  Dollars: a purchase converted with the day's rate, one still waiting for a rate.
    diego  Already over his monthly budget and over a category limit.
    elena  New: a mailbox with no banks chosen yet (onboarding), plus an expired inbox.

    bruno and carla also share an Interbank card (****8888): the same alert reaches each
    of them, and each must see it (it's a duplicate only within one person).

Totals the tests rely on (only today's alerts, so the day of the month doesn't matter):
    ana today S/ 36.50 · bruno today S/ 59.60 · diego this period S/ 230.00 of S/ 100.00
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from sqlmodel import Session

from app.banks import TEMPLATES
from app.categorize import category_id_by_name
from app.models import DEFAULT_USER_ID, Budget, EmailAccount, ExchangeRate, TrackingRule, User
from app.normalize import categories as cat
from app.parsers.base import RawEmail
from app.testing import fake_mail as fm

DOMAIN = "e2e.test"  # reserved for testing (RFC 2606): never a real mailbox
USD_RATE = "3.500"


@dataclass
class Persona:
    key: str
    name: str
    own_names: str = ""
    # inbox email -> (status, template ids already confirmed)
    accounts: dict[str, tuple[str, list[str]]] = field(default_factory=dict)

    @property
    def email(self) -> str:
        return f"{self.key}@{DOMAIN}"


PERSONAS: list[Persona] = [
    Persona("ana", "Ana", accounts={
        f"ana@{DOMAIN}": ("active", ["bcp_debit_purchase"]),
        f"ana.trabajo@{DOMAIN}": ("active", ["bcp_debit_purchase"]),
    }),
    Persona("bruno", "Bruno", own_names="BRUNO PRUEBA RAMOS", accounts={
        f"bruno@{DOMAIN}": ("active", ["interbank_card_purchase", "plin_payment"]),
    }),
    Persona("carla", "Carla", accounts={
        f"carla@{DOMAIN}": ("active", ["interbank_card_purchase"]),
    }),
    Persona("diego", "Diego", accounts={
        f"diego@{DOMAIN}": ("active", ["bcp_debit_purchase"]),
    }),
    Persona("elena", "Elena", accounts={
        f"elena@{DOMAIN}": ("active", []),
        f"elena.antigua@{DOMAIN}": ("needs_reauth", []),
    }),
]
BY_KEY = {p.key: p for p in PERSONAS}
ALLOWED_EMAILS = [p.email for p in PERSONAS]  # ana first: she is the owner (user 1)


# --- dates relative to now ------------------------------------------------------------


def _today(now: datetime, minutes_ago: int) -> datetime:
    """A moment earlier today, never before midnight (tests may run at 00:05)."""
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return max(midnight, (now - timedelta(minutes=minutes_ago)).replace(second=0, microsecond=0))


def _ago(now: datetime, days: int, hour: int, minute: int) -> datetime:
    return (now - timedelta(days=days)).replace(hour=hour, minute=minute, second=0, microsecond=0)


def mailboxes(now: datetime) -> dict[str, list[RawEmail]]:
    """What each synthetic inbox holds, built for this moment (`now` in Lima time)."""
    bcp, ib, plin = fm.bcp_debit_purchase, fm.interbank_card_purchase, fm.plin_payment
    shared = dict(when=_ago(now, 3, 20, 10), amount="42.00", merchant="CINEPLANET ALCAZAR", last4="8888")
    tambo = dict(when=_today(now, 30), amount="4.00", merchant="IZI*TAMBO DELCA*0010392", last4="1111",
                 operation="910001", first_name="Ana")
    return {
        f"ana@{DOMAIN}": [
            bcp("ana-1", **tambo),
            bcp("ana-2", _today(now, 10), "32.50", "NIUBIZ*RAPPI PERU", "1111", "910002", "Ana"),
            bcp("ana-3", _ago(now, 1, 13, 5), "18.90", "IZI*INKAFARMA LARCO", "1111", "910003", "Ana"),
            bcp("ana-4", _ago(now, 3, 19, 40), "15.00", "PLIN-JUAN PRUEBA PEREZ", "1111", "910004", "Ana"),
            bcp("ana-5", _ago(now, 6, 8, 10), "12.40", "CABIFY", "1111", "910005", "Ana"),
            bcp("ana-6", _ago(now, 12, 20, 30), "145.60", "PLAZA VEA AV ARENALES", "1111", "910006", "Ana"),
            fm.bcp_unreadable("ana-bad", _ago(now, 2, 9, 0), "Ana"),
        ],
        # The same Tambo alert also reached her work inbox: it must be counted once.
        f"ana.trabajo@{DOMAIN}": [bcp("ana-trabajo-1", **tambo)],
        f"bruno@{DOMAIN}": [
            ib("bruno-1", _today(now, 40), "35.70", "SB118 - WONG SAN MIGUEL", "2222", first_name="Bruno"),
            plin("bruno-2", _today(now, 25), "200.00", "BRUNO PRUEBA RAMOS", "6666", "92000002", "Yape"),
            plin("bruno-3", _today(now, 15), "23.90", "MARIA FICTICIA LOPEZ", "6666", "92000003"),
            ib("bruno-4", _ago(now, 4, 18, 9), "60.00", "DBS CC PLAZA NORTE", "3333",
               product="Visa Débito Clásica", first_name="Bruno"),
            ib("bruno-shared", **shared, first_name="Bruno"),
        ],
        f"carla@{DOMAIN}": [
            ib("carla-1", _today(now, 50), "18.00", "STARBUCKS LARCOMAR", "5555", first_name="Carla"),
            ib("carla-2", _today(now, 20), "409.00", "AMAZON MKTPLACE", "5555", currency="USD", first_name="Carla"),
            # Yesterday: the only stored rate is today's, so this one waits ("sin TC").
            ib("carla-3", _ago(now, 1, 21, 15), "12.00", "NETFLIX.COM", "5555", currency="USD", first_name="Carla"),
            ib("carla-shared", **shared, first_name="Carla"),
        ],
        f"diego@{DOMAIN}": [
            bcp("diego-1", _today(now, 35), "150.00", "IZI*PLAZA VEA SURCO", "4444", "940001", "Diego"),
            bcp("diego-2", _today(now, 5), "80.00", "IZI*POLLERIA LA LENA", "4444", "940002", "Diego"),
        ],
        f"elena@{DOMAIN}": [
            bcp("elena-1", _today(now, 45), "28.00", "IZI*CINEPLANET ALCAZAR", "7777", "950002", "Elena"),
            bcp("elena-2", _ago(now, 2, 17, 30), "6.50", "IZI*TAMBO MIRAFLORES", "7777", "950001", "Elena"),
        ],
    }


def seed_people(session: Session, today: date) -> None:
    """Users, inboxes, confirmed banks, budgets and exchange rates (no transactions yet)."""
    for persona in PERSONAS:
        user = session.get(User, DEFAULT_USER_ID) if persona.key == "ana" else None
        user = user or User(display_name=persona.name)
        user.email, user.display_name = persona.email, persona.name
        user.own_names = persona.own_names or None
        session.add(user)
        session.commit()
        session.refresh(user)
        for inbox, (status, template_ids) in persona.accounts.items():
            account = EmailAccount(user_id=user.id, email=inbox, encrypted_token="fake", status=status,
                                   last_error="sign-in expired" if status == "needs_reauth" else None)
            session.add(account)
            session.commit()
            session.refresh(account)
            for template_id in template_ids:
                t = TEMPLATES[template_id]
                session.add(TrackingRule(user_id=user.id, email_account_id=account.id, template_id=t.id,
                                         source=t.source, sender_address=t.sender_address,
                                         subject_pattern=t.subject_pattern, parser_id=t.parser_id))
        if persona.key == "diego":
            restaurants = category_id_by_name(session, user.id, cat.RESTAURANTS_DELIVERY)
            session.add(Budget(user_id=user.id, amount_cents=100_00, start_day=1))
            session.add(Budget(user_id=user.id, category_id=restaurants, amount_cents=50_00, start_day=1))
    session.add(ExchangeRate(day=today, rate=USD_RATE))  # only today's: yesterday's USD purchase waits
    session.commit()
