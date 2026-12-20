from datetime import datetime
from decimal import Decimal

import pytest

from app.config import LIMA_TZ
from app.parsers.base import ParseError
from app.parsers.interbank import InterbankCardPurchaseParser
from app.parsers.registry import parse_email
from tests.conftest import load_fixture

parser = InterbankCardPurchaseParser()

DEBIT_USD_TEXT = """María, realizaste un consumo con tu Tarjeta Interbank Visa Débito Clásica
Conoce el detalle:
Tarjeta: ****8765
Comercio: DLC*RAPPI PERU
Monto: $ 409.00
Fecha: 04/11/2026
Hora: 08:11 PM
"""


@pytest.fixture
def credit_email(make_email):
    return make_email(html=load_fixture("interbank_card_purchase.html"))


def test_matches(credit_email):
    assert parser.matches(credit_email)


def test_parse_credit_card_purchase(credit_email):
    tx = parser.parse(credit_email)
    assert tx.source == "Interbank"
    assert tx.type == "credit_card_purchase"
    assert tx.amount == Decimal("35.70")
    assert tx.currency == "PEN"
    assert tx.merchant_raw == "SB118 - WONG SAN MIGUEL"
    assert tx.merchant == "Wong"
    assert tx.category == "Food & groceries"
    assert tx.counterparty_type == "business"
    assert tx.occurred_at == datetime(2026, 11, 21, 18, 9, tzinfo=LIMA_TZ)
    assert tx.instrument_label == "Interbank ****4321"
    assert tx.instrument_last4 == "4321"
    assert tx.operation_id is None
    assert tx.parser_id == "interbank_card_purchase"


def test_parse_debit_card_in_usd(make_email):
    tx = parser.parse(make_email(text=DEBIT_USD_TEXT))
    assert tx.type == "debit_card_purchase"
    assert tx.amount == Decimal("409.00")
    assert tx.currency == "USD"
    assert tx.merchant == "Rappi"
    assert tx.payment_processor == "dLocal"
    assert tx.instrument_label == "Interbank ****8765"
    assert tx.occurred_at == datetime(2026, 11, 4, 20, 11, tzinfo=LIMA_TZ)


def test_missing_time_is_flagged(make_email):
    with pytest.raises(ParseError):
        parser.parse(make_email(text=DEBIT_USD_TEXT.replace("Hora: 08:11 PM", "")))


def test_does_not_match_other_banks(make_email):
    assert not parser.matches(make_email(html=load_fixture("bcp_debit_purchase.html")))
    assert not parser.matches(make_email(html=load_fixture("plin_payment.html")))


def test_registry_routes_to_interbank(credit_email):
    result = parse_email(credit_email)
    assert result.status == "parsed"
    assert result.parser_id == "interbank_card_purchase"
