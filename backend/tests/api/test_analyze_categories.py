"""REQ-47 gaps: /api/analyze/{symbol}[?category=] resolves through the instruments table.

S&P 500 and commodity symbols are analysed by their provider symbol (no .IS suffix);
crypto and gold have no analysis here and answer 422 instead of a guessed suffix.
"""
import asyncio
import secrets

import pytest
from starlette.testclient import TestClient

import main
from database import AsyncSessionLocal
from models import Instrument

client = TestClient(main.app)
KINDS = {
    "bist100": ("BIST", "equity", "share", "TRY"), "sp500": ("US", "equity", "share", "USD"),
    "commodity": ("CMDTY", "commodity", "unit", "USD"), "crypto": ("CRYPTO", "crypto", "coin", "USDT"),
    "gold_tr": ("TR_GOLD", "gold", "gram", "TRY"),
}


def _instrument(category, symbol=None, provider=None):
    symbol = symbol or f"A{secrets.token_hex(3).upper()}"
    exchange, asset_class, unit, currency = KINDS[category]
    provider = provider or {"bist100": f"{symbol}.IS", "crypto": f"{symbol}USDT",
                            "gold_tr": symbol.lower()}.get(category, symbol)

    async def add():
        async with AsyncSessionLocal() as session:
            session.add(Instrument(symbol=symbol, exchange=exchange, provider_symbol=provider, currency=currency,
                                   asset_class=asset_class, category=category, quantity_unit=unit, name=symbol))
            await session.commit()

    asyncio.run(add())
    return symbol, provider


@pytest.fixture
def analyzed(monkeypatch):
    calls = []

    def fake(symbol, is_commodity=False, detailed=False, history=None):
        calls.append((symbol, is_commodity, detailed))
        return {"symbol": symbol, "price": 1.0}

    monkeypatch.setattr(main, "analyze_stock", fake)
    return calls


@pytest.mark.parametrize("category, provider, commodity", [
    ("sp500", "BRK-B", False), ("commodity", None, True), ("bist100", None, False)])
def test_equities_and_commodities_use_the_provider_symbol(analyzed, category, provider, commodity):
    symbol = f"A{secrets.token_hex(3).upper()}"
    if category == "commodity":
        symbol += "=F"
    _instrument(category, symbol, provider=provider)
    expected = provider or (f"{symbol}.IS" if category == "bist100" else symbol)

    response = client.get(f"/api/analyze/{symbol}", params={"category": category})

    assert response.status_code == 200, response.text
    assert analyzed == [(expected, commodity, True)]


def test_without_category_an_sp500_symbol_is_not_suffixed(analyzed):
    symbol, _ = _instrument("sp500")
    assert client.get(f"/api/analyze/{symbol}").status_code == 200
    assert analyzed == [(symbol, False, True)]


@pytest.mark.parametrize("category", ["crypto", "gold_tr"])
def test_crypto_and_gold_are_422(analyzed, category):
    symbol, _ = _instrument(category)
    response = client.get(f"/api/analyze/{symbol}", params={"category": category})
    assert response.status_code == 422
    assert response.json()["detail"] == {"code": "analysis_not_available", "category": category}
    assert analyzed == []


def test_ambiguous_symbol_409_and_bad_category_400(analyzed):
    symbol = f"G{secrets.token_hex(3).upper()}"
    _instrument("crypto", symbol)
    _instrument("gold_tr", symbol)
    assert client.get(f"/api/analyze/{symbol}").status_code == 409
    assert client.get(f"/api/analyze/{symbol}", params={"category": "nasdaq"}).status_code == 400


def test_an_unknown_symbol_keeps_the_legacy_bist_path(analyzed):
    assert client.get("/api/analyze/NOTINTABLE").status_code == 200
    assert analyzed == [("NOTINTABLE.IS", False, True)]
