from datetime import datetime
from decimal import Decimal

import pytest

from app.config import LIMA_TZ
from app.parsers.base import ParseError
from app.parsers.plin import PlinPaymentParser
from app.parsers.registry import parse_email
from tests.conftest import load_fixture

parser = PlinPaymentParser()

PLIN_TEXT = """Constancia de Pago Plin
Te enviamos el detalle de tu operación

Código de operación     00112233
Fecha y hora            16 Nov 2026 01:41 AM
Cuenta cargo            Cuenta Simple Soles ***8765
Destinatario            MARIA FICTICIA LOPEZ
Destino                 Plin
Monto y moneda          S/ 23.90
"""


@pytest.fixture(params=["html", "text"])
def plin_email(request, make_email):
    if request.param == "html":
        return make_email(html=load_fixture("plin_payment.html"))
    return make_email(text=PLIN_TEXT)


def test_matches(plin_email):
    assert parser.matches(plin_email)


def test_parse_expected_fields(plin_email):
    tx = parser.parse(plin_email)
    assert tx.source == "Interbank"
    assert tx.type == "p2p_transfer_out"
    assert tx.amount == Decimal("23.90")
    assert tx.currency == "PEN"
    assert tx.merchant == "MARIA FICTICIA LOPEZ"
    assert tx.merchant_raw == "MARIA FICTICIA LOPEZ"
    assert tx.counterparty_type == "person"
    assert tx.occurred_at == datetime(2026, 11, 16, 1, 41, tzinfo=LIMA_TZ)
    assert tx.occurred_at.isoformat() == "2026-11-16T01:41:00-05:00"
    assert tx.instrument_label == "Interbank ****8765"
    assert tx.instrument_last4 == "8765"
    assert tx.operation_id == "00112233"  # keep leading zeros
    assert tx.category == "Transfers to people"
    assert tx.parser_id == "plin_payment"


def test_does_not_match_bcp(make_email):
    assert not parser.matches(make_email(html=load_fixture("bcp_debit_purchase.html")))


def test_missing_amount_is_flagged(make_email):
    with pytest.raises(ParseError):
        parser.parse(make_email(text=PLIN_TEXT.replace("S/ 23.90", "")))


def test_registry_routes_to_plin(make_email):
    result = parse_email(make_email(html=load_fixture("plin_payment.html")))
    assert result.status == "parsed"
    assert result.parser_id == "plin_payment"


def test_dedupe_key_same_for_same_alert_in_two_inboxes(make_email):
    a = parser.parse(make_email(html=load_fixture("plin_payment.html"), message_id="inbox-1"))
    b = parser.parse(make_email(text=PLIN_TEXT, message_id="inbox-2"))
    assert a.dedupe_key == b.dedupe_key
