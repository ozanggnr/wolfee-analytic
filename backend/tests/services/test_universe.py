"""REQ-42, DATABASE_CONTRACT §4.6: reviewed universe lists, the diff script and the
instrument sync with deactivation instead of deletion (D10)."""
import asyncio
import json
import os
import sys
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from database import Base  # noqa: E402
from models import Instrument  # noqa: E402
from services import instrument_service, universe  # noqa: E402
from services.universe import ListEntry  # noqa: E402


# ------------------------------------------------------------------ parsers
def write_spy_xlsx(path: Path) -> None:
    import openpyxl

    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.append(["Fund Name:", "SPDR S&P 500 ETF Trust"])
    sheet.append(["Holdings:", "As of 03-Dec-2026"])
    sheet.append([])
    sheet.append(["Name", "Ticker", "Identifier", "SEDOL", "Weight"])
    sheet.append(["APPLE INC", "AAPL", "x", "x", 7.9])
    sheet.append(["BERKSHIRE HATHAWAY INC CL B", "BRK.B", "x", "x", 1.6])
    sheet.append(["CONTRA HOLOGIC INCORPO", "2602335D", "x", "x", 0.0])
    sheet.append(["US DOLLAR", "-", "x", "x", 0.1])
    sheet.append([])
    sheet.append(["Before investing in a fund, consider its objectives."])
    workbook.save(path)


def test_spy_holdings_give_canonical_and_provider_symbols_and_skip_placeholders(tmp_path):
    path = tmp_path / "spy.xlsx"
    write_spy_xlsx(path)

    entries, as_of = universe.parse_spy_holdings(path)

    assert as_of == "2026-12-03"
    assert entries == (ListEntry("AAPL", "AAPL", "APPLE INC"),
                       ListEntry("BRK.B", "BRK-B", "BERKSHIRE HATHAWAY INC CL B"))


def test_bist_symbol_file_adds_the_provider_suffix_and_rejects_duplicates(tmp_path):
    good = tmp_path / "bist.csv"
    good.write_text("symbol;name\nTHYAO.E;Türk Hava Yolları\nGARAN;\n", encoding="utf-8")
    duplicate = tmp_path / "dup.txt"
    duplicate.write_text("THYAO\nthyao\n", encoding="utf-8")

    assert universe.parse_symbol_file(good, "bist100") == (
        ListEntry("THYAO", "THYAO.IS", "Türk Hava Yolları"), ListEntry("GARAN", "GARAN.IS", "GARAN"))
    with pytest.raises(ValueError, match="twice"):
        universe.parse_symbol_file(duplicate, "bist100")


def test_crypto_list_keeps_ranked_coins_with_a_trading_usdt_pair_and_drops_pegged_or_wrapped():
    ranking = [
        {"symbol": "btc", "name": "Bitcoin"},
        {"symbol": "usdt", "name": "Tether"},
        {"symbol": "eth", "name": "Ethereum"},
        {"symbol": "steth", "name": "Lido Staked Ether"},
        {"symbol": "wbtc", "name": "Wrapped Bitcoin"},
        {"symbol": "leo", "name": "LEO Token"},          # no Binance pair
        {"symbol": "halt", "name": "Halted Coin"},       # pair not TRADING
        {"symbol": "sol", "name": "Solana"},
        {"symbol": "xrp", "name": "XRP"},
    ]
    pairs = [("BTC", "TRADING"), ("ETH", "TRADING"), ("STETH", "TRADING"), ("WBTC", "TRADING"),
             ("HALT", "BREAK"), ("SOL", "TRADING"), ("XRP", "TRADING")]
    exchange_info = {"symbols": [{"baseAsset": b, "quoteAsset": "USDT", "status": s} for b, s in pairs]
                     + [{"baseAsset": "USDT", "quoteAsset": "TRY", "status": "TRADING"}]}

    entries = universe.parse_crypto_inputs(ranking, exchange_info, size=3)

    assert entries == (ListEntry("BTC", "BTCUSDT", "Bitcoin"), ListEntry("ETH", "ETHUSDT", "Ethereum"),
                       ListEntry("SOL", "SOLUSDT", "Solana"))


# ------------------------------------------------------------------ files and diff
def test_written_list_round_trips_and_the_manifest_detects_edits(tmp_path):
    entries = (ListEntry("MSFT", "MSFT", "MICROSOFT CORP"), ListEntry("BRK.B", "BRK-B", "BERKSHIRE, CL B"))

    universe.write_list("sp500", entries, source="test", as_of="2026-12-03", directory=tmp_path)

    assert universe.read_list("sp500", tmp_path) == tuple(sorted(entries, key=lambda e: e.symbol))
    manifest = json.loads((tmp_path / "MANIFEST.json").read_text(encoding="utf-8"))
    assert manifest["sp500"]["count"] == 2 and manifest["sp500"]["as_of"] == "2026-12-03"
    assert universe.verify_manifest(tmp_path) == []
    with (tmp_path / "sp500.csv").open("a", encoding="utf-8") as handle:
        handle.write("NVDA,NVDA,NVIDIA\n")
    assert any("sha256" in problem for problem in universe.verify_manifest(tmp_path))


def test_diff_lists_reports_added_and_removed_symbols():
    old = (ListEntry("A", "A", "a"), ListEntry("B", "B", "b"))
    new = (ListEntry("B", "B", "b"), ListEntry("C", "C", "c"))

    result = universe.diff_lists(old, new)

    assert [e.symbol for e in result.added] == ["C"]
    assert [e.symbol for e in result.removed] == ["A"]
    assert result.count == 2


def test_diff_command_prints_the_diff_and_writes_only_with_write(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(universe, "UNIVERSE_DIR", tmp_path)
    monkeypatch.setattr(universe.read_list, "__defaults__", (tmp_path,))
    monkeypatch.setattr(universe.write_list, "__kwdefaults__",
                        {**universe.write_list.__kwdefaults__, "directory": tmp_path})
    source = tmp_path / "in.txt"
    source.write_text("THYAO\nGARAN\n", encoding="utf-8")

    universe.main(["diff", "--list", "bist100", "--input", str(source)])
    assert not (tmp_path / "bist100.csv").exists()
    universe.main(["diff", "--list", "bist100", "--input", str(source), "--write"])

    output = capsys.readouterr().out
    assert "bist100: 2 symbols" in output and "+ GARAN\tGARAN.IS" in output
    assert [e.symbol for e in universe.read_list("bist100", tmp_path)] == ["GARAN", "THYAO"]
    record = json.loads((tmp_path / "MANIFEST.json").read_text(encoding="utf-8"))["bist100"]
    assert record["reviewed_by"] == "pending review" and "note" not in record

    universe.main(["diff", "--list", "bist100", "--input", str(source), "--write", "--source", "manual copy",
                   "--as-of", "2026-12-07", "--reviewed-by", "Reviewer", "--note", "one extra code"])
    record = json.loads((tmp_path / "MANIFEST.json").read_text(encoding="utf-8"))["bist100"]
    assert (record["source"], record["as_of"], record["count"], record["reviewed_by"], record["note"]) == (
        "manual copy", "2026-12-07", 2, "Reviewer", "one extra code")
    assert universe.verify_manifest(tmp_path) == []


# ------------------------------------------------------------------ seed
def test_without_list_files_todays_equities_stay_listed(tmp_path):
    seeds = universe.universe_seeds(tmp_path)
    by_category = {}
    for seed in seeds:
        by_category.setdefault(seed.category, []).append(seed)

    assert len(by_category["gold_tr"]) == 9 and len(by_category["commodity"]) == 13
    assert all(s.listed for s in seeds)
    assert "crypto" not in by_category
    assert universe.list_driven_categories(tmp_path) == {"gold_tr", "commodity"}


def test_a_list_file_makes_todays_symbols_outside_it_unlisted(tmp_path):
    universe.write_list("sp500", (ListEntry("AAPL", "AAPL", "APPLE INC"),), source="t", as_of="2026-12-03",
                        directory=tmp_path)

    sp500 = [s for s in universe.universe_seeds(tmp_path) if s.category == "sp500"]

    assert [s.symbol for s in sp500 if s.listed] == ["AAPL"]
    assert {"ASML", "TSM", "MSFT"} <= {s.symbol for s in sp500 if not s.listed}
    assert "sp500" in universe.list_driven_categories(tmp_path)


def test_gold_seed_follows_the_contract_table():
    gold = {s.symbol: s for s in universe.universe_seeds() if s.category == "gold_tr"}

    assert set(gold) == {"GRAM", "CEYREK", "YARIM", "TAM", "CUMHURIYET", "ATA", "RESAT", "BILEZIK22", "ONS"}
    assert gold["CEYREK"].quantity_unit == "piece" and gold["CEYREK"].provider_symbol == "ceyrek_altin"
    assert gold["BILEZIK22"].quantity_unit == "gram" and gold["GRAM"].quantity_unit == "gram"
    assert (gold["ONS"].quantity_unit, gold["ONS"].currency) == ("troy_oz", "USD")
    assert {s.exchange for s in gold.values()} == {"TR_GOLD"}


def test_committed_lists_match_their_manifest_and_report_the_gram_collision():
    assert universe.verify_manifest() == []
    sp500 = universe.read_list("sp500")
    crypto = universe.read_list("crypto")
    assert 495 <= len(sp500) <= 510
    assert len(crypto) == 25
    assert not {e.symbol for e in crypto} & universe.EXCLUDED_CRYPTO
    seeds = universe.universe_seeds()
    unlisted_us = {s.symbol for s in seeds if s.category == "sp500" and not s.listed}
    assert {"ASML", "TSM"} <= unlisted_us
    assert universe.collisions(seeds).get("GRAM") == ["crypto", "gold_tr"]


# ------------------------------------------------------------------ sync
def run_with_session(scenario):
    async def go():
        engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        try:
            async with async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)() as session:
                return await scenario(session)
        finally:
            await engine.dispose()

    return asyncio.run(go())


def seed(symbol, category="sp500", listed=True):
    exchange, asset_class, currency, unit = universe._CATEGORY_IDENTITY[category]
    return universe.UniverseSeed(symbol, exchange, symbol if category != "crypto" else f"{symbol}USDT",
                                 currency, asset_class, None, category, unit, listed)


async def states(session):
    rows = (await session.scalars(select(Instrument).order_by(Instrument.symbol))).all()
    return [(r.symbol, r.category, r.is_active) for r in rows]


def test_sync_deactivates_a_symbol_that_left_its_list_and_never_deletes_it():
    async def scenario(session):
        await instrument_service.sync_instruments(session, [seed("AAPL"), seed("ASML")],
                                                  list_driven_categories={"sp500"})
        result = await instrument_service.sync_instruments(session, [seed("AAPL"), seed("ASML", listed=False)],
                                                           list_driven_categories={"sp500"})
        return result, await states(session)

    result, rows = run_with_session(scenario)

    assert result.deactivated == ("ASML (sp500)",)
    assert rows == [("AAPL", "sp500", True), ("ASML", "sp500", False)]


def test_sync_deactivates_a_list_driven_row_no_seed_names_and_reactivates_a_relisted_one():
    async def scenario(session):
        await instrument_service.sync_instruments(session, [seed("BTC", "crypto"), seed("XYZ", "crypto")],
                                                  list_driven_categories={"crypto"})
        dropped = await instrument_service.sync_instruments(session, [seed("BTC", "crypto")],
                                                            list_driven_categories={"crypto"})
        after_drop = await states(session)
        back = await instrument_service.sync_instruments(session, [seed("BTC", "crypto"), seed("XYZ", "crypto")],
                                                         list_driven_categories={"crypto"})
        return dropped, after_drop, back, await states(session)

    dropped, after_drop, back, rows = run_with_session(scenario)

    assert dropped.deactivated == ("XYZ (crypto)",)
    assert after_drop == [("BTC", "crypto", True), ("XYZ", "crypto", False)]
    assert back.reactivated == ("XYZ (crypto)",)
    assert rows == [("BTC", "crypto", True), ("XYZ", "crypto", True)]


def test_sync_of_the_full_universe_is_idempotent_and_keeps_gold_provider_keys(tmp_path):
    seeds = universe.universe_seeds()
    categories = universe.list_driven_categories()

    async def scenario(session):
        first = await instrument_service.sync_instruments(session, seeds, list_driven_categories=categories)
        second = await instrument_service.sync_instruments(session, seeds, list_driven_categories=categories)
        count = await session.scalar(select(func.count()).select_from(Instrument))
        gold = await session.scalar(select(Instrument).where(Instrument.symbol == "CEYREK"))
        inactive = await session.scalar(select(func.count()).select_from(Instrument)
                                        .where(Instrument.is_active.is_(False)))
        return first, second, count, gold.provider_symbol, gold.quantity_unit, inactive

    first, second, count, provider, unit, inactive = run_with_session(scenario)

    assert first.inserted == len(seeds) == count
    assert (second.inserted, second.updated, second.deactivated) == (0, 0, ())
    assert (provider, unit) == ("ceyrek_altin", "piece")
    assert inactive == sum(not s.listed for s in seeds)


def test_sync_without_list_driven_categories_leaves_unnamed_rows_alone():
    async def scenario(session):
        await instrument_service.sync_instruments(session, [seed("AAPL"), seed("MSFT")])
        await instrument_service.sync_instruments(session, [seed("AAPL")])
        return await states(session)

    assert run_with_session(scenario) == [("AAPL", "sp500", True), ("MSFT", "sp500", True)]
