"""BCP notification parsers.

Confirmed template: debit card purchase (CLAUDE.md section 4.1).
Sender: notificaciones@notificacionesbcp.com.pe
Subject: "Realizaste un consumo con tu Tarjeta de Débito BCP"
The same template is used for Plin payments to people charged to the debit card;
then "Empresa" reads "PLIN-<RECIPIENT NAME>".
"""

from __future__ import annotations

import re

from app.normalize.categories import TRANSFERS_TO_PEOPLE
from app.normalize.dates import DateParseError, parse_spanish_datetime
from app.normalize.merchants import clean_merchant
from app.normalize.money import MoneyParseError, parse_money
from app.parsers.base import (
    ParsedTransaction,
    ParseError,
    RawEmail,
    find_value,
    last4,
    make_instrument_label,
    require,
)

_INTRO_AMOUNT_RE = re.compile(r"Realizaste un consumo de\s+(.+?)\s+con tu", re.IGNORECASE)
_INTRO_MERCHANT_RE = re.compile(r"con tu Tarjeta de D[eé]bito BCP en\s+(.+?)\.?$", re.IGNORECASE | re.MULTILINE)
_PLIN_RECIPIENT_RE = re.compile(r"PLIN\s*-\s*(.+)$", re.IGNORECASE)


class BcpDebitPurchaseParser:
    id = "bcp_debit_purchase"
    source = "BCP"

    def matches(self, msg: RawEmail) -> bool:
        text = msg.folded
        return (
            "realizaste un consumo" in text
            and "tarjeta de debito" in text
            and ("bcp" in text or "bcp" in (msg.sender or "").lower())
        )

    def parse(self, msg: RawEmail) -> ParsedTransaction:
        lines = msg.lines

        # Amount: the table value is the source of truth; the intro sentence must agree.
        try:
            money = parse_money(require(find_value(lines, "Total del consumo"), "Total del consumo"))
        except MoneyParseError as exc:
            raise ParseError(f"bad amount: {exc}") from exc
        if intro := _INTRO_AMOUNT_RE.search(msg.plain):
            try:
                intro_money = parse_money(intro.group(1))
            except MoneyParseError as exc:
                raise ParseError(f"bad amount in intro sentence: {exc}") from exc
            if intro_money != money:
                raise ParseError(f"amount mismatch: table {money} vs intro {intro_money}")

        try:
            occurred_at = parse_spanish_datetime(require(find_value(lines, "Fecha y hora"), "Fecha y hora"))
        except DateParseError as exc:
            raise ParseError(f"bad date: {exc}") from exc

        merchant_raw = find_value(lines, "Empresa")
        if not merchant_raw and (m := _INTRO_MERCHANT_RE.search(msg.plain)):
            merchant_raw = m.group(1).strip()
        merchant_raw = require(merchant_raw, "Empresa")

        card_last4 = last4(find_value(lines, "Número de Tarjeta de Débito"))
        label = make_instrument_label(self.source, card_last4)

        # "PLIN-MIGUEL UCEDA": a Plin payment to a person charged to the debit card.
        if plin := _PLIN_RECIPIENT_RE.match(merchant_raw):
            tx_type, counterparty = "p2p_transfer_out", "person"
            merchant, category, processor = plin.group(1).strip().title(), TRANSFERS_TO_PEOPLE, "Plin"
        else:
            info = clean_merchant(merchant_raw)
            tx_type, counterparty = "debit_card_purchase", "business"
            merchant, category, processor = info.merchant, info.category, info.payment_processor

        return ParsedTransaction(
            source=self.source,
            type=tx_type,
            amount=money.amount,
            currency=money.currency,
            merchant_raw=merchant_raw,
            merchant=merchant,
            category=category,
            payment_processor=processor,
            counterparty_type=counterparty,
            occurred_at=occurred_at,
            instrument_label=label,
            instrument_last4=card_last4,
            operation_id=find_value(lines, "Número de operación"),
            parser_id=self.id,
            gmail_message_id=msg.message_id,
        )
