"""Binance client: parsing, weight accounting, back-off and fallback labelling.

Every response is a recorded Binance body (``tests/fixtures/binance_*``,
captured 2026-12-05) served through ``httpx.MockTransport``; no test opens a
network connection.
"""
import json
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import httpx
import pytest

from data_sources import crypto_market as cm
from quant.types import DailyBar

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
TICKERS = json.loads((FIXTURES / "binance_ticker24hr_4pairs_2026-12-05.json").read_text())
USDTTRY = json.loads((FIXTURES / "binance_ticker24hr_USDTTRY_2026-12-05.json").read_text())
KLINES = json.loads((FIXTURES / "binance_klines_BTCUSDT_1d_2026-12-05.json").read_text())
INVALID = json.loads((FIXTURES / "binance_error_invalid_symbol_2026-12-05.json").read_text())

# The recording was made at 2026-12-05 15:50 UTC, inside the 2026-12-05 candle.
RECORDED_AT = datetime(2026, 12, 5, 15, 50, 45, tzinfo=timezone.utc)


class FakeClock:
    def __init__(self):
        self.now = 0.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def make_client(handler, clock=None, now=lambda: RECORDED_AT, budget=cm.WEIGHT_BUDGET_PER_MINUTE):
    clock = clock or FakeClock()
    return cm.BinanceClient(
        transport=httpx.MockTransport(handler), clock=clock, sleep=clock.sleep, now=now,
        weight_budget=budget,
    )


def serve(body, status=200, headers=None, seen=None):
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        return httpx.Response(status, json=body, headers=headers or {})
    return handler


# ----------------------------------------------------------------------------- tickers

def test_tickers_parse_the_recorded_response_in_the_quote_asset():
    seen = []
    client = make_client(serve(TICKERS, headers={"x-mbx-used-weight-1m": "2"}, seen=seen))

    tickers = cm.fetch_crypto_tickers(["BTCUSDT", "ETHUSDT", "BTCTRY", "USDTTRY"], client=client)

    assert set(tickers) == {"BTCUSDT", "ETHUSDT", "BTCTRY", "USDTTRY"}
    btc = tickers["BTCUSDT"]
    assert (btc.base_asset, btc.currency, btc.source) == ("BTC", "USDT", "binance")
    assert btc.last_price == Decimal("42444.30000000")
    assert btc.change_pct == Decimal("-16.983")
    assert btc.high_24h == Decimal("51464.01000000")
    assert btc.low_24h == Decimal("40832.87000000")
    assert btc.volume_24h == Decimal("174569.54579000")          # coins
    assert btc.quote_volume_24h == Decimal("7861105176.18908650")  # USDT
    assert btc.as_of == datetime(2026, 12, 5, 15, 50, 45, 13000, tzinfo=timezone.utc)
    assert tickers["BTCTRY"].currency == "TRY"
    assert tickers["BTCTRY"].last_price == Decimal("2185146.00000000")
    # One request for all pairs, with a compact JSON symbols list.
    assert len(seen) == 1
    assert seen[0].url.path == "/api/v3/ticker/24hr"
    assert json.loads(seen[0].url.params["symbols"]) == ["BTCUSDT", "ETHUSDT", "BTCTRY", "USDTTRY"]


def test_usdt_try_rate_comes_from_the_binance_pair():
    client = make_client(serve(USDTTRY))

    rate = cm.fetch_usdt_try_rate(client=client)

    assert rate is not None
    assert (rate.pair, rate.base_asset, rate.currency) == ("USDTTRY", "USDT", "TRY")
    assert rate.last_price == Decimal("51.45000000")


def test_usdt_try_rate_is_none_when_binance_does_not_return_the_pair():
    client = make_client(serve([]))

    assert cm.fetch_usdt_try_rate(client=client) is None


def test_unknown_pair_falls_back_to_one_all_pairs_request_and_keeps_only_requested():
    seen = []

    def handler(request):
        seen.append(request)
        if "symbols" in request.url.params:
            return httpx.Response(400, json=INVALID)
        return httpx.Response(200, json=TICKERS)

    client = make_client(handler)

    tickers = cm.fetch_crypto_tickers(["BTCUSDT", "NOPEUSDT"], client=client)

    assert set(tickers) == {"BTCUSDT"}
    assert len(seen) == 2
    assert "symbols" not in seen[1].url.params


def test_malformed_rows_are_skipped_not_guessed():
    rows = [
        {"symbol": "BTCUSDT", "lastPrice": "0", "closeTime": 1},            # no usable price
        {"symbol": "ETHUSDT", "lastPrice": "abc", "closeTime": 1},          # not a number
        {"symbol": "BNBUSDT", "lastPrice": "600.1", "closeTime": "late"},   # bad timestamp
        {"symbol": "XRPEUR", "lastPrice": "1.2", "closeTime": 1},           # unsupported quote asset
        {"symbol": "SOLUSDT", "lastPrice": "150.5", "closeTime": 1796485845013,
         "priceChangePercent": None, "highPrice": "-1"},
    ]
    client = make_client(serve(rows))

    tickers = cm.fetch_crypto_tickers(["BTCUSDT", "ETHUSDT", "BNBUSDT", "XRPEUR", "SOLUSDT"], client=client)

    assert set(tickers) == {"SOLUSDT"}
    assert tickers["SOLUSDT"].change_pct is None
    assert tickers["SOLUSDT"].high_24h is None


@pytest.mark.parametrize("bad", ["btcusdt", "BTC-USDT", "", "B", 42])
def test_invalid_pair_names_are_rejected_before_any_request(bad):
    seen = []
    client = make_client(serve(TICKERS, seen=seen))

    with pytest.raises(ValueError):
        cm.fetch_crypto_tickers([bad], client=client)
    assert seen == []


def test_no_pairs_sends_no_request():
    seen = []
    assert cm.fetch_crypto_tickers([], client=make_client(serve(TICKERS, seen=seen))) == {}
    assert seen == []


@pytest.mark.parametrize("count, weight", [(1, 2), (20, 2), (21, 40), (100, 40), (101, 80), (None, 80)])
def test_ticker_weight_follows_binance_table(count, weight):
    assert cm.ticker_weight(count) == weight


# ----------------------------------------------------------------------------- klines

def test_klines_drop_the_unfinished_utc_candle_and_keep_ohlcv():
    seen = []
    client = make_client(serve(KLINES, seen=seen))

    bars = cm.fetch_daily_klines("BTCUSDT", client=client, now=RECORDED_AT)

    assert [bar.date for bar in bars] == [date(2026, 12, 2), date(2026, 12, 3), date(2026, 12, 4)]
    assert bars[0] == DailyBar(
        date=date(2026, 12, 2), close=Decimal("58934.83000000"), open=Decimal("59696.32000000"),
        high=Decimal("60751.05000000"), low=Decimal("58800.00000000"), volume=Decimal("18423.83255000"),
    )
    assert bars[-1].close == Decimal("45500.00000000")
    assert seen[0].url.params["interval"] == "1d"
    assert seen[0].url.params["symbol"] == "BTCUSDT"


def test_klines_keep_the_last_candle_once_its_utc_day_has_ended():
    client = make_client(serve(KLINES))

    bars = cm.fetch_daily_klines("BTCUSDT", client=client, now=datetime(2026, 12, 6, 0, 0, 1, tzinfo=timezone.utc))

    assert bars[-1].date == date(2026, 12, 5)
    assert bars[-1].close == Decimal("42452.13000000")


def test_klines_start_asks_from_utc_midnight_of_that_day():
    seen = []
    client = make_client(serve(KLINES, seen=seen))

    cm.fetch_daily_klines("BTCUSDT", start=date(2026, 12, 2), limit=10, client=client, now=RECORDED_AT)

    assert seen[0].url.params["startTime"] == "1796169600000"  # 2026-12-02 00:00 UTC
    assert seen[0].url.params["limit"] == "10"


def test_klines_skip_malformed_rows():
    rows = [["x"], [1, "1", "1", "1", "0", "1", 2], KLINES[0], "junk"]
    client = make_client(serve(rows))

    bars = cm.fetch_daily_klines("BTCUSDT", client=client, now=RECORDED_AT)

    assert [bar.date for bar in bars] == [date(2026, 12, 2)]


@pytest.mark.parametrize("kwargs", [{"pair": "btc"}, {"pair": "BTCUSDT", "limit": 0}, {"pair": "BTCUSDT", "limit": 1001}])
def test_klines_reject_bad_arguments(kwargs):
    with pytest.raises(ValueError):
        cm.fetch_daily_klines(client=make_client(serve(KLINES)), **kwargs)


# ----------------------------------------------------------------------------- weights and back-off

def test_client_waits_for_the_next_minute_when_the_budget_would_be_passed():
    clock = FakeClock()
    client = make_client(serve(KLINES), clock=clock, budget=4)

    for _ in range(3):  # weight 2 each: the third would make 6 > 4
        cm.fetch_daily_klines("BTCUSDT", client=client, now=RECORDED_AT)

    assert clock.sleeps == [60.0]


def test_client_trusts_the_servers_used_weight_header():
    clock = FakeClock()
    client = make_client(serve(KLINES, headers={"x-mbx-used-weight-1m": "2999"}), clock=clock, budget=3000)

    cm.fetch_daily_klines("BTCUSDT", client=client, now=RECORDED_AT)
    cm.fetch_daily_klines("BTCUSDT", client=client, now=RECORDED_AT)

    assert clock.sleeps == [60.0]


def test_429_backs_off_using_retry_after_then_succeeds():
    clock = FakeClock()
    responses = iter([
        httpx.Response(429, json={"code": -1003}, headers={"Retry-After": "7"}),
        httpx.Response(200, json=KLINES),
    ])
    client = make_client(lambda request: next(responses), clock=clock)

    bars = cm.fetch_daily_klines("BTCUSDT", client=client, now=RECORDED_AT)

    assert len(bars) == 3
    assert clock.sleeps == [7]


def test_persistent_429_raises_after_bounded_retries():
    clock = FakeClock()
    seen = []
    client = make_client(serve({"code": -1003}, status=429, headers={"Retry-After": "1"}, seen=seen), clock=clock)

    with pytest.raises(cm.BinanceError):
        cm.fetch_daily_klines("BTCUSDT", client=client, now=RECORDED_AT)
    assert len(seen) == cm.MAX_RETRIES_ON_429 + 1
    assert clock.sleeps == [1, 2]  # exponential


def test_418_bans_the_client_and_sends_nothing_until_retry_after_has_passed():
    current = {"now": RECORDED_AT}
    seen = []
    client = make_client(
        serve({"code": -1003}, status=418, headers={"Retry-After": "120"}, seen=seen),
        now=lambda: current["now"],
    )

    with pytest.raises(cm.BinanceBanned) as first:
        cm.fetch_daily_klines("BTCUSDT", client=client, now=RECORDED_AT)
    assert first.value.until == RECORDED_AT + timedelta(seconds=120)

    with pytest.raises(cm.BinanceBanned):
        cm.fetch_crypto_tickers(["BTCUSDT"], client=client)
    assert len(seen) == 1  # the second call never reached the network

    current["now"] = RECORDED_AT + timedelta(seconds=121)
    with pytest.raises(cm.BinanceBanned):  # the server still answers 418; one more request was allowed
        cm.fetch_daily_klines("BTCUSDT", client=client, now=RECORDED_AT)
    assert len(seen) == 2


def test_other_http_errors_and_non_json_raise_binance_error():
    with pytest.raises(cm.BinanceError):
        cm.fetch_daily_klines("BTCUSDT", client=make_client(serve({"code": -1000}, status=500)), now=RECORDED_AT)
    text_client = make_client(lambda request: httpx.Response(502, text="Bad gateway"))
    with pytest.raises(cm.BinanceError):
        cm.fetch_daily_klines("BTCUSDT", client=text_client, now=RECORDED_AT)


def test_transport_failure_raises_binance_error():
    def handler(request):
        raise httpx.ConnectError("offline", request=request)

    with pytest.raises(cm.BinanceError):
        cm.fetch_crypto_tickers(["BTCUSDT"], client=make_client(handler))


# ----------------------------------------------------------------------------- yfinance fallback

class FakeFastInfo:
    def __init__(self, last, previous):
        self.last_price = last
        self.previous_close = previous


def test_fallback_quote_is_labelled_usd_and_yfinance(monkeypatch):
    yf = pytest.importorskip("yfinance")
    asked = []

    class FakeTicker:
        def __init__(self, symbol):
            asked.append(symbol)
            self.fast_info = FakeFastInfo(42410.5, 50000.0)

    monkeypatch.setattr(yf, "Ticker", FakeTicker)

    quote = cm.fetch_crypto_quote_fallback("BTC")

    assert asked == ["BTC-USD"]
    assert quote.currency == "USD"            # never relabelled USDT
    assert quote.source == "yfinance"
    assert quote.last_price == Decimal("42410.5")
    assert quote.change_pct == Decimal("-15.18")
    assert quote.high_24h is None and quote.volume_24h is None


def test_fallback_without_previous_close_has_no_change(monkeypatch):
    yf = pytest.importorskip("yfinance")
    monkeypatch.setattr(yf, "Ticker", lambda symbol: type("T", (), {"fast_info": FakeFastInfo(1.5, None)})())

    quote = cm.fetch_crypto_quote_fallback("ETH")

    assert quote.change_pct is None


def test_fallback_returns_none_when_yfinance_fails(monkeypatch):
    yf = pytest.importorskip("yfinance")

    def broken(symbol):
        raise RuntimeError("no data")

    monkeypatch.setattr(yf, "Ticker", broken)

    assert cm.fetch_crypto_quote_fallback("BTC") is None


def test_fallback_rejects_bad_coin_codes():
    with pytest.raises(ValueError):
        cm.fetch_crypto_quote_fallback("btc; drop")
