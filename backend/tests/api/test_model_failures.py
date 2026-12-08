"""The live model path of /api/ai/lens and /api/ai/analyze, against a fake Gemini client (R1.2).

Every earlier test ran without a key, so only the template path was exercised. Here
``ai_service`` has a (fake) key and its SDK model is replaced by a fake that answers
the way Gemini does: valid JSON, invalid JSON, prose around the JSON, empty text, a
blocked answer, a timeout, a server error, a quota error, a retired model and an
unexpected exception. Every failure must give a 200 with the template
(``is_fallback: true``), never an error, and must not be cached as the day's answer.
"""
import asyncio
import json
import logging
import re
import secrets
from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest
from google.api_core import exceptions as api
from starlette.testclient import TestClient

import ai_service
from ai.lenses import validate_lens_response
from ai.provider import gemini_generate
from database import AsyncSessionLocal
from main import app
from models import Instrument, PriceHistory, StockData
from services import ai_insight_service, lens_service

client = TestClient(app)
LAST_DAY = date(2026, 12, 4)
LENS = "seykota-systematic-trend"


# --------------------------------------------------------------------------- fake Gemini client

class FakeResponse:
    """Like the SDK's GenerateContentResponse: ``.text`` raises when the answer has no text part."""

    def __init__(self, text=None, *, blocked=False):
        self._text, self._blocked = text, blocked

    @property
    def text(self):
        if self._blocked:
            raise ValueError("The `response.text` quick accessor requires the response to contain a valid "
                             "`Part`, but none were returned. The candidate's finish_reason is 3 (SAFETY).")
        return self._text


def _statements(prompt):
    """The numbered statements of a lens prompt, as a faithful rephrasing would return them."""
    block = prompt.split("Statements:\n", 1)[1].split("\n</data>", 1)[0]
    return [re.sub(r"^\d+\.\s*", "", line) for line in block.splitlines() if line.strip()]


def _valid(prompt):
    if "Statements:\n" in prompt:
        return FakeResponse(json.dumps(_statements(prompt)))
    return FakeResponse("Markets are calm.")


def _advice(prompt):
    if "Statements:\n" in prompt:
        return FakeResponse(json.dumps(["Strong buy, target 150."] * len(_statements(prompt))))
    return FakeResponse("Strong buy: target 150.")


BEHAVIOURS = {
    "valid": _valid,
    "fenced_json": lambda p: FakeResponse("```json\n" + _valid(p).text + "\n```"),
    "invalid_json": lambda p: FakeResponse('["The close is above its average", '),
    "prose_around_json": lambda p: FakeResponse("Sure! Here is the rewrite:\n" + _valid(p).text + "\nHope this helps."),
    "wrong_count": lambda p: FakeResponse(json.dumps(["Only one statement."])),
    "empty_text": lambda p: FakeResponse(""),
    "blocked": lambda p: FakeResponse(blocked=True),
    "advice": _advice,
}
ERRORS = {
    "timeout": lambda: api.DeadlineExceeded("504 Deadline Exceeded"),
    "server_error": lambda: api.InternalServerError("500 An internal error has occurred."),
    "unavailable": lambda: api.ServiceUnavailable("503 The model is overloaded. Please try again later."),
    "quota": lambda: api.ResourceExhausted(
        "429 You exceeded your current quota, please check your plan and billing details."),
    "retired_model": lambda: api.NotFound(
        "404 models/gemini-1.0-pro is not found for API version v1beta, or is not supported for generateContent."),
    "bad_key": lambda: api.InvalidArgument("400 API key not valid. Please pass a valid API key."),
    "unexpected": lambda: RuntimeError("socket closed"),
}
PAUSE_KIND = {"timeout": "transient", "server_error": "transient", "unavailable": "transient",
              "quota": "quota", "retired_model": "config", "bad_key": "config", "unexpected": "transient"}


class FakeGemini:
    def __init__(self):
        self.mode = "valid"
        self.calls = []   # (model name, request_options)

    def model(self, name):
        fake = self

        class Model:
            def generate_content(self, prompt, request_options=None):
                fake.calls.append((name, request_options))
                if fake.mode in ERRORS:
                    raise ERRORS[fake.mode]()
                return BEHAVIOURS[fake.mode](prompt)

        return Model()


@pytest.fixture
def gemini(monkeypatch):
    fake = FakeGemini()
    monkeypatch.setattr(ai_service, "GEMINI_API_KEY", "fake-key-for-tests")
    monkeypatch.setattr(ai_service, "_configured", True)          # no SDK configure call
    monkeypatch.setattr(ai_service, "_new_model", fake.model)
    monkeypatch.setattr(ai_insight_service, "generate_text", gemini_generate)   # the real provider path
    ai_service.reset_state()
    lens_service.lens_rate_limiter.requests.clear()
    yield fake
    ai_service.reset_state()
    lens_service.lens_rate_limiter.requests.clear()


# --------------------------------------------------------------------------- data

def _add(*objects):
    async def run():
        async with AsyncSessionLocal() as session:
            session.add_all(objects)
            await session.commit()
            return [o.id for o in objects]

    return asyncio.run(run())


def _lens_instrument():
    symbol = f"M{secrets.token_hex(3).upper()}"
    instrument_id = _add(Instrument(symbol=symbol, exchange="US", provider_symbol=symbol, currency="USD",
                                    asset_class="equity", category="sp500", quantity_unit="share",
                                    is_active=True, name=symbol))[0]
    days, day = [], LAST_DAY
    while len(days) < 260:
        if day.weekday() < 5:
            days.insert(0, day)
        day -= timedelta(days=1)
    _add(*[PriceHistory(instrument_id=instrument_id, date=d, close=Decimal(100) + Decimal(i) / 4,
                        open=Decimal(99) + Decimal(i) / 4, high=Decimal(101) + Decimal(i) / 4,
                        low=Decimal(98) + Decimal(i) / 4, volume=Decimal(1000 + i), currency="USD", source="test")
           for i, d in enumerate(days)])
    return symbol


def _stock():
    symbol = f"ZM{secrets.token_hex(3).upper()}"
    _add(StockData(symbol=symbol, name=symbol, price=101.5, change_pct=1.25, currency="TRY",
                   market_type="BIST", updated_at=datetime(2026, 12, 4, 15, 0)))
    return symbol


def _lens(symbol):
    return client.get(f"/api/ai/lens/{symbol}", params={"lens": LENS, "category": "sp500"})


def _analyze(symbol):
    return client.get(f"/api/ai/analyze/{symbol}")


# --------------------------------------------------------------------------- model answers

def test_a_valid_lens_answer_is_served_and_cached(gemini):
    symbol = _lens_instrument()

    body = _lens(symbol).json()
    again = _lens(symbol).json()

    assert (body["is_fallback"], body["generated_by"]) == (False, ai_service.GEMINI_MODEL)
    assert validate_lens_response(body) == ()
    assert again == body and len(gemini.calls) == 1


def test_a_fenced_json_lens_answer_is_accepted(gemini):
    gemini.mode = "fenced_json"

    body = _lens(_lens_instrument()).json()

    assert body["is_fallback"] is False


def test_a_valid_analysis_is_served(gemini):
    body = _analyze(_stock()).json()

    assert (body["analysis"], body["generated_by"], body["is_fallback"]) == (
        "Markets are calm.", ai_service.GEMINI_MODEL, False)


def test_one_model_from_one_config_value_one_bounded_attempt(gemini):
    _lens(_lens_instrument())
    _analyze(_stock())

    assert [name for name, _ in gemini.calls] == [ai_service.GEMINI_MODEL] * 2
    for _, options in gemini.calls:
        assert options == {"timeout": ai_service.GEMINI_TIMEOUT_SECONDS, "retry": None}
    assert 0 < ai_service.GEMINI_TIMEOUT_SECONDS <= 30
    assert ai_service.DEFAULT_MODEL == ai_service.GEMINI_MODEL
    assert not hasattr(ai_service, "FALLBACK_MODELS")


# --------------------------------------------------------------------------- bad output

@pytest.mark.parametrize("mode", ["invalid_json", "prose_around_json", "wrong_count", "empty_text", "blocked",
                                  "advice"])
def test_bad_lens_output_is_the_template(gemini, mode):
    gemini.mode = mode

    response = _lens(_lens_instrument())

    assert response.status_code == 200
    body = response.json()
    assert (body["is_fallback"], body["generated_by"]) == (True, "template")
    assert validate_lens_response(body) == () and body["disclaimer"]


@pytest.mark.parametrize("mode", ["empty_text", "blocked", "advice"])
def test_bad_analysis_output_is_the_template(gemini, mode):
    gemini.mode = mode

    response = _analyze(_stock())

    assert response.status_code == 200
    body = response.json()
    assert (body["is_fallback"], body["generated_by"]) == (True, "template")
    assert body["analysis"] and body["disclaimer"]


def test_bad_output_does_not_pause_the_model(gemini):
    gemini.mode = "invalid_json"
    _lens(_lens_instrument())

    assert ai_service.paused() is None


# --------------------------------------------------------------------------- provider errors

@pytest.mark.parametrize("mode", sorted(ERRORS))
def test_a_provider_error_is_the_template_on_both_routes(gemini, mode):
    gemini.mode = mode

    lens = _lens(_lens_instrument())
    ai_service.reset_state()
    analysis = _analyze(_stock())

    assert lens.status_code == 200 and analysis.status_code == 200
    assert (lens.json()["is_fallback"], lens.json()["generated_by"]) == (True, "template")
    assert (analysis.json()["is_fallback"], analysis.json()["generated_by"]) == (True, "template")


@pytest.mark.parametrize("mode", sorted(ERRORS))
def test_a_provider_error_pauses_the_model_so_callers_do_not_wait(gemini, mode):
    gemini.mode = mode
    _lens(_lens_instrument())
    calls = len(gemini.calls)

    second = _lens(_lens_instrument()).json()
    analysis = _analyze(_stock()).json()

    assert ai_service.paused() == PAUSE_KIND[mode]
    assert len(gemini.calls) == calls == 1        # paused: no further model calls
    assert second["is_fallback"] is True and analysis["is_fallback"] is True


def test_the_quota_pause_is_longer_than_a_timeout_pause():
    assert (ai_service.PAUSE_AFTER_TRANSIENT_SECONDS < ai_service.PAUSE_AFTER_QUOTA_SECONDS
            <= ai_service.PAUSE_AFTER_CONFIG_SECONDS)


def test_a_retired_model_is_logged_as_a_config_error(gemini, caplog):
    gemini.mode = "retired_model"

    with caplog.at_level(logging.ERROR, logger="ai_service"):
        _lens(_lens_instrument())

    record = next(r for r in caplog.records if r.name == "ai_service" and r.levelno == logging.ERROR)
    assert ai_service.GEMINI_MODEL in record.getMessage() and "GEMINI_MODEL" in record.getMessage()
    assert "fake-key-for-tests" not in caplog.text


def test_a_failed_lens_is_not_cached_so_it_recovers(gemini):
    symbol = _lens_instrument()
    gemini.mode = "quota"
    assert _lens(symbol).json()["is_fallback"] is True

    ai_service.reset_state()          # the pause has run out
    gemini.mode = "valid"
    recovered = _lens(symbol).json()

    assert (recovered["is_fallback"], recovered["generated_by"]) == (False, ai_service.GEMINI_MODEL)


def test_without_a_key_the_template_is_cached_and_no_model_is_called(gemini, monkeypatch):
    monkeypatch.setattr(ai_service, "GEMINI_API_KEY", None)
    symbol = _lens_instrument()

    first, second = _lens(symbol).json(), _lens(symbol).json()

    assert first == second and first["is_fallback"] is True and gemini.calls == []


def test_classify_error():
    assert ai_service.classify_error(api.ResourceExhausted("429")) == ai_service.QUOTA
    assert ai_service.classify_error(api.NotFound("404")) == ai_service.CONFIG
    assert ai_service.classify_error(api.PermissionDenied("403")) == ai_service.CONFIG
    assert ai_service.classify_error(api.DeadlineExceeded("504")) == ai_service.TRANSIENT
    assert ai_service.classify_error(TimeoutError()) == ai_service.TRANSIENT
