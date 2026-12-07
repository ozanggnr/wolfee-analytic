# API Contract

Last updated: 2026-11-11 by Agent 1 (audit of commit `66ddcab`; branch review of `agent/backend` `d4af8bd`, `agent/quant-ai` `19d0501`, `agent/frontend` `cc3fcc3`).

- §1–§3 are **VERIFIED** on `main`: read from `backend/main.py`, `backend/auth_routes.py`, `backend/watchlist_routes.py` and `backend/security_middleware.py`.
- §4–§6 started as **PROPOSED**. Items marked **IMPLEMENTED ON BRANCH** were read from an unmerged agent branch and tested there; they are not on `main` and nothing in them is deployed.
- §7 records the frontend rendering rules for AI text and other untrusted strings.

Response examples in §2 list the fields the code returns. They were read from source, not captured from a running server.

---

## 1. Cross-cutting behaviour (VERIFIED)

### 1.1 Transport and format

- FastAPI app, JSON over HTTP. The same process serves the frontend from `/` (static mount of `frontend/`).
- There is **no response envelope**. Each endpoint returns its own top-level object.
- Errors raised as `HTTPException` return `{"detail": "<message>"}` with the status code. Unhandled errors return `500 {"detail": "An internal server error occurred. Please try again later."}`.
- Several market-data endpoints **catch errors and return HTTP 200 with an empty list** (noted per endpoint). Clients cannot tell "no data" from "failure" on those.
- No API versioning prefix. No OpenAPI customisation beyond FastAPI defaults.

### 1.2 Authentication

- Server-side sessions in the `user_sessions` table. The session id travels in the `wolfee_session` cookie: `HttpOnly`, `SameSite=Lax`, `Secure` when the connection is HTTPS or the app runs on Railway, lifetime `SESSION_DURATION_DAYS` (default 30) with sliding renewal.
- `get_current_user` returns `401` when the cookie is missing, unknown or expired. `get_optional_user` returns `None` instead.
- Only the watchlist endpoints, `/api/auth/me` and the watchlist fallback inside `POST /api/export/portfolio` use the session. **Every other endpoint is public.**

### 1.3 CSRF

- Double-submit cookie: cookie `csrf_token` (readable by JS) must equal header `X-CSRF-Token`.
- Enforced on `POST`, `PUT`, `DELETE`, `PATCH` when a session cookie is present, or when a CSRF cookie is present and the route is not one of the pre-auth routes (`register`, `login`, `forgot-password`, `resend-verification`, `reset-password`).
- `POST /api/export/portfolio` is exempt.
- Failure: `403 {"detail": "CSRF validation failed: missing or invalid X-CSRF-Token header."}`.
- The frontend sends it through `window.authFetch` (`frontend/js/auth.js`).

### 1.4 Rate limiting (in-memory, per process, per client IP)

| Scope | Limit | Response |
|-------|-------|----------|
| `POST`/`PUT` on `/api/auth/{login,register,forgot-password,resend-verification,reset-password}` | 10 per 60 s | `429` + `Retry-After` |
| Rejected invite codes on `POST /api/auth/register` | 5 per hour per IP | `429` + `Retry-After` (also for a correct code until the hour passes) |
| All other `/api/*` | 120 per 60 s | `429` + `Retry-After` |

Client IP is taken from `CF-Connecting-IP`, then the first `X-Forwarded-For` entry, then the socket. **Both headers are client-supplied**, so every per-IP limit above can be bypassed by sending a different value on each request; REQ-39 (Agent 2) switches to Fly's `Fly-Client-IP` before the first deploy (DEPLOYMENT §2.1 D6).

### 1.5 Symbols

- Accepted pattern: `^[A-Za-z0-9]+(?:[.\-=][A-Za-z0-9]+)*$`, 1–20 characters. Otherwise `400`.
- Path symbols without `.IS` and without `=` are treated as BIST and get `.IS` appended **unless** they are in `GLOBAL_SYMBOLS`.
- Symbols containing `=` are commodities (`GC=F`).
- The form returned in responses is not uniform; see DATABASE_CONTRACT §2.6.

### 1.6 CORS

Allow-list of fixed origins plus `RAILWAY_PUBLIC_DOMAIN`, `CORS_ORIGINS` (comma separated) and the regex `https://*.up.railway.app`. Credentials allowed.

---

## 2. Existing endpoints (VERIFIED) — shapes are frozen

"Used by frontend" is from a search of `frontend/js` and `frontend/index.html`.

### 2.1 Health and root

| Method | Path | Auth | Response |
|--------|------|------|----------|
| GET, HEAD | `/` | no | `frontend/index.html` |
| GET | `/health`, `/healthz` | no | `{"status": "healthy"\|"degraded", "service": "Wolfee Analytics API", "database": "connected"\|"disconnected"}` — always 200 |

### 2.2 Market data

| Method | Path | Auth | Used by frontend | Response |
|--------|------|------|------------------|----------|
| GET | `/api/stocks` | no | no | `{"stocks": [symbol], "commodities": [symbol], "bist_count", "global_count", "commodity_count"}` |
| GET | `/api/market-data/quick` | no | yes | `{"stocks": [Stock], "updated_at": iso\|null}`. Empty DB: `{"stocks": [], "status": "loading", "message"}` and a background refresh starts. On error: 200 `{"stocks": [], "error": "<exception text>"}` |
| GET | `/api/market-data/full` | no | no | `{"stocks": [Stock]}`. On error: 200 `{"stocks": []}` |
| GET | `/api/market-data` | no | no | Alias of `/quick` |
| GET | `/api/turkish-gold` | no | yes | `{"gold": [{"gold_type", "display_name", "buying_price", "selling_price", "change_pct", "updated_at"}]}`; `change_pct` is null when the source shows none. On error: 200 with `[]` |
| GET | `/api/exchange-rates` | no | yes | `{"rates": [{"pair", "display_name", "buying", "selling", "change_pct", "updated_at"}]}`; `change_pct` is null without a previous close. On error: 200 with `[]` |

`/quick` and `/full` currently return the same rows: all of `stock_data`, de-duplicated by symbol with `.IS` stripped, excluding rows with price ≤ 0.

**`Stock` object** (from `_stock_to_dict`):

Shape after decisions D4 (2026-11-12) and the 2026-11-14 label decisions. `| null` = not available; it is never filled in.

```
symbol            string
name              string
price             number
change_pct        number | null   percent, e.g. 1.25; null when the provider gives no previous close
                                  (unknown, not 0). Since 836c3a3
volume            number
day_high          number | null   provider value only; never price ±1 %; 0 = not available
day_low           number | null   same
open              number | null   provider value only; never derived from previous_close or the change
previous_close    number | null   provider value only; never derived from the change
bid, ask          number          always 0 from current providers (0 = not available)
rsi               number | null   RSI 14 (Wilder) from real daily closes (needs 15 closes)
ma_20             number | null   20-day simple average of real daily closes (needs 20)
volatility        "LOW" | "MEDIUM" | "HIGH" | null   from volatility_pct: LOW < 25, MEDIUM 25 to < 50, HIGH >= 50
volatility_pct    number | null   20-day volatility, annualised over 252 days, percent (needs 21 closes)
indicators_as_of  "YYYY-MM-DD" | null   date of the latest close used; null unless an indicator is real
indicator_method  string | null   e.g. "RSI 14 (Wilder), 20-day simple average and 20-day volatility
                                  annualised over 252 days, from daily closing prices"; null with indicators_as_of
currency          string          "TRY", "USD", or provider currency
market_type       "BIST" | "GLOBAL" | "COMMODITY"
prediction        string | null   descriptive label, see "Card labels" below; never advice
reason            string | null   same text as prediction
is_favorable      boolean | null  change_pct > 0; null without a real RSI
is_buyable        boolean | null  change_pct > 0.5 and rsi < 65; null without a real RSI. A data field, not advice
market_cap        number
```

**Card labels** (`prediction` / `reason`, `quant.signals.indicator_label`, decided 2026-11-14). Rule order:

| Condition | Label |
|-----------|-------|
| no real RSI | `null` |
| RSI < 30 | `RSI below 30 (oversold)` |
| RSI > 70 | `RSI above 70 (overbought)` |
| price or `ma_20` unavailable | `RSI between 30 and 70` |
| price within **2 %** of `ma_20` | `Near 20-day average` |
| otherwise | `Above 20-day average` / `Below 20-day average` |

The temporary legacy mode and its `Up 1.0% today` / `Down 1.0% today` / `Unchanged today` labels were removed at `836c3a3` (2026-11-15). The old `PURCHASABLE` / `ACCUMULATE` / `WATCH TO BUY` / `AVOID FOR NOW` / `TAKE PROFITS` labels are gone.

Presentation rules (Agent 4, decided 2026-11-14): a null value (including a null `change_pct`) and a price of 0 display as "Not available". `estimated_fields` is no longer sent by `analysis.analyze_stock` (`836c3a3`); clients may keep ignoring it. The day's direction reads "Up today" / "Down today", never "Bullish" / "Bearish". Every timestamp is shown in the viewer's local time zone; a timestamp without a zone is read as UTC.

**Implementation status on `integration` (updated 2026-11-15, after the `agent/backend` merge `a63f25d` and the `agent/quant-ai` merge `836c3a3`):**

- `quant.signals.enrich_quote` and `quant.indicators.daily_indicators` implement all of the above (merge `da57548`). They estimate nothing.
- **Market cards** (`/api/market-data/*`, `/api/opportunities`): the workers now enrich every quote with `enrich_quote` and the daily closes stored in `price_history` (REQ-10, REQ-26; `7fa5856`). `workers._enrich_stock_data` is gone. An instrument with too little stored history gets null indicators and labels, shown as "Not available". The `StockData` Python-side defaults are removed, so a null stays null in the cache. `open` / `previous_close` are null when the provider gives none (REQ-30, `5881616`). On a fresh database the cards stay "Not available" until the daily-close job has stored enough closes (15 for RSI, 20 for the average, 21 for volatility).
- `/api/opportunities` needs a real `is_favorable`, so it is empty for instruments without history.
- **Legacy mode is gone** (`agent/quant-ai` `631dc76`, merged at `836c3a3`, 2026-11-15): `analysis.analyze_stock` estimates nothing and no longer returns `estimated_fields`. `/api/analyze` and `/api/live-price` return null indicators and labels when no history is passed, and null `day_high` / `day_low` when the provider gives none.
- `change_pct` is null when the provider gives no previous close (`daily_change_pct`). Chart bars (`data_sources` history) have a null `open` / `high` / `low` when the provider gave none, instead of the close repeated. Since `fe6d8c6` (REQ-31) the same holds everywhere: the cards (`stock_card`, no `estimated_fields` any more), the watchlist, gold and exchange rates keep a null `change_pct` null, and the last-resort chart fallback in `main.py` uses `chart_row`.
- The frontend (`ceecbda`) still shows any non-null indicator without checking `indicators_as_of` (REQ-29 a). With the workers on `enrich_quote` this no longer exposes estimates on the cards, but the check stays required.
- No field states yet whether a price on `/api/analyze` and `/api/live-price` is real-time, delayed or end-of-day.

### 2.3 Analysis, prices and history

| Method | Path | Auth | Used by frontend | Response |
|--------|------|------|------------------|----------|
| GET | `/api/analyze/{symbol}` | no | no | `Stock` fields plus `buy_signals: []` (always empty). `404` if no data |
| GET | `/api/live-price/{symbol}` | no | yes (stock modal) | Same as `/api/analyze`. Fetches from the provider on each call and queues a DB upsert. `404`, `500` |
| GET | `/api/history/{symbol}?period=1y` | no | no | `{"symbol", "name", "history": [Candle]}`. `400` bad period, `404`, `500` |
| GET | `/api/chart/{symbol}/{period}` | no | yes | `{"history": [Candle]}`. `400`, `404`, `500` |

`Candle`: `{"time": "YYYY-MM-DD HH:MM", "open", "high", "low", "close", "volume"}`.

Accepted `period` values: `1d, 5d, 1wk, 1mo, 3mo, 6mo, 1y, 5y, max`. The data-source maps only define `1d, 1w, 1mo, 3mo, 6mo, 1y, 5y`; `5d`, `1wk` and `max` pass validation and silently fall back to one month of daily data.

"Live" in `/api/live-price` means "fetched now from yfinance", not exchange real-time data.

### 2.4 Opportunities and AI

| Method | Path | Auth | Used by frontend | Response |
|--------|------|------|------------------|----------|
| GET | `/api/opportunities` | no | yes | `{"opportunities": [Stock]}` — up to 15 rows where `is_favorable` and `change_pct > 0.5`, BIST first. On error: 200 with `[]` |
| GET | `/opportunities` | no | no caller once `agent/frontend` merges (REQ-6) — was legacy `api.js` | Alias |
| GET | `/api/insight` | no | yes | D5 shape below — newest `daily` row **with provenance**, else generated now (only once both markets are cached, REQ-20) and stored. Never fails; returns the guarded template on error |
| GET | `/insight` | no | no caller once `agent/frontend` merges (REQ-6) — was legacy `api.js` | Alias |
| GET | `/api/ai/analyze/{symbol}` | no | yes (stock modal) | D5 shape below. `404` if the stock is unknown. On other errors: 200 with the guarded template |

The AI text comes from Gemini when `GEMINI_API_KEY` is set, otherwise from a template; `generated_by` and `is_fallback` say which.

**Decision D5 (user, 2026-11-12), extended 2026-11-14.** `/api/insight` and `/api/ai/analyze/{symbol}` use the guarded AI layer (§5.4.1): facts computed by deterministic code go in (`ai.facts.market_facts` / `stock_facts`), the model writes descriptive text only, `find_violations` checks it, a disclaimer is attached, and the template is used on any violation or provider error. No model call is made when there is no market data. No buy recommendations, entry points, targets or predictions. An indicator reaches the model only when `indicators_as_of` is a real date. While the market cache is still filling, `market_insight(..., loading=True)` returns the "still loading" template without calling the model (`631dc76`); `/api/insight` passes it while the cache is below the readiness threshold (`fe6d8c6`).

Response shape (the existing fields stay; provenance fields added alongside):

```
GET /api/insight, /insight        GET /api/ai/analyze/{symbol}
{ "insight": string,              { "symbol": string, "analysis": string,
  "generated_by": "gemini-… | template",
  "generated_at": ISO-8601 UTC,
  "inputs_as_of": ISO-8601 UTC | null,
  "is_fallback": boolean,
  "disclaimer": string }          (same five fields) }
```

`violations` is never returned. Text is plain, may contain `\n`, and is rendered only through `aiTextToHTML()` (§7), with the disclaimer always visible and the timestamps in the viewer's local time.

**Implementation status on `integration` (updated 2026-11-15, merge `a63f25d`):**

- The guarded builders `ai.insights.market_insight_response(…)` / `stock_analysis_response(symbol, …)` (merge `da57548`) are wired into `/api/insight`, `/insight` and `/api/ai/analyze/{symbol}` through `services/ai_insight_service.py` (REQ-28, `f972bb9`). The model call runs in `asyncio.to_thread`; concurrent first requests generate once.
- `/api/insight` serves only rows whose `generated_by` and `generated_at` are set (migration `e4a8c2f6b1d3`, DATABASE_CONTRACT §4.4). Pre-D5 rows are never served; a new row is generated and stored with all four provenance values.
- `inputs_as_of` is the `updated_at` of the oldest cached quote used (market insight), the cached quote's `updated_at`, or the fetch time when `/api/ai/analyze` had to fetch the quote.

### 2.5 Refresh

| Method | Path | Auth | Used by frontend | Response |
|--------|------|------|------------------|----------|
| POST | `/api/refresh` | **no** | yes | `{"status": "Refresh triggered", "message"}` — starts a forced full refresh in the background |
| GET | `/api/refresh` | **no** | no | `{"status": "Refresh triggered"}` — same effect through a GET |

### 2.6 Export (Excel, `.xlsx` attachment)

| Method | Path | Auth | Used by frontend | Request | Notes |
|--------|------|------|------------------|---------|-------|
| POST | `/api/export/portfolio` | optional | yes | `{"period": "daily"\|"weekly"\|"monthly", "stocks": [Stock-like]}` | Body is an untyped `dict`. Rows are built from the **client-supplied** stock objects. If `stocks` is empty and the caller is signed in, the watchlist is used. `400` if neither. CSRF-exempt |
| GET | `/api/export/portfolio?symbols=A,B&period=` | no | no | max 50 symbols | Fetches each symbol from the provider. Failed symbols produce a row of zeros |
| GET | `/api/export/{period}` | no | no | | Up to 113 symbols fetched one by one from yfinance inside the request |

Columns: Symbol, Currency, Name, Report Period, Analysis Date, Trend, Current Price, Start Price, Change %, Change Amt, Period High, High Date, Period Low, Low Date, RSI (14), RSI Status, Volatility %, MA(20), Volume (Period).

In the two portfolio exports, `period` only changes a label: the figures are single-day values, "Period High/Low" are the day's high/low (or price ±1 % when missing) and "RSI (14)" is the estimate from §2.2. Only `/api/export/{period}` computes real period statistics.

D4 status (2026-11-14): `/api/export/{period}` leaves a figure it cannot compute empty and writes RSI Status `Not available` / `Oversold` / `Overbought` / `Neutral` (merged, `da57548`). The two portfolio exports now write "Not available" instead of price ±1 %, RSI 50 or `MEDIUM` (`services/market_display.portfolio_export_row`, merged at `a63f25d`); the "±1 %" and "RSI estimate" sentence above describes the old behaviour.

### 2.7 Authentication — prefix `/api/auth`

| Method | Path | Request | Success | Errors |
|--------|------|---------|---------|--------|
| POST | `/register` | `{"email", "password", "invite_code"}` (`invite_code` ≤ 256 chars) | 200 `{"message"}` — same generic message whether or not the email exists; with `REQUIRE_EMAIL_VERIFICATION=false` the account is verified at once and the message says so | **403** `"Registration requires a valid invite code."` for a missing or wrong code **and** when registration is closed (`REGISTRATION_INVITE_CODE` unset); checked before anything else. **429** + `Retry-After` after 5 rejected codes per IP per hour (then even the right code is refused until the hour passes); 400 password policy; 422 body validation; 429 auth limit |
| GET | `/verify-email?token=` | | HTML page | HTML error page |
| POST | `/resend-verification` | `{"email"}` | 200 `{"message"}` | **503** `"Email verification is not available yet."` when no e-mail provider is configured (no lookup, no token created); 429 |
| POST | `/login` | `{"email", "password"}` | 200 `{"user": {"id", "email", "email_verified"}, "message"}` + session and CSRF cookies | 401 generic, 401 locked (with seconds), 403 unverified, 429 |
| POST | `/logout` | | 200 `{"message"}`, cookies cleared | 403 CSRF |
| GET | `/me` | | 200 `{"id", "email", "email_verified", "created_at"}` | 401 |
| POST | `/forgot-password` | `{"email"}` | 200 generic `{"message"}` | **503** `"Password reset is not available yet."` when no e-mail provider is configured (no lookup, no token created); 429 |
| POST | `/reset-password` | `{"token", "new_password"}` | 200 `{"message"}`, all sessions revoked | 400 policy, 400 invalid token, 429 |
| GET | `/csrf` | | 200 `{"csrf_token"}` | |
| GET | `/config` | | 200 `{"email_enabled": bool, "registration_open": bool}`. Public, no auth. `email_enabled`: an e-mail provider is configured (`RESEND_API_KEY`, `SENDGRID_API_KEY` or SMTP); `registration_open`: `REGISTRATION_INVITE_CODE` is set. Never returns a key or the code | |

**CAPTCHA removed** (decision D1, 2026-11-16, merged at `7bf4d6b`): no `captcha_token` field and no `X-Captcha-Required` header anywhere; an old client that still sends `captcha_token` is not rejected for it (unknown fields are ignored). Without an e-mail provider no verification or reset token is created and no link is ever logged (REQ-36 c).

Password policy: minimum 10 characters plus a common-password blocklist. Lockout: 1 min after 5 failures, 5 min after 6, 15 min after 7 or more.

### 2.8 Watchlist — prefix `/api/watchlist` (session required)

| Method | Path | Request | Success | Errors |
|--------|------|---------|---------|--------|
| GET | `` | | `{"items": [WatchlistItem], "count"}` | 401 |
| POST | `` | `{"ticker", "market"?}` — market one of `BIST100, US, GLOBAL, COMMODITY`; inferred when omitted | 201 `{"message", "ticker", "market"}`. If already present: **201** `{"message", "ticker"}` | 401, 403 CSRF, 422 validation |
| DELETE | `/{ticker}` | | 200 `{"message", "ticker"}` | 401, 403, 404 |
| GET | `/summary?force_refresh=false` | | `WatchlistSummary` | 401 |

`WatchlistItem`: `id, ticker, market, added_at, name, price, change_pct (null without a previous close), volume, day_high, day_low, rsi, currency, prediction, market_type`. `ticker` is stored without `.IS` for `BIST100`.

`WatchlistSummary`: `total_count, up_count, down_count, flat_count, avg_change_pct, biggest_mover {symbol, name, price, change_pct, currency, direction, market} | null, ticker_changes [{symbol, name, price, change_pct, currency, market}], last_updated, from_cache, cache_expires_in`. Cached 60 s per user in process memory.

`avg_change_pct` is the unweighted mean of the known daily percentage changes, null when none is known. A null change is listed in `ticker_changes` but not counted in `up_count` / `down_count` / `flat_count` or used for `biggest_mover`. It is a watchlist statistic, not a portfolio return.

---

## 3. Shared types in use today (VERIFIED)

There is no shared type definition. The backend has Pydantic models only for auth requests, `UserResponse` and `AddWatchlistRequest`. Every other response is a hand-built `dict`. The frontend is untyped JavaScript that reads fields by name.

Enumerations as they appear in the data:

| Name | Values | Where |
|------|--------|-------|
| `market_type` | `BIST`, `GLOBAL`, `COMMODITY` | `stock_data`, Stock responses |
| watchlist `market` | `BIST100`, `US`, `GLOBAL`, `COMMODITY` | `watchlist_items` — a different vocabulary from `market_type` |
| card label (`prediction` / `reason`) | `RSI below 30 (oversold)`, `RSI above 70 (overbought)`, `RSI between 30 and 70`, `Near 20-day average`, `Above 20-day average`, `Below 20-day average`, or `null` (the legacy day-move labels were removed at `836c3a3`) | `quant.signals.indicator_label`, §2.2. Replaces the advisory labels (`PURCHASABLE` …) removed 2026-11-14 |
| `volatility` band | `LOW` < 25 %, `MEDIUM` 25 % to < 50 %, `HIGH` ≥ 50 % annualised, or `null` | `quant.signals.classify_volatility` |
| export `period` | `daily`, `weekly`, `monthly` | export endpoints |

---

## 4. Proposed conventions for new endpoints (PROPOSED)

These apply to new endpoints only. Existing endpoints keep their shapes.

- Prefix `/api/v1/`.
- Every request and response has a Pydantic schema in `backend/schemas/`; no untyped `dict` bodies.
- Errors keep the existing `{"detail": ...}` form, with correct status codes. No 200-with-empty-list on failure.
- All user-owned resources require a session and are scoped by `user_id`; a resource owned by someone else returns `404`.
- State-changing methods require the CSRF header, with no exemptions.
- Money and quantities are serialised as **decimal strings** (`"1234.5600"`), never floats.
- Timestamps are ISO-8601 UTC with offset. Trade dates are `YYYY-MM-DD`.
- Lists are paginated: `?limit=&offset=`, response `{"items": [...], "total", "limit", "offset"}`.
- Every market-derived value carries its provenance:

```
PriceQuote {
  symbol       string        canonical form, see DATABASE_CONTRACT §3.1
  price        decimal string
  currency     ISO 4217
  as_of        ISO-8601 UTC
  freshness    "realtime" | "delayed" | "end_of_day" | "stale"
  source       string        e.g. "yfinance"
}
```

- A value that cannot be computed is `null` with a reason; it is never estimated.

---

## 5. Proposed endpoints (PROPOSED — none exist)

Listed to reserve names and let the agents plan. Field-level schemas are written by Agent 1 with Agents 2 and 3 once the open decisions (COORDINATION §9) are settled.

### 5.1 Portfolios and transactions — Agent 2

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/api/v1/portfolios` | List the caller's portfolios |
| POST | `/api/v1/portfolios` | Create (`name`, `base_currency`, `kind`: `real` \| `paper`) |
| GET | `/api/v1/portfolios/{id}` | Read |
| PATCH | `/api/v1/portfolios/{id}` | Rename |
| DELETE | `/api/v1/portfolios/{id}` | Archive (soft; history is kept) |
| GET | `/api/v1/portfolios/{id}/transactions` | Paginated ledger |
| POST | `/api/v1/portfolios/{id}/transactions` | Append a transaction |
| POST | `/api/v1/portfolios/{id}/transactions/{tx_id}/void` | Reverse a transaction; rows are never edited or deleted |

`TransactionCreate` (draft): `type` (`BUY`, `SELL`, `DIVIDEND`, `FEE`, `DEPOSIT`, `WITHDRAWAL`, `SPLIT`), `symbol`, `quantity`, `price`, `fee`, `currency`, `fx_rate_to_base` (optional), `trade_date`, `note`.

#### 5.1.1 As implemented — IMPLEMENTED ON BRANCH `agent/backend` `d4af8bd` (not merged)

All eight routes above exist with these paths. Every route needs a session; writes need the CSRF header. Responses carry `Cache-Control: no-store`. Errors: unknown or another user's resource → `404` (never `403`, so ids are not confirmed); conflict → `409`; validation → `422`. Request bodies reject unknown fields.

| Route | Detail |
|-------|--------|
| `GET /api/v1/portfolios` | Query `include_archived` (default false), `limit`, `offset`. Returns `Page[PortfolioOut]` |
| `POST /api/v1/portfolios` | `PortfolioCreate{name, base_currency, kind="real"}`. `base_currency` limited to `TRY`, `USD` until D3 is decided. Duplicate active name → `409` |
| `PATCH /api/v1/portfolios/{id}` | `PortfolioUpdate{name}` only. An archived portfolio → `409` |
| `DELETE /api/v1/portfolios/{id}` | Archives; returns `PortfolioOut` with `archived_at`. Repeating it keeps the first time |
| `GET …/transactions` | Newest first (`trade_date` desc, `id` desc). `Page[TransactionOut]` |
| `POST …/transactions` | `201`. Archived portfolio → `409` |
| `POST …/transactions/{tx_id}/void` | `201`, optional body `TransactionVoid{note}`. Appends a reversal row; the original is untouched. A second void, or voiding a reversal → `409` |

`PortfolioOut`: `id, name, base_currency, kind, created_at, archived_at`. The owner id is not exposed.

`TransactionCreate` **adds** to the draft:

- `exchange` (optional). Needed only when a symbol is listed on more than one exchange; otherwise ambiguous symbols are `422`.
- `executed_at` (optional, must carry a UTC offset; stored in UTC).
- Money and quantity fields must be JSON strings or integers. Floats and booleans are rejected, so no binary rounding enters the ledger.
- `trade_date` must be between 1900-01-01 and today + 1 day.

Rules enforced by `TransactionCreate` and the service:

| Type | `symbol` | `quantity` | `price` | `fee` |
|------|----------|------------|---------|-------|
| `BUY`, `SELL`, `DIVIDEND` | required | > 0 | required | ≥ 0 |
| `SPLIT` | required | > 0, the ratio of new units per old unit | — | must be 0 |
| `FEE` | optional | must be 0 | — | > 0 |
| `DEPOSIT`, `WITHDRAWAL` | not allowed | > 0, the cash amount | — | must be 0 |

`—` in the price column means the field is rejected. `currency` is required whenever there is no symbol.

- The symbol must resolve to an active row in `instruments`. The canonical form or the provider form both work (`THYAO` or `THYAO.IS`). An unknown symbol → `422`; it is never guessed.
- For `BUY`, `SELL` and `SPLIT` the currency must equal the instrument's currency.
- When the trade currency equals the portfolio base currency, `fx_rate_to_base` is stored as `1`, and any other value is rejected. For a foreign currency, a missing rate stays `null` and is never looked up or estimated.

`TransactionOut` **adds** to the draft: `symbol`, `exchange`, `source`, `voids_transaction_id`, `voided_by_transaction_id`, `created_at`. Decimals are serialised as strings at fixed scale: quantity 8, money 6, rate 8.

A reversal row copies the original's `type`, amounts and instrument, and sets `voids_transaction_id`. Consumers must ignore **both** the reversal and the row it voids. `quant.positions` already does this.

### 5.2 Portfolio analytics — maths by Agent 3, routes by Agent 2

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/api/v1/portfolios/{id}/holdings` | Positions derived from transactions: quantity, cost basis, market value, unrealised P/L, each with `PriceQuote` provenance |
| GET | `/api/v1/portfolios/{id}/performance` | Realised and unrealised P/L, dividends, fees, by currency and in base currency |
| GET | `/api/v1/portfolios/{id}/allocation` | Weights by instrument, market, currency |
| GET | `/api/v1/portfolios/{id}/risk` | Volatility, drawdown, concentration, computed from stored price history |

#### 5.2.1 Holdings and performance as implemented — IMPLEMENTED ON BRANCH `agent/backend` `6170686` (not merged)

`allocation` and `risk` do not exist yet. Both routes below need a session, return `404` for another user's portfolio, carry `Cache-Control: no-store`, and take the query parameter `cost_basis_method` = `weighted_average` | `fifo`.

**Default: `weighted_average` (decision D2); `fifo` on request.** Done in `agent/backend` `5e464a7` (REQ-13) and in `quant` (`DEFAULT_COST_BASIS_METHOD`, merged into `integration` at `d489b68`).

All amounts are decimal strings at fixed scale: quantity 8, money 6, rate 8, weight 10. A figure that cannot be computed is `null`; it is never estimated.

Common header (`AnalyticsHeader`):

| Field | Type | Notes |
|-------|------|-------|
| `portfolio_id` | int | |
| `base_currency` | string | `TRY` (D3) |
| `cost_basis_method` | `weighted_average` \| `fifo` | the method actually used |
| `computed_at` | UTC datetime | |
| `is_complete` | bool | false when any position could not be valued |
| `unvalued_symbols` | string[] | positions without a value in base currency |

`GET /api/v1/portfolios/{id}/holdings` → `HoldingsOut` = header +

| Field | Type |
|-------|------|
| `positions` | `HoldingOut[]` |
| `total_market_value`, `total_cost_basis`, `total_unrealized_pnl` | money \| null, in base currency |

`HoldingOut`:

| Field | Type | Notes |
|-------|------|-------|
| `symbol`, `exchange`, `name` (nullable), `currency` | string | |
| `quantity`, `average_cost`, `cost_basis` | decimal | in the instrument's currency |
| `cost_basis_base` | money \| null | at each trade's stored FX rate |
| `market_value`, `unrealized_pnl` | money \| null | instrument currency |
| `market_value_base`, `unrealized_pnl_base` | money \| null | base currency |
| `weight` | ratio \| null | share of the valued total |
| `quote` | `QuoteOut` \| null | `{price, currency, as_of, freshness, source}` |
| `fx_rate` | `FxRateOut` \| null | `{base, quote, rate, as_of (date), source}` |
| `unavailable_reason` | string \| null | `missing_quote`, `quote_currency_mismatch`, `missing_fx_rate`, `quote_symbol_mismatch`, `invalid_quote_price` |

`GET /api/v1/portfolios/{id}/performance` → `PerformanceOut` = header +

| Field | Type | Notes |
|-------|------|-------|
| `realized_pnl` | `{currency, amount}[]` | per trade currency |
| `realized_pnl_base` | money \| null | null if any lot lacks a base-currency figure |
| `unrealized_pnl_base` | money \| null | same figure as holdings `total_unrealized_pnl` |
| `dividends`, `fees`, `net_deposits`, `cash_balances` | `{currency, amount}[]` | from `quant.cash_summary` |
| `realized_lots` | `RealizedLotOut[]` | `symbol, exchange, currency, quantity, acquired, disposed, cost, proceeds, pnl, cost_base?, proceeds_base?, pnl_base?, buy_transaction_id?, sell_transaction_id` |

Approved behaviour (user, 2026-11-11):

- `freshness` is `delayed` for a cached quote up to one hour old and `stale` after that. The cache is never labelled `realtime`. `source` is `wolfee_quote_cache`.
- A portfolio is limited to **10,000 transactions**. At the limit, new transactions are refused with a message naming the limit; reading still works.
- Realised P/L is summed per currency, and into base currency, in `analytics_service` (Agent 2) **temporarily**; it moves to a `quant` function (REQ-17). Every other figure comes from `quant`.

Decision D3 (TRY base, FX from `exchange_rates`):

- **Base currency is TRY only.** The API accepts no other base currency; the database constraint that also allows USD stays as it is (user decision 2026-11-12).
- **REQ-15 — done in `agent/backend`, merged into `integration` at `a63f25d`.** A position in a foreign currency gets `fx_rate` from the latest `exchange_rates` row, selling rate (`base`=foreign currency, `quote`=`TRY`, `as_of`=the row's `updated_at`, `source` `exchange_rates`). With no usable rate it reports `missing_fx_rate`. **Data caveat:** the smoke test found `exchange_rates` empty (REQ-18, high priority); until that is fixed every foreign position reports `missing_fx_rate`.
- **REQ-14 — done in `quant`, merged into `integration` at `d489b68`.** When some positions are unvalued, `total_market_value` sums the valued positions, `is_complete` is false, `unvalued_symbols` lists the rest, and `weight` is each valued position's share of that partial total (unvalued positions have `weight` null). Totals are `null` only when no position could be valued. `total_cost_basis` and `total_unrealized_pnl` are also `null` when a valued position has no base-currency cost (a trade without a stored FX rate). Nothing is assumed for the positions left out.
- `allocation_by` (for the future `/allocation` route) still returns `null` for an incomplete valuation: a group with unvalued holdings would show too small a share.
- The frontend shows `is_complete=false` as "partial total — N positions not valued" and lists `unvalued_symbols` next to the totals. A partial total must never be presented as the whole. The AI facts (`ai.facts.portfolio_facts`) already word every total as partial in this case.

### 5.3 Market data additions — Agent 3 and Agent 2

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/api/v1/instruments?query=` | Search the supported universe |
| GET | `/api/v1/quotes/{symbol}` | `PriceQuote` plus day statistics, with freshness |
| GET | `/api/v1/indicators/{symbol}` | Real RSI(14), SMA(20/50), annualised volatility from price history, with the window and `as_of` |

### 5.4 AI — Agent 3 and Agent 2

| Method | Path | Purpose |
|--------|------|---------|
| POST | `/api/v1/portfolios/{id}/ai/summary` | Explanation of already-computed portfolio figures. The model receives numbers; it does not produce them |
| GET | `/api/v1/ai/insights?scope=` | Stored insights, with `model`, `generated_at`, `is_fallback` and a disclaimer field |

AI responses always include: `generated_by` (`model name` or `template`), `generated_at`, the `inputs_as_of` timestamp of the data used, and `disclaimer`.

#### 5.4.1 AI layer as implemented — IMPLEMENTED ON BRANCH `agent/quant-ai` `19d0501` (not merged; no route exists yet)

The pieces behind `POST /api/v1/portfolios/{id}/ai/summary` exist as library code in `backend/ai/`. No endpoint uses them yet. Agent 2 builds the route once holdings exist (§5.2).

```python
# backend/ai/facts.py
def portfolio_facts(valuation: PortfolioValuation, risk: RiskMetrics | None = None
                    ) -> tuple[tuple[Fact, ...], datetime | None]: ...   # facts, inputs_as_of (oldest quote)

# backend/ai/explain.py
def explain_portfolio(facts: Sequence[Fact], *, now: datetime, inputs_as_of: datetime | None,
                      generate: Callable[[str], Generation | None] | None = None) -> AIResult: ...

# backend/ai/provider.py
def gemini_generate(prompt: str) -> Generation | None: ...   # wraps ai_service; synchronous network I/O

# backend/ai/guardrails.py
@dataclass(frozen=True)
class Fact:       label: str; value: str              # already formatted by deterministic code
@dataclass(frozen=True)
class Generation: text: str; model: str
@dataclass(frozen=True)
class AIResult:
    text: str
    generated_by: str            # model name, or "template"
    generated_at: datetime       # supplied by the caller (`now`)
    inputs_as_of: datetime | None
    is_fallback: bool
    disclaimer: str              # guardrails.DISCLAIMER
    violations: tuple[str, ...] = ()
def find_violations(text: object, facts: Sequence[Fact]) -> tuple[str, ...]: ...
```

Behaviour:

- The model receives only `Fact` lines and returns prose. Its text is used only when `find_violations` returns nothing. Otherwise, and on any provider error or empty output, the deterministic template is returned with `is_fallback=True`. `explain_portfolio` never raises because of the model. It raises `ValueError` only when `facts` is empty.
- Values of `violations`: `empty`, `no_output`, `too_long` (over 2,000 characters), `ungrounded_number`, `number_word`, `prohibited_language` (advice, prediction or guarantee wording), `markup`, `provider_error`.
- **`violations` is for logs and audit only.** The route must not return it to the browser and the UI must not display it. Log it server-side together with `generated_by`.
- `Fact` must never be built from free text a user typed, such as a portfolio name or a note. Numbers in it become figures the model is allowed to quote.
- `gemini_generate` and `explain_portfolio` block. From an async route, call them with `await asyncio.to_thread(explain_portfolio, …)`.

Response shape the route will return (fixed now so Agent 4 can build against it):

```json
{ "text": "string, plain text, may contain \n",
  "generated_by": "gemini-… | template",
  "generated_at": "ISO-8601 UTC", "inputs_as_of": "ISO-8601 UTC | null",
  "is_fallback": true, "disclaimer": "string" }
```

Frontend rendering requirements for this response are in §7.

### 5.5 Paper trading — later phase

`/api/v1/paper/orders` (create, list, cancel). Fills are simulated against stored quotes and written as transactions in a `paper` portfolio. No endpoint places a real order.

---

## 6. Internal contract between Agent 2 and Agent 3 (PROPOSED)

Agent 3 exposes pure functions; Agent 2 calls them. Draft signatures, to be finalised before either side implements:

```python
# backend/quant/symbols.py
def normalize_symbol(raw: str, market_hint: str | None = None) -> CanonicalSymbol: ...

# backend/quant/positions.py
def build_positions(transactions: Sequence[Transaction], method: CostBasisMethod) -> list[Position]: ...
def realized_pnl(transactions: Sequence[Transaction], method: CostBasisMethod) -> list[RealizedLot]: ...

# backend/quant/valuation.py
def value_positions(positions: Sequence[Position], quotes: Mapping[str, PriceQuote],
                    fx: Mapping[str, FxRate], base_currency: str) -> PortfolioValuation: ...

# backend/quant/indicators.py
def rsi(closes: Sequence[Decimal], period: int = 14) -> Decimal | None: ...
def sma(closes: Sequence[Decimal], window: int) -> Decimal | None: ...

# backend/quant/risk.py
def risk_metrics(daily_values: Sequence[DatedValue]) -> RiskMetrics: ...
```

Rules: inputs and outputs are immutable dataclasses using `Decimal`; no I/O; same input always gives the same output; insufficient data returns `None`, never an estimate.

### 6.1 As implemented — MERGED INTO `integration` (`agent/quant-ai` `a7bb094`, merge `d489b68`)

The draft signatures above are honoured, with the additions below. Defaults follow decisions D2 and D3: `method` defaults to `CostBasisMethod.WEIGHTED_AVERAGE` and `base_currency` to `"TRY"` wherever a function takes them (`quant.types.DEFAULT_COST_BASIS_METHOD`, `quant.types.DEFAULT_BASE_CURRENCY`). `value_positions` keeps `base_currency` required. All types are frozen dataclasses in `backend/quant/types.py`. Every public function runs in a fixed `Decimal` context (precision 60, ROUND_HALF_EVEN). Tests pass on Python 3.11.9, the production version.

```python
# quant/symbols.py
def normalize_symbol(raw: str, market_hint: str | None = None) -> CanonicalSymbol   # ValueError if invalid
def instrument_seed() -> tuple[InstrumentSeed, ...]   # 361 rows: 119 BIST/TRY, 229 US/USD, 13 CMDTY/USD
#   market_hint accepts both vocabularies: BIST, BIST100, US, GLOBAL, COMMODITY, CMDTY, FX

# quant/positions.py — raise LedgerError (a ValueError) on an invalid ledger
def build_positions(transactions: Sequence[Transaction],
                    method: CostBasisMethod = WEIGHTED_AVERAGE) -> list[Position]
def realized_pnl(transactions: Sequence[Transaction],
                 method: CostBasisMethod = WEIGHTED_AVERAGE) -> list[RealizedLot]
def realized_summary(transactions: Sequence[Transaction],
                     method: CostBasisMethod = WEIGHTED_AVERAGE,
                     base_currency: str = "TRY") -> RealizedSummary              # added (REQ-17)
def sum_realized(lots: Iterable[RealizedLot], base_currency: str = "TRY") -> RealizedSummary  # added (REQ-17)
#   realized_summary(t, m, b) == sum_realized(realized_pnl(t, m), b)
def cash_summary(transactions: Sequence[Transaction]) -> CashSummary            # added

# quant/valuation.py
def value_positions(positions, quotes: Mapping[str, PriceQuote], fx: Mapping[str, FxRate],
                    base_currency: str) -> PortfolioValuation                    # partial totals (REQ-14)
def convert_amounts(amounts: Sequence[CurrencyAmount], fx: Mapping[str, FxRate],
                    base_currency: str = "TRY") -> ConvertedAmounts              # added (REQ-14)
#   fx maps a currency to FxRate(base=<currency>, quote=<base_currency>); a rate <= 0, a
#   mismatched pair or a malformed currency code raises ValueError

# quant/allocation.py                                                            # added
def allocation_by(valuation: PortfolioValuation, group_of: Mapping[str, str]) -> tuple[AllocationSlice, ...] | None
def concentration(weights: Mapping[str, Decimal]) -> Concentration | None

# quant/indicators.py
def rsi(closes, period: int = 14, method: RsiMethod = RsiMethod.WILDER) -> Decimal | None   # `method` added
def sma(closes, window: int) -> Decimal | None
def annualized_volatility_pct(closes, ...) -> Decimal | None                    # added

# quant/risk.py
def risk_metrics(daily_values: Sequence[DatedValue], periods_per_year: int = 252) -> RiskMetrics

# quant/signals.py — legacy float enrichment, moved out of analysis.py value for value (H1)
def enrich_quote(data: Mapping[str, object], market_type: str, currency: str) -> dict
```

Key types:

| Type | Fields |
|------|--------|
| `Transaction` (input) | `id, type: TransactionType, trade_date, currency, quantity=0, price=None, fee=0, symbol=None, fx_rate_to_base=None, voids_transaction_id=None` |
| `Position` | `symbol, currency, quantity, cost_basis, average_cost, cost_basis_base, lots` |
| `RealizedLot` | `…, pnl, pnl_base, buy_transaction_id, sell_transaction_id` |
| `CashSummary` | `balances, dividends, fees, net_deposits` — each a tuple of `CurrencyAmount(currency, amount)` |
| `PriceQuote` | `symbol, price, currency, as_of, freshness: Freshness, source` |
| `FxRate` | `base, quote, rate, as_of, source` |
| `PortfolioValuation` | `base_currency, positions: tuple[ValuedPosition], total_market_value, total_cost_basis, total_unrealized_pnl, is_complete, unvalued_symbols` |
| `ValuedPosition` | position fields, value and P/L in both currencies, weight, quote provenance, `unavailable_reason` (`missing_quote`, `quote_currency_mismatch`, `missing_fx_rate`, `quote_symbol_mismatch`, `invalid_quote_price`) |
| `RiskMetrics` | `observations, start, end, period_return_pct, daily_volatility_pct, annualized_volatility_pct, max_drawdown_pct, max_drawdown_peak, max_drawdown_trough` |
| `ConvertedAmount` | `currency, amount, amount_base (None without a rate), fx_rate, unavailable_reason` (`missing_fx_rate`) |
| `ConvertedAmounts` | `base_currency, items: tuple[ConvertedAmount]` (input order), `total_base` (sum of what could be converted; None only when nothing could), `is_complete, missing_currencies` |
| `RealizedSummary` | `base_currency, by_currency: tuple[CurrencyAmount], total_base, missing_base_currencies`. `total_base` uses each lot's `pnl_base` (the FX rate stored on the trades, never today's rate); a lot already in the base currency counts at 1; None when any other lot has no `pnl_base` |
| `CostBasisMethod` | `fifo`, `weighted_average` — default `WEIGHTED_AVERAGE` (D2) |

Semantics the adapter must respect:

- Agent 2's ORM → `quant.types.Transaction` adapter is not written yet. It is the first task of Phase 3.
- `fx_rate_to_base` is passed through as stored. A `null` rate makes the `*_base` fields `None`. It is never filled in.
- Positions are keyed by `symbol` alone. The current seed has no symbol listed on two exchanges, which was checked. If that ever changes, the adapter must pass a unique key, for example `provider_symbol`.
- A reversal and its target are both excluded. Selling more than is held raises `LedgerError`; shorts are not supported.
- The functions are CPU-bound. For large ledgers, call them through `asyncio.to_thread`.
- `value_positions` uses quotes whatever their freshness, and carries the label through. The route must show it.
- If some positions cannot be valued (D3, REQ-14), the totals sum the valued positions, weights are shares of that partial total, `is_complete` is false and `unvalued_symbols` names what is missing. Totals are `None` only when nothing could be valued. Callers always pass `is_complete` through to the client.
- `convert_amounts` follows the same rule for currency amounts (cash balances, dividends, fees): a currency without a rate is marked `missing_fx_rate` and left out of a partial `total_base`.
- Realised P/L totals come from `sum_realized` / `realized_summary`. Agent 2 replaces its temporary `analytics_service` summing with them (REQ-17, Agent 2 half).

---

## 7. Frontend rendering rules (IMPLEMENTED ON BRANCH `agent/frontend` `cc3fcc3` for existing views; binding for new ones)

- Text from the API that is not markup is rendered as **plain text**. This covers AI output, instrument and provider names, portfolio names, notes and error messages. Use `textContent`, or `escapeHTML` from `frontend/js/core/safe-html.js` before any `innerHTML`.
- AI text (`/api/insight`, `/api/ai/analyze/{symbol}`, and the future §5.4 `text`) goes only through `aiTextToHTML()`. It strips markdown, escapes everything and turns `\n` into `<br>`. Never insert it as HTML or markdown.
- Every AI view shows `disclaimer`, and shows `generated_by` and `inputs_as_of` when the API returns them. `violations` is never sent to the browser.
- Symbols typed by the user are checked with `isValidSymbol()`, the §1.5 pattern, before any request. In URLs they are wrapped in `encodeURIComponent`.
- Existing classic scripts reach the helpers through `window.WolfeeSafe`, set by the module `js/core/globals.js`. New code imports `safe-html.js` directly.
- Financial figures for real portfolios are displayed exactly as the API returns them, as decimal strings. The frontend does no portfolio arithmetic (TEAM_STRUCTURE H10).

---

## 8. Market categories, crypto, gold and investor lenses (PROPOSED 2026-12-05 by Agent 1 — fixed for REQ-42…REQ-47)

Follows §4 (decimal strings, ISO-8601 UTC, `{"detail"}` errors, pagination). The frozen endpoints in §2 keep their shapes; the frontend moves to §8.1 and drops the TR/Global switch. Schema: DATABASE_CONTRACT §4.5, lists §4.6.

### 8.1 `GET /api/v1/market` and `GET /api/v1/market/categories` — Agent 2 (no session)

```
GET /api/v1/market?category=<c>&q=<text>&sort=<s>&limit=<n>&offset=<n>
  category  gold_tr | commodity | bist100 | sp500 | crypto; unknown value 400.
            Required unless q is given; neither category nor q: 400
  q         1–40 chars: symbol prefix or name substring; case- and accent-insensitive,
            Turkish İ/ı/I/i fold together ("cumhuriyet" finds "Cumhuriyet Altını")
  sort      symbol (default) | name | change_pct_desc | change_pct_asc   (nulls last)
  limit     1–200, default 50;  offset ≥ 0
→ 200 { "items": [MarketItem], "total", "limit", "offset", "category", "as_of": ISO | null }

GET /api/v1/market/categories
→ 200 { "items": [ { "category", "label", "count", "as_of": ISO | null } ] }   order: gold_tr, commodity, bist100, sp500, crypto
   label: "Turkish gold", "Commodities", "BIST 100", "S&P 500", "Crypto" (the UI may translate)
```

**Listing versus search (decision D10, user 2026-12-05):**

| Request | Returns |
|---------|---------|
| `category` only | that category's **listed** instruments (`is_active`, i.e. in the current index list) |
| `q` only | matches in **all five categories**, listed **and unlisted** |
| `q` and `category` | matches in that category, listed and unlisted |

"Unlisted" means an instrument that is not in its category's current list (DATABASE_CONTRACT §4.6), for example ASML or TSM after the S&P 500 list replaces today's US list. It stays findable through search so a user can still open it and add it to a watchlist or portfolio, and it is still refreshed and valued. Search order: exact symbol match, then symbol prefix, then name match; listed before unlisted within each group; then `sort`. `total` counts what the request matches. `/categories` counts listed instruments only.

Served from the cache tables; never calls a provider. Public rate limiter (§1.4). An empty category (cache still filling) is `200` with `items: []` and `as_of: null`, not an error.

```
MarketItem {
  symbol          string      canonical (DATABASE_CONTRACT §4.5.1), e.g. "THYAO", "BRK.B", "BTC", "CEYREK"
  name            string
  category        string
  listed          boolean     false: not in the category's current index list (found by search only, D10);
                              the UI says so, e.g. "Not in the S&P 500 list"
  currency        "TRY" | "USD" | "USDT" | …     currency of `price`
  quantity_unit   "share" | "unit" | "piece" | "gram" | "troy_oz" | "coin"
  price           decimal string | null   last price per quantity_unit; gold: the selling (satış) price
  change_pct      decimal string | null   percent, e.g. "1.25"; null = unknown, never 0
  as_of           ISO-8601 UTC | null     time of the quote at the source, else fetch time
  freshness       "realtime" | "delayed" | "end_of_day" | "stale"
  source          "yfinance" | "binance" | "bigpara" | …
  equity | null   for bist100, sp500, commodity: the §2.2 Stock indicator fields as decimal strings
                  { volume, day_high, day_low, open, previous_close, rsi, ma_20, volatility,
                    volatility_pct, indicators_as_of, indicator_method, prediction }
  gold   | null   for gold_tr (below)
  crypto | null   for crypto (below)
}
gold {
  buy             decimal string          alış: what a dealer pays (used to value holdings, §8.4)
  sell            decimal string          satış: what a buyer pays
  change_pct      decimal string | null
  unit            "piece" | "gram" | "troy_oz"
  currency        "TRY" | "USD"
}
crypto {
  price_usdt      decimal string | null
  price_try       decimal string | null
  try_basis       "try_pair" | "usdt_try_rate" | "usd_try_rate" | null   "try_pair": Binance XXXTRY last price;
                                          "usdt_try_rate": price_usdt × exchange_rates USDT/TRY;
                                          "usd_try_rate": yfinance USD fallback × USD/TRY (§8.1 rules); null: none
  usdt_try_rate   decimal string | null   the rate used when try_basis is "usdt_try_rate"
  high_24h, low_24h            decimal string | null    rolling 24 h, from /api/v3/ticker/24hr
  volume_24h                   decimal string | null    in coins
  quote_volume_24h             decimal string | null    in USDT
  change_pct_basis             "rolling_24h"            crypto change is 24 h rolling, not since a daily close
}
```

Rules:

- **Source is for debugging only (user, 2026-12-06).** Every response keeps `source`, but the UI does **not** show a per-price source label. The UI shows each price's freshness (`as_of`, "delayed", "stale") and one general line in the footer and in the account sheet: "Prices come from third-party public sources and may be delayed. Not investment advice." Bigpara (Hürriyet) terms of use are unconfirmed: acceptable for the private app; before any public launch, replace it with a licensed gold source or get permission (COORDINATION D11).
- **Freshness.** `binance` quotes are `realtime` at fetch; yfinance and bigpara are `delayed`; daily-close-only values are `end_of_day`. Any quote older than 2 × the refresh interval for its market while that market is open is `stale`. The UI shows `as_of` next to every price.
- **Crypto fallback.** When Binance fails, the yfinance quote (`BTC-USD`) is used with `currency: "USD"`, `source: "yfinance"`, `price_usdt: null`, and `price_try` only through USD/TRY with `try_basis: "usd_try_rate"`. USD is never relabelled as USDT.
- **Gold `price`** is the selling price so the list shows what a buyer pays; `gold.buy` and `gold.sell` are both always shown.
- Symbols in §8 are resolved through `instruments`, **not** the §1.5 ".IS unless global" rule. The §1.5 pattern still validates them.

### 8.2 `GET /api/ai/lens/{symbol}?lens=<name>[&category=<c>]` — maths and text by Agent 3, route by Agent 2 (no session)

`lens`: `darvas-box` | `turtle-trading` | `seykota-systematic-trend` | `minervini-vcp`. Any other value `400`. Unknown symbol `404`. Symbol active in two categories without `category`: `409 {"detail": {"code": "ambiguous_symbol", "categories": [...]}}`. Lens not applicable to the category (§8.3): `422 {"detail": {"code": "lens_not_applicable", "lens", "category"}}`. AI rate limit as `/api/ai/analyze`.

```
200 {
  "symbol": "THYAO", "category": "bist100",
  "lens": "darvas-box",
  "method": { "name": "Darvas Box", "summary": string (fixed text from backend/ai, not the model),
              "source": "questflowai/investorskills@2844d78, MIT" },
  "stance": "aligned" | "mixed" | "not_aligned" | "insufficient_data",
  "stance_label": string,         fixed text per lens and stance, e.g. "Price is above the 20-session range"
  "facts": [ { "id": "box_high_20", "label": "Highest high, last 20 sessions", "value": "312.50",
               "unit": "TRY" | "%" | "sessions" | null, "as_of": "YYYY-MM-DD" } ],
  "reasons":           [ { "text": string, "fact_refs": ["box_high_20", "close"] } ],   1–5 items
  "what_would_change": [ { "text": string, "fact_refs": [...] } ],                       0–3 items
  "risks":             [ { "text": string, "fact_refs": [...] } ],                       1–3 items; may cite none
  "missing": [ string ],          inputs the method wants that Wolfee lacks, e.g. "Earnings growth"
  "generated_by": "gemini-… | template",
  "generated_at": ISO-8601 UTC, "inputs_as_of": ISO-8601 UTC | null,
  "is_fallback": boolean,
  "disclaimer": string
}
```

Rules (D5 revised, COORDINATION §9):

1. **Code decides, the model words.** `facts`, `stance`, `stance_label`, the reason, change and risk *items* and their `fact_refs` are computed by deterministic code (Agent 3, `backend/quant/lenses/` and `backend/ai/lenses.py`). The model may only rephrase each item's `text`. It cannot add, drop or reorder items, change a stance, or introduce a number.
2. **Every reason cites a fact.** Each `reasons[].fact_refs` is non-empty and every id exists in `facts`. Every number in an item's text must equal (after formatting) a value of a fact it cites; `find_violations` checks this **per item**. Any violation, provider error or missing item → the whole response is the template (`is_fallback: true`).
3. **Words.** Stances are descriptive. Never: buy, sell, enter, add, accumulate, take profit, target, stop (as an instruction), "breakout buy", guaranteed or certain returns, position size, share of a portfolio, leverage. A computed level may be stated as a fact ("the 20-session high is 312.50"), never as an action ("buy above 312.50"). `what_would_change` describes data, e.g. "A daily close above the 20-session high (312.50) would change this to aligned".
4. **No personal data.** The lens never reads a user's holdings, cash or risk budget; it is the same for every viewer. No sizing, no Turtle units, no "portfolio heat".
5. **Insufficient data.** If a required fact is missing, `stance` is `insufficient_data`, the missing input is named in `missing`, and no model call is made.
6. **Provenance and disclaimer** as in §2.4. The vendored `backend/ai/skills/**` files are never sent to the model (PROVENANCE.md).
7. **Caching.** One generation per `(instrument, lens, inputs_as_of date)`, stored in `ai_insights` with `insight_type = 'lens:<lens>'` (`ai_insights.insight_type` is String(20), no column change: `seykota-systematic-trend` is stored as **`lens:seykota`**; the other three use their full names `lens:darvas-box`, `lens:turtle-trading`, `lens:minervini-vcp`; user, 2026-12-07), `symbol`, the full JSON body in `insight_text` and the §4.4 provenance columns (no DDL). Concurrent first requests generate once.

#### 8.2.1 Facts, units and the insufficient-data body (as implemented, `agent/quant-ai` `515ba2b`, recorded 2026-12-06)

**Fact ids** are those of §8.3 plus:

| id | Lenses | Meaning |
|----|--------|---------|
| `sessions_stored` | all | daily bars available for this instrument |
| `sessions_required` | all | the lens minimum (252, 56, 220, 273) |
| `trend_template_passed` | minervini-vcp | how many of the 7 checks pass (only when all 7 are known) |
| `pullback_count_60` | minervini-vcp | number of swing pullbacks in the latest 60 sessions |
| `pullback_depths_60_1` … `pullback_depths_60_N` | minervini-vcp | depth of each pullback in %, **oldest first**, N = `pullback_count_60` (zero facts when N = 0). Swing rule: a high ≥ the 5 highs before it and > the 5 after it, inside the 60-session window; depth to the lowest low before the next swing high; zero depths dropped |

A fact whose value cannot be computed is **left out** of `facts` (never `null`, never estimated); items cannot cite it.

**Units and formatting** (`facts[].unit`, `facts[].value` as decimal strings):

| Kind | `unit` | `value` |
|------|--------|---------|
| price levels (`close`, highs, lows, averages, `atr_20`) | the instrument's currency code, 3–5 letters: `TRY`, `USD`, `USDT` | 2 decimals; 8 decimals when below 1 |
| percents (`pct_from_high_252`, `box_depth_pct`, slopes, volatility, pullback depths) | `%` | 2 decimals |
| session counts (`sessions_stored`, `sessions_required`) | `sessions` | integer |
| ratios (`volume_ratio_50`, `volume_ratio_10_50`) and other counts | `null` | ratios 2 decimals, counts integer |

**Insufficient-data body.** No model call; `generated_by: "template"`, `is_fallback: true`.

```
stance: "insufficient_data"
stance_label: "Not enough price history for the <method> view"
              (gold + turtle-trading: "Not available for this asset: needs daily highs and lows", §8.3)
facts: sessions_stored, sessions_required, plus every fact that could be computed
reasons: exactly 1 item —
  too few sessions:  "<M> daily sessions are stored; this method uses at least <N>."  cites both session facts
  enough sessions, a required value missing:
                     "The <M> stored sessions lack the high, low or volume data this method uses."  cites sessions_stored
what_would_change: too few sessions: 1 item "The view can be formed once <N> daily sessions are stored."
                   otherwise (and always for gold + turtle): []
risks: 1 item, no fact_refs: "This view uses price and volume history only; news and company results are not part of it."
missing: non-empty, in order —
  "Price history: at least <N> daily sessions (stored: <M>)"         when too few sessions
  "<fact label> (needs high, low or volume data)"                    per missing required fact
  then the lens's permanent gaps: Darvas "Relative strength versus a benchmark or industry";
  Turtle "Portfolio heat and unit sizing (left out on purpose)"; Seykota "Backtest of the rule on this
  instrument", "Portfolio heat and unit sizing (left out on purpose)"; Minervini "Earnings and sales growth",
  "Relative strength versus a benchmark or industry"
```

The permanent gaps are listed in `missing` for **every** stance, not only `insufficient_data`.

### 8.3 Lens definitions and where they apply — Agent 3

Fixed parameters, so results are reproducible and testable. Daily completed bars from `price_history`. "Close" is the latest stored close.

| Lens | Categories | Minimum closes | Facts (ids) | `aligned` when | `not_aligned` when |
|------|------------|----------------|-------------|----------------|--------------------|
| `darvas-box` | bist100, sp500 | 252 | `close`, `high_252` (52-week high), `pct_from_high_252`, `box_high_20`, `box_low_20` (highest high / lowest low of the 20 sessions **before** the latest), `box_depth_pct`, `volume_ratio_50` (latest volume ÷ the average volume of the **50 sessions before the latest day**, so the latest day is not in its own average) | close within 5 % of `high_252` **and** close > `box_high_20` **and** `volume_ratio_50` ≥ 1.5 | close < `box_low_20`, or close more than 25 % below `high_252` |
| `turtle-trading` | bist100, sp500, commodity, crypto; **gold_tr: always not available** (below) | 56 | `close`, `donchian_high_20`, `donchian_low_20`, `donchian_high_55`, `donchian_low_55` (prior sessions, excluding the latest), `exit_low_10`, `atr_20` (Wilder; needs high/low) | close > `donchian_high_20` or > `donchian_high_55` | close < `exit_low_10` |
| `seykota-systematic-trend` | all five | 220 | `close`, `sma_50`, `sma_200`, `sma_200_slope_20` (% change of `sma_200` over 20 sessions), `volatility_20_annualised` | close > `sma_50` > `sma_200` **and** `sma_200_slope_20` > 0 | close < `sma_50` < `sma_200` **and** slope < 0 |
| `minervini-vcp` | bist100, sp500 | 273 | Trend Template: `close`, `sma_50`, `sma_150`, `sma_200`, `sma_200_slope_21`, `low_252`, `high_252`; contractions: `pullback_depths_60` (successive swing pullbacks over 60 sessions, deterministic swing rule fixed by Agent 3 with tests), `volume_ratio_10_50` (average volume of the latest 10 sessions ÷ that of the latest 50, both windows ending with the latest day) | all 7 Trend Template checks pass (close > sma_150 and sma_200; sma_150 > sma_200; slope > 0; sma_50 > sma_150 > sma_200; close > sma_50; close ≥ 1.30 × low_252; close ≥ 0.75 × high_252) **and** each pullback shallower than the one before | 3 or more Trend Template checks fail |

- **Turtle on gold (user, 2026-12-06):** gold history has closes only (DATABASE_CONTRACT §4.5.3), and the channels and ATR need daily highs and lows. They are **never** built from closes. For `gold_tr` the Turtle response is always `stance: "insufficient_data"`, `stance_label: "Not available for this asset: needs daily highs and lows"`, `missing` starting with that same sentence, and no "once N sessions are stored" item: more history will not change it (REQ-48). The route still answers `200`, not `422`, so the UI can show why.
- Otherwise `mixed`. Below the minimum closes, or a required fact null (for example `atr_20` without high/low): `insufficient_data` for that lens. `atr_20` is reported but not required for the Turtle stance.
- Not available, always listed in `missing` where the method asks for it: earnings and sales growth (Minervini), relative strength versus a benchmark or industry (Darvas, Minervini) until benchmark history exists, backtests (Seykota), portfolio heat and unit sizing (Turtle, Seykota; excluded on purpose).
- Gold has close-only history built from snapshots (DATABASE_CONTRACT §4.5.3), so its lenses stay `insufficient_data` for months. Crypto days are UTC days.
- Value and fundamental lenses are out of scope until a fundamentals source exists.

### 8.4 Portfolios: crypto and gold — Agent 2 (API), Agent 3 (valuation)

Extends §5.1.1 and §5.2.1; no new endpoints.

| `quantity_unit` | Quantity rule on BUY / SELL | `price` means |
|-----------------|-----------------------------|---------------|
| `share` | as today (> 0, up to 8 decimals) | per share |
| `unit` (commodities) | as today | per unit |
| `piece` (gold coins) | **whole number** ≥ 1, else `422` "Gold coins are recorded in whole pieces." | per piece |
| `gram` (gram altın, 22-ayar bilezik) | > 0, up to **3** decimals | per gram |
| `troy_oz` (ons) | > 0, up to 8 decimals | per troy ounce |
| `coin` (crypto) | > 0, up to **8** decimals | per coin |

- `price` accepts up to **12** decimals (DATABASE_CONTRACT §4.5.2); `MoneyIn` for price becomes `max_digits=28, decimal_places=12`. `fee` is unchanged.
- Trade `currency`: `TRY`, `USD`, `EUR`, `GBP`, or `USDT` (crypto only). `fx_rate_to_base` is required when the currency is not `TRY`, as today.
- **Valuation:** crypto is marked at `price_usdt` and converted with `USDT/TRY` from `exchange_rates`; without it the position is `missing_fx_rate` (D3). Gold is marked at the latest **buying** (alış) price, ons converted with `USD/TRY`. Holdings rows gain `quantity_unit` and, for gold, `"price_basis": "buy"`; other rows `"price_basis": "last"`.
- `quant.valuation` accepts 3- to 5-letter currency codes (`USDT`); everything else stays deterministic Decimal arithmetic.
- DIVIDEND and SPLIT are rejected for `crypto` and `gold_tr` instruments (`422`).

### 8.5 Legacy routes for every category (REQ-47 gaps) — Agent 2, APPROVED by the user 2026-12-07 (implemented at `agent/backend` `cf16b2c`, merged into `integration` at `5bbcfff`)

Found by Agent 4's browser test of REQ-47. Additive: existing fields stay; the `?category=` parameter is optional.

**Symbol resolution** (`services/instrument_lookup.py`), used by `/api/chart`, `/api/history`, `/api/analyze`, `/api/live-price` and `/api/ai/analyze`:
- The path symbol is matched against `instruments.symbol` or `instruments.provider_symbol` (case-insensitive); a suffix is never appended.
- `?category=<c>` (one of the §8.1 categories) limits the match. A bad value is `400`; no match in that category is `404`.
- Without `category`, a symbol in two categories is `409 {"code": "ambiguous_symbol", "categories": [...]}` (GRAM: crypto and gold_tr), unless only one of them is listed.
- A symbol the table does not know, with no `category`, keeps the legacy behaviour of §2.3 (BIST `.IS` guess), so old callers still work.

**`GET /api/chart/{symbol}/{period}[?category=<c>]`** for a resolved instrument:

```json
{"symbol": "AAPL", "category": "sp500", "currency": "USD", "period": "1mo", "interval": "1d",
 "source": "price_history", "close_only": false, "as_of": "2026-12-04",
 "history": [{"time": "2026-12-04", "open": 1.0, "high": 1.0, "low": 1.0, "close": 1.0, "volume": 100}]}
```

- `period`: `1d, 5d, 1wk, 1mo, 3mo, 6mo, 1y, 5y, max`, else `400`.
- Daily-or-longer (`1wk`=7, `1mo`=31, `3mo`=92, `6mo`=183, `1y`=366, `5y`=1827 calendar days back from the latest stored bar; `max`=everything stored) come from `price_history` only. There is no upstream call. `time` is the trading day `YYYY-MM-DD`; `interval` is `"1d"`; `source` is `"price_history"`.
- Intraday (`1d`, `5d`): Yahoo 15-minute bars over 5 days, for `bist100`, `sp500` and `commodity` only, through a 120-second in-process cache. A failed fetch is not cached. `time` is `YYYY-MM-DD HH:MM` in UTC; `interval` is `"15m"`; `source` is `"yahoo"`.
- Crypto and gold intraday: `422 {"code": "intraday_not_available", "category": "<c>"}`.
- Gold stores closes only: `close_only: true`, and `open`, `high`, `low` and `volume` are null. `close_only` is true for any series without open/high/low.
- Prices are JSON numbers, for drawing only (as §2.3). `volume` is null when not stored.
- Nothing stored or fetched for the period: `404`. Other failures: `500`.
- `as_of` is the last bar's `time`.

**`GET /api/analyze/{symbol}[?category=<c>]`**: resolved `bist100`, `sp500` and `commodity` instruments are analysed by `provider_symbol` (`BRK.B` → `BRK-B`; commodities as commodities). Crypto and gold_tr: `422 {"code": "analysis_not_available", "category": "<c>"}`. Same `400` / `404` / `409` as above; response shape unchanged.

**`GET /api/live-price/{symbol}[?category=<c>]`** for a resolved instrument returns the **§8.1 market item** (`symbol, name, category, listed, currency, quantity_unit, price, change_pct, as_of, freshness, source, equity | gold | crypto`). Decimal strings are returned as stored.
- `bist100`, `sp500`, `commodity`: the stored quote while `freshness` is `realtime`, `delayed` or `end_of_day`.
  - Otherwise there is one live Yahoo fetch by `provider_symbol` through a 120-second in-process cache. A failed fetch is not cached.
  - A live result has `source: "yfinance"`, `freshness: "delayed"` and `as_of` set to the fetch time. Its `equity` indicators (`rsi`, `ma_20`, `volatility`, `prediction`, …) are null (D4).
  - The fetched quote is written to the quote cache in the background.
- `crypto`: the stored Binance quote (`crypto.price_usdt`, …). `gold_tr`: the stored snapshot (`gold.buy`, `gold.sell`). There is never an upstream call for either.
- With no quote at all, the response is `200` with null prices, `as_of: null` and `freshness: "stale"`.
- Same `400` / `404` / `409` as above; `500` on a defect.
- Unknown symbols with no `category` keep the legacy `Stock` body and its BIST guess (§2.3).

**`GET /api/history/{symbol}?period=<p>[&category=<c>]`**: a resolved instrument gets the `/api/chart` body plus `name`. The errors are the same as `/api/chart`.

**`GET /api/ai/analyze/{symbol}[?category=<c>]`**: for a resolved `bist100`, `sp500` or `commodity` instrument, the input is the stored quote (found under `symbol` or `provider_symbol`). With no stored quote, it uses one live fetch through the same 120-second cache. Crypto and gold_tr: `422 analysis_not_available`. The response shape is unchanged.

**Still guessing or not covering every category** (not changed). **Decision D12 (user, 2026-12-07): deferred to the next release** — watchlist support for crypto and gold is REQ-51, the BRK.B stored-quote lookup is REQ-52 (Agent 2), the UI part is REQ-53 (Agent 4). Until then the UI hides the watchlist button for crypto and gold; "Add to portfolio" works for every category:
- `/api/watchlist` (GET, POST, DELETE, `/summary`) and `/api/export/portfolio` (which reuses the watchlist enrichment):
  - `watchlist_items.market` allows only `BIST100 | US | GLOBAL | COMMODITY`, so crypto and gold cannot be watched. Adding them needs a contract change.
  - Enrichment looks up `stock_data` by `ticker` (plus `ticker.IS` when the stored market is `BIST100`), so S&P 500 symbols whose provider symbol differs (`BRK.B` → `BRK-B`) miss the cache and fall back to a live fetch under the canonical spelling.
  - For a symbol known nowhere, `services/watchlist_symbols.resolve` still defaults to BIST (REQ-19 step 4).

**Freshness fields** (`as_of` ISO-8601 UTC or null, and `freshness` one of `realtime | delayed | end_of_day | stale`, the §8.1 rules) are added to:
- `/api/exchange-rates` rows: USDT/TRY with source `binance` follows the crypto rules; other rates follow the gold/FX refresh (30 min, Istanbul hours). `updated_at` stays.
- `/api/watchlist` items: the stored quote's time and label. A live Yahoo fallback gets the request time and `delayed`. No data at all gets `null` and `stale`.
- `/api/opportunities` items: the newest stored quote per symbol. No stored quote gets `null` and `stale`.
