"""Run each email through the first parser that matches it."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from app.normalize.transfers import mark_own_transfer
from app.parsers.base import BankParser, ParsedTransaction, ParseError, RawEmail
from app.parsers.bcp import BcpDebitPurchaseParser
from app.parsers.interbank import InterbankCardPurchaseParser
from app.parsers.plin import PlinPaymentParser

PARSERS: list[BankParser] = [
    BcpDebitPurchaseParser(),
    InterbankCardPurchaseParser(),
    PlinPaymentParser(),
]


@dataclass(frozen=True)
class ParseResult:
    status: Literal["parsed", "unparsed", "error"]
    parser_id: str | None = None
    transaction: ParsedTransaction | None = None
    error: str | None = None


def parse_email(msg: RawEmail, own_names: tuple[str, ...] = ()) -> ParseResult:
    """own_names: the user's own names as banks print them, to spot transfers to themselves."""
    for parser in PARSERS:
        if parser.matches(msg):
            try:
                tx = mark_own_transfer(parser.parse(msg), own_names)
                return ParseResult("parsed", parser.id, tx)
            except ParseError as exc:
                # Flag for review; never fall through to a guess.
                return ParseResult("error", parser.id, error=str(exc))
    return ParseResult("unparsed")
