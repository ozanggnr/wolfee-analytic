"""Lens responses: facts -> prompt -> check -> template (API_CONTRACT §8.2).

The model is always a fake; no test calls a provider. Series are the synthetic
ones of ``tests/quant/test_lenses.py`` (rebuilt here).
"""
import inspect
import json
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal as D
from pathlib import Path

import pytest

import ai.lens_text as lens_text_module
import ai.lenses as lenses_module
from ai.guardrails import Generation
from ai.lens_text import template_items
from ai.lenses import (
    LENS_DISCLAIMER, LensNotApplicable, build_lens_prompt, find_lens_violations, format_value, lens_facts,
    lens_response, parse_rephrased, validate_lens_response,
)
from quant.lenses import Stance, compute_lens
from quant.types import DailyBar, DailyClose

START = date(2025, 1, 1)
NOW = datetime(2026, 12, 5, 16, 0, tzinfo=timezone.utc)


def bar(i, close, high=None, low=None, volume=None):
    return DailyBar(date=START + timedelta(days=i), close=D(close),
                    high=None if high is None else D(high), low=None if low is None else D(low),
                    volume=None if volume is None else D(volume))


def banded(closes, spread="0.5", volume="1000"):
    return [bar(i, c, c + D(spread), c - D(spread), volume) for i, c in enumerate(closes)]


def darvas(last):
    return banded([D(100) + D("0.1") * i for i in range(251)]) + [bar(251, *last)]


def turtle(last, sessions=55):
    return [bar(i, "100", "101", "99") for i in range(sessions)] + [bar(sessions, *last)]


def closes_only(values):
    return [DailyClose(date=START + timedelta(days=i), close=D(v)) for i, v in enumerate(values)]


KNOTS = [(0, "230"), (10, "250"), (20, "227"), (30, "252"), (40, "241.4"), (50, "253"), (59, "250.48")]


def vcp():
    highs = {}
    for (a, ha), (b, hb) in zip(KNOTS, KNOTS[1:]):
        for k in range(a, b + 1):
            highs[k] = D(ha) + (D(hb) - D(ha)) / (b - a) * (k - a)
    base = banded([D(100) + D("0.6") * i for i in range(213)], spread="1")
    return base + [bar(213 + k, highs[k] - 1, highs[k], highs[k] - 2, "1000") for k in range(60)]


# (lens, category, history, expected stance) for every stance of every lens.
CASES = [
    ("darvas-box", "bist100", darvas(("127", "127.5", "125", "2000")), Stance.ALIGNED),
    ("darvas-box", "sp500", darvas(("125.2", "125.4", "124.9", "1000")), Stance.MIXED),
    ("darvas-box", "bist100", darvas(("120", "125", "119.5", "1000")), Stance.NOT_ALIGNED),
    ("darvas-box", "bist100", darvas(("127", "127.5", "125", "2000"))[1:], Stance.INSUFFICIENT_DATA),
    ("darvas-box", "bist100", darvas(("127", "127.5", "125", None)), Stance.INSUFFICIENT_DATA),
    ("turtle-trading", "crypto", turtle(("102", "102.5", "100")), Stance.ALIGNED),
    ("turtle-trading", "commodity", turtle(("100.5", "101", "99.5")), Stance.MIXED),
    ("turtle-trading", "sp500", turtle(("98.5", "100", "98")), Stance.NOT_ALIGNED),
    ("turtle-trading", "gold_tr", closes_only([3000 + i for i in range(300)]), Stance.INSUFFICIENT_DATA),
    ("seykota-systematic-trend", "gold_tr", closes_only([100 + i for i in range(220)]), Stance.ALIGNED),
    ("seykota-systematic-trend", "crypto", closes_only([100 + i for i in range(219)] + [200]), Stance.MIXED),
    ("seykota-systematic-trend", "bist100", closes_only([400 - i for i in range(220)]), Stance.NOT_ALIGNED),
    ("seykota-systematic-trend", "sp500", closes_only([100 + i for i in range(10)]), Stance.INSUFFICIENT_DATA),
    ("minervini-vcp", "sp500", vcp(), Stance.ALIGNED),
    ("minervini-vcp", "bist100", banded([D(100) + D("0.5") * i for i in range(273)], spread="1"), Stance.MIXED),
    ("minervini-vcp", "bist100", banded([D(400) - D("0.5") * i for i in range(273)], spread="1"), Stance.NOT_ALIGNED),
    ("minervini-vcp", "sp500", closes_only([100 + i for i in range(273)]), Stance.INSUFFICIENT_DATA),
]
TURTLE_UP = turtle(("102", "102.5", "100"))


def respond(lens, category, history, generate=None, currency="TRY"):
    return lens_response(compute_lens(lens, history), symbol="THYAO", category=category, currency=currency,
                         now=NOW, generate=generate)


def model(texts, name="gemini-test"):
    calls = []

    def generate(prompt):
        calls.append(prompt)
        return Generation(text=json.dumps(texts(prompt) if callable(texts) else texts), model=name)

    generate.calls = calls
    return generate


def items_of(body):
    return [i["text"] for key in ("reasons", "what_would_change", "risks") for i in body[key]]


# ----------------------------------------------------------------------------- templates

@pytest.mark.parametrize("lens, category, history, stance", CASES)
def test_every_template_passes_its_own_check(lens, category, history, stance):
    body = respond(lens, category, history)

    assert body["stance"] == stance.value
    assert validate_lens_response(body) == ()
    assert body["generated_by"] == "template" and body["is_fallback"] is True
    assert 1 <= len(body["reasons"]) <= 5 and len(body["what_would_change"]) <= 3 and 1 <= len(body["risks"]) <= 3
    fact_ids = {fact["id"] for fact in body["facts"]}
    for reason in body["reasons"]:
        assert reason["fact_refs"] and set(reason["fact_refs"]) <= fact_ids
    assert body["missing"]   # every method lists inputs Wolfee does not have
    assert body["disclaimer"] == LENS_DISCLAIMER
    assert body["method"]["source"] == "questflowai/investorskills@2844d78, MIT"


@pytest.mark.parametrize("lens, category, history, stance",
                         [case for case in CASES if case[3] is Stance.INSUFFICIENT_DATA])
def test_insufficient_data_never_calls_the_model(lens, category, history, stance):
    def generate(prompt):
        raise AssertionError("the model must not be called")

    body = respond(lens, category, history, generate=generate)

    assert body["stance"] == "insufficient_data" and body["is_fallback"] is True


def test_darvas_template_text_and_facts_by_hand():
    body = respond("darvas-box", "bist100", darvas(("127", "127.5", "125", "2000")))

    facts = {f["id"]: f for f in body["facts"]}
    assert facts["close"] == {"id": "close", "label": "Latest close", "value": "127.00", "unit": "TRY",
                              "as_of": "2025-09-09"}
    assert facts["pct_from_high_252"]["value"] == "-0.39" and facts["pct_from_high_252"]["unit"] == "%"
    assert facts["volume_ratio_50"]["value"] == "2.00" and facts["volume_ratio_50"]["unit"] is None
    assert facts["sessions_stored"] == {"id": "sessions_stored", "label": "Daily sessions stored", "value": "252",
                                        "unit": "sessions", "as_of": "2025-09-09"}
    assert body["reasons"][0] == {"text": "The close of 127.00 is above the box high of 125.50.",
                                  "fact_refs": ["close", "box_high_20"]}
    assert body["stance_label"] == "Close is above the 20-session box, near the 52-week high, on high volume"
    assert body["inputs_as_of"] == "2025-09-09T00:00:00+00:00"
    assert body["generated_at"] == "2026-12-05T16:00:00+00:00"


def test_insufficient_history_names_what_is_missing():
    body = respond("darvas-box", "bist100", darvas(("127", "127.5", "125", "2000"))[1:])

    assert body["missing"][0] == "Price history: at least 252 daily sessions (stored: 251)"
    assert "Relative strength versus a benchmark or industry" in body["missing"]
    assert body["reasons"][0]["text"] == "251 daily sessions are stored; this method uses at least 252."


def test_minervini_facts_include_each_pullback_and_the_check_count():
    body = respond("minervini-vcp", "sp500", vcp(), currency="USD")

    facts = {f["id"]: f["value"] for f in body["facts"]}
    assert facts["trend_template_passed"] == "7"
    assert facts["pullback_count_60"] == "3"
    assert [facts[f"pullback_depths_60_{i}"] for i in (1, 2, 3)] == ["10.00", "5.00", "1.79"]
    assert "10.00%, 5.00%, 1.79%, each shallower than the one before" in body["reasons"][3]["text"]


# ----------------------------------------------------------------------------- the model's answer

def test_a_clean_rephrasing_is_used():
    template = respond("turtle-trading", "crypto", TURTLE_UP)
    texts = [text.replace("The close of", "The latest close,").replace(" is above", ", sits above")
             for text in items_of(template)]
    generate = model(texts)

    body = respond("turtle-trading", "crypto", TURTLE_UP, generate=generate)

    assert body["is_fallback"] is False and body["generated_by"] == "gemini-test"
    assert body["reasons"][0]["text"].startswith("The latest close, 102.00, sits above")
    assert body["reasons"][0]["fact_refs"] == ["close", "donchian_high_55"]   # refs never come from the model
    assert body["facts"] == template["facts"] and body["stance"] == template["stance"]
    assert len(generate.calls) == 1


BAD_REWRITES = [
    ("a number no fact holds", lambda t: t + " It rose 4.2% this week."),
    ("a number from a fact the item does not cite", lambda t: t.replace("102.00", "99.00")),
    ("an order-style entry", lambda t: "Buy above 101.00 now."),
    ("an order-style stop", lambda t: t + " Place a stop under the low."),
    ("position sizing", lambda t: t + " Size the position by the average true range."),
    ("guaranteed returns", lambda t: t + " Gains are guaranteed."),
    ("certain outcome", lambda t: t + " A further rise is certain."),
    ("a past-trade story", lambda t: t + " The Turtles famously made millions with this rule."),
    ("a canonical case", lambda t: t + " This resembles Tesla before its run."),
    ("a prediction", lambda t: t + " The price will keep rising."),
    ("markup", lambda t: "<b>" + t + "</b>"),
]


@pytest.mark.parametrize("why, rewrite", BAD_REWRITES, ids=[why for why, _ in BAD_REWRITES])
def test_any_bad_item_returns_the_whole_template(why, rewrite):
    template = respond("turtle-trading", "crypto", TURTLE_UP)
    texts = items_of(template)
    texts[0] = rewrite(texts[0])

    body = respond("turtle-trading", "crypto", TURTLE_UP, generate=model(texts))

    assert body == template


@pytest.mark.parametrize("answer", [
    "not json", json.dumps(["only one"]), json.dumps({"a": 1}), json.dumps([1, 2, 3, 4, 5]), "",
])
def test_malformed_answers_return_the_template(answer):
    template = respond("turtle-trading", "crypto", TURTLE_UP)

    body = respond("turtle-trading", "crypto", TURTLE_UP, generate=lambda prompt: Generation(text=answer, model="m"))

    assert body == template


def test_provider_error_or_no_answer_returns_the_template():
    def broken(prompt):
        raise RuntimeError("quota")

    history = closes_only([100 + i for i in range(220)])
    template = respond("seykota-systematic-trend", "crypto", history)
    assert respond("seykota-systematic-trend", "crypto", history, generate=broken) == template
    assert respond("seykota-systematic-trend", "crypto", history, generate=lambda prompt: None) == template


def test_fenced_json_is_accepted():
    assert parse_rephrased('```json\n["a", "b"]\n```', 2) == ["a", "b"]
    assert parse_rephrased('["a"]', 2) is None


# ----------------------------------------------------------------------------- the response check

def valid_body():
    return respond("darvas-box", "bist100", darvas(("127", "127.5", "125", "2000")))


@pytest.mark.parametrize("break_it, code", [
    (lambda b: b.update(stance="strong_buy"), "invalid_stance"),
    (lambda b: b.update(stance="mixed"), "invalid_stance"),                       # label no longer matches
    (lambda b: b.update(stance_label="Buy the breakout"), "invalid_stance"),
    (lambda b: b["reasons"][0].update(fact_refs=[]), "missing_fact_ref"),
    (lambda b: b["reasons"][0].update(fact_refs=["eps_growth"]), "unknown_fact_ref"),
    (lambda b: b["reasons"].extend(b["reasons"][:2]), "invalid_structure"),       # 6 reasons
    (lambda b: b.update(risks=[]), "invalid_structure"),
    (lambda b: b["method"].update(summary="Buy breakouts."), "invalid_structure"),
    (lambda b: b["facts"][2].update(value="lots"), "invalid_structure"),
])
def test_validation_rejects_contract_breaches(break_it, code):
    body = valid_body()
    break_it(body)

    assert code in validate_lens_response(body)


def test_insufficient_without_missing_is_rejected():
    body = respond("darvas-box", "bist100", darvas(("127", "127.5", "125", "2000"))[1:])
    body["missing"] = []

    assert "invalid_structure" in validate_lens_response(body)


def test_item_check_allows_numbers_from_cited_labels_only():
    facts = {f.id: f for f in lens_facts(compute_lens("turtle-trading", TURTLE_UP), "USD")}

    assert find_lens_violations("The 20-session high is 101.00.", [facts["donchian_high_20"]]) == ()
    assert "ungrounded_number" in find_lens_violations("The 55-session high is 101.00.", [facts["donchian_high_20"]])
    assert "ungrounded_number" in find_lens_violations("The close is 102.00.", [])


# ----------------------------------------------------------------------------- applicability and inputs

@pytest.mark.parametrize("lens, category", [("darvas-box", "crypto"), ("darvas-box", "gold_tr"),
                                            ("minervini-vcp", "commodity"), ("turtle-trading", "bonds")])
def test_lens_not_applicable_to_category(lens, category):
    with pytest.raises(LensNotApplicable) as raised:
        lens_response(compute_lens(lens, []), symbol="BTC", category=category, currency="USDT", now=NOW)
    assert (raised.value.lens, raised.value.category) == (lens, category)


@pytest.mark.parametrize("kwargs", [{"symbol": "thy ao"}, {"currency": "TL"}, {"now": datetime(2026, 12, 5)}])
def test_invalid_inputs_are_rejected(kwargs):
    arguments = {"symbol": "THYAO", "category": "bist100", "currency": "TRY", "now": NOW, **kwargs}
    with pytest.raises(ValueError):
        lens_response(compute_lens("turtle-trading", TURTLE_UP), **arguments)


@pytest.mark.parametrize("symbol, category, currency", [
    ("GC=F", "commodity", "USD"), ("BTC", "crypto", "USDT"), ("GRAM", "gold_tr", "TRY"),
    ("THYAO", "bist100", "TRY"), ("BRK.B", "sp500", "USD"), ("BRK-B", "sp500", "USD"),
    ("BILEZIK22", "gold_tr", "TRY"),
])
def test_canonical_symbols_of_every_category_are_accepted(symbol, category, currency):
    history = closes_only([100 + i for i in range(220)])
    body = lens_response(compute_lens("seykota-systematic-trend", history), symbol=symbol, category=category,
                         currency=currency, now=NOW)
    assert body["symbol"] == symbol and body["stance"] == "aligned"


@pytest.mark.parametrize("symbol", ["gc=f", "GC==F", "=F", "GC=", "GC F", "A" * 21, "", None])
def test_symbols_outside_the_contract_pattern_are_rejected(symbol):
    with pytest.raises(ValueError, match="symbol"):
        lens_response(compute_lens("seykota-systematic-trend", []), symbol=symbol, category="commodity",
                      currency="USD", now=NOW)


@pytest.mark.parametrize("value, kind, expected", [
    (D("312.5"), "price", "312.50"), (D("0.0000123"), "price", "0.00001230"), (D("-0.3921568627"), "percent", "-0.39"),
    (D("2"), "ratio", "2.00"), (D("252"), "count", "252"), (D("2.005"), "price", "2.00"),
])
def test_format_value(value, kind, expected):
    assert format_value(value, kind) == expected


# ----------------------------------------------------------------------------- vendored files stay out

def test_vendored_skill_files_are_never_loaded_or_sent():
    source = inspect.getsource(lenses_module) + inspect.getsource(lens_text_module)
    assert "open(" not in source and "read_text" not in source and "importlib.resources" not in source

    skill = (Path(lenses_module.__file__).parent / "skills" / "darvas-box" / "SKILL.md").read_text(encoding="utf-8")
    result = compute_lens("darvas-box", darvas(("127", "127.5", "125", "2000")))
    facts = lens_facts(result, "TRY")
    reasons, changes, risks = template_items(result, {f.id: f.value for f in facts})
    prompt = build_lens_prompt(result, facts, (*reasons, *changes, *risks))
    assert "Buy Breakout" in skill and "Buy Breakout" not in prompt
    assert not any(line.strip() in prompt for line in skill.splitlines() if len(line.strip()) > 30)


# ----------------------------------------------------------------------------- REQ-48: Turtle on gold

NOT_AVAILABLE_LABEL = "Not available for this asset: needs daily highs and lows"


def gold_turtle(history, generate=None):
    return lens_response(compute_lens("turtle-trading", history), symbol="GRAM", category="gold_tr",
                         currency="TRY", now=NOW, generate=generate)


def test_turtle_on_gold_is_not_available_never_not_enough_history():
    generate = model(["unused"])
    body = gold_turtle(closes_only([3000 + i for i in range(300)]), generate)

    assert (body["stance"], body["stance_label"]) == ("insufficient_data", NOT_AVAILABLE_LABEL)
    assert body["missing"] == [NOT_AVAILABLE_LABEL, "Portfolio heat and unit sizing (left out on purpose)"]
    assert body["reasons"] == [{"text": "The 300 stored sessions for this asset have closing prices only; "
                                        "this method uses daily highs and lows.", "fact_refs": ["sessions_stored"]}]
    assert body["what_would_change"] == []
    assert len(body["risks"]) == 1 and body["risks"][0]["fact_refs"] == []
    assert [(f["id"], f["value"]) for f in body["facts"]] == [
        ("sessions_stored", "300"), ("sessions_required", "56"), ("close", "3299.00")]
    assert (body["generated_by"], body["is_fallback"]) == ("template", True)
    assert generate.calls == []
    assert validate_lens_response(body) == ()


@pytest.mark.parametrize("history", [[], closes_only([3000 + i for i in range(10)]),
                                     banded([D(3000) + i for i in range(300)])])
def test_turtle_on_gold_shows_no_channel_whatever_history_is_stored(history):
    body = gold_turtle(history, model(["unused"]))
    assert body["stance_label"] == NOT_AVAILABLE_LABEL and body["what_would_change"] == []
    assert {f["id"] for f in body["facts"]} <= {"sessions_stored", "sessions_required", "close"}
    assert not any("Price history" in line for line in body["missing"])


def test_channels_are_never_built_from_closes():
    result = compute_lens("turtle-trading", closes_only([3000 + i for i in range(300)]))
    assert all(result.features[k] is None for k in result.features if k != "close")


def test_turtle_on_a_commodity_with_highs_and_lows_is_unchanged():
    body = lens_response(compute_lens("turtle-trading", turtle(("102", "102.5", "100"))), symbol="GC=F",
                         category="commodity", currency="USD", now=NOW)
    assert (body["stance"], body["stance_label"]) == ("aligned", "Close is above the prior 20- or 55-session high")
    short = lens_response(compute_lens("turtle-trading", turtle(("102", "102.5", "100"), sessions=20)),
                          symbol="GC=F", category="commodity", currency="USD", now=NOW)
    assert short["stance_label"] == "Not enough price history for the Turtle Trading view"
    assert short["what_would_change"][0]["text"] == "The view can be formed once 56 daily sessions are stored."


def test_the_check_rejects_a_gold_turtle_body_without_the_not_available_shape():
    body = gold_turtle(closes_only([3000 + i for i in range(300)]))
    assert validate_lens_response({**body, "stance_label": "Not enough price history for the Turtle Trading view"}) \
        == ("invalid_stance",)
    assert validate_lens_response({**body, "stance": "aligned",
                                   "stance_label": "Close is above the prior 20- or 55-session high"}) \
        == ("invalid_stance",)
