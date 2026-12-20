from datetime import datetime
from decimal import Decimal

import pytest

from app.config import LIMA_TZ
from app.parsers.base import ParseError
from app.parsers.bcp import BcpDebitPurchaseParser
from app.parsers.registry import parse_email
from tests.conftest import load_fixture

parser = BcpDebitPurchaseParser()


@pytest.fixture(params=["html", "text"])
def bcp_email(request, make_email):
    if request.param == "html":
        return make_email(html=load_fixture("bcp_debit_purchase.html"))
    return make_email(text=load_fixture("bcp_debit_purchase.txt"))


def test_matches(bcp_email):
    assert parser.matches(bcp_email)


def test_parse_expected_fields(bcp_email):
    tx = parser.parse(bcp_email)
    assert tx.source == "BCP"
    assert tx.type == "debit_card_purchase"
    assert tx.amount == Decimal("4.00")
    assert tx.currency == "PEN"
    assert tx.merchant_raw == "IZI*TAMBO DELCA*0010392"
    assert tx.merchant == "Tambo"
    assert tx.payment_processor == "Izipay"
    assert tx.occurred_at == datetime(2026, 11, 18, 20, 16, tzinfo=LIMA_TZ)
    assert tx.occurred_at.isoformat() == "2026-11-18T20:16:00-05:00"
    assert tx.instrument_label == "BCP ****4321"
    assert tx.instrument_last4 == "4321"
    assert tx.operation_id == "111222"
    assert tx.category == "Convenience stores"
    assert tx.counterparty_type == "business"
    assert tx.parser_id == "bcp_debit_purchase"


def test_never_stores_full_card_number(bcp_email):
    tx = parser.parse(bcp_email)
    assert "*" * 12 not in tx.instrument_label
    assert len(tx.instrument_last4) == 4


def test_does_not_match_plin(make_email):
    assert not parser.matches(make_email(html=load_fixture("plin_payment.html")))


def test_amount_mismatch_is_flagged_not_guessed(make_email):
    # Intro sentence says 4.00 but the table says 40.00: refuse to pick one.
    html = load_fixture("bcp_debit_purchase.html").replace("<b>S/ 4.00</b>", "<b>S/ 40.00</b>")
    with pytest.raises(ParseError):
        parser.parse(make_email(html=html))


def test_missing_amount_is_flagged(make_email):
    text = load_fixture("bcp_debit_purchase.txt").replace("S/ 4.00", "")
    with pytest.raises(ParseError):
        parser.parse(make_email(text=text))


def test_missing_date_is_flagged(make_email):
    text = load_fixture("bcp_debit_purchase.txt").replace("18 de noviembre de 2026 - 08:16 PM", "")
    with pytest.raises(ParseError):
        parser.parse(make_email(text=text))


def test_registry_routes_to_bcp(make_email):
    result = parse_email(make_email(html=load_fixture("bcp_debit_purchase.html")))
    assert result.status == "parsed"
    assert result.parser_id == "bcp_debit_purchase"
    assert result.transaction.amount == Decimal("4.00")


def test_registry_flags_broken_email_as_error(make_email):
    html = load_fixture("bcp_debit_purchase.html").replace("<b>S/ 4.00</b>", "<b>S/ 40.00</b>")
    result = parse_email(make_email(html=html))
    assert result.status == "error"
    assert result.transaction is None
    assert result.error


def test_registry_unknown_email_is_unparsed(make_email):
    result = parse_email(make_email(text="Hola, tu pedido ha sido enviado."))
    assert result.status == "unparsed"
    assert result.transaction is None


def test_plin_payment_charged_to_debit_card_is_a_transfer(make_email):
    text = load_fixture("bcp_debit_purchase.txt").replace("IZI*TAMBO DELCA*0010392", "PLIN-MARIA FICTICIA")
    tx = parser.parse(make_email(text=text))
    assert tx.type == "p2p_transfer_out"
    assert tx.counterparty_type == "person"
    assert tx.merchant == "Maria Ficticia"
    assert tx.merchant_raw == "PLIN-MARIA FICTICIA"
    assert tx.category == "Transfers to people"
    assert tx.payment_processor == "Plin"
