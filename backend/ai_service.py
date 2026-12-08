"""Gemini client and the legacy text entry points for market and stock AI output.

The model client lives here: one model (``GEMINI_MODEL``), one bounded attempt per
call, and a pause after a failure so callers get the template at once.
What the model is asked and what is allowed back is decided in the guarded
layer, :mod:`ai.insights` (decision D5): facts in, description out, checked,
with a disclaimer and a template fallback. The adviser-style prompts that used
to be in this module are gone.
"""
import os
import logging
import threading
import time
from datetime import datetime, timezone

from typing import Optional

logger = logging.getLogger(__name__)

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")

# The one model used, from one config value (R1.2). No discovery and no fallback chain:
# walking every listed model made one request try dozens of models, each burning its own
# free-tier quota and its own timeout.
GEMINI_MODEL = (os.getenv("GEMINI_MODEL") or "").strip() or "gemini-3.6-flash"
DEFAULT_MODEL = GEMINI_MODEL   # kept for existing importers

# One attempt, bounded. The SDK's default for generate_content retries for up to 600 s,
# which held a lens request for about 7 minutes in production (2026-12-08).
GEMINI_TIMEOUT_SECONDS = float(os.getenv("GEMINI_TIMEOUT_SECONDS") or 20)

# After a failure the model is not called again for a while; every caller gets the
# template at once instead of waiting for the same failure.
PAUSE_AFTER_QUOTA_SECONDS = 15 * 60      # 429: quota or rate limit
PAUSE_AFTER_CONFIG_SECONDS = 60 * 60     # unknown or retired model, bad key, no permission
PAUSE_AFTER_TRANSIENT_SECONDS = 60       # timeout, 5xx, network

QUOTA = "quota"
CONFIG = "config"
TRANSIENT = "transient"
_PAUSES = {QUOTA: PAUSE_AFTER_QUOTA_SECONDS, CONFIG: PAUSE_AFTER_CONFIG_SECONDS,
           TRANSIENT: PAUSE_AFTER_TRANSIENT_SECONDS}

_working_gemini_model: Optional[str] = None   # GEMINI_MODEL once it has answered
_state_lock = threading.Lock()
_paused_until = 0.0
_pause_kind: Optional[str] = None
_configured = False


def model_configured() -> bool:
    """True when a key is set, so a template answer means the model failed (not 'no model')."""
    return bool(GEMINI_API_KEY)


def paused() -> Optional[str]:
    """The failure kind while model calls are paused, else None."""
    with _state_lock:
        return _pause_kind if time.monotonic() < _paused_until else None


def reset_state() -> None:
    """Clear the pause and the working model (tests, and a deploy that changes the config)."""
    global _paused_until, _pause_kind, _working_gemini_model
    with _state_lock:
        _paused_until, _pause_kind, _working_gemini_model = 0.0, None, None


def classify_error(exc: BaseException) -> str:
    """QUOTA, CONFIG or TRANSIENT for a failed model call."""
    try:
        from google.api_core import exceptions as api
    except Exception:  # SDK missing: nothing to classify against
        return TRANSIENT
    if isinstance(exc, api.ResourceExhausted):
        return QUOTA
    if isinstance(exc, (api.NotFound, api.InvalidArgument, api.PermissionDenied, api.Unauthenticated,
                        api.FailedPrecondition)):
        return CONFIG
    return TRANSIENT


def _pause(kind: str) -> None:
    global _paused_until, _pause_kind
    with _state_lock:
        _paused_until = time.monotonic() + _PAUSES[kind]
        _pause_kind = kind


def _short(exc: BaseException) -> str:
    """The error's first line, capped: enough to diagnose, never the whole provider payload."""
    text = str(exc).strip().splitlines()[0] if str(exc).strip() else ""
    return f"{type(exc).__name__}: {text[:200]}"


def _configure() -> None:
    global _configured
    if _configured:
        return
    import google.generativeai as genai
    genai.configure(api_key=GEMINI_API_KEY)
    _configured = True


def _new_model(name: str):
    """The SDK model object; tests replace this with a fake client."""
    import google.generativeai as genai
    return genai.GenerativeModel(name)


def _response_text(response) -> Optional[str]:
    """The answer's text, or None when there is none (blocked, no candidates, empty)."""
    try:
        text = response.text   # the SDK raises ValueError when the answer has no text parts
    except Exception:
        return None
    return text if isinstance(text, str) and text.strip() else None


def _generate_with_gemini(prompt: str) -> Optional[str]:
    """One bounded call to GEMINI_MODEL. None on any failure; the caller serves the template."""
    global _working_gemini_model
    if not GEMINI_API_KEY:
        return None
    kind = paused()
    if kind is not None:
        logger.info("Gemini paused after a %s error; template served", kind)
        return None
    try:
        _configure()
        model = _new_model(GEMINI_MODEL)
        response = model.generate_content(
            prompt, request_options={"timeout": GEMINI_TIMEOUT_SECONDS, "retry": None})
    except Exception as exc:
        kind = classify_error(exc)
        _pause(kind)
        if kind == CONFIG:
            logger.error("Gemini model %s unusable (%s); check GEMINI_MODEL and the key. "
                         "Template for %d min", GEMINI_MODEL, _short(exc), _PAUSES[kind] // 60)
        else:
            logger.warning("Gemini call failed (%s, %s); template for %d s", kind, _short(exc), _PAUSES[kind])
        return None
    text = _response_text(response)
    if text is None:
        logger.warning("Gemini answered with no text; template served")
        return None
    if _working_gemini_model != GEMINI_MODEL:
        _working_gemini_model = GEMINI_MODEL
        logger.info("Gemini answering with model %s", GEMINI_MODEL)
    return text


def get_market_insight(market_data: list, opportunities: list = None) -> str:
    """Text of the guarded market summary (see ``ai.insights.market_insight``).

    Kept for the callers that store or return a plain string. Routes should use
    ``ai.insights.market_insight_response``, which also returns who generated
    the text, when, and the disclaimer. ``opportunities`` is ignored: the text
    describes figures and recommends nothing.
    """
    from ai.insights import market_insight  # local import: ai.provider imports this module

    return market_insight(market_data, now=datetime.now(timezone.utc)).text


def get_stock_analysis(symbol: str, stock_data: dict) -> str:
    """Text of the guarded description of one instrument (see ``ai.insights.stock_analysis``).

    Kept for the callers that return a plain string. Routes should use
    ``ai.insights.stock_analysis_response``.
    """
    from ai.insights import stock_analysis  # local import: ai.provider imports this module

    return stock_analysis(stock_data, now=datetime.now(timezone.utc)).text
