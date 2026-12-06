"""bigpara gold parsing: all nine contract types, read row by row, never derived.

Uses the recorded page ``tests/fixtures/bigpara_altin_2026-12-05.html``
(scripts and navigation removed) and ``httpx.MockTransport``; no network.
"""
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

import httpx
import pytest

from data_sources import gold_tr

PAGE = (Path(__file__).resolve().parents[1] / "fixtures" / "bigpara_altin_2026-12-05.html").read_text(encoding="utf-8")
FETCHED_AT = datetime(2026, 12, 5, 12, 5, tzinfo=timezone.utc)
PAGE_TIME = datetime(2026, 12, 5, 12, 2, 31, tzinfo=timezone.utc)  # 15:02:31 Istanbul

# (gold_type, symbol, unit, currency, buy, sell, change_pct) as shown on the recorded page.
EXPECTED = [
    ("gram_altin", "GRAM", "gram", "TRY", "6207.42", "6208.45", "1.40"),
    ("ceyrek_altin", "CEYREK", "piece", "TRY", "10204.00", "10355.00", "1.82"),
    ("yarim_altin", "YARIM", "piece", "TRY", "20408.00", "20585.00", "1.51"),
    ("tam_altin", "TAM", "piece", "TRY", "40177.68", "40972.45", "1.46"),
    ("cumhuriyet_altini", "CUMHURIYET", "piece", "TRY", "40690.00", "41138.00", "1.82"),
    ("ata_altin", "ATA", "piece", "TRY", "41433.23", "42480.64", "1.46"),
    ("resat_altini", "RESAT", "piece", "TRY", "40722.47", "41170.95", "1.90"),
    ("bilezik_22_ayar", "BILEZIK22", "gram", "TRY", "5702.00", "5738.00", "1.18"),
    ("ons", "ONS", "troy_oz", "USD", "3786.38", "3786.99", "1.18"),
]


def test_recorded_page_gives_every_contract_type_with_buy_sell_change_and_unit():
    quotes = gold_tr.parse_gold_page(PAGE, now=FETCHED_AT)

    actual = [(q.gold_type, q.symbol, q.unit, q.currency, q.buy, q.sell, q.change_pct) for q in quotes]
    assert actual == [
        (g, s, u, c, Decimal(b), Decimal(se), Decimal(ch)) for g, s, u, c, b, se, ch in EXPECTED
    ]
    assert {q.source for q in quotes} == {"bigpara"}
    assert {q.as_of for q in quotes} == {PAGE_TIME}


def test_resat_is_not_confused_with_kulplu_resat():
    quotes = {q.gold_type: q for q in gold_tr.parse_gold_page(PAGE, now=FETCHED_AT)}

    # Kulplu Reşat (40.724,69) is listed after Reşat (40.722,47) on the page.
    assert quotes["resat_altini"].buy == Decimal("40722.47")


def test_contract_types_cover_database_contract_table():
    assert [t.gold_type for t in gold_tr.GOLD_TYPES.values()] == [row[0] for row in EXPECTED]


def table(rows, headers=("Sembol", "Alış", "Satış", "Fark (%)")):
    head = "".join(f"<th>{h}</th>" for h in headers)
    body = "".join(
        f'<tr><td><a href="/altin/{slug}-fiyati/">x</a></td>' + "".join(f"<td>{c}</td>" for c in cells) + "</tr>"
        for slug, cells in rows
    )
    return f"<table><tr>{head}</tr>{body}</table>"


def test_a_coin_missing_from_the_page_is_absent_not_derived_from_ons_or_gram():
    page = table([("altin-ons", ["3.786,38", "3.786,99", "%+1,18"]), ("gram-altin", ["6.207,42", "6.208,45", "%+1,40"])])

    quotes = gold_tr.parse_gold_page(page, now=FETCHED_AT)

    assert [q.gold_type for q in quotes] == ["gram_altin", "ons"]


@pytest.mark.parametrize("cells", [["-", "6.208,45", "%+1,40"], ["0,00", "6.208,45", "%+1,40"], ["6.207,42", "abc", "%+1,40"]])
def test_a_row_without_a_usable_buy_and_sell_is_left_out(cells):
    assert gold_tr.parse_gold_page(table([("gram-altin", cells)]), now=FETCHED_AT) == []


def test_unreadable_change_is_none_and_columns_follow_the_headers():
    page = table([("ceyrek-altin", ["%-0,50", "10.355,00", "10.204,00"])], headers=("Sembol", "Fark (%)", "Satış", "Alış"))
    no_change = table([("tam-altin", ["40.177,68", "40.972,45", "-"])])

    [ceyrek] = gold_tr.parse_gold_page(page, now=FETCHED_AT)
    [tam] = gold_tr.parse_gold_page(no_change, now=FETCHED_AT)

    assert (ceyrek.buy, ceyrek.sell, ceyrek.change_pct) == (Decimal("10204.00"), Decimal("10355.00"), Decimal("-0.50"))
    assert tam.change_pct is None


def test_a_table_without_buy_and_sell_headers_is_ignored():
    page = table([("gram-altin", ["1", "2", "3"])], headers=("Sembol", "Fiyat", "Fark", "Grafik"))

    assert gold_tr.parse_gold_page(page, now=FETCHED_AT) == []


def test_without_a_page_time_as_of_is_the_fetch_time():
    [quote] = gold_tr.parse_gold_page(table([("gram-altin", ["1,00", "2,00", "-"])]), now=FETCHED_AT)

    assert quote.as_of == FETCHED_AT


@pytest.mark.parametrize("text, now, expected", [
    ("Son Güncelleme 05 Aralık, 15:02:31", FETCHED_AT, PAGE_TIME),
    # Shown on 1 January for a quote of 31 December: the previous year.
    ("Son Güncelleme 31 Aralık, 18:00", datetime(2027, 1, 1, 7, tzinfo=timezone.utc),
     datetime(2026, 12, 31, 15, 0, tzinfo=timezone.utc)),
    ("Son Güncelleme 05 Smarch, 15:02", FETCHED_AT, None),
    ("Son Güncelleme 31 Şubat, 15:02", FETCHED_AT, None),
    ("no time here", FETCHED_AT, None),
])
def test_page_updated_at_reads_the_turkish_text(text, now, expected):
    assert gold_tr.page_updated_at(text, now=now) == expected


@pytest.mark.parametrize("text, expected", [
    ("6.207,42", Decimal("6207.42")), ("%+1,40", Decimal("1.40")), ("%-0,05", Decimal("-0.05")),
    ("121.144,00", Decimal("121144.00")), ("-", None), ("", None), ("1,2,3", None),
])
def test_parse_tr_number(text, expected):
    assert gold_tr.parse_tr_number(text) == expected


def test_fetch_reads_the_page_once():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, text=PAGE)

    quotes = gold_tr.fetch_gold_quotes(transport=httpx.MockTransport(handler), now=FETCHED_AT)

    assert len(quotes) == 9
    assert [str(r.url) for r in seen] == [gold_tr.URL]


@pytest.mark.parametrize("response", [httpx.Response(503, text="down"), httpx.Response(200, text="<html></html>")])
def test_fetch_returns_none_on_failure_or_an_empty_page(response):
    assert gold_tr.fetch_gold_quotes(transport=httpx.MockTransport(lambda r: response), now=FETCHED_AT) is None
