"""Interbank card purchase alert.

Sender: servicioalcliente@netinterbank.com.pe
Subject: "<First name>, realizaste un consumo con tu Tarjeta Interbank"
Body (one "Label: value" per line):

    <Name>, realizaste un consumo con tu Tarjeta Interbank Visa Clásica
    Conoce el detalle:
    Tarjeta: ****1234
    Comercio: DBS CC PLAZA NORTE
    Monto: S/. 35.70          (or "$ 409.00" for USD)
    Fecha: 21/11/2026
    Hora: 06:09 PM

The product name after "Tarjeta Interbank" tells debit from credit: debit cards say
"Débito" ("Visa Débito Clásica"); anything else is treated as a credit card.
The email has no operation number.
"""

from __future__ import annotations

import re

from app.normalize.dates import DateParseError, parse_spanish_datetime
from app.normalize.merchants import clean_merchant
from app.normalize.money import MoneyParseError, parse_money
from app.parsers.base import (
    ParsedTransaction,
    ParseError,
    RawEmail,
    find_value,
    fold,
    last4,
    make_instrument_label,
    require,
)

_PRODUCT_RE = re.compile(r"realizaste un consumo con tu tarjeta (?:de debito )?interbank\s*(.*)$", re.MULTILINE)


class InterbankCardPurchaseParser:
    id = "interbank_card_purchase"
    source = "Interbank"

    def matches(self, msg: RawEmail) -> bool:
        text = msg.folded
        return (
            "realizaste un consumo con tu tarjeta" in text
            and "interbank" in text
            and "comercio:" in text
        )

    def parse(self, msg: RawEmail) -> ParsedTransaction:
        lines = msg.lines

        try:
            money = parse_money(require(find_value(lines, "Monto"), "Monto"))
        except MoneyParseError as exc:
            raise ParseError(f"bad amount: {exc}") from exc

        date = require(find_value(lines, "Fecha"), "Fecha")
        time = require(find_value(lines, "Hora"), "Hora")
        try:
            occurred_at = parse_spanish_datetime(f"{date} {time}")
        except DateParseError as exc:
            raise ParseError(f"bad date: {exc}") from exc

        merchant_raw = require(find_value(lines, "Comercio"), "Comercio")
        info = clean_merchant(merchant_raw)

        product = m.group(1).strip() if (m := _PRODUCT_RE.search(msg.folded)) else ""
        is_debit = "debito" in product
        card_last4 = last4(find_value(lines, "Tarjeta"))

        return ParsedTransaction(
            source=self.source,
            type="debit_card_purchase" if is_debit else "credit_card_purchase",
            amount=money.amount,
            currency=money.currency,
            merchant_raw=merchant_raw,
            merchant=info.merchant,
            category=info.category,
            payment_processor=info.payment_processor,
            counterparty_type="business",
            occurred_at=occurred_at,
            instrument_label=make_instrument_label(self.source, card_last4),
            instrument_last4=card_last4,
            operation_id=None,
            parser_id=self.id,
            gmail_message_id=msg.message_id,
        )
