"""Batched yfinance quotes and the chunked back-fill.

The frames are real ``yfinance.download`` results recorded on 2026-12-05 (a
Saturday) as CSV (``tests/fixtures/yf_download_*``) and served by a fake
``download``; no test opens a network connection.
"""
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

pd = pytest.importorskip("pandas")

from data_sources import yf_batch  # noqa: E402
from quant.types import DailyBar  # noqa: E402

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def recorded(name):
    return pd.read_csv(FIXTURES / name, header=[0, 1], index_col=0, parse_dates=True)


QUOTES = recorded("yf_download_quotes_5d_2026-12-05.csv")      # THYAO.IS, AAPL, BRK-B, NOPEXX.IS (failed)
HISTORY = recorded("yf_download_history_2026-11-24_2026-12-05.csv")  # THYAO.IS, AAPL
TODAY = date(2026, 12, 5)


class FakeDownload:
    def __init__(self, frame=None, error=None):
        self.frame, self.error, self.calls = frame, error, []

    def __call__(self, symbols, **kwargs):
        self.calls.append((list(symbols), kwargs))
        if self.error:
            raise self.error
        return self.frame


# ----------------------------------------------------------------------------- batches

def test_batches_hold_at_most_100_and_put_unlisted_symbols_after_listed_ones():
    listed = [f"S{i}" for i in range(150)]

    batches = yf_batch.quote_batches(listed, unlisted=["ASML", "S3", "TSM"])

    assert [len(b) for b in batches] == [100, 52]
    assert batches[1][-2:] == ["ASML", "TSM"]      # S3 is listed already: once only
    assert sum(len(b) for b in batches) == 152


@pytest.mark.parametrize("bad", ["aapl", "AAPL;", "", "A" * 21, None])
def test_invalid_symbols_are_rejected(bad):
    with pytest.raises(ValueError):
        yf_batch.quote_batches([bad])


@pytest.mark.parametrize("size", [0, 101, True])
def test_batch_size_is_bounded(size):
    with pytest.raises(ValueError):
        yf_batch.quote_batches(["AAPL"], size=size)


# ----------------------------------------------------------------------------- quotes

def test_one_download_per_batch_and_quotes_from_the_recorded_frame():
    download = FakeDownload(QUOTES)

    quotes = yf_batch.fetch_quotes_batched(["THYAO.IS", "AAPL"], unlisted=["BRK-B", "NOPEXX.IS"], download=download)

    assert len(download.calls) == 1
    assert download.calls[0] == (["THYAO.IS", "AAPL", "BRK-B", "NOPEXX.IS"], {"period": "5d"})
    assert set(quotes) == {"THYAO.IS", "AAPL", "BRK-B"}   # the failed symbol is absent, not zero
    thyao = quotes["THYAO.IS"]
    assert thyao.session_date == date(2026, 12, 4)
    assert thyao.price == Decimal("317.250000")
    assert thyao.previous_close == Decimal("319.000000")
    assert thyao.change_pct == Decimal("-0.55")            # (317.25 - 319) / 319 = -0.5486 %
    assert (thyao.open, thyao.high, thyao.low) == (Decimal("319.750000"), Decimal("320.000000"), Decimal("316.500000"))
    assert thyao.volume == Decimal("18161704")
    assert thyao.source == "yfinance"
    # Yahoo's float noise is cut at 6 decimals, like services.daily_bars.
    assert quotes["AAPL"].price == Decimal("345.869995")
    assert quotes["AAPL"].change_pct == Decimal("-0.28")    # (345.869995 - 346.850006) / 346.850006
    assert quotes["BRK-B"].change_pct == Decimal("1.30")    # (581.950012 - 574.460022) / 574.460022


def test_150_symbols_take_two_downloads():
    download = FakeDownload(QUOTES)

    yf_batch.fetch_quotes_batched([f"S{i}" for i in range(150)], download=download)

    assert [len(symbols) for symbols, _ in download.calls] == [100, 50]


def test_a_failing_batch_is_skipped_and_returns_nothing():
    assert yf_batch.fetch_quotes_batched(["AAPL"], download=FakeDownload(error=RuntimeError("boom"))) == {}


def test_single_row_has_no_previous_close_and_no_change():
    frame = HISTORY.loc[pd.to_datetime(["2026-12-04"])]

    quotes = yf_batch.fetch_quotes_batched(["THYAO.IS"], download=FakeDownload(frame))

    assert quotes["THYAO.IS"].previous_close is None
    assert quotes["THYAO.IS"].change_pct is None


def test_single_level_frame_is_read_for_a_single_symbol():
    frame = HISTORY["THYAO.IS"]

    quotes = yf_batch.fetch_quotes_batched(["THYAO.IS"], download=FakeDownload(frame))

    assert quotes["THYAO.IS"].price == Decimal("317.250000")


# ----------------------------------------------------------------------------- plan

def test_plan_fetches_only_missing_days_grouped_by_start():
    latest = {
        "AAPL": date(2026, 12, 4),        # Friday stored, today Saturday: up to date
        "THYAO.IS": date(2026, 12, 2),    # misses 3 and 4 December
        "GARAN.IS": date(2026, 12, 2),
        "MSFT": None,                     # never stored: one year
    }

    chunks = yf_batch.plan_backfill(latest, TODAY, chunk_size=1)

    assert chunks == [
        yf_batch.BackfillChunk(date(2025, 12, 5), TODAY, ("MSFT",)),
        yf_batch.BackfillChunk(date(2026, 12, 3), TODAY, ("THYAO.IS",)),
        yf_batch.BackfillChunk(date(2026, 12, 3), TODAY, ("GARAN.IS",)),
    ]


def test_a_gap_of_only_a_weekend_needs_no_request():
    assert yf_batch.plan_backfill({"AAPL": date(2026, 12, 4)}, date(2026, 12, 7)) == []  # Monday: Sat, Sun missing
    assert len(yf_batch.plan_backfill({"AAPL": date(2026, 12, 4)}, date(2026, 12, 8))) == 1  # Tuesday: Monday missing


def test_plan_chunks_are_at_most_chunk_size():
    latest = {f"S{i}": None for i in range(120)}

    chunks = yf_batch.plan_backfill(latest, TODAY, chunk_size=50)

    assert [len(c.symbols) for c in chunks] == [50, 50, 20]


# ----------------------------------------------------------------------------- back-fill

def test_backfill_stores_each_chunk_and_skips_missing_days_only():
    download = FakeDownload(HISTORY)
    stored, sleeps = {}, []

    report = yf_batch.backfill_history(
        {"THYAO.IS": date(2026, 11, 25), "AAPL": date(2026, 11, 25)},
        lambda symbol, bars: stored.setdefault(symbol, []).extend(bars),
        TODAY, download=download, sleep=sleeps.append, chunk_size=1,
    )

    assert [kwargs for _, kwargs in download.calls] == [{"start": "2026-11-26", "end": "2026-12-05"}] * 2
    assert [b.date for b in stored["THYAO.IS"]] == [
        date(2026, 11, 26), date(2026, 11, 27), date(2026, 11, 30),
        date(2026, 12, 1), date(2026, 12, 2), date(2026, 12, 3), date(2026, 12, 4),
    ]
    # US Thanksgiving (26 November) has no AAPL row: it is absent, not filled in.
    assert date(2026, 11, 26) not in [b.date for b in stored["AAPL"]]
    assert stored["AAPL"][0] == DailyBar(
        date=date(2026, 11, 27), close=Decimal("358.540009"), open=Decimal("358.209991"),
        high=Decimal("359.500000"), low=Decimal("355.640015"), volume=Decimal("22683900"),
    )
    assert sleeps == [yf_batch.BACKFILL_PAUSE_SECONDS]   # between the two chunks only
    assert report == yf_batch.BackfillReport(chunks=2, symbols_fetched=2, symbols_without_bars=(),
                                             bars=7 + 6, up_to_date=0)


def test_backfill_resumes_after_a_failed_chunk():
    stored = {}
    latest = {"THYAO.IS": date(2026, 11, 25), "AAPL": date(2026, 11, 25)}

    first = yf_batch.backfill_history(latest, lambda s, b: stored.setdefault(s, b), TODAY,
                                      download=FakeDownload(error=TimeoutError()), sleep=lambda s: None)
    assert first.symbols_fetched == 0 and stored == {}
    assert set(first.symbols_without_bars) == {"THYAO.IS", "AAPL"}

    # The next run starts from what is stored (nothing): the same days are asked for again.
    second = yf_batch.backfill_history(latest, lambda s, b: stored.setdefault(s, b), TODAY,
                                       download=FakeDownload(HISTORY), sleep=lambda s: None)
    assert second.symbols_fetched == 2

    # Once stored, a run with the new latest dates asks for nothing.
    done = {symbol: bars[-1].date for symbol, bars in stored.items()}
    download = FakeDownload(HISTORY)
    third = yf_batch.backfill_history(done, lambda s, b: None, TODAY, download=download)
    assert download.calls == [] and third.up_to_date == 2


def test_chunk_drops_rows_outside_the_requested_days():
    chunk = yf_batch.BackfillChunk(date(2026, 12, 2), date(2026, 12, 4), ("THYAO.IS",))

    bars = yf_batch.fetch_backfill_chunk(chunk, download=FakeDownload(HISTORY))

    assert [b.date for b in bars["THYAO.IS"]] == [date(2026, 12, 2), date(2026, 12, 3)]


def test_bars_with_bad_values_are_dropped_or_left_none():
    frame = HISTORY.loc[pd.to_datetime(["2026-12-03", "2026-12-04"])].copy()
    frame[("THYAO.IS", "High")] = [300.0, float("nan")]   # 3 Dec: high below low -> dropped
    frame[("THYAO.IS", "Volume")] = [1.0, -5.0]           # 4 Dec: negative volume -> None

    bars = yf_batch.fetch_backfill_chunk(
        yf_batch.BackfillChunk(date(2026, 12, 3), TODAY, ("THYAO.IS",)), download=FakeDownload(frame))

    [bar] = bars["THYAO.IS"]
    assert bar.date == date(2026, 12, 4)
    assert bar.high is None and bar.volume is None and bar.close == Decimal("317.250000")
