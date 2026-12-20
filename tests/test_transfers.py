from app.parsers.registry import parse_email
from tests.conftest import load_fixture

OWN = ("Maria F. Lopez G", "Otra Persona")


def _plin_to(make_email, recipient):
    html = load_fixture("plin_payment.html").replace("MARIA FICTICIA LOPEZ", recipient)
    return make_email(html=html)


def test_transfer_to_own_name_is_not_spending(make_email):
    tx = parse_email(_plin_to(make_email, "MARÍA F LOPEZ G"), own_names=OWN).transaction
    assert tx.type == "own_account_transfer"
    assert tx.category == "Own account transfers"
    assert tx.counterparty_type == "self"


def test_similar_name_is_still_a_transfer_to_someone_else(make_email):
    tx = parse_email(_plin_to(make_email, "MARIA F LOPEZ"), own_names=OWN).transaction
    assert tx.type == "p2p_transfer_out"
    assert tx.counterparty_type == "person"


def test_without_own_names_nothing_changes(make_email):
    tx = parse_email(_plin_to(make_email, "Maria F Lopez G")).transaction
    assert tx.type == "p2p_transfer_out"


def test_purchases_are_never_marked_as_own_transfers(make_email):
    tx = parse_email(make_email(html=load_fixture("bcp_debit_purchase.html")), own_names=("Tambo",)).transaction
    assert tx.type == "debit_card_purchase"
