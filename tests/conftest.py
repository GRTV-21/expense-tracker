from pathlib import Path

import pytest

from app.parsers.base import RawEmail

FIXTURES = Path(__file__).parent / "fixtures"


def load_fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


@pytest.fixture(autouse=True)
def no_exchange_rate_downloads(monkeypatch):
    """Tests never call the BCRP. A test that needs rates stores them or patches fx.download."""
    from app import fx

    def offline(start, end):
        raise fx.requests.ConnectionError("no network in tests")

    monkeypatch.setattr(fx, "download", offline)
    monkeypatch.setattr(fx, "_last_failure", 0.0)


@pytest.fixture
def make_email():
    def _make(html: str | None = None, text: str | None = None, **kwargs) -> RawEmail:
        defaults = dict(message_id="test-msg-1", sender="", subject="", received_at=None)
        defaults.update(kwargs)
        return RawEmail(html=html, text=text, **defaults)

    return _make
