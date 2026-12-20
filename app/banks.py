"""Bank email templates the app knows how to read.

Onboarding shows these as choices. When the user confirms a real sample of one,
it becomes a TrackingRule for that Gmail account.
"""

from __future__ import annotations

from dataclasses import dataclass

BCP_SENDER = "notificaciones@notificacionesbcp.com.pe"
INTERBANK_SENDER = "servicioalcliente@netinterbank.com.pe"


@dataclass(frozen=True)
class BankTemplate:
    id: str
    bank: str  # shown in the bank picker
    label: str  # Spanish, shown in the UI
    source: str
    sender_address: str
    subject_pattern: str  # Gmail subject: search phrase
    parser_id: str

    def gmail_query(self) -> str:
        return f'from:{self.sender_address} subject:"{self.subject_pattern}"'


TEMPLATES: dict[str, BankTemplate] = {
    t.id: t
    for t in [
        BankTemplate(
            id="bcp_debit_purchase",
            bank="BCP",
            label="Consumos con tarjeta de débito BCP",
            source="BCP",
            sender_address=BCP_SENDER,
            subject_pattern="Realizaste un consumo con tu Tarjeta de Débito BCP",
            parser_id="bcp_debit_purchase",
        ),
        BankTemplate(
            id="interbank_card_purchase",
            bank="Interbank",
            label="Consumos con tarjeta Interbank (crédito y débito)",
            source="Interbank",
            sender_address=INTERBANK_SENDER,
            subject_pattern="realizaste un consumo con tu Tarjeta Interbank",
            parser_id="interbank_card_purchase",
        ),
        BankTemplate(
            id="plin_payment",
            bank="Plin (Interbank)",
            label="Constancias de pago Plin",
            source="Interbank",
            sender_address=INTERBANK_SENDER,
            subject_pattern="Constancia de Pago Plin",
            parser_id="plin_payment",
        ),
    ]
}

BANKS: list[str] = list(dict.fromkeys(t.bank for t in TEMPLATES.values()))


def templates_for_banks(banks: list[str]) -> list[BankTemplate]:
    return [t for t in TEMPLATES.values() if t.bank in banks]
