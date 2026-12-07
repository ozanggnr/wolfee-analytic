"""The instrument universe: reviewed list files, the seed built from them, and the
manual update script (DATABASE_CONTRACT §4.6, REQ-42).

Nothing here scrapes an index list at runtime. The lists are static files in
``backend/data/universe`` that a person reviews and commits:

    python -m services.universe diff --list sp500 --input holdings-daily-us-en-spy.xlsx
    python -m services.universe diff --list bist100 --input bist100.csv
    python -m services.universe diff --list crypto --input coins.json --binance exchangeInfo.json
    ... add --write to rewrite the CSV and MANIFEST.json (never pushes, never seeds)

The release command's instrument sync (``python -m services.instrument_service``)
then applies the committed lists: a listed symbol is active, a symbol that left its
list is set inactive and kept (D10: hidden from the category list, still searchable,
refreshed and valued).
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Iterable, Optional

UNIVERSE_DIR = Path(__file__).resolve().parent.parent / "data" / "universe"
MANIFEST = "MANIFEST.json"
LIST_NAMES = ("bist100", "sp500", "crypto")
CSV_COLUMNS = ("symbol", "provider_symbol", "name")
CRYPTO_LIST_SIZE = 25

# category -> (exchange, asset_class, currency, quantity_unit) for list-driven categories
_CATEGORY_IDENTITY = {
    "bist100": ("BIST", "equity", "TRY", "share"),
    "sp500": ("US", "equity", "USD", "share"),
    "crypto": ("CRYPTO", "crypto", "USDT", "coin"),
    "commodity": ("CMDTY", "commodity", "USD", "unit"),
}
# DATABASE_CONTRACT §4.5.1 back-fill, also used for seeds that carry no category.
EXCHANGE_CATEGORY = {
    "BIST": ("bist100", "share"),
    "US": ("sp500", "share"),
    "CMDTY": ("commodity", "unit"),
    "CRYPTO": ("crypto", "coin"),
}

# A ticker starts with a letter: SPY's file also lists contra/CVR placeholders such as
# "2602335D CONTRA HOLOGIC", which are not index constituents.
_EQUITY_SYMBOL = re.compile(r"[A-Z][A-Z0-9]{0,9}(?:\.[A-Z])?")
_CRYPTO_ASSET = re.compile(r"[A-Z0-9]{2,15}")

# §4.6: stablecoins and wrapped, staked or bridged duplicates are not a market view.
# Gold-backed tokens are excluded too: they track an asset the gold category covers.
EXCLUDED_CRYPTO = frozenset({
    "USDT", "USDC", "DAI", "FDUSD", "TUSD", "USDE", "USDS", "PYUSD", "USD1", "BUSD", "RLUSD",
    "FRAX", "USDD", "USDP", "GUSD", "LUSD", "EURC", "EURI", "AEUR", "BFUSD", "USDF", "USDTB",
    "USD0", "USDG", "USDX", "SUSDE", "SUSDS", "XUSD",
    "WBTC", "WETH", "STETH", "WSTETH", "WEETH", "CBBTC", "RETH", "METH", "BETH", "WBETH",
    "CBETH", "JITOSOL", "MSOL", "BNSOL", "LBTC", "SOLVBTC", "CLBTC", "TBTC", "BTCB", "WBNB",
    "XAUT", "PAXG",
})
_EXCLUDED_NAME_WORDS = ("wrapped", "staked", "bridged", "liquid staking", "restaked", "stablecoin")


@dataclass(frozen=True)
class ListEntry:
    symbol: str           # canonical, e.g. BRK.B, THYAO, BTC
    provider_symbol: str  # what the provider needs, e.g. BRK-B, THYAO.IS, BTCUSDT
    name: str


@dataclass(frozen=True)
class UniverseSeed:
    """One instrument for ``instrument_service.sync_instruments``. ``listed`` False
    means the instrument is kept (and refreshed) but not in its category's list."""
    symbol: str
    exchange: str
    provider_symbol: str
    currency: str
    asset_class: str
    name: Optional[str]
    category: str
    quantity_unit: str
    listed: bool


# ------------------------------------------------------------------ list files
def list_path(name: str, directory: Path = UNIVERSE_DIR) -> Path:
    if name not in LIST_NAMES:
        raise ValueError(f"unknown list {name!r}; expected one of {', '.join(LIST_NAMES)}")
    return directory / f"{name}.csv"


def read_list(name: str, directory: Path = UNIVERSE_DIR) -> Optional[tuple[ListEntry, ...]]:
    """The committed list, or None when its file does not exist yet."""
    path = list_path(name, directory)
    if not path.exists():
        return None
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        if tuple(reader.fieldnames or ()) != CSV_COLUMNS:
            raise ValueError(f"{path.name}: columns must be {','.join(CSV_COLUMNS)}")
        entries = tuple(ListEntry(row["symbol"].strip(), row["provider_symbol"].strip(), row["name"].strip())
                        for row in reader)
    _check_unique(entries, path.name)
    return entries


def _check_unique(entries: Iterable[ListEntry], label: str) -> None:
    seen_symbols, seen_providers = set(), set()
    for entry in entries:
        if not entry.symbol or not entry.provider_symbol:
            raise ValueError(f"{label}: a row has an empty symbol or provider_symbol")
        if entry.symbol in seen_symbols or entry.provider_symbol in seen_providers:
            raise ValueError(f"{label}: {entry.symbol} is listed twice")
        seen_symbols.add(entry.symbol)
        seen_providers.add(entry.provider_symbol)


def _csv_bytes(entries: Iterable[ListEntry]) -> bytes:
    lines = [",".join(CSV_COLUMNS)]
    for entry in sorted(entries, key=lambda e: e.symbol):
        lines.append(",".join(_csv_field(v) for v in (entry.symbol, entry.provider_symbol, entry.name)))
    return ("\n".join(lines) + "\n").encode("utf-8")


def _csv_field(value: str) -> str:
    if any(ch in value for ch in ',"\n'):
        return '"' + value.replace('"', '""') + '"'
    return value


def write_list(name: str, entries: tuple[ListEntry, ...], *, source: str, as_of: str,
               reviewed_by: str = "pending review", note: Optional[str] = None,
               directory: Path = UNIVERSE_DIR) -> Path:
    """Rewrite ``<name>.csv`` (sorted by symbol) and its MANIFEST.json entry."""
    _check_unique(entries, name)
    directory.mkdir(parents=True, exist_ok=True)
    payload = _csv_bytes(entries)
    path = list_path(name, directory)
    path.write_bytes(payload)
    manifest_path = directory / MANIFEST
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}
    manifest[name] = {
        "source": source,
        "as_of": as_of,
        "count": len(entries),
        "sha256": hashlib.sha256(payload).hexdigest(),
        "reviewed_by": reviewed_by,
    }
    if note:
        manifest[name]["note"] = note
    manifest_path.write_text(json.dumps(dict(sorted(manifest.items())), indent=2, ensure_ascii=False) + "\n",
                             encoding="utf-8")
    return path


def verify_manifest(directory: Path = UNIVERSE_DIR) -> list[str]:
    """Problems between the CSV files and MANIFEST.json (empty when they agree)."""
    manifest_path = directory / MANIFEST
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}
    problems = []
    for name in LIST_NAMES:
        path = list_path(name, directory)
        if not path.exists():
            if name in manifest:
                problems.append(f"{name}: in MANIFEST.json but {path.name} is missing")
            continue
        record = manifest.get(name)
        if record is None:
            problems.append(f"{name}: {path.name} has no MANIFEST.json entry")
            continue
        entries = read_list(name, directory) or ()
        # LF bytes, as written: a Windows checkout may have turned them into CRLF.
        if hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest() != record.get("sha256"):
            problems.append(f"{name}: sha256 differs from MANIFEST.json")
        if len(entries) != record.get("count"):
            problems.append(f"{name}: {len(entries)} rows, MANIFEST.json says {record.get('count')}")
    return problems


# ------------------------------------------------------------------ input parsers
def parse_spy_holdings(path: Path) -> tuple[tuple[ListEntry, ...], Optional[str]]:
    """State Street SPDR SPY daily holdings (.xlsx) -> entries and the file's as-of date.

    Rows without a usable equity ticker (cash, futures, "-") are skipped.
    """
    import openpyxl

    workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        rows = list(workbook.active.iter_rows(values_only=True))
    finally:
        workbook.close()
    as_of = None
    header_index = None
    for index, row in enumerate(rows):
        first = str(row[0] or "").strip()
        if first.startswith("Holdings:") and len(row) > 1 and row[1]:
            as_of = _spy_date(str(row[1]))
        if first == "Name" and len(row) > 1 and str(row[1] or "").strip() == "Ticker":
            header_index = index
            break
    if header_index is None:
        raise ValueError("SPY holdings: header row 'Name, Ticker' not found")
    entries = []
    for row in rows[header_index + 1:]:
        ticker = str(row[1] or "").strip().upper()
        name = " ".join(str(row[0] or "").split())
        if not ticker or not name:
            break  # the holdings table ends at the first empty row
        if not _EQUITY_SYMBOL.fullmatch(ticker):
            continue
        entries.append(ListEntry(ticker, ticker.replace(".", "-"), name))
    return tuple(entries), as_of


def _spy_date(text: str) -> Optional[str]:
    match = re.search(r"(\d{2}-[A-Za-z]{3}-\d{4})", text)
    return datetime.strptime(match.group(1), "%d-%b-%Y").date().isoformat() if match else None


def parse_symbol_file(path: Path, list_name: str) -> tuple[ListEntry, ...]:
    """A reviewed CSV or text file of tickers: a ``symbol`` column (``name`` optional), or
    one ticker per line. Used for the BIST 100 file exported from Borsa İstanbul's index
    constituent data. BIST tickers get the ``.IS`` provider suffix."""
    lines = [line for line in path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]
    if not lines:
        raise ValueError(f"{path.name} is empty")
    delimiter = ";" if ";" in lines[0] else ","
    rows = list(csv.reader(lines, delimiter=delimiter))
    header = [cell.strip().lower() for cell in rows[0]]
    if "symbol" in header:
        symbol_at = header.index("symbol")
        name_at = header.index("name") if "name" in header else None
        pairs = [(row[symbol_at], row[name_at] if name_at is not None and name_at < len(row) else "")
                 for row in rows[1:]]
    else:
        pairs = [(row[0], "") for row in rows]
    entries = []
    for raw_symbol, name in pairs:
        symbol = raw_symbol.strip().upper().removesuffix(".IS").removesuffix(".E")
        if not _EQUITY_SYMBOL.fullmatch(symbol):
            raise ValueError(f"{path.name}: {raw_symbol!r} is not a ticker")
        provider = f"{symbol}.IS" if list_name == "bist100" else symbol.replace(".", "-")
        entries.append(ListEntry(symbol, provider, name.strip() or symbol))
    _check_unique(entries, path.name)
    return tuple(entries)


def parse_crypto_inputs(ranking: list[dict], exchange_info: dict,
                        size: int = CRYPTO_LIST_SIZE) -> tuple[ListEntry, ...]:
    """Top ``size`` coins by market cap (a public ranking, e.g. CoinGecko /coins/markets,
    already ordered by market cap) that have a TRADING Binance spot ``<COIN>USDT`` pair.
    Stablecoins and wrapped, staked or bridged duplicates are excluded (§4.6)."""
    pairs = {
        s["baseAsset"].upper()
        for s in exchange_info.get("symbols", [])
        if s.get("quoteAsset") == "USDT" and s.get("status") == "TRADING"
    }
    entries: list[ListEntry] = []
    for coin in ranking:
        asset = str(coin.get("symbol", "")).upper()
        name = " ".join(str(coin.get("name", "")).split())
        if (not _CRYPTO_ASSET.fullmatch(asset) or asset in EXCLUDED_CRYPTO
                or any(word in name.lower() for word in _EXCLUDED_NAME_WORDS)
                or asset not in pairs or any(e.symbol == asset for e in entries)):
            continue
        entries.append(ListEntry(asset, f"{asset}USDT", name or asset))
        if len(entries) == size:
            break
    return tuple(entries)


# ------------------------------------------------------------------ seed
def _legacy_symbols(category: str) -> tuple[str, ...]:
    """Today's equity universe (quant.universe), canonical symbols."""
    from quant.universe import BIST_SYMBOLS, GLOBAL_SYMBOLS

    if category == "bist100":
        return tuple(s.removesuffix(".IS") for s in BIST_SYMBOLS)
    return tuple(GLOBAL_SYMBOLS)


def _provider(category: str, symbol: str) -> str:
    return f"{symbol}.IS" if category == "bist100" else symbol.replace(".", "-")


def _seed(category: str, entry: ListEntry, listed: bool) -> UniverseSeed:
    exchange, asset_class, currency, unit = _CATEGORY_IDENTITY[category]
    return UniverseSeed(entry.symbol, exchange, entry.provider_symbol, currency, asset_class,
                        entry.name or None, category, unit, listed)


def _equity_seeds(category: str, directory: Path) -> list[UniverseSeed]:
    """Listed symbols from the reviewed file; today's symbols outside it are kept
    unlisted (D10). Without a file yet, today's symbols stay listed."""
    legacy = _legacy_symbols(category)
    listed = read_list(category, directory)
    if listed is None:
        return [_seed(category, ListEntry(s, _provider(category, s), ""), True) for s in legacy]
    in_list = {entry.symbol for entry in listed}
    seeds = [_seed(category, entry, True) for entry in listed]
    seeds += [_seed(category, ListEntry(s, _provider(category, s), ""), False)
              for s in legacy if s not in in_list]
    return seeds


def universe_seeds(directory: Path = UNIVERSE_DIR) -> tuple[UniverseSeed, ...]:
    """Every instrument Wolfee tracks: gold (§4.5.1), commodities, BIST 100, S&P 500, crypto."""
    from data_sources.gold_tr import GOLD_TYPES
    from quant.universe import COMMODITIES_SYMBOLS

    seeds = [
        UniverseSeed(g.symbol, "TR_GOLD", g.gold_type, g.currency, "gold", g.display_name,
                     "gold_tr", g.unit, True)
        for g in GOLD_TYPES.values()
    ]
    seeds += [_seed("commodity", ListEntry(symbol, symbol, name), True)
              for symbol, name in COMMODITIES_SYMBOLS.items()]
    seeds += _equity_seeds("bist100", directory)
    seeds += _equity_seeds("sp500", directory)
    seeds += [_seed("crypto", entry, True) for entry in read_list("crypto", directory) or ()]
    return tuple(seeds)


def list_driven_categories(directory: Path = UNIVERSE_DIR) -> frozenset[str]:
    """Categories whose membership the seed defines completely: a row of such a category
    that is not in the seed has left its list and is deactivated by the sync."""
    categories = {"gold_tr", "commodity"}
    categories |= {name for name in LIST_NAMES if list_path(name, directory).exists()}
    return frozenset(categories)


def collisions(seeds: Iterable[UniverseSeed]) -> dict[str, list[str]]:
    """Symbols listed (active) in more than one category; the market and lens endpoints
    require ``category`` for them (API_CONTRACT §8.1)."""
    by_symbol: dict[str, list[str]] = {}
    for seed in seeds:
        if seed.listed:
            by_symbol.setdefault(seed.symbol, []).append(seed.category)
    return {symbol: sorted(cats) for symbol, cats in sorted(by_symbol.items()) if len(cats) > 1}


# ------------------------------------------------------------------ diff script
@dataclass(frozen=True)
class ListDiff:
    added: tuple[ListEntry, ...]
    removed: tuple[ListEntry, ...]
    count: int


def diff_lists(old: Optional[tuple[ListEntry, ...]], new: tuple[ListEntry, ...]) -> ListDiff:
    old_by_symbol = {e.symbol: e for e in old or ()}
    new_by_symbol = {e.symbol: e for e in new}
    return ListDiff(
        added=tuple(e for s, e in sorted(new_by_symbol.items()) if s not in old_by_symbol),
        removed=tuple(e for s, e in sorted(old_by_symbol.items()) if s not in new_by_symbol),
        count=len(new),
    )


def _load_input(args) -> tuple[tuple[ListEntry, ...], str, str]:
    """(entries, source, as_of) from the downloaded file(s) given on the command line."""
    path = Path(args.input)
    today = date.today().isoformat()
    if args.list == "sp500":
        if path.suffix.lower() == ".xlsx":
            entries, as_of = parse_spy_holdings(path)
            return entries, args.source or "State Street SPDR SPY daily holdings (ssga.com)", \
                args.as_of or as_of or today
        return parse_symbol_file(path, "sp500"), args.source or path.name, args.as_of or today
    if args.list == "bist100":
        return (parse_symbol_file(path, "bist100"),
                args.source or "Borsa İstanbul index constituent file (borsaistanbul.com)",
                args.as_of or today)
    if not args.binance:
        raise SystemExit("--list crypto needs --binance <exchangeInfo.json>")
    ranking = json.loads(path.read_text(encoding="utf-8"))
    exchange_info = json.loads(Path(args.binance).read_text(encoding="utf-8"))
    return (parse_crypto_inputs(ranking, exchange_info),
            args.source or "CoinGecko /coins/markets by market cap; Binance /api/v3/exchangeInfo USDT pairs",
            args.as_of or today)


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m services.universe")
    commands = parser.add_subparsers(dest="command", required=True)
    diff_cmd = commands.add_parser("diff", help="compare a downloaded list with the committed one")
    diff_cmd.add_argument("--list", required=True, choices=LIST_NAMES)
    diff_cmd.add_argument("--input", required=True)
    diff_cmd.add_argument("--binance", help="Binance exchangeInfo JSON (crypto only)")
    diff_cmd.add_argument("--source", help="override the source recorded in MANIFEST.json")
    diff_cmd.add_argument("--as-of", dest="as_of", help="override the as-of date (YYYY-MM-DD)")
    diff_cmd.add_argument("--write", action="store_true", help="rewrite the CSV and MANIFEST.json")
    diff_cmd.add_argument("--reviewed-by", dest="reviewed_by", default="pending review",
                          help="who reviewed the diff (recorded in MANIFEST.json)")
    diff_cmd.add_argument("--note", help="free-text note recorded in MANIFEST.json")
    commands.add_parser("verify", help="check the CSV files against MANIFEST.json")
    commands.add_parser("report", help="print counts, unlisted symbols and collisions of the seed")
    args = parser.parse_args(argv)

    if args.command == "verify":
        problems = verify_manifest()
        print("\n".join(problems) if problems else "MANIFEST.json matches the list files")
        return 1 if problems else 0
    if args.command == "report":
        return _report()

    entries, source, as_of = _load_input(args)
    result = diff_lists(read_list(args.list), entries)
    print(f"{args.list}: {result.count} symbols (as of {as_of}); "
          f"{len(result.added)} added, {len(result.removed)} removed")
    for entry in result.added:
        print(f"+ {entry.symbol}\t{entry.provider_symbol}\t{entry.name}")
    for entry in result.removed:
        print(f"- {entry.symbol}\t{entry.provider_symbol}\t{entry.name}")
    if args.write:
        path = write_list(args.list, entries, source=source, as_of=as_of, reviewed_by=args.reviewed_by,
                          note=args.note)
        print(f"wrote {path} and {MANIFEST}; review the diff and commit it on a branch")
    return 0


def _report() -> int:
    seeds = universe_seeds()
    by_category: dict[str, list[UniverseSeed]] = {}
    for seed in seeds:
        by_category.setdefault(seed.category, []).append(seed)
    for category, rows in by_category.items():
        unlisted = sorted(s.symbol for s in rows if not s.listed)
        print(f"{category}: {sum(s.listed for s in rows)} listed, {len(unlisted)} unlisted")
        if unlisted:
            print("  unlisted: " + ", ".join(unlisted))
    found = collisions(seeds)
    print("collisions: " + (", ".join(f"{s} ({'/'.join(c)})" for s, c in found.items()) or "none"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
