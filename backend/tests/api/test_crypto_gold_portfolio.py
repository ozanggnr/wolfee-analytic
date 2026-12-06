"""REQ-44: crypto and gold in portfolios (API_CONTRACT §8.4, D10).

Crypto: 8-decimal coin quantities, 12-decimal USDT prices, valued at price_usdt and
converted with USDT/TRY, else missing_fx_rate; a USD fallback quote is never used as
USDT. Gold: whole pieces or 3-decimal grams, valued at the buying price.
"""
import asyncio
import secrets
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from database import AsyncSessionLocal
from models import GoldPriceSnapshot, Instrument, StockData


# quant.positions / quant.valuation (Agent 3) still accept only 3-letter currency codes, so a
# USDT trade fails the ledger replay (409). API_CONTRACT §8.4 assigns the 3- to 5-letter change
# to Agent 3; strict, so these start failing (and must be un-marked) once it lands.
NEEDS_QUANT_USDT = pytest.mark.xfail(strict=True, reason="Agent 3: quant accepts 3- to 5-letter codes (§8.4)")


def url(portfolio: dict, view: str) -> str:
    return f"/api/v1/portfolios/{portfolio['id']}/{view}"


def trade(kind, symbol, quantity, price, currency=None, fx=None, exchange=None) -> dict:
    body = {"type": kind, "symbol": symbol, "quantity": quantity, "price": price, "trade_date": "2026-12-01"}
    if currency:
        body["currency"] = currency
    if fx:
        body["fx_rate_to_base"] = fx
    if exchange:
        body["exchange"] = exchange
    return body


def _add(*objects):
    async def run():
        async with AsyncSessionLocal() as session:
            session.add_all(objects)
            await session.commit()
            return [o.id for o in objects]

    return asyncio.run(run())


@pytest.fixture
def coin():
    symbol = f"C{secrets.token_hex(3).upper()}"
    _add(Instrument(symbol=symbol, exchange="CRYPTO", provider_symbol=f"{symbol}USDT", currency="USDT",
                    asset_class="crypto", category="crypto", quantity_unit="coin", name=symbol))
    return symbol


def _crypto_quote(coin, price="0.000012345678", currency="USDT", source="binance"):
    _add(StockData(symbol=f"{coin}USDT", name=coin, price=float(price), currency=currency, market_type="CRYPTO",
                   updated_at=datetime.now(timezone.utc).replace(tzinfo=None),
                   extra_data={"source": source, "as_of": datetime.now(timezone.utc).isoformat(), "price": price,
                               "price_usdt": price if currency == "USDT" else None}))


def _gold(unit, buy="7000.5", sell="7100.25"):
    symbol = f"G{secrets.token_hex(3).upper()}"
    instrument_id = _add(Instrument(symbol=symbol, exchange="TR_GOLD", provider_symbol=symbol.lower(),
                                    currency="TRY", asset_class="gold", category="gold_tr", quantity_unit=unit,
                                    name=symbol))[0]
    _add(GoldPriceSnapshot(instrument_id=instrument_id, date=date.today(), buying_price=Decimal(buy),
                           selling_price=Decimal(sell), currency="TRY", source="bigpara",
                           captured_at=datetime.now(timezone.utc)))
    return symbol


def _position(user, portfolio):
    body = user.get(url(portfolio, "holdings")).json()
    assert len(body["positions"]) == 1, body
    return body["positions"][0]


@NEEDS_QUANT_USDT
def test_crypto_is_valued_at_price_usdt_times_usdt_try(user, coin, fx_rate):
    portfolio = user.create_portfolio(base_currency="TRY")
    response = user.post(url(portfolio, "transactions"),
                         json=trade("BUY", coin, "1000000.12345678", "0.000011000001", currency="USDT", fx="42.1"))
    assert response.status_code == 201, response.text
    assert response.json()["price"] == "0.000011000001" and response.json()["currency"] == "USDT"
    _crypto_quote(coin)
    fx_rate("USDT/TRY", 42.5)

    position = _position(user, portfolio)
    assert (position["quantity"], position["quantity_unit"], position["price_basis"]) == (
        "1000000.12345678", "coin", "last")
    assert position["unavailable_reason"] is None
    assert position["quote"]["price"] == "0.000012345678" and position["quote"]["currency"] == "USDT"
    assert position["quote"]["source"] == "binance"
    value = Decimal("1000000.12345678") * Decimal("0.000012345678")
    assert Decimal(position["market_value"]) == value.quantize(Decimal("0.000001"))
    assert Decimal(position["market_value_base"]) == (value * Decimal("42.5")).quantize(Decimal("0.000001"))
    assert position["fx_rate"]["base"] == "USDT"


@NEEDS_QUANT_USDT
def test_crypto_without_usdt_try_is_missing_fx_rate(user, coin, fx_rate):
    portfolio = user.create_portfolio(base_currency="TRY")
    user.post(url(portfolio, "transactions"), json=trade("BUY", coin, "2", "100", currency="USDT", fx="42"))
    _crypto_quote(coin, price="101")
    fx_rate("USDT/TRY", None)
    fx_rate("USD/TRY", 41.0)   # never used in its place
    assert _position(user, portfolio)["unavailable_reason"] == "missing_fx_rate"


@NEEDS_QUANT_USDT
def test_a_usd_fallback_quote_is_never_used_for_a_usdt_position(user, coin, fx_rate):
    portfolio = user.create_portfolio(base_currency="TRY")
    user.post(url(portfolio, "transactions"), json=trade("BUY", coin, "2", "100", currency="USDT", fx="42"))
    _crypto_quote(coin, price="99", currency="USD", source="yfinance")
    fx_rate("USDT/TRY", 42.5)
    assert _position(user, portfolio)["unavailable_reason"] == "missing_quote"


def test_gold_coins_in_whole_pieces_valued_at_the_buying_price(user):
    symbol = _gold("piece")
    portfolio = user.create_portfolio(base_currency="TRY")
    for quantity in ("1.5", "0"):
        response = user.post(url(portfolio, "transactions"), json=trade("BUY", symbol, quantity, "7050"))
        assert response.status_code == 422
    response = user.post(url(portfolio, "transactions"), json=trade("BUY", symbol, "1.5", "7050"))
    assert response.json()["detail"] == "Gold coins are recorded in whole pieces."
    assert user.post(url(portfolio, "transactions"), json=trade("BUY", symbol, "3", "7050")).status_code == 201

    position = _position(user, portfolio)
    assert (position["quantity_unit"], position["price_basis"]) == ("piece", "buy")
    assert Decimal(position["quote"]["price"]) == Decimal("7000.5")
    assert Decimal(position["market_value"]) == Decimal("21001.5")


def test_grams_take_at_most_three_decimals(user):
    symbol = _gold("gram")
    portfolio = user.create_portfolio(base_currency="TRY")
    assert user.post(url(portfolio, "transactions"), json=trade("BUY", symbol, "2.1234", "3500")).status_code == 422
    assert user.post(url(portfolio, "transactions"), json=trade("BUY", symbol, "2.125", "3500")).status_code == 201


@pytest.mark.parametrize("kind", ["DIVIDEND", "SPLIT"])
def test_no_dividends_or_splits_on_crypto_or_gold(user, coin, kind):
    gold = _gold("gram")
    portfolio = user.create_portfolio(base_currency="TRY")
    user.post(url(portfolio, "transactions"), json=trade("BUY", coin, "1", "10", currency="USDT", fx="42"))
    user.post(url(portfolio, "transactions"), json=trade("BUY", gold, "1", "3500"))
    for symbol, currency in ((coin, "USDT"), (gold, None)):
        body = {"type": kind, "symbol": symbol, "quantity": "2", "trade_date": "2026-12-02"}
        if kind == "DIVIDEND":
            body["price"] = "1"
        if currency:
            body.update(currency=currency, fx_rate_to_base="42")
        response = user.post(url(portfolio, "transactions"), json=body)
        assert response.status_code == 422, response.text


def test_usdt_is_only_for_crypto(user, make_instrument):
    portfolio = user.create_portfolio(base_currency="TRY")
    stock = make_instrument(exchange="US", currency="USD")
    response = user.post(url(portfolio, "transactions"), json=trade("BUY", stock["symbol"], "1", "10",
                                                                    currency="USDT", fx="42"))
    assert response.status_code == 422
    response = user.post(url(portfolio, "transactions"), json={
        "type": "DEPOSIT", "quantity": "100", "currency": "USDT", "fx_rate_to_base": "42", "trade_date": "2026-12-01"})
    assert response.status_code == 422
    assert response.json()["detail"] == "USDT is only accepted for crypto."


def test_a_symbol_in_two_categories_needs_the_exchange(user):
    symbol = f"D{secrets.token_hex(3).upper()}"
    _add(Instrument(symbol=symbol, exchange="CRYPTO", provider_symbol=f"{symbol}USDT", currency="USDT",
                    asset_class="crypto", category="crypto", quantity_unit="coin"),
         Instrument(symbol=symbol, exchange="TR_GOLD", provider_symbol=symbol.lower(), currency="TRY",
                    asset_class="gold", category="gold_tr", quantity_unit="gram"))
    portfolio = user.create_portfolio(base_currency="TRY")
    assert user.post(url(portfolio, "transactions"), json=trade("BUY", symbol, "1", "10")).status_code == 422
    response = user.post(url(portfolio, "transactions"), json=trade("BUY", symbol, "1.5", "3500",
                                                                    exchange="TR_GOLD"))
    assert response.status_code == 201 and response.json()["exchange"] == "TR_GOLD"


def test_prices_keep_six_decimals_unless_they_need_more(user, instrument):
    portfolio = user.create_portfolio(base_currency="TRY")
    response = user.post(url(portfolio, "transactions"), json=trade("BUY", instrument["symbol"], "1", "12.5"))
    assert response.json()["price"] == "12.500000"
    response = user.post(url(portfolio, "transactions"),
                         json=trade("BUY", instrument["symbol"], "1", "12.1234567890123"))
    assert response.status_code == 422   # 13 decimals
