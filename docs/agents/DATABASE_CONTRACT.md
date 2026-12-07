# Database Contract

Last updated: 2026-11-11 by Agent 1 (audit of commit `66ddcab`; branch review of `agent/backend` `d4af8bd` — see §4.1 and §5).

- §1–§2 are **VERIFIED** from `backend/models.py`, `backend/database.py`, `backend/alembic/` and the code that reads and writes each table.
- §3–§4 are **PROPOSED**. No proposed table exists. Nothing here authorises a migration.

No database was queried or modified during the audit. The production database was not inspected.

---

## 1. Engine and lifecycle (VERIFIED)

| Item | Value |
|------|-------|
| ORM | SQLAlchemy 2.x async, `DeclarativeBase` in `database.py` |
| Production | PostgreSQL through `asyncpg`, from `DATABASE_URL` (`postgres://` and `postgresql://` are rewritten; `sslmode=` is converted to `ssl=require`) |
| Local and tests | SQLite file `./wolfee.db` through `aiosqlite` when `DATABASE_URL` is unset |
| Pool (Postgres) | size 5, overflow 10, timeout 30 s, recycle 1800 s |
| Table creation | `init_db()` runs `Base.metadata.create_all` on **every startup** |
| Migrations | Alembic, one revision `8c15c00878ff`. `start.sh` runs `alembic upgrade head \|\| echo ...` before uvicorn, so a failed migration is ignored and startup continues |
| Ownership | Agent 2 owns models and migrations. Agent 1 approves changes. Destructive changes need user approval |

---

## 2. Existing schema (VERIFIED)

### 2.1 Migration coverage — unresolved risk

| Table | In Alembic revision `8c15c00878ff` | Created by `create_all` |
|-------|-------------------------------------|--------------------------|
| `users` | yes | yes |
| `watchlist_items` | yes | yes |
| `user_sessions` | yes | yes |
| `auth_tokens` | yes | yes |
| `security_logs` | yes | yes |
| `stock_data` | **no** | yes |
| `turkish_gold` | **no** | yes |
| `exchange_rates` | **no** | yes |
| `ai_insights` | **no** | yes |

Consequences:

- Four tables have no migration. Alembic autogenerate would see them as new.
- If `create_all` created the auth tables before Alembic ever ran against a database, `alembic upgrade head` fails with "table already exists", the failure is swallowed by `start.sh`, and that database has **no `alembic_version` row**. Whether production is in this state is unknown.
- The migration uses `server_default` for `email_verified`, `failed_login_count` and `is_used`; the models use Python-side `default` only. A database built by `create_all` has no server defaults on those columns.

**Required before any new migration:** read `alembic_version` and the actual table definitions in production (read-only), then decide between stamping the existing revision and writing a baseline migration. This is decision D8 in COORDINATION §9.

### 2.2 `users`

| Column | Type | Constraints |
|--------|------|-------------|
| `id` | Integer | PK, autoincrement |
| `email` | String(255) | NOT NULL, unique index. Stored lower-cased by the routes |
| `password_hash` | String(255) | NOT NULL. bcrypt, cost 12 |
| `email_verified` | Boolean | NOT NULL, default false |
| `created_at` | DateTime(tz) | NOT NULL, server default now |
| `failed_login_count` | Integer | NOT NULL, default 0 |
| `locked_until` | DateTime(tz) | nullable |

Relationships: `watchlist_items`, `sessions`, `auth_tokens`, all `cascade="all, delete-orphan"`.

There is no display name, role, locale, base currency or soft-delete column. There is no account-deletion endpoint.

### 2.3 `watchlist_items`

| Column | Type | Constraints |
|--------|------|-------------|
| `id` | Integer | PK |
| `user_id` | Integer | NOT NULL, FK `users.id` ON DELETE CASCADE, indexed |
| `ticker` | String(20) | NOT NULL. Upper-case; `.IS` removed when market is `BIST100` |
| `market` | String(20) | NOT NULL. Written values: `BIST100`, `US`, `GLOBAL`, `COMMODITY` |
| `added_at` | DateTime(tz) | NOT NULL, server default now |

Unique `(user_id, ticker)` as `uq_user_ticker`. Index `idx_watchlist_user_ticker (user_id, ticker)` duplicates the unique constraint's index.

This is the only user-owned financial table. It records interest in a ticker, with **no quantity, price, date or cost**. The UI calls it "Portfolio".

### 2.4 `user_sessions`

| Column | Type | Constraints |
|--------|------|-------------|
| `id` | String(64) | PK. The raw session token (256-bit hex), stored unhashed |
| `user_id` | Integer | NOT NULL, FK `users.id` CASCADE, indexed |
| `created_at` | DateTime(tz) | NOT NULL |
| `expires_at` | DateTime(tz) | NOT NULL, indexed. Extended on use |
| `ip_address` | String(45) | nullable |
| `user_agent` | String(255) | nullable |

No job deletes expired rows.

### 2.5 `auth_tokens` and `security_logs`

`auth_tokens`: `id` PK; `user_id` FK CASCADE, indexed; `token_hash` String(64) unique (SHA-256 of the raw token); `token_type` String(30) — `verify_email` or `password_reset`; `created_at`; `expires_at` indexed; `is_used` Boolean default false.

`security_logs`: `id` PK; `event_type` String(50) indexed; `email` String(255) nullable, indexed; `ip_address` String(45) NOT NULL; `user_agent` String(255); `details` Text; `created_at` DateTime(tz) indexed. It has no `user_id` and no foreign key, and it grows without pruning.

### 2.6 `stock_data` — a latest-quote cache, not history

| Column | Type | Notes |
|--------|------|-------|
| `id` | Integer | PK |
| `symbol` | String(20) | NOT NULL, indexed, **not unique** |
| `name` | String(200) | Providers return the ticker itself as the name |
| `price`, `change_pct`, `volume`, `open_price`, `previous_close`, `bid`, `ask`, `market_cap` | Float | Python-side default 0. `bid` and `ask` are always 0 from current providers. A 0 price is displayed as "Not available". `open_price` / `previous_close` have **no default** and are NULL when the provider gives none (decision 2026-11-14, REQ-30, `5881616`, merged `a63f25d`) |
| `day_high`, `day_low` | Float NULL | Provider value or NULL; never price ±1 % (D4) |
| `rsi` | Float NULL | NULL unless computed from real daily closes (RSI 14, Wilder) (D4). No default |
| `ma_20` | Float NULL | NULL unless computed from real daily closes (SMA 20) (D4). No default |
| `volatility` | String(10) NULL | `LOW` < 25 %, `MEDIUM` 25 % to < 50 %, `HIGH` ≥ 50 % of annualised 20-day volatility, or NULL (D4). No default |
| `currency` | String(5) | default `TRY` |
| `market_type` | String(20) | `BIST`, `GLOBAL`, `COMMODITY` |
| `prediction`, `reason` | String(500) NULL | Descriptive label (API_CONTRACT §2.2 "Card labels"); both hold the same string; NULL without a real RSI |
| `is_favorable`, `is_buyable` | Boolean NULL | NULL without a real RSI. No default |

No DDL is involved: in the migrations every column above is nullable with no server default (`c3f5a7e91d20`). The old Python-side defaults (`rsi` 50, `ma_20` 0, `volatility` `LOW`, `day_high`/`day_low` 0, `is_favorable`/`is_buyable` False) were removed by Agent 2 (pre-reviewed as `bb00a11`, approved 2026-11-14; rebased into `agent/backend` `13b8c61` and merged into `integration` at `a63f25d` on 2026-11-15). The workers now write these columns from `quant.signals.enrich_quote` with stored daily closes (REQ-10, REQ-26), so a NULL means "not enough real history".
| `extra_data` | JSON | Never written |
| `updated_at` | DateTime (**naive**) | server default now, on update now |

Indexes: `(symbol, updated_at)`, `(market_type)`.

One row per symbol is intended, enforced only by application code (`_upsert_stock` selects by exact symbol, then updates or inserts).

**Symbol inconsistency.** The scheduled BIST refresh stores symbols without the suffix (`fetch_bist_stock` returns `THYAO`). `/api/live-price` passes the `analyze_stock` result, whose symbol is `THYAO.IS`, to the same upsert. An exact-match lookup for `THYAO.IS` does not find `THYAO`, so a second row is inserted. `_deduplicate_stocks` in `main.py` hides this from the market grid by keeping the first row per suffix-stripped symbol. `/api/ai/analyze/{symbol}` looks up one exact symbol with `scalar_one_or_none`. This was established by reading the code; it was not reproduced against a database.

There is no price history table on `main`. Charts are fetched from the provider on every request. `price_history` is approved (§4.3) and implemented on `agent/backend` (`d7b2e6f4a913`); its history client stays in Agent 2's `services/daily_bars.py` (user, 2026-11-14).

### 2.7 `turkish_gold`, `exchange_rates`, `ai_insights`

`turkish_gold`: `id` PK; `gold_type` String(50) unique (`gram_altin`, `ceyrek_altin`, `yarim_altin`, `tam_altin`, `cumhuriyet_altini`); `display_name`; `buying_price`, `selling_price`, `change_pct` Float; `updated_at` naive. Source: HTML scrape of bigpara.hurriyet.com.tr.

`exchange_rates`: `id` PK; `pair` String(10) unique (`USD/TRY`, `EUR/TRY`, `GBP/TRY`); `display_name`; `buying`, `selling`, `change_pct` Float; `updated_at` naive. Buying and selling come from the TCMB daily XML; `change_pct` comes from yfinance, a different source. Latest value only — no dated history.

`ai_insights`: `id` PK; `insight_type` String(20) default `daily` (lens rows: `lens:darvas-box`, `lens:turtle-trading`, `lens:seykota` for seykota-systematic-trend, `lens:minervini-vcp`; no column change, user 2026-12-07); `symbol` String(20) nullable; `insight_text` Text; `created_at` naive. Only `daily` rows are written; the newest 10 are kept and older ones deleted. No `user_id`, model name or fallback flag (provenance columns approved in §4.4).

### 2.8 Observations that affect new work

1. All monetary values are `Float`. Acceptable for a display cache; not acceptable for a ledger.
2. Auth tables use timezone-aware timestamps; market tables use naive ones. The code patches this at read time.
3. Two vocabularies exist for market (`BIST`/`GLOBAL`/`COMMODITY` and `BIST100`/`US`/`GLOBAL`/`COMMODITY`), plus the two symbol forms in §2.6.
4. No table records where a price came from or how fresh it is.
5. There are no `CHECK` constraints or database enums; every enumeration is a free string.

---

## 3. Proposed schema additions (PROPOSED)

All additive. No existing table or column is dropped, renamed or retyped. Types below are Postgres; SQLite is used for tests only.

### 3.1 `instruments` — one canonical identity per tradable thing

Purpose: end the symbol ambiguity and give transactions something stable to reference.

| Column | Type | Notes |
|--------|------|-------|
| `id` | Integer PK | |
| `symbol` | String(20) NOT NULL | Canonical display form without provider suffix, e.g. `THYAO`, `AAPL`, `GC=F` |
| `exchange` | String(10) NOT NULL | `BIST`, `US`, `CMDTY`, `FX`, `TR_GOLD` |
| `provider_symbol` | String(30) NOT NULL | What the data source needs, e.g. `THYAO.IS` |
| `name` | String(200) | |
| `currency` | CHAR(3) NOT NULL | |
| `asset_class` | String(20) NOT NULL | `equity`, `commodity`, `fx`, `gold` |
| `is_active` | Boolean NOT NULL default true | |

Unique `(symbol, exchange)`. Seeded from the symbol lists in `analysis.py`. `stock_data` and `watchlist_items` are not altered in the first phase; they are mapped through the normaliser.

### 3.2 `portfolios`

| Column | Type | Notes |
|--------|------|-------|
| `id` | Integer PK | |
| `user_id` | Integer NOT NULL, FK `users.id` | ON DELETE RESTRICT — see §3.7 |
| `name` | String(100) NOT NULL | |
| `base_currency` | CHAR(3) NOT NULL | |
| `kind` | String(10) NOT NULL | `real` (user-recorded) or `paper` (simulated). CHECK constraint |
| `created_at` | timestamptz NOT NULL | |
| `archived_at` | timestamptz | soft delete |

Unique `(user_id, name)` among non-archived rows. Index `(user_id)`.

### 3.3 `transactions` — the source of truth for holdings

| Column | Type | Notes |
|--------|------|-------|
| `id` | BigInteger PK | |
| `portfolio_id` | Integer NOT NULL, FK `portfolios.id` | |
| `instrument_id` | Integer, FK `instruments.id` | NULL for cash-only rows |
| `type` | String(12) NOT NULL | `BUY`, `SELL`, `DIVIDEND`, `FEE`, `DEPOSIT`, `WITHDRAWAL`, `SPLIT`. CHECK |
| `quantity` | NUMERIC(24,8) NOT NULL | ≥ 0; direction comes from `type` |
| `price` | NUMERIC(20,6) | per unit, in `currency` |
| `fee` | NUMERIC(20,6) NOT NULL default 0 | |
| `currency` | CHAR(3) NOT NULL | Trade currency |
| `fx_rate_to_base` | NUMERIC(20,8) | Rate applied at trade time; stored, never recomputed |
| `trade_date` | Date NOT NULL | |
| `executed_at` | timestamptz | when known |
| `note` | String(500) | |
| `source` | String(20) NOT NULL | `manual`, `import`, `paper_fill` |
| `voids_transaction_id` | BigInteger, FK `transactions.id` | Set on a reversal row |
| `created_at` | timestamptz NOT NULL | |
| `created_by_user_id` | Integer NOT NULL, FK `users.id` | |

Rules:

- **Append-only.** No UPDATE or DELETE from application code. A correction is a new row that voids an earlier one.
- Holdings, cost basis and P/L are always derived from this table by Agent 3's functions. No table stores an editable "current quantity".
- Index `(portfolio_id, trade_date, id)`; index `(instrument_id)`.

### 3.4 `price_history` and `fx_rate_history`

Needed for valuation on past dates, real indicators and risk metrics.

`price_history`: **APPROVED 2026-11-12 — final definition in §4.3.**

`fx_rate_history`: `base` CHAR(3), `quote` CHAR(3), `date`, `rate` NUMERIC(20,8), `source`, `fetched_at`. Primary key `(base, quote, date)`.

### 3.5 Additive columns on existing tables

| Table | Column | Why |
|-------|--------|-----|
| `stock_data` | `source` String(20) NULL, `as_of` timestamptz NULL, `freshness` String(12) NULL | Label delayed / real-time / end-of-day data |
| `ai_insights` | `user_id` NULL FK, `portfolio_id` NULL FK, `model` String(50) NULL, `is_fallback` Boolean NULL, `inputs_as_of` timestamptz NULL | Per-user insights and traceability. **Provenance part superseded by §4.4** (`generated_by`, `generated_at`, `inputs_as_of`, `is_fallback`, approved 2026-11-14); `user_id` / `portfolio_id` deferred |

All nullable, so existing rows and existing code keep working.

A unique constraint on `stock_data.symbol` is desirable but **not additive**: duplicate rows may exist (§2.6) and would have to be merged first. It is deferred and needs user approval.

### 3.6 Decisions these tables depend on

| ID | Question | Agent 1 recommendation |
|----|----------|------------------------|
| D2 | Cost-basis method | **DECIDED by the user 2026-11-11:** default **weighted average**; FIFO available as the `cost_basis_method` request parameter. Not stored per portfolio; nothing in the schema changes (REQ-13) |
| D3 | Base currency and FX source | **DECIDED by the user 2026-11-11:** base currency **TRY** (the only accepted value for now). Valuation FX comes from the existing `exchange_rates` table (latest row per pair, e.g. `USD/TRY`), not a new history table. The rate a user gives on a transaction is still stored on that transaction and used for cost in TRY. A foreign position with no usable rate is reported as `missing_fx_rate`; the other positions are still valued and totalled (REQ-14, REQ-15). TCMB history (§3.4) is deferred. **2026-11-12:** the column stays `CHAR(3)` with no CHECK restricting it to TRY; the API alone enforces TRY |
| — | Is cash tracked? | Yes, through `DEPOSIT` / `WITHDRAWAL` rows, optional per portfolio |
| — | Turkish gold and FX as holdings | Supported through `instruments` rows with `asset_class` `gold` / `fx`, in a later phase |

### 3.7 Ownership and deletion

- Every query on `portfolios` and `transactions` filters by the authenticated `user_id` (directly or through the portfolio).
- `portfolios.user_id` and `transactions.portfolio_id` use `ON DELETE RESTRICT`, unlike the existing `CASCADE` on watchlist and sessions, so deleting a user cannot silently erase a ledger. Account deletion needs an explicit, separately designed procedure.

---

## 4. Proposed migration order (PROPOSED)

| Step | Migration | Depends on |
|------|-----------|------------|
| M0 | Establish the Alembic baseline (stamp or baseline revision, after read-only inspection) | D8 |
| M1 | `instruments` + seed from the existing symbol lists | M0 |
| M2 | `portfolios`, `transactions` | M1, D2, D3 |
| M3 | `price_history` — **approved, §4.3**. `fx_rate_history` stays deferred (D3) | M1 |
| M4 | Nullable provenance columns on `stock_data` (open) and `ai_insights` (**approved, §4.4**) | M0 |
| later | De-duplicate `stock_data` and add the unique constraint | user approval |

Each step is one migration by Agent 2, reviewed by Agent 1, tested for upgrade and downgrade on a copy of the data.

### 4.1 Migrations written so far — IMPLEMENTED ON BRANCH `agent/backend` `d4af8bd` (not merged, **not approved for production**)

| Revision | Down revision | Plan step | Creates |
|----------|---------------|-----------|---------|
| `a1f3c9d27b10` create_instruments | `8c15c00878ff` (existing head) | M1, schema only | `instruments` |
| `b2e4d8a31c55` create_portfolios_and_transactions | `a1f3c9d27b10` | M2 | `portfolios`, `transactions` |

- The chain is linear with a single head. No other branch adds a revision.
- Neither migration alters or drops an existing table. Both downgrades drop only the tables they created.
- **M1 deviation:** the migration does not seed rows. Seeding is meant to happen through `services.instrument_service.sync_instruments(db, quant.symbols.instrument_seed())`, but **nothing calls it yet** (REQ-7). With an empty `instruments` table every `BUY`, `SELL`, `DIVIDEND` and `SPLIT` returns `422`.
- **M0 was skipped.** The Alembic state of production is still unknown (§2.1, D8).

Differences from the §3.1–3.3 proposal (all additive and accepted by Agent 1):

| Table | Difference |
|-------|------------|
| `instruments` | `is_active` has `server_default true`. Constraint named `uq_instruments_symbol_exchange` |
| `portfolios` | `created_at` `server_default now()`. CHECK `ck_portfolios_kind`. Index `ix_portfolios_user_id`. "Unique name among non-archived rows" is a **partial unique index** `uq_portfolios_user_name_active … WHERE archived_at IS NULL` |
| `transactions` | `id` and `voids_transaction_id` are BigInteger on Postgres and Integer on SQLite, so SQLite autoincrement works. `fee` `server_default 0`. `created_at` `server_default now()` |
| `transactions` CHECKs | `type` in the seven types; `source` in `manual`, `import`, `paper_fill`; `quantity >= 0`; `fee >= 0`; `price IS NULL OR price >= 0`; `fx_rate_to_base IS NULL OR fx_rate_to_base > 0` |
| `transactions` FKs | All four (`portfolio_id`, `instrument_id`, `voids_transaction_id`, `created_by_user_id`) are `ON DELETE RESTRICT` |
| `transactions` indexes | `ix_transactions_portfolio_date_id (portfolio_id, trade_date, id)`, `ix_transactions_instrument_id`, and **unique** `uq_transactions_voids_transaction_id`, so a row can be voided only once even under a race |
| ORM guard | `models.Transaction` has `before_update` and `before_delete` listeners that raise `LedgerError`. They cover ORM unit-of-work changes only. Bulk `update()`/`delete()` statements and raw SQL bypass them. A database-level guard (trigger or revoked privileges) is still open (§5) |

Verified locally on 2026-11-11 against SQLite with Python 3.11.9: `upgrade head` → `downgrade base` → `upgrade head` all ran cleanly. **Not verified against PostgreSQL.**

---

## 4.2 Approved: migration that completes the chain (APPROVED by the user 2026-11-11 — Agent 2 to write)

One new Alembic revision by Agent 2, `down_revision = "b2e4d8a31c55"`. It makes a database built **only** from migrations identical to the models. After it, `alembic check` on a freshly migrated database must report no differences.

| Object | Definition (must match `models.py` exactly — what `create_all` builds today) |
|--------|------------------------------------------------------------------------------|
| `stock_data` | `id` Integer PK; `symbol` String(20) NOT NULL; `name` String(200); `price`, `change_pct`, `volume`, `day_high`, `day_low`, `open_price`, `previous_close`, `bid`, `ask` Float; `rsi` Float; `ma_20` Float; `volatility` String(10); `currency` String(5); `market_type` String(20); `prediction` String(500); `reason` String(500); `is_favorable`, `is_buyable` Boolean; `market_cap` Float; `extra_data` JSON; `updated_at` DateTime `server_default now()`. Indexes `ix_stock_data_symbol (symbol)`, `idx_stock_symbol_updated (symbol, updated_at)`, `idx_stock_market_type (market_type)` |
| `turkish_gold` | `id` Integer PK; `gold_type` String(50) NOT NULL **unique**; `display_name` String(100); `buying_price`, `selling_price`, `change_pct` Float; `updated_at` DateTime `server_default now()` |
| `exchange_rates` | `id` Integer PK; `pair` String(10) NOT NULL **unique**; `display_name` String(50); `buying`, `selling`, `change_pct` Float; `updated_at` DateTime `server_default now()` |
| `ai_insights` | `id` Integer PK; `insight_type` String(20); `symbol` String(20) NULL; `insight_text` Text; `created_at` DateTime `server_default now()` |
| `ix_auth_tokens_user_id` | index on `auth_tokens(user_id)` (declared `index=True` in the model, missing from `8c15c00878ff`) |
| `uq_instruments_provider_symbol` | **unique** constraint on `instruments(provider_symbol)`. Checked: the 361-row seed has 361 distinct `provider_symbol` values. Also lets `find_active` resolve a provider spelling to exactly one row |

Rules for this migration:

- Python-side defaults in the models (`default=0`, `'TRY'`, `'BIST'`, `dict`) stay Python-side. The migration adds no `server_default` the models do not declare, so `alembic check` stays clean. The existing model types (Float prices on the display cache) are kept as they are; this migration is about coverage, not redesign.
- `downgrade` drops exactly these objects, in reverse order.
- Tested by Agent 2 on PostgreSQL 16 and SQLite: `upgrade head` → `downgrade base` → `upgrade head`, then `alembic check` with no differences. Report the commands and output.

**Migrations become the only way tables are created in production.** In the same change, Agent 2 limits `init_db()`'s `Base.metadata.create_all` to SQLite (local development and tests). With a Postgres `DATABASE_URL`, start-up creates nothing. On Fly the release command (`alembic upgrade head`, then `python -m services.instrument_service`) builds and seeds the schema before the app starts. If a table is missing, the app fails loudly instead of creating it quietly. This closes REQ-8 and §5 P1–P3.

## 4.3 Approved: `price_history` (APPROVED by the user 2026-11-12 — Agent 2 to write, REQ-26)

**Why a table and not a cache:** Fly stops idle machines (`min_machines_running = 0`). An in-memory cache would be empty after every cold start and refetch the history of every instrument each time. Daily closes are stored once and extended incrementally.

One new Alembic revision by Agent 2, `down_revision` = the §4.2 revision (`c3f5a7e91d20` on `agent/backend` `7c484e9`). Model and migration land in the same change, and `alembic check` stays clean.

| Column | Type | Notes |
|--------|------|-------|
| `id` | BigInteger PK (Integer on SQLite, as for `transactions`) | |
| `instrument_id` | Integer NOT NULL, FK `instruments.id` **ON DELETE RESTRICT** | |
| `date` | Date NOT NULL | trading day, exchange-local |
| `open`, `high`, `low` | NUMERIC(20,6) NULL | as supplied; never filled in |
| `close` | NUMERIC(20,6) NOT NULL | the value indicators use |
| `volume` | NUMERIC(24,2) NULL | |
| `currency` | CHAR(3) NOT NULL | currency of the prices, checked against the instrument |
| `source` | String(30) NOT NULL | the provider `/api/chart` uses, e.g. `yfinance` |
| `fetched_at` | timestamptz NOT NULL, `server_default now()` | |

Constraints and indexes:

- **Unique `uq_price_history_instrument_date (instrument_id, date)`**. It also serves the "closes for one instrument, ordered by date" query, so no extra index is needed.
- CHECK `ck_price_history_prices`: `close > 0`; `open`, `high` and `low` are NULL or > 0; `volume` is NULL or ≥ 0; `high >= low` when both are present.

Rules:

- **End-of-day only.** No intraday rows. Today's unfinished bar is not stored. Writes are upserts on `(instrument_id, date)`: a re-fetched day replaces the row, so a provider correction overwrites it. This is a price cache, not a ledger, so it is not append-only.
- Only real fetched data. A day the provider does not return stays missing; nothing is interpolated or estimated. Indicators with too few closes are `null` (D4).
- The fetch respects the existing market-aware scheduling and rate limits, and fetches only days that are missing.
- No retention or pruning in this migration. About 1 year × 361 instruments is roughly 90,000 rows, which is small.
- `downgrade` drops the table and its constraints only.
- Tested by Agent 2 on PostgreSQL 16 and SQLite: `upgrade head` → `downgrade base` → `upgrade head`, then `alembic check` with no differences, as for §4.2.
- History client: stays in Agent 2's `services/daily_bars.py` (user, 2026-11-14). It fetches from the same provider `/api/chart` uses, and hands `quant.types.DailyClose` values to `quant.indicators.daily_indicators` / `quant.signals.enrich_quote`. No quant code fetches data.

## 4.4 Approved: AI provenance columns on `ai_insights` (APPROVED by the user 2026-11-14 — IMPLEMENTED, REQ-28)

Implemented as revision **`e4a8c2f6b1d3`** (revises `d7b2e6f4a913`; Agent 2, `f972bb9`; merged into `integration` at `a63f25d`, 2026-11-15). Additive only. Model and migration landed in the same change. Verified on PostgreSQL 16.16: upgrade → downgrade base → upgrade clean, single head `e4a8c2f6b1d3`, `alembic check` clean, all four columns nullable with no default (TESTING.md §5). Not applied to any production database.

| Column | Type | Notes |
|--------|------|-------|
| `generated_by` | String(100) NULL | model name (e.g. `gemini-…`) or `template`, from `AIResult.generated_by` |
| `generated_at` | timestamptz NULL | from `AIResult.generated_at` (UTC) |
| `inputs_as_of` | timestamptz NULL | age of the oldest quote used; NULL when unknown |
| `is_fallback` | Boolean NULL | `AIResult.is_fallback` |

Rules:

- All four are **nullable with no server default**, so the migration needs no backfill. A NULL means "written before provenance existed".
- **Old rows are ignored:** a row whose `generated_by` is NULL is never served. `/api/insight` regenerates through `ai.insights.market_insight_response` (and stores the new row with all four values) instead of returning pre-D5 adviser text. Old rows are not deleted or rewritten by the migration; the existing "keep the newest 10" cleanup removes them over time.
- New rows always set all four columns; `generated_by` and `generated_at` are never NULL on a new row (enforced in code; a NOT NULL constraint would conflict with the old rows).
- The disclaimer is not stored. It is a constant (`ai.guardrails.DISCLAIMER`) added when the response is built, so a wording change applies to old rows too. `violations` is not stored in this table; it goes to the server log only.
- This replaces the `model` / `is_fallback` / `inputs_as_of` part of the §3.5 proposal. `user_id` / `portfolio_id` stay deferred until per-user insights are designed.
- `downgrade` drops the four columns only. Tested on PostgreSQL 16 and SQLite as for §4.2 (TESTING.md §3.2).

## 4.5 Approved: market categories, crypto and gold (APPROVED by the user 2026-12-05 for Agent 2 to write — REQ-42)

The user asked Agent 1 to plan this change and approve the migration for Agent 2 (2026-12-05). The approval covers writing, testing and merging it into `integration`. It reaches production only through a deploy the user triggers (the release command runs `alembic upgrade head`); take a database snapshot first (§5 P7).

**One** new Alembic revision by Agent 2, `down_revision = "e4a8c2f6b1d3"`. Model and migration land in the same change; `alembic check` stays clean. Nothing is dropped or renamed. Four column types are **widened** (more digits, longer codes); no stored value changes.

### 4.5.1 `instruments`

| Change | Definition | Notes |
|--------|------------|-------|
| add `category` | String(10) NOT NULL, CHECK `ck_instruments_category` IN (`gold_tr`, `commodity`, `bist100`, `sp500`, `crypto`) | Where the instrument is listed in the UI. Add nullable, back-fill, then set NOT NULL |
| add `quantity_unit` | String(10) NOT NULL, CHECK `ck_instruments_quantity_unit` IN (`share`, `unit`, `piece`, `gram`, `troy_oz`, `coin`) | The unit a transaction quantity and a price refer to |
| widen `currency` | CHAR(3) → String(5) | Needed for `USDT` |
| index | `ix_instruments_category_active (category, is_active)` | Serves `GET /api/v1/market` |

Back-fill of existing rows (all 361 are seeded, none user-created):

| `exchange` | `category` | `asset_class` | `quantity_unit` |
|------------|------------|---------------|-----------------|
| `BIST` | `bist100` | `equity` | `share` |
| `US` | `sp500` | `equity` | `share` |
| `CMDTY` | `commodity` | `commodity` | `unit` |

New rows (seeded by the existing instrument sync, §4.6):

| Category | `exchange` | `asset_class` | `currency` | `quantity_unit` | `symbol` / `provider_symbol` |
|----------|------------|---------------|------------|-----------------|------------------------------|
| `gold_tr` | `TR_GOLD` | `gold` | `TRY`, except ons `USD` | `piece` for çeyrek, yarım, tam, Cumhuriyet, Ata, Reşat; `gram` for gram altın and 22-ayar bilezik; `troy_oz` for ons | `GRAM`, `CEYREK`, `YARIM`, `TAM`, `CUMHURIYET`, `ATA`, `RESAT`, `BILEZIK22`, `ONS` / the `turkish_gold.gold_type` key (`gram_altin`, …) |
| `crypto` | `CRYPTO` | `crypto` | `USDT` | `coin` | `BTC` / `BTCUSDT` (the Binance pair) |

- `asset_class` gains the value `crypto` (free string today; no CHECK added).
- A symbol may exist in two categories (unique key stays `(symbol, exchange)`). The seed must report any symbol that is active in more than one category; new endpoints then require `category` for it (API_CONTRACT §8.1).
- The yfinance fallback symbol for crypto (`BTC-USD`) is derived in code, not stored. A fallback quote is in **USD**, not USDT, and says so (API_CONTRACT §8.1).

### 4.5.2 Quantities and prices

| Table.column | Change | Why |
|--------------|--------|-----|
| `transactions.quantity` | none: NUMERIC(24,8) already holds 8 decimals | crypto needs ≥ 8 |
| `transactions.price` | NUMERIC(20,6) → **NUMERIC(28,12)** | low-priced coins (for example 0.0000123 USDT) lose all significant digits at 6 decimals |
| `transactions.currency` | CHAR(3) → String(5) | a crypto trade may be in `USDT` |
| `price_history.open`, `high`, `low`, `close` | NUMERIC(20,6) → **NUMERIC(28,12)** | same reason |
| `price_history.volume` | NUMERIC(24,2) → NUMERIC(30,8) | crypto volume is in fractional coins |
| `price_history.currency` | CHAR(3) → String(5) | `USDT` |

`fee` and `fx_rate_to_base` keep their types. The API rules per unit (whole pieces, decimals for grams and coins) are in API_CONTRACT §8.4; the database does not enforce them.

On PostgreSQL each `ALTER COLUMN … TYPE` rewrites the table under an exclusive lock; the tables are small (§4.3), so this takes seconds. **`downgrade`** narrows the types back only if no row would lose digits or characters: it first checks for `USDT` currencies, prices with more than 6 decimals and crypto or gold instruments, and **raises with a clear message instead of truncating**. Otherwise it drops `gold_price_snapshots`, `exchange_rates.source`, the index, the two CHECKs and the two columns.

### 4.5.3 `price_history` for crypto and gold

- **Crypto:** daily klines from Binance (`/api/v3/klines`, `interval=1d`), in USDT, `source = 'binance'`. `date` is the **UTC** calendar day (Binance's daily candle), not exchange-local. The candle whose close time is in the future is not stored. Back-fill 365 days once, then only missing days. yfinance (USD) is never written to crypto history, so one instrument never mixes USD and USDT closes.
- **Gold (`gold_tr`):** no history source exists. History starts the day this ships and is built from the daily snapshot (§4.5.4). For completed Istanbul day D, `close` = that day's last `buying_price` (alış, what a dealer pays a holder, which is also what valuation uses); `open`, `high`, `low`, `volume` are NULL; `source = 'bigpara_snapshot'`. Today's row is written only after the day ends. Indicators and lenses for gold stay "not available" until enough days exist; nothing is back-filled or estimated.
- Commodities, BIST 100 and S&P 500 keep the §4.3 rules unchanged.

### 4.5.4 New table `gold_price_snapshots`

| Column | Type | Notes |
|--------|------|-------|
| `id` | BigInteger PK (Integer on SQLite) | |
| `instrument_id` | Integer NOT NULL, FK `instruments.id` ON DELETE RESTRICT | a `gold_tr` instrument |
| `date` | Date NOT NULL | Europe/Istanbul calendar day |
| `buying_price` | NUMERIC(20,6) NOT NULL | alış |
| `selling_price` | NUMERIC(20,6) NOT NULL | satış |
| `change_pct` | NUMERIC(10,4) NULL | as the source shows it; NULL when it shows none |
| `currency` | String(5) NOT NULL | `TRY`, or `USD` for ons |
| `source` | String(30) NOT NULL | `bigpara` |
| `captured_at` | timestamptz NOT NULL | time of the last update written for that day |

Unique `uq_gold_snapshot_instrument_date (instrument_id, date)`. CHECK `buying_price > 0 AND selling_price > 0`. Each gold refresh upserts today's row, so the row ends the day holding the day's last quote. Not append-only (a quote cache, like `price_history`); no pruning.

`turkish_gold` stays the latest-value table behind the frozen `/api/turkish-gold`. Four new `gold_type` keys (`ata_altin`, `resat_altini`, `bilezik_22_ayar`, `ons`) need no DDL. Agent 2 confirms the bigpara pages for them exist before seeding; a type without a working source is not seeded.

### 4.5.5 `exchange_rates`

- add `source` String(30) NULL (existing rows stay NULL; new writes set `tcmb`, `binance`, …).
- new pair `USDT/TRY` from Binance `USDTTRY` (`source = 'binance'`). D3 still applies: valuation reads this table; a crypto position without a usable `USDT/TRY` rate is `missing_fx_rate`. USD/TRY is **never** used as a stand-in for USDT/TRY.

### 4.5.6 Tests (Agent 2, reported with commands and output)

PostgreSQL 16 and SQLite: `upgrade head` → `downgrade base` → `upgrade head`, `alembic check` clean; back-fill gives exactly the table in §4.5.1; a value with 12 decimals round-trips through asyncpg unchanged; the guarded `downgrade` refuses when a `USDT` row or a 7-decimal price exists.

## 4.6 Instrument universe: lists and how they change (decided 2026-12-05, Agent 1)

Reviewed static files in the repository plus a manual update script. Nothing scrapes an index list at runtime.

| List | File | Primary source | Cross-check | Expected size | Review cadence |
|------|------|----------------|-------------|---------------|----------------|
| BIST 100 | `backend/data/universe/bist100.csv` | **2026-12-07 (user):** a 101-code list the user took from a public web page, because the official Borsa İstanbul constituent download was not available to us. Agent 2 loads it with `python -m services.universe diff`; the user reviews the diff before anything is written; `MANIFEST.json` records the page as `source` and the count as found (101, one more than the index size, to be resolved in that review). **Written 2026-12-07** (`047f1a6`, REQ-50b): 101 codes, reviewed by the user; `MANIFEST.json` keeps the note to reconcile the extra code at the next quarterly update; 50 former BIST codes are unlisted (D10). Replace with the official file when it becomes available | KAP announcements | 100 | after each periodic BIST 100 change (Borsa İstanbul revises the index on a fixed calendar; check every quarter) and on any announced change |
| S&P 500 | `backend/data/universe/sp500.csv` | State Street SPDR **SPY** daily holdings file (public) | Wikipedia "List of S&P 500 companies" (502 rows parsed on 2026-12-05) | ~503 (share classes such as `GOOGL`/`GOOG`, `BRK.B` count separately) | monthly, and after an S&P DJI change announcement |
| Crypto | `backend/data/universe/crypto.csv` | Top by market cap from a public ranking, **only** coins with a Binance `XXXUSDT` spot pair | Binance `/api/v3/exchangeInfo` | 25 | monthly |
| Commodities, gold | in code (`quant/universe.py`, gold table §4.5.1) | — | — | 13 + 9 | on request |

- CSV columns: `symbol,provider_symbol,name`; one `backend/data/universe/MANIFEST.json` records per list `source`, `as_of`, `count`, `sha256` and `reviewed_by`. `symbol` is the canonical form (`BRK.B`); `provider_symbol` is what the provider needs (`BRK-B`, `THYAO.IS`, `BTCUSDT`).
- Crypto list excludes stablecoins (USDT, USDC, …) and wrapped or staked duplicates (WBTC, stETH, …): their price is not a market view.
- Update script (Agent 2): `python -m services.universe diff --list sp500 --input <downloaded file>` prints added and removed symbols and the new count; `--write` rewrites the CSV and the manifest. The script never pushes or seeds. A person reviews the diff, commits it on a branch, Agent 1 merges, and the release command's instrument sync applies it.
- Sync rules: a new symbol is inserted as active; a removed symbol is set `is_active = false`, never deleted (ledgers reference it with RESTRICT). An inactive instrument is hidden from the category lists only (D10, decided by the user 2026-12-05): it stays findable through market search in every category (API_CONTRACT §8.1), and it keeps being refreshed and valued, so it can still be opened, added to a watchlist or portfolio, and valued there. Refreshing stops only for an inactive instrument that has had no successful quote for 30 days and is on no watchlist and in no ledger (delisted); it remains searchable, with its last price shown as stale.
- **Effect on today's universe (decision D10, COORDINATION §9):** of the 229 current US symbols, 168 are in the S&P 500 and **61 are not** (ADRs and others: ASML, TSM, NVO, SAP, SHOP, BABA, MSTR, …). Under the rule above they leave the category lists but stay searchable, refreshed and valued (D10, decided 2026-12-05). Today's BIST list has 119 symbols, so about 19 leave the BIST 100 list the same way.

---

## 5. Production database blockers (open)

Status after the decisions of 2026-11-11 (Fly.io, empty database — DEPLOYMENT.md):

| # | Status |
|---|--------|
| P1 | Closed once §4.2 is merged (`create_all` limited to SQLite) |
| P2 | **Resolved** — production starts empty on Fly; the release command runs `alembic upgrade head` and a failure aborts the deploy. `start.sh` fixed in `5afdb26` |
| P3 | Closed once §4.2 is merged |
| P4 | Migrations verified on PostgreSQL 16 (DEPLOYMENT §8). API tests on Postgres still blocked by test fixtures (REQ-9) |
| P5 | Open — ORM-level append-only guard only |
| P6 | Seed CLI exists on `agent/backend` `6170686` and runs in the release command; verified at Step 2 |
| P7 | Reduced — data is disposable; take a volume snapshot before risky migrations |

The original analysis follows.

None of these is resolved. Until they are, neither migration may run against production, and `agent/backend` must not reach `main`. `main` is what Railway deploys.

| # | Blocker | Why it matters | Needs |
|---|---------|----------------|-------|
| P1 | **`init_db()` runs `Base.metadata.create_all` on every start** (§1) | Merging `agent/backend` and deploying **creates `instruments`, `portfolios` and `transactions` in production immediately**, through `create_all` and not Alembic, whatever was approved. `alembic_version` would then not match the tables | A decision on how new tables reach production: either `create_all` stops creating new tables, or the user explicitly accepts it. Agent 2 change after Agent 1 sign-off |
| P2 | Production Alembic state unknown (§2.1, D8) | `start.sh` runs `alembic upgrade head \|\| echo …`, so a failure is **swallowed** and the app starts anyway. Reproduced on SQLite: on a database built by `create_all`, `upgrade head` fails at `8c15c00878ff` with "table users already exists" | D8: read-only inspection of `alembic_version` and the table list, then M0 (stamp or baseline) |
| P3 | Migration chain does not cover the whole model | `alembic check` on a fully migrated database reports 8 differences: `stock_data`, `turkish_gold`, `exchange_rates`, `ai_insights` and their indexes, plus `ix_auth_tokens_user_id`, exist only through `create_all`. A database built only from migrations lacks them | M0 baseline revision |
| P4 | Never run on PostgreSQL | Untested: partial unique index; `SELECT … FOR UPDATE` in `load_writable`; BigInteger self-FK; CHECK constraints; `server_default true` and `now()`; NUMERIC round-trip through asyncpg; `IntegrityError` → `409` mapping with asyncpg's error types | Run the full `backend/tests` suite and upgrade/downgrade against a disposable Postgres matching the production major version |
| P5 | No data-level append-only guard | ORM listeners do not stop bulk statements or manual SQL | Decide: a Postgres trigger rejecting UPDATE/DELETE on `transactions`, or accept ORM-level only |
| P6 | Instruments not seeded | The ledger is unusable without rows (REQ-7) | Seeding path chosen and run, idempotently |
| P7 | No backup or rollback rehearsal | First schema change to a live financial database | Snapshot before migrating; downgrade rehearsed on a copy |

The user has **not** approved either migration for production. Agent 1 does not approve them either.
