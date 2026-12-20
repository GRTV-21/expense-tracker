"""Interbank Plin payment receipt ("Constancia de Pago Plin"), CLAUDE.md section 4.2.

Sender: servicioalcliente@netinterbank.com.pe
Subject: "Constancia de Pago Plin"
"Destino" is "Plin" or "Yape" (Plin can pay Yape users). Real emails show the
charged account without digits ("Cuenta Simple").
"""

from __future__ import annotations

from app.normalize.categories import TRANSFERS_TO_PEOPLE
from app.normalize.dates import DateParseError, parse_spanish_datetime
from app.normalize.money import MoneyParseError, parse_money
from app.parsers.base import (
    ParsedTransaction,
    ParseError,
    RawEmail,
    find_value,
    last4,
    require,
    make_instrument_label,
)


class PlinPaymentParser:
    id = "plin_payment"
    source = "Interbank"

    def matches(self, msg: RawEmail) -> bool:
        return "constancia de pago plin" in msg.folded

    def parse(self, msg: RawEmail) -> ParsedTransaction:
        lines = msg.lines

        try:
            money = parse_money(require(find_value(lines, "Monto y moneda"), "Monto y moneda"))
        except MoneyParseError as exc:
            raise ParseError(f"bad amount: {exc}") from exc

        try:
            occurred_at = parse_spanish_datetime(require(find_value(lines, "Fecha y hora"), "Fecha y hora"))
        except DateParseError as exc:
            raise ParseError(f"bad date: {exc}") from exc

        recipient = require(find_value(lines, "Destinatario"), "Destinatario")

        account_last4 = last4(find_value(lines, "Cuenta cargo"))
        label = make_instrument_label(self.source, account_last4)

        return ParsedTransaction(
            source=self.source,
            type="p2p_transfer_out",
            amount=money.amount,
            currency=money.currency,
            merchant_raw=recipient,
            merchant=recipient,
            category=TRANSFERS_TO_PEOPLE,
            # Plin can also pay businesses by QR; revisit when we see one of those emails.
            counterparty_type="person",
            occurred_at=occurred_at,
            instrument_label=label,
            instrument_last4=account_last4,
            operation_id=find_value(lines, "Código de operación"),
            parser_id=self.id,
            gmail_message_id=msg.message_id,
        )
