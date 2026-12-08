# Coordination, Git Workflow and Integration Process

Last updated: 2026-11-11 by Agent 1.

Everything in this document is **PROPOSED** process, except §1 which records the verified starting state.

---

## 1. Starting state (VERIFIED)

- Remote: `origin` on GitHub. Local branch `main` at `66ddcab`. One other remote branch, `origin/update_worker_name_to_wolfeeanalytics`.
- One worktree only (the repository root). No agent worktrees exist yet.
- `CLAUDE.md` and `docs/` are **untracked** — they are not committed, so a fresh worktree will not contain them until they are.
- No CI configuration exists (no `.github/`). Nothing runs tests automatically.
- `railway.json` deployed with `cd backend && bash start.sh`. (Deleted on `integration` 2026-11-16 together with `wrangler.jsonc`: Railway is gone and Cloudflare is being disconnected; production moves to Fly.io.)

---

## 2. Branch strategy

```
main            production. Only the user merges here.
└── integration shared staging branch, created from main. Agent 1 curates it.
    ├── agent1/<topic>
    ├── agent2/<topic>
    ├── agent3/<topic>
    └── agent4/<topic>
```

- Each agent works in its own git worktree, for example `../wolfee-agent2`, on a branch named `agent<N>/<short-topic>`.
- Branches are short-lived and cut from the current `integration`.
- Agents open pull requests into `integration`, never into `main`.
- Agent 1 reviews and merges into `integration`. The user merges `integration` into `main`.
- No force-push to `integration` or `main`. Rebase your own branch onto `integration` before opening a PR.

First step once this plan is approved: commit `CLAUDE.md` and `docs/` on a branch, create `integration`, then create the worktrees.

---

## 3. Commit and PR rules

- Conventional commits: `feat|fix|refactor|docs|test|chore|perf|ci(scope): description`.
- One concern per PR. A PR touches only files its author owns (TEAM_STRUCTURE §2–3).
- A PR that needs a file owned by someone else is split: the owner makes that part.
- Never commit another agent's uncommitted work, `wolfee.db`, `.env`, exports, or secrets.
- PR description states: what changed, which contract sections it implements, test evidence (command and result), and anything not verified.

---

## 4. Definition of done

A change is done when all of these hold:

1. Tests for the new behaviour exist and pass, and the pre-existing suite still passes.
2. Financial results are reproduced by a test with hand-checked expected values.
3. Every user-owned resource is filtered by the authenticated `user_id`, with a test proving user A cannot read or change user B's data.
4. Input is validated by a schema at the boundary.
5. No fabricated or estimated value is returned as if it were market data (CLAUDE.md "Financial Integrity").
6. The relevant contract and `IMPLEMENTATION_STATUS.md` are updated in the same PR, or a request to Agent 1 is filed.
7. Code review and, for auth, input handling, queries or external calls, security review have been run.

---

## 5. Requesting a change outside your ownership

Add an entry to §9 of this document (through Agent 1) with:

```
ID:        REQ-<n>
From:      Agent <N>
To:        Agent <M>
Needs:     the exact change (endpoint, field, column, function signature, dependency)
Why:       what it unblocks
Blocking:  yes/no
Status:    open | accepted | done | rejected
```

Agent 1 answers contract questions and updates the contract first; implementation follows the contract, never the other way round.

---

## 6. Contract change process

1. Proposer describes the change and whether it is additive or breaking.
2. Agent 1 updates `API_CONTRACT.md` or `DATABASE_CONTRACT.md`, marks the item PROPOSED, and names the affected agents.
3. Additive changes proceed after Agent 1 approval. Breaking changes and any destructive database change wait for the user.
4. Order of work for a new endpoint: contract → Agent 3 pure function (if maths is involved) → Agent 2 schema, service, route → Agent 4 UI.
5. When implemented and merged, the item is re-labelled VERIFIED with the commit that introduced it.

Existing response shapes listed in API_CONTRACT §2 are frozen: fields may be added, never renamed or removed, without step 3.

---

## 7. Database change process

- Schema changes ship only as Alembic migrations written by Agent 2.
- Migrations are additive by default: new tables, new nullable columns, new indexes.
- Not allowed without explicit user approval: dropping or renaming tables or columns, narrowing types, deleting or rewriting rows, changing the meaning of an existing column.
- Every migration has a working `downgrade` and is run against a copy of real data before merge.
- **Blocker before the first new migration:** the Alembic state of the production database is unknown (DATABASE_CONTRACT §2.1). It must be inspected, read-only, before anything is migrated.

---

## 8. Integration cadence

- Agent 1 keeps `integration` green: after each merge, run the backend suite and a manual smoke test of the existing dashboard (market grid, stock modal with chart, watchlist add/remove, export, login/logout).
- "Preserve existing functionality" is checked against the smoke list in IMPLEMENTATION_STATUS §8 on every integration.
- Agents rebase on `integration` at the start of each work session.
- `IMPLEMENTATION_STATUS.md` is the single status board. Each agent reports status changes to Agent 1, who edits the file.

---

## 9. Open requests and decisions log

### Decisions waiting on the user

| ID | Decision | Detail in |
|----|----------|-----------|
| D1 | ~~Approve the proposed architecture, ownership and branch strategy~~ — **APPROVED by the user on 2026-11-11** (architecture and shared contracts). D2–D9 remain open | this document, TEAM_STRUCTURE |
| D2 | ~~Cost-basis method for realised P/L~~ — **DECIDED 2026-11-11: default weighted average; FIFO stays available as a request parameter** | DATABASE_CONTRACT §3.6, API_CONTRACT §5.2 |
| D3 | ~~Portfolio base currency and FX source~~ — **DECIDED 2026-11-11: base currency TRY; FX from the existing `exchange_rates` source; a foreign position without a rate is marked `missing_fx_rate` and the rest is still totalled** | DATABASE_CONTRACT §3.6, API_CONTRACT §5.2 |
| D4 | ~~Estimated RSI / MA20 / day range shown as real values~~ — **DECIDED 2026-11-12 (option 1): they return `null` ("not available") until computed from real price history with `quant.indicators` (volatility too, added the same day); buy/favourable labels that depend on them get the same treatment. Real history comes from the same source `/api/chart` already uses** — REQ-24, REQ-26, REQ-27 | IMPLEMENTATION_STATUS §5 (R1) |
| D5 | ~~Wording and guardrails of AI output~~ — **DECIDED 2026-11-12 (option 1): `/api/insight` and `/api/ai/analyze` move onto the guarded AI layer: computed facts in, descriptive output only, guardrail check, disclaimer, template fallback. No buy recommendations** — REQ-25, REQ-27 | IMPLEMENTATION_STATUS §5 (R2), API_CONTRACT §5.4.1 |
| D6 | Frontend direction: keep vanilla JS, or introduce a build step and TypeScript | IMPLEMENTATION_STATUS §6 |
| D7 | Location of the "Trader Skill" referenced in CLAUDE.md — not found in the repository or in the local skills directory | IMPLEMENTATION_STATUS §6 |
| D8 | ~~Inspect the production database~~ — **RESOLVED 2026-11-11: production moves to Fly.io and starts with an empty database; Railway data is disposable; no export or baseline stamp** | DEPLOYMENT.md |
| D9 | Whether `/api/refresh` and `/api/export/{period}` should require authentication | IMPLEMENTATION_STATUS §5 (R5) |
| D5r | ~~AI views on instruments~~ — **DECIDED by the user 2026-12-05 (D5 revised):** the AI may give a view only through four named methods from questflowai/investorskills (MIT): darvas-box, turtle-trading, seykota-systematic-trend, minervini-vcp. Code computes facts and the stance; the model never invents numbers; every reason cites a computed fact; no personal position sizing; no guaranteed-return wording; disclaimer and provenance stay. Value and fundamental lenses stay out until a fundamentals source exists — REQ-44, REQ-46, REQ-47 | API_CONTRACT §8.2–§8.3, backend/ai/skills/PROVENANCE.md |
| D10 | ~~Symbols outside the new index lists~~ — **DECIDED by the user 2026-12-05:** Agent 1's default with one change. The 61 current US symbols outside the S&P 500 and the ~19 BIST symbols outside the BIST 100 become inactive: hidden from the category lists, still refreshed and valued for watchlists and portfolios, **and findable through market search (`GET /api/v1/market?q=`) across all categories**, so a user can still find and add e.g. ASML or TSM. Results carry `listed: false` — REQ-42, REQ-43, REQ-44, REQ-47 | API_CONTRACT §8.1, DATABASE_CONTRACT §4.6 |
| D11 | ~~Agent 3's points at `515ba2b`~~ — **DECIDED by the user 2026-12-06:** (1) Yahoo stays one request per symbol; no undocumented Yahoo batch endpoints; load is controlled by refreshing each market only in its trading hours plus one close-of-day refresh: S&P 500 every 15 min, BIST every 10 min, commodities every 15 min, crypto every 5 min via Binance; watch the logs for 429 after deploy. (2) Turtle on gold is permanently not available (closes only); the response says "Not available for this asset: needs daily highs and lows"; channels are never built from closes. (3) `volume_ratio_50` divides by the average of the 50 sessions before the latest day. (4) Agent 3's extra fact ids, units, `pullback_depths_60_N` and the insufficient-data body are contract. (5) No per-price source label in the UI; `source` stays in API responses for debugging; the UI shows freshness and one general line in the footer and account sheet: "Prices come from third-party public sources and may be delayed. Not investment advice." Bigpara/Hürriyet terms are unconfirmed: acceptable for the private app, revisit (licensed gold source or permission) before any public launch. (6) Every agent uses its own test database names | DEPLOYMENT §12.3–12.4, API_CONTRACT §8.1, §8.2.1, §8.3, TESTING §2.1, REQ-43, REQ-46, REQ-47, REQ-48 |
| D11r | ~~Revisions after Agent 2's and Agent 3's work~~ — **DECIDED by the user 2026-12-07:** (a) refresh schedule replaces D11 (1): during trading hours held/watched symbols every 15 min, full S&P 500 every 60 min, full BIST 100 every 30 min, commodities every 30 min, unlisted symbols hourly, crypto every 5 min via Binance, one close-of-day refresh per market; ≈ 7,000 Yahoo requests per weekday (built by Agent 2). (b) the Fly app machine must not sleep: `min_machines_running = 1`, about $3–4/month extra; `REFRESH_INTERVAL_MINUTES` removed from `fly.toml`. (c) lens cache key `lens:seykota` for seykota-systematic-trend (`insight_type` is String(20)); no column change. (d) `ai/facts.py` accepting only 3-letter currency codes is acceptable for now (crypto is excluded from the market insight); low-priority REQ-49. (e) BIST 100 list: the user's 101-code list from a public page (the official Borsa İstanbul download was not available); Agent 2 loads it with the diff script, the user reviews the diff before anything is written | DEPLOYMENT §9, §12.3, §12.5; `fly.toml`; API_CONTRACT §8.2 rule 7; DATABASE_CONTRACT §2 `ai_insights`, §4.6; REQ-49, REQ-50 |
| D12 | ~~Agent 2's REQ-47 gaps at `cf16b2c`~~ — **DECIDED by the user 2026-12-07:** API_CONTRACT §8.5 approved as written by Agent 2. Watchlist support for crypto and gold, and the stored-quote lookup for symbols whose provider symbol differs (BRK.B → BRK-B) in the watchlist, are deferred to the next release. Until then the UI hides the watchlist button for crypto and gold instruments; "Add to portfolio" works for every category — REQ-51, REQ-52, REQ-53 | API_CONTRACT §8.5 |
| R1 | **Release 2026-12-07 (market categories)** — `main` fast-forwarded to `integration` by Agent 1; not pushed. Contents: REQ-42 to REQ-48, REQ-50, REQ-53 (first part), API_CONTRACT §8.1–§8.5, migration `f5b1d9a3c742`. The user approved the UI (Agent 4's screenshots, 2026-12-07). Deploy runbook: DEPLOYMENT §10.4 | DEPLOYMENT §10.4, TESTING §5 |
| R1.1 | **Hotfix 2026-12-07 (frontend v16.8, page caching)** — `main` fast-forwarded to `integration` by Agent 1; not pushed. Contents: `agent/frontend` `4ac4a3d` (version-stamped module imports and the module-graph test, fixing the live `MARKET_EXCHANGES` SyntaxError; share card grid for BIST 100 and S&P 500; markets panel from a top-bar menu button, left sidebar removed, mobile panel below the top bar; Portfolio and Watchlist for signed-in users only; market insight collapsed by default; "no price history yet" chart states) and `Cache-Control: no-cache, must-revalidate` on every HTML page (Agent 4's suggestion, made by Agent 1). **No migration** (head stays `f5b1d9a3c742`). Deploy notes: DEPLOYMENT §10.5 | DEPLOYMENT §10.5, TESTING §5 |
| R1.2 | **Hotfix 2026-12-08 (AI model path)** — `main` fast-forwarded to `integration` by Agent 1; not pushed. Production with `GEMINI_API_KEY`: a lens request waited about 7 minutes (SDK default retry up to 600 s, then `504 Deadline Exceeded`), the model chain then walked every listed model into the free-tier daily quota (20 requests per model), and the template served was cached for the day. Fix by Agent 1 as a small hotfix in Agent 3's `ai_service.py` and Agent 2's `services/lens_service.py`: one model from `GEMINI_MODEL`, one 20 s attempt without SDK retry, a pause after failures (quota 15 min, config 60 min, transient 60 s), failed-model templates not cached; `tests/api/test_model_failures.py` (fake Gemini client). No migration. Follow-ups: REQ-56 (Agent 4), REQ-57 (Agent 3) | DEPLOYMENT §10.6, TESTING §5 |

Decision status after the first branch review (2026-11-11). Every one of D2–D9 is still open:

| ID | Blocks merge of first branches? | Blocks next work? |
|----|--------------------------------|-------------------|
| D2 | Decided — REQ-13 | — |
| D3 | Decided — REQ-14, REQ-15 | — |
| D4 | Decided 2026-11-12 — REQ-24 (Agent 3), REQ-26 (Agent 2), REQ-27 (Agent 4) | Until done, cards still show the legacy proxies |
| D5 | Decided 2026-11-12 — REQ-25 (Agent 3), REQ-27 (Agent 4) | Until done, legacy `/api/ai/analyze` and `/api/insight` still use adviser wording |
| D6 | No — Agent 4 stayed with vanilla JS and added a `node --test` runner without dependencies | Yes: before building portfolio screens |
| D7 | No | Only Phase 5 |
| D8 | Resolved (empty Fly database) | — |
| D9 | No | Security hardening; unchanged by these branches |

Also approved by the user on 2026-11-11 (Agent 2's choices on `agent/backend` `6170686`):

- Quote freshness labels: every cached quote is `delayed` at best, and `stale` when older than one hour (`quote_service.QUOTE_DELAYED_MAX_AGE`). Nothing is labelled real-time.
- A cap of 10,000 transactions per portfolio (`ledger_adapter.MAX_TRANSACTIONS_PER_PORTFOLIO`); the next write is refused with a clear message.
- Summing realised P/L per currency and into the base currency stays in Agent 2's `analytics_service` **temporarily**; it moves to Agent 3's `quant` functions (REQ-17).

Also decided by the user on 2026-11-12:

- Portfolio base currency: the database keeps accepting other codes (`portfolios.base_currency` is `CHAR(3)` with no CHECK limiting it to TRY); the API enforces TRY only (`schemas.portfolio.SUPPORTED_BASE_CURRENCIES`). No migration is needed to add or remove a currency later.

Decided by the user on 2026-11-14 (Step 3c):

- **Volatility bands:** `LOW` < 25 %, `MEDIUM` 25 % to < 50 %, `HIGH` ≥ 50 % of annualised 20-day volatility; `null` without history (`quant.signals.classify_volatility`).
- **`open` / `previous_close`:** `null` when the provider does not supply them; never derived from each other or from the day's change (REQ-30 for the cache).
- **Descriptive labels (extends D5):** Agent 3's label table (API_CONTRACT §2.2 "Card labels") with a **2 %** "near the 20-day average" threshold; "Up today" / "Down today" instead of "Bullish" / "Bearish"; every timestamp shown in the viewer's local time zone; a price of 0 is "not available".
- **`ai_insights` provenance:** a migration by Agent 2 adds `generated_by`, `generated_at`, `inputs_as_of`, `is_fallback`; old rows (no provenance) are ignored (DATABASE_CONTRACT §4.4, REQ-28).
- **History client** stays in Agent 2's `services/daily_bars.py` (DATABASE_CONTRACT §4.3).
- Agent 2's `bb00a11` (seven `StockData` Python-side defaults removed) is **pre-approved by Agent 1**. It was rebased into `agent/backend` and merged in Step 3b.

Decided by the user on 2026-11-15 (Step 3b):

- **`agent/backend` merged alone:** reviewed and merged at `13b8c61` into `integration` (`a63f25d`).
- **`agent/frontend` waits:** it is not merged in this step. Agent 4 does a UI redesign first; REQ-29 belongs in that work. Until then `integration` serves the frontend from `f0b9fc9` (`ceecbda`, assets `v=15.4`). It is compatible with the merged backend: it reads `insight` / `analysis` plus the provenance fields, which the routes now return.

Decided by the user on 2026-11-15 (Step 3d):

- **`agent/quant-ai` merged at `631dc76`** into `integration` (`836c3a3`): legacy estimate mode and `estimated_fields` removed from `analysis.analyze_stock`; `change_pct` is null without a previous close; chart bars no longer repeat the close for a missing open/high/low; a "still loading" market fact.
- **Known watchlist crash accepted on `integration`:** `integration` is local-only, so the `round(None)` in `watchlist_routes.py:167` may stay until Agent 2's fix (REQ-31 a) lands next. It must be fixed before anything is deployed.
- **Portfolio page** for Agent 4 after the redesign (REQ-32).

Decided by the user on 2026-11-15 (Step 4, final integration):

- **`agent/backend` `98ee277` merged** (`fe6d8c6`): REQ-31 (a)–(f) done, so the watchlist crash accepted in Step 3d is gone.
- **`agent/frontend` `a75332b` merged** (`10318c3`): the UI redesign, approved by the user from screenshots; REQ-29 included; assets `v=16.0`; IBM Plex fonts self-hosted under the SIL OFL (licence files in `frontend/fonts/`).
- **Agent 2's "▲ 0.00%" report** (`portfolio.js:342–419`, `ui.js:177–218`, pre-redesign) re-checked on `10318c3`: no longer true. `changeHTML` → `WolfeeFields.formatChange` returns "Not available" for a null change, with no arrow and no colour, on cards, gold, exchange rates, the watchlist pills and the biggest mover; the summary average uses the same rule. Nothing logged for Agent 4.
- REQ-32 (Portfolio page) is now unblocked: the redesign is done.
- **Final verification on `10318c3`** (TESTING.md §5): backend 598, frontend 41/41, PG16 API 191, migrations base→head→base→head clean, `alembic check` clean, seed 361/0, browser smoke test of every page at 1440 px and 390 px passed. Deployment readiness: DEPLOYMENT.md §2.1 (must-settle items D1–D5). New REQ-33 (Agent 2), REQ-34 (Agent 4), REQ-35 (Agent 3).

Decided by the user on 2026-11-16 (deployment readiness, DEPLOYMENT §2.1):

- **D1 — no CAPTCHA; invite code instead.** Registration requires an invite code checked against the new secret `REGISTRATION_INVITE_CODE`. `CAPTCHA_SECRET_KEY` (and the other CAPTCHA settings) are removed from the plan. Backend: Agent 2 (REQ-36). Form: Agent 4 (REQ-37). REQ-34 (b) is replaced by REQ-37.
- **D2 — `REQUIRE_EMAIL_VERIFICATION=false` for launch** (set in `fly.toml`). Password reset stays unavailable until an e-mail provider is added. Without a provider the backend must not create or log reset / verification links (REQ-36 c); the UI hides those actions (REQ-37 b).
- **D3 — check `show timezone` right after creating the Fly database and set it to UTC** if it is not. REQ-33 (a) stays open as the permanent fix.
- **D4 — check the app name at deploy time** (`fly apps create`); change `fly.toml` `app`, `APP_BASE_URL` and `CORS_ORIGINS` together if needed.
- **Old deploy configs deleted:** `railway.json` and `wrangler.jsonc` (Railway is gone; Cloudflare is being disconnected). Nothing deploys from them.
- **Deploy is blocked** until REQ-36 and REQ-37 are merged and verified. Agent 1 waits for Agents 2, 3 and 4.

Merged on 2026-11-16 (user instruction, order quant-ai → backend → frontend):

- `agent/quant-ai` `f8bef1d` → `6fbb26d` (REQ-35); `agent/backend` `cf440a2` → `7bf4d6b` (REQ-36, REQ-33); `agent/frontend` `ee33aee` → `dd08370` (REQ-32, REQ-34, REQ-37; assets v=16.2). REQ-32 to REQ-37 are DONE.
- Final verification and the deploy sequence: TESTING.md §5, DEPLOYMENT.md §2.1 and §10. New: REQ-38 (Agent 2, drop the DISCLAIMER import fallback), REQ-39 (Agent 2, client IP from `Fly-Client-IP`, DEPLOYMENT §2.1 D6), REQ-40 (Agent 4, stale CAPTCHA comment).
- 2026-11-16: deploys move to GitHub Actions on push to `main` (user). Merged `agent/backend` `c238476` → `c9aff26` (REQ-38, REQ-39) and `agent/frontend` `0475bc8` → `3a75e0a` (REQ-40). Dockerfile without `--proxy-headers` / `--forwarded-allow-ips=*` (`037077d`), `.github/workflows/deploy.yml` (`d90f9d9`), `.gitignore` hardened (`2762671`). New REQ-41 (Agent 2, low).
- 2026-12-07: release R1. `agent/frontend` `a71970a` (REQ-47, REQ-53 first part, sheet wiring) reviewed and merged into `integration` with `--no-ff` (`b819423`); `origin/main` `d2e66e3` (LICENSE, added on GitHub) merged (`b4d9875`) so `main` fast-forwards. Full verification, a production-shaped release rehearsal and a browser smoke test at 1440 and 390 px passed (TESTING §5). REQ-47 done; REQ-53 first part done. New: REQ-54 (Agent 4, low: USDT/TRY ticker sheet), REQ-55 (Agent 2, low: WBD has no Yahoo quote).
- 2026-12-07: hotfix R1.1. `agent/frontend` `4ac4a3d` (v16.8) reviewed and merged into `integration` with `--no-ff` (`2d01ec3`); every HTML page now served with `Cache-Control: no-cache, must-revalidate`, with tests (`2639f9e`). WSL: backend 1026 passed, frontend 124/124 (module-graph test included), PG16 API 284; no migration; browser smoke signed out and signed in at 390 and 1440 px passed (TESTING §5).
- 2026-12-08: hotfix R1.2 (AI model path). Diagnosed from `fly logs` (read-only): 504 after ~7 min on a lens call, then 429 free-tier quota (20 per day for gemini-3.6-flash); every failure already returned the template with 200, but only after the wait, and the template was cached for the day. Fixed in `6e16776` (Agent 1 hotfix in `ai_service.py` and `services/lens_service.py`, tests with a fake Gemini client). WSL: backend 1059 passed, frontend 124/124, PG16 API 317. New: REQ-56 (Agent 4: client timeout and lens request reuse), REQ-57 (Agent 3: move to `google-genai`). The free tier allows 20 model calls per day; more needs a paid Gemini plan (user's decision).
- 2026-12-07: `agent/backend` `cf16b2c` (REQ-47 backend gaps: category-aware `/api/chart`, `/api/history`, `/api/analyze`, `/api/live-price`, `/api/ai/analyze` via the instruments table; as_of + freshness on exchange rates, watchlist and opportunities) reviewed and merged into `integration` with `--no-ff` (`5bbcfff`). D12: API_CONTRACT §8.5 approved; watchlist crypto/gold and the BRK.B watchlist lookup deferred to the next release (REQ-51, REQ-52 for Agent 2; REQ-53 for Agent 4).
- 2026-12-07: `agent/backend` `2043b71` (REQ-42 to REQ-45, REQ-50) reviewed and merged into `integration` with `--no-ff` (`a473980`). The user accepted the new Yahoo budget of ≈ 7,290 requests per weekday (101 listed + 50 unlisted BIST codes); schedule unchanged; DEPLOYMENT §12.3 updated. REQ-47 confirmed ready for Agent 4 with the build list in its entry.
- 2026-12-07: D11r decided by the user. `agent/quant-ai` `521d69a` (USDT codes in quant, contract symbol format in lens responses, REQ-48) reviewed and merged into `integration` with `--no-ff`. DEPLOYMENT §12.3 rewritten (≈ 7,000 Yahoo requests per weekday), §12.5 and `fly.toml`: machine always on; lens key `lens:seykota` recorded; BIST 100 list source recorded (DATABASE_CONTRACT §4.6). REQ-48 done; REQ-49 (Agent 3) and REQ-50 (Agent 2) opened.
- 2026-12-06: D11 decided by the user (Agent 3's points at `515ba2b`). `agent/quant-ai` `515ba2b` reviewed and merged into `integration` with `--no-ff` so Agent 2 builds on it. DEPLOYMENT §12.3 rewritten with per-market schedules and real request counts (~25,000 Yahoo requests per weekday); API_CONTRACT §8.1/§8.2.1/§8.3 and TESTING §2.1 updated; REQ-43, REQ-46, REQ-47 amended; REQ-48 opened for Agent 3.
- 2026-12-05: D10 decided by the user: non-index symbols hidden from category lists, still refreshed and valued, and findable through market search across all categories (`listed: false`). API_CONTRACT §8.1, DATABASE_CONTRACT §4.6, DEPLOYMENT §12, REQ-42/43/44/47 amended.
- 2026-12-05: market categories (gold_tr, commodity, bist100, sp500, crypto) and investor lenses planned (user). Vendored four investorskills folders at `2844d78` (`9ec3f3c`, review `c64b7e5`); DATABASE_CONTRACT §4.5 migration **approved for Agent 2**, §4.6 universe lists; API_CONTRACT §8; DEPLOYMENT §12 capacity. New REQ-42…REQ-47. Nothing pushed.
- 2026-11-16 (live incident, user-approved): the Fly app is `wolfee-analytic` (not `wolfee-analytics`); renamed in fly.toml, the workflow and docs. `POST /api/auth/register` returned 500: `backend/database.py` (Agent 2's file) forced asyncpg `ssl="require"` whenever the URL had any `sslmode`, and Fly's `sslmode=disable` URL then reset the TLS handshake; fixed by Agent 1 to pass the URL's own sslmode (tests in `backend/tests/test_database_ssl.py`). Also the database had no tables: it was attached after the first deploy, so the release command had run without it. Agent 2: please review the change in `database.py` and `alembic/env.py`.

Branch naming in practice is `agent/backend`, `agent/quant-ai` and `agent/frontend`, cut from `main` with no `integration` branch yet. §2 is updated when the user decides whether `integration` is still wanted.

### Requests between agents

REQ-1 to REQ-5 were raised in the agents' own reports. Agent 1 has not seen them, so they are not copied here. They will be added when relayed.

```
ID:        REQ-6
From:      Agent 4
To:        Agent 1
Needs:     remove the stale "legacy api.js" references from the docs. api.js, mock-data.js
           and yahoo-client.js are deleted on agent/frontend.
Why:       docs would describe callers that no longer exist
Blocking:  no
Status:    done in docs (API_CONTRACT §2.4, IMPLEMENTATION_STATUS §1.6). The /opportunities and
           /insight aliases stay — removing an endpoint is a contract change needing approval.

ID:        REQ-7
From:      Agent 1
To:        Agent 2 (call site), Agent 3 (seed already provided: quant.symbols.instrument_seed)
Needs:     a single, idempotent way to run sync_instruments(db, instrument_seed()) — e.g. a CLI
           command or start-up step after migrations — plus a test that a BUY of THYAO succeeds
           on a freshly migrated database
Why:       instruments is empty after migration, so every instrument transaction returns 422
Blocking:  yes, for the ledger being usable
Status:    DONE 2026-11-15 — `python -m services.instrument_service` (3b9dcfe), merged at a63f25d.
           Verified by Agent 1 on PG 16.16 after `alembic upgrade head`: run 1 "361 inserted",
           run 2 "0 inserted, 0 updated" (idempotent). Tests: test_fresh_database.py
           (BUY of THYAO succeeds after sync, rejected before). fly.toml release_command now works

ID:        REQ-8
From:      Agent 1
To:        Agent 2
Needs:     new tables must not appear in production through init_db() create_all before the
           migration path is approved (DATABASE_CONTRACT §5 P1). Proposal for Agent 1 review.
Why:       merging agent/backend would otherwise create tables in production on the next deploy
Blocking:  yes, for merging agent/backend to main
Status:    CLOSED — superseded by REQ-16 (done 2026-11-15)

ID:        REQ-9
From:      Agent 1
To:        Agent 2
Needs:     run backend/tests and alembic upgrade/downgrade against a disposable PostgreSQL;
           report results (DATABASE_CONTRACT §5 P4)
Why:       every test so far ran on SQLite
Blocking:  yes, for production; no, for integration
Status:    DONE 2026-11-15 — opt-in WOLFEE_TEST_POSTGRES_URL run (7677dec), merged at a63f25d.
           On integration @ a63f25d, PG 16.16: 187 API tests passed; migration chain clean
           (TESTING.md §5)

ID:        REQ-10
From:      Agent 1
To:        Agent 2
Needs:     replace workers._enrich_stock_data (and main.py's import of it) with
           quant.signals.enrich_quote, in one dedicated PR, with a characterization test
           (TEAM_STRUCTURE H1)
Why:       there are still two copies of the enrichment logic
Blocking:  no
Status:    DONE 2026-11-15 — 7fa5856: workers enrich with quant.signals.enrich_quote and stored
           daily closes; _enrich_stock_data removed (main.py's import too); tests in
           test_card_enrichment.py. Merged at a63f25d

ID:        REQ-11
From:      Agent 1
To:        Agents 2, 3 and 4
Needs:     make backend tests independent of the working directory. Run from backend/, three
           tests in test_performance_and_sources.py fail on main too, because they patch
           "backend.data_sources…"; run from the repo root, all pass. Agree one command:
           `python -m pytest backend/tests` from the repository root.
Why:       explains Agent 2's "3 pre-existing failures"
Blocking:  no
Status:    open (test file owner: Agent 2). Re-checked 2026-11-15 on integration @ a63f25d in
           WSL: from the repo root 564 passed; from backend/ the same 3 tests in
           test_performance_and_sources.py fail (ModuleNotFoundError: No module named 'backend').
           Not a regression; the official command (TESTING.md §2) runs from the root

ID:        REQ-12
From:      Agent 1
To:        Agent 2
Needs:     backend/alembic/env.py must name the psycopg2 driver ("postgresql+psycopg2://");
           SQLAlchemy 2.1 maps a bare "postgresql://" to psycopg 3, which is not installed
Why:       every Postgres migration failed (DEPLOYMENT §2 F1)
Blocking:  yes, for any Postgres deploy
Status:    CLOSED 2026-11-11 — fixed by Agent 2 on agent/backend in 6170686. Not duplicated on
           integration; it arrives with the agent/backend merge (Step 2).
```

```
ID:        REQ-13
From:      Agent 1 (decision D2)
To:        Agent 2
Needs:     analytics_service.DEFAULT_COST_BASIS_METHOD = WEIGHTED_AVERAGE (currently FIFO);
           responses keep reporting cost_basis_method; tests updated
Why:       D2
Blocking:  yes, for the holdings/performance defaults
Status:    DONE 2026-11-15 — reviewed and merged at a63f25d (rebased as 2e8f964)

ID:        REQ-14
From:      Agent 1 (decision D3)
To:        Agent 3
Needs:     quant.valuation.value_positions: when some positions cannot be valued, still return
           total_market_value / total_cost_basis / total_unrealized_pnl summed over the valued
           positions, with is_complete=false and unvalued_symbols listing the rest; weights are
           computed against that partial total. No estimate for the missing positions.
           Update API_CONTRACT §6.1 note and tests.
Why:       D3 — "mark missing_fx_rate but still total the rest"
Blocking:  yes, for foreign positions in holdings
Status:    DONE 2026-11-12 — agent/quant-ai 8d2b13c (plus convert_amounts), reviewed and merged
           into integration at d489b68. API_CONTRACT §5.2.1 / §6.1 updated.

ID:        REQ-15
From:      Agent 1 (decision D3)
To:        Agent 2 (Agent 3 for any conversion helper)
Needs:     supply FxRate values to value_positions from the exchange_rates table: pair "USD/TRY"
           etc. → FxRate(base=<foreign>, quote="TRY", rate=<selling, as Decimal from its string
           form>, as_of=updated_at, source="exchange_rates"). Missing or zero rate → no FxRate
           (position reports missing_fx_rate). Accept only TRY as portfolio base currency for
           now (remove USD from SUPPORTED_BASE_CURRENCIES; no data exists yet). Remove the
           "no automatic rates until D3" note from analytics_service.
Why:       D3
Blocking:  yes, for foreign positions in holdings
Status:    DONE 2026-11-15 — reviewed and merged at a63f25d (rebased as d7e7c6f); selling
           rate. Data source fixed by REQ-18 (de61ad8). The DB constraint that
           allows USD stays; the API enforces TRY only (user, 2026-11-12).
```

```
ID:        REQ-16
From:      Agent 1 (approved by the user 2026-11-11)
To:        Agent 2
Needs:     the migration in DATABASE_CONTRACT §4.2 (stock_data, turkish_gold, exchange_rates,
           ai_insights, ix_auth_tokens_user_id, uq_instruments_provider_symbol) and, in the same
           change, init_db() create_all limited to SQLite; evidence: upgrade/downgrade/upgrade and
           a clean `alembic check` on PostgreSQL 16 and SQLite
Why:       migrations become the only way tables are created in production; closes REQ-8
Blocking:  yes, before the first Fly deploy
Status:    DONE 2026-11-15 — merged at a63f25d (rebased as 2c36d99): migration c3f5a7e91d20,
           init_db creates nothing on Postgres. Evidence on PG 16.16 in TESTING.md §5
```

REQ-8 is superseded by REQ-16.

```
ID:        REQ-17
From:      Agent 1 (user decision 2026-11-11)
To:        Agent 3, then Agent 2
Needs:     a pure quant function that sums realised P/L per currency and into the base currency
           from RealizedLot values (None when any lot lacks a base figure); Agent 2 then replaces
           analytics_service._realized_by_currency / _realized_in_base with it. The response
           shape (API_CONTRACT §5.2.1) does not change.
Why:       all portfolio arithmetic belongs in quant; the service copy is temporary
Blocking:  no
Status:    Agent 3 half DONE 2026-11-12 — quant.positions.sum_realized / realized_summary in
           agent/quant-ai ba52666, merged into integration at d489b68. Agent 2 half DONE 2026-11-15:
           analytics_service uses quant.sum_realized (86e625d) and value_positions (63959bd),
           merged at a63f25d.
```

From Agent 4's browser smoke test (agent/frontend ad6cf21, merged into integration cc488f0, 2026-11-12):

```
ID:        REQ-18
From:      Agent 4 (smoke test), logged by Agent 1
To:        Agent 2
Priority:  HIGH
Needs:     /api/exchange-rates returned an empty list for the whole run. Find out why
           refresh_exchange_rates / data_sources.turkish_market.fetch_exchange_rates leave the
           exchange_rates table empty, fix it, and add a test with a recorded source response.
           If the source is unreachable, log it loudly; never fill in rates.
Why:       REQ-15 (TRY conversion from exchange_rates, decision D3) has no data without it
Blocking:  yes, blocks REQ-15
Status:    DONE 2026-11-15 — de61ad8 (writes lost to SQLite write-lock collisions; recorded TCMB
           fixture test), merged at a63f25d

ID:        REQ-19
From:      Agent 4 (smoke test), logged by Agent 1
To:        Agent 2 (Agent 3's quant.symbols.normalize_symbol is the reference)
Needs:     adding THYAO to the watchlist stores market "US" instead of BIST. Resolve the market
           with quant.symbols.normalize_symbol (or the instruments table) instead of the current
           guess, and add a test for THYAO, THYAO.IS, AAPL and GC=F
Why:       wrong market means wrong currency and quote lookups for BIST tickers
Blocking:  no
Status:    DONE 2026-11-15 — 64772cf (server resolves the market; client value is a hint),
           merged at a63f25d

ID:        REQ-20
From:      Agent 4 (smoke test), logged by Agent 1
To:        Agent 2 (worker scheduling); Agent 3 if the insight logic changes
Needs:     the daily AI insight is generated before the first data refresh finishes and says
           "0 stocks, +0.00%". Do not generate (or cache) an insight from an empty or partial
           stock_data set; generate after the first successful refresh, or return the
           "data not loaded yet" placeholder without storing it
Why:       the app presents an insight built on no data as if it were real
Blocking:  no
Status:    DONE 2026-11-15 — f6022a3 (services/insight_readiness: no insight until both markets
           are cached; the template is returned and not stored), merged at a63f25d

ID:        REQ-21
From:      Agent 4 (smoke test), logged by Agent 1
To:        Agent 2
Needs:     invalidate the watchlist summary cache for the user when a ticker is added or
           removed; test that the summary changes immediately after POST/DELETE
Why:       the summary card shows stale content after a watchlist change
Blocking:  no
Status:    DONE 2026-11-15 — b9ed2ca (summary is never browser-cached), merged at a63f25d

ID:        REQ-22
From:      Agent 4 (smoke test), logged by Agent 1
To:        Agent 4
Needs:     the market grid is empty on a fresh server start, before the first refresh finishes.
           Show a "loading market data" state and retry or poll until data arrives, rather than
           an empty grid. Coordinate with REQ-20 (backend side of the same start-up gap)
Why:       first visit after a deploy or a scale-to-zero wake looks broken
Blocking:  no
Status:    DONE 2026-11-12 — agent/frontend b5f8c6d (polling), merged at d3f30bf (status corrected
           2026-11-15)

ID:        REQ-23
From:      Agent 4 (smoke test), logged by Agent 1
To:        Agent 4
Needs:     frontend/js/chart.js:19 builds `${API_URL}/api/chart/${symbol}/${period}` without
           encoding. Wrap both in encodeURIComponent (API_CONTRACT §7)
Why:       symbols such as GC=F or a malformed symbol break or redirect the request
Blocking:  no
Status:    DONE 2026-11-12 — agent/frontend b5f8c6d, merged at d3f30bf (status corrected 2026-11-15)
```

REQ-7 (instrument seed): `python -m services.instrument_service` arrived with the `agent/backend` merge (`a63f25d`) and was verified on PG 16.16 (see REQ-7). `fly.toml`'s release_command can now run.

REQ-22 and REQ-23: done by Agent 4 in `agent/frontend` `b5f8c6d` (empty-grid polling, chart URL encoding, assets v=15.2), reviewed and merged into `integration` at `d3f30bf` on 2026-11-12.

From decisions D4 and D5 (user, 2026-11-12; API_CONTRACT §2.2 and §2.4):

```
ID:        REQ-24
From:      Agent 1 (decision D4)
To:        Agent 3
Needs:     quant side of D4. quant.signals.enrich_quote (and anything else producing rsi, ma_20,
           day range or the labels built on them) stops estimating: without real daily closes
           it returns None for rsi / ma_20 / day range and for every label that depends on them
           (is_buyable, is_favorable, signal prefix of prediction). When closes are supplied,
           compute rsi and ma_20 with quant.indicators (RSI 14 Wilder, SMA 20) and say so.
           Volatility gets the same treatment (user, 2026-11-12): null without real history,
           otherwise quant.indicators.annualized_volatility_pct from daily closes (state the
           window); the one-day change_pct proxy is removed.
           Agree with Agent 2 the input shape (e.g. a sequence of dated Decimal closes) before
           Agent 2 wires it in. Tests: no history -> all None; known closes -> known values.
Why:       D4 — never present an estimate as an indicator
Blocking:  no (blocks REQ-26 wiring and REQ-27 display)
Status:    DONE (Agent 3 side) 2026-11-14 — agent/quant-ai 7683167, 38e14d7, 724b2b2, merged into
           integration at da57548. Input shape: Sequence[quant.types.DailyClose]. Temporary
           legacy_estimates mode in analysis.analyze_stock (flagged in estimated_fields) until
           Agent 2's consumers accept null and history is wired (REQ-26, bb00a11)

ID:        REQ-25
From:      Agent 1 (decision D5)
To:        Agent 3 (ai/), with Agent 2 for the two route handlers
Needs:     move /api/insight (and /insight) and /api/ai/analyze/{symbol} onto the guarded layer:
           market/stock facts built by deterministic code (new fact builders in ai/facts.py),
           explain_* with find_violations, DISCLAIMER and template fallback; descriptive text
           only — no buy/sell recommendations, entry points, targets or predictions. Response
           keeps `insight` / `symbol`, `analysis` and adds generated_by, generated_at,
           inputs_as_of, is_fallback, disclaimer (API_CONTRACT §2.4); violations logged, never
           returned. Retire the adviser-wording prompts in ai_service. Coordinate with REQ-20
           (no insight from an empty data set).
Why:       D5 — the legacy prompts ask the model to act as a financial adviser
Blocking:  no
Status:    DONE (Agent 3 side) 2026-11-14 — fc9640a, def3511, merged at da57548:
           ai.insights.market_insight_response / stock_analysis_response; adviser prompts
           removed. Route wiring and the ai_insights provenance columns: Agent 2, REQ-28

ID:        REQ-26
From:      Agent 1 (decision D4)
To:        Agent 2
Needs:     fetch and cache daily price history for the market-card symbols from the same source
           /api/chart already uses, and feed it to the REQ-24 quant function so rsi / ma_20 /
           day range are real. Store or cache with as_of and source; respect the existing
           market-aware scheduling and rate limits; a symbol whose history fails stays null
           (never estimated). Storage: the price_history table, APPROVED by the user 2026-11-12
           (DATABASE_CONTRACT §4.3), one migration after c3f5a7e91d20, plus the model.
Why:       D4 — real indicators need real history; Fly stops idle machines, so an in-memory
           cache would refetch every instrument's history on each cold start
Blocking:  no
Status:    DONE 2026-11-15 — 2c6682b (price_history d7b2e6f4a913, daily-close job,
           services/daily_bars.py) and 7fa5856 (cards enriched from it, REQ-10); merged at
           a63f25d. Cards show indicators only after enough closes are stored

ID:        REQ-27
From:      Agent 1 (decisions D4 and D5)
To:        Agent 4
Needs:     (a) show "not available" (not 0, not a dash that reads as a value) wherever rsi,
           ma_20, day range or a dependent label is null: market cards, stock modal, watchlist,
           opportunities; no buy/favourable badge without its inputs.
           (b) render the new descriptive AI output for /api/insight and /api/ai/analyze through
           aiTextToHTML(), with the disclaimer always visible and a "template" note when
           is_fallback is true or generated_by is "template". Never show violations.
           Bump the asset version.
Why:       D4 and D5
Blocking:  no — the frontend can handle null now; the backend changes follow
Status:    DONE 2026-11-14 — agent/frontend 3aef977, ceecbda (market-fields.js, assets v=15.4),
           merged into integration at f0b9fc9. Follow-ups in REQ-29
```

Logged 2026-11-14 (Step 3c review):

```
ID:        REQ-28
From:      Agent 1 (user decisions 2026-11-14)
To:        Agent 2
Needs:     (a) the ai_insights migration of DATABASE_CONTRACT §4.4 (generated_by, generated_at,
           inputs_as_of, is_fallback; nullable, no backfill) plus the model;
           (b) wire /api/insight, /insight and /api/ai/analyze/{symbol} to
           ai.insights.market_insight_response / stock_analysis_response (call them through
           asyncio.to_thread), store new insight rows with all four provenance values, and never
           serve a row whose generated_by is NULL (regenerate instead);
           (c) tests: old row ignored, new row carries provenance, violations never in a response.
Why:       D5 — today the routes return text only, and /api/insight may serve pre-D5 adviser text
Blocking:  no
Status:    DONE 2026-11-15 — f972bb9: migration e4a8c2f6b1d3, services/ai_insight_service.py,
           routes wired via asyncio.to_thread; tests in test_insight_api.py. Merged at a63f25d

ID:        REQ-29
From:      Agent 1 (Step 3c review)
To:        Agent 4
Needs:     (a) show rsi / ma_20 / volatility as values only when indicators_as_of is a real date
           (as the AI layer already does). Today any non-null value is shown, so the cards still
           display the workers' single-day estimates, which carry neither estimated_fields nor
           indicators_as_of;
           (b) the opportunities "Oversold" badge uses rsi < 35; align it with the label table
           (rsi < 30) or drop it;
           (c) the "Uptrend" badge is driven by one day's change_pct > 2: reword it in the
           "Up today" style (e.g. "Up more than 2% today") or drop it.
           Bump the asset version.
Why:       D4 and the 2026-11-14 label decisions
Blocking:  no
Status:    DONE 2026-11-15 — 458ce2a (indicators shown only with indicators_as_of; badges use
           RSI < 30 and "Up more than 2% today"), part of the redesign a75332b (assets v=16.0).
           Merged at 10318c3

ID:        REQ-30
From:      Agent 1 (user decision 2026-11-14: open/previous_close null when not provided)
To:        Agent 2
Needs:     data_sources (global_market.py and the BIST source) return None instead of 0.0 for a
           missing open / previous_close; drop default=0 from StockData.open_price and
           previous_close (Python-side only, no DDL: the columns are nullable without a server
           default); readers accept None. Same shape as bb00a11.
Why:       analysis.analyze_stock already returns None, but the cache and the market cards still
           store and show 0
Blocking:  no
Status:    DONE 2026-11-15 — 5881616 (data_sources return None; no model default; tests in
           test_provider_open_close.py). Merged at a63f25d

ID:        REQ-31
From:      Agent 1 (review of agent/quant-ai 631dc76, merged at 836c3a3, 2026-11-15)
To:        Agent 2
Needs:     (a) HIGH — watchlist_routes.py:167 `round(live_data.get("change_pct", 0.0), 2)` raises
               TypeError when change_pct is None (no previous close). Accept None and return
               null; the summary (avg_change_pct, up/down/flat counts, biggest_mover) skips it.
           (b) services/ai_insight_service.market_placeholder: pass `loading=True` to
               market_insight_response while the cache is still filling, so the "still loading"
               fact is used instead of "no instrument has a price".
           (c) main.py:454-456, the direct Yahoo chart fallback still fills a missing
               open/high/low with the close. Use data_sources.provided.chart_row instead.
           (d) services/market_display.stock_card: stop sending `estimated_fields` (line 139)
               and keep a null change_pct null (line 126 `stock.change_pct or 0`); the export
               row (line 75) shows "Not available" for it, not 0.0 %.
           (e) Exchange rates and gold (turkish_market.py ~254, ~303, ~367): a missing previous
               change is None, not 0.0.
           (f) Delete backend/api_router.py: nothing imports it.
Why:       D4 / "never fabricate": since 836c3a3 change_pct and chart open/high/low can be null,
           and 0 would state a move that was not observed
Blocking:  (a) blocks deployment, not the local integration branch (user, 2026-11-15)
Status:    DONE 2026-11-15 — de7b239 (a), c924427 (b), 69d20d4 (c), 1e6e91e (d), d4eb20e (e),
           96f39e2 (f); agent/backend 98ee277, merged at fe6d8c6. Watchlist summary: a null
           change is listed but not counted up/down/flat or averaged; avg_change_pct is null
           when no change is known. TurkishGold / ExchangeRate change_pct lost their
           Python-side default only (no DDL; alembic check clean)

ID:        REQ-32
From:      Agent 1 (user, 2026-11-15)
To:        Agent 4
Needs:     after the UI redesign, a Portfolio page on /api/v1/portfolios (API_CONTRACT §5):
           create and select a portfolio; add and void transactions; holdings; performance;
           realised P/L in TRY. Show the partial-total state (`is_complete` false: "partial
           total — N positions not valued" with `unvalued_symbols` next to the totals, API
           §5.2.1) and the `missing_fx_rate` state (`unavailable_reason` on a position or
           amount: shown as "Not available", never estimated). Bump the asset version.
Why:       the ledger API is on integration since a63f25d and has no UI yet
Blocking:  no — starts after the redesign
Status:    DONE 2026-11-16 — 7e61301 (Portfolio page on /api/v1/portfolios), agent/frontend ee33aee, merged at dd08370

ID:        REQ-33
From:      Agent 1 (final verification, 2026-11-15)
To:        Agent 2
Needs:     (a) stock_data / turkish_gold / exchange_rates `updated_at` and ai_insights
               `created_at` store the database server's local time (`timestamp without time
               zone`, server_default now()) but are read as UTC. Make them `timestamptz` (a
               migration: ALTER ... TYPE timestamptz USING ... AT TIME ZONE 'UTC', approved by
               Agent 1 first, DATABASE_CONTRACT §7) or write UTC explicitly on insert and update.
               The workers already set `datetime.utcnow()` on update, so rows mix both today.
           (b) main.py CORS: drop the `*.up.railway.app` regex, RAILWAY_PUBLIC_DOMAIN,
               wolfee-backend.onrender.com and the workers.dev origin; keep localhost and
               CORS_ORIGINS. security_middleware.py comments still mention Railway HTTPS.
Why:       (a) on a non-UTC Postgres the market insight's "data as of" is hours off (seen on
           the WSL cluster); (b) stale credentialed origins (DEPLOYMENT §2.1 S1)
Blocking:  (a) no, if the Fly database runs in UTC (DEPLOYMENT §2.1 D3); (b) no
Status:    DONE 2026-11-16 — 41a47c9 (a: the application writes UTC on insert and update; no migration), 85fd500 (b: exact CORS origins only); agent/backend cf440a2, merged at 7bf4d6b

ID:        REQ-34
From:      Agent 1 (browser smoke test, 2026-11-15)
To:        Agent 4
Needs:     (a) index.html:169 "AI generated" badge shows even when the insight is the template
               (no model call): show it only for model text, or say "Template". The
               provenance line already shows a "template" chip.
           (b) SUPERSEDED 2026-11-16 by REQ-37 (no CAPTCHA; invite code instead).
           (c) auth.js showAuthAlert(data.detail): a 422 has `detail` as an array, so the
               alert would read "[object Object]". Show the first `msg` or a generic line.
           (d) Watchlist pills use one decimal (0.2%) next to the two-decimal biggest move
               (0.24%) for the same instrument; consider one precision.
Why:       the label must not claim AI wrote template text; registration must work in
           production; readable errors
Blocking:  (b) depends on the user's D1 decision; the rest no
Status:    DONE 2026-11-16 — 21ffc67 (a), 92fbcf3 (c), 1b7394e (d); (b) superseded by REQ-37; merged at dd08370

ID:        REQ-35
From:      Agent 1 (browser smoke test, 2026-11-15)
To:        Agent 3
Needs:     ai/guardrails.py disclaimer says "figures calculated ... from your recorded
           transactions and from market data" also under the market summary, which uses no
           transactions. Use a market-only wording for market and stock insights.
Why:       the disclaimer should describe the inputs actually used
Blocking:  no
Status:    DONE 2026-11-16 — f8bef1d (MARKET_DISCLAIMER for market and stock text, PORTFOLIO_DISCLAIMER for portfolio text), merged at 6fbb26d

ID:        REQ-36
From:      Agent 1 (user decisions D1 and D2, 2026-11-16)
To:        Agent 2
Needs:     (a) Invite code: POST /api/auth/register takes `invite_code` (required string) and
               accepts it only when it equals the secret REGISTRATION_INVITE_CODE, compared with
               secrets.compare_digest. Unset or empty REGISTRATION_INVITE_CODE = registration is
               closed (fail closed). A wrong or missing code returns 403 with one generic message;
               the code is never logged, stored or echoed; the existing auth rate limit applies.
               Check the code before the email-exists branch so the anti-enumeration message is
               unchanged for valid codes. Tests: right code, wrong code, missing code, unset
               secret, timing-safe comparison used.
           (b) Remove CAPTCHA: verify_captcha, captcha_token in register / login /
               forgot-password, the X-Captcha-Required login path and the CAPTCHA_* settings.
               The failed-login lockout stays as it is.
           (c) No e-mail provider: when none of RESEND_API_KEY / SENDGRID_API_KEY / SMTP is
               configured, /forgot-password and /resend-verification return 503 (e.g. "Password
               reset is not available yet.") without creating a token, and send_email never
               writes an action link to the log (today the fallback logs the full link: a live
               reset token in the logs). Expose `email_enabled: bool` on a public endpoint
               (e.g. GET /api/auth/config) so the UI can hide those actions.
           (d) List the API_CONTRACT §2.7 changes in the branch report; Agent 1 edits the
               contract on merge.
Why:       D1 (no CAPTCHA, invite-only registration) and D2 (no e-mail provider at launch)
Blocking:  yes — the first Fly deploy (DEPLOYMENT §2.1 D1, D2)
Status:    DONE 2026-11-16 — ccfc76d, 7d00ac2 (a, b: invite code, 403, 5/hour then 429; CAPTCHA removed), d2ac740, 08b8d33 (c: 503 without a provider, no token created or logged, GET /api/auth/config); merged at 7bf4d6b

ID:        REQ-37
From:      Agent 1 (user decisions D1 and D2, 2026-11-16)
To:        Agent 4
Needs:     (a) Register form: an "Invite code" field (required, autocomplete off), sent as
               `invite_code`; show the 403 message from the server. Remove the hidden
               `dev-captcha-pass` inputs and the login CAPTCHA wrap (index.html:396-399, :425-426;
               auth.js:274, :324) and the "protected by automated bot detection" line.
           (b) Hide "Forgot password" and "Resend verification email" (tab and links) while
               GET /api/auth/config reports `email_enabled: false` (REQ-36 c).
           (c) Replaces REQ-34 (b). REQ-34 (a), (c), (d) stay.
           (d) Delete frontend/worker.js (Cloudflare Pages worker; wrangler.jsonc was deleted).
           Bump the asset version.
Why:       D1 and D2
Blocking:  yes — the first Fly deploy, together with REQ-36
Status:    DONE 2026-11-16 — 29a3414 (a), ee33aee (b), bc6d4b9 (d), assets v=16.2; merged at dd08370. Leftover: the header comment in frontend/js/auth.js:7 still lists "CAPTCHA integration" (REQ-40)

ID:        REQ-38
From:      Agent 1 (merge of f8bef1d before cf440a2, 2026-11-16)
To:        Agent 2
Needs:     services/ai_insight_service.py:24-27: drop the temporary
               try: from ai.guardrails import MARKET_DISCLAIMER
               except ImportError: from ai.guardrails import DISCLAIMER as MARKET_DISCLAIMER
           and import MARKET_DISCLAIMER directly; MARKET_DISCLAIMER is on integration since
           6fbb26d. Adjust tests/services/test_insight_disclaimer_import.py if it covers the
           fallback.
Why:       the fallback hides a real import error behind the old alias
Blocking:  no
Status:    DONE 2026-11-16 — cb670b7, merged at c9aff26

ID:        REQ-39
From:      Agent 1 (review of cf440a2, 2026-11-16)
To:        Agent 2
Needs:     security_middleware.get_client_ip: on Fly, use the `Fly-Client-IP` header (set by the
           Fly proxy) and stop trusting `CF-Connecting-IP` and the left-most `X-Forwarded-For`,
           which the client controls. Keep the socket address for local runs. Tests: a spoofed
           CF-Connecting-IP / X-Forwarded-For does not change the key; Fly-Client-IP does.
           Consider dropping `--forwarded-allow-ips=*` from the Dockerfile CMD in the same
           change (tell Agent 1; the Dockerfile is Agent 1's file).
Why:       with a fresh fake IP per request every per-IP limit can be bypassed, including the
           5-per-hour invite-code limit (DEPLOYMENT §2.1 D6, API_CONTRACT §1)
Blocking:  recommended before the first deploy; a long random invite code is the stopgap
Status:    DONE 2026-11-16 — b4b7116 (Fly-Client-IP on Fly, socket peer elsewhere, CF/XFF never read), merged at c9aff26; Dockerfile flags dropped by Agent 1 at 037077d

ID:        REQ-40
From:      Agent 1 (review of ee33aee, 2026-11-16)
To:        Agent 4
Needs:     frontend/js/auth.js:7 header comment still lists "CAPTCHA integration"; remove it.
Why:       CAPTCHA was removed (D1)
Blocking:  no
Status:    DONE 2026-11-16 — 0475bc8, merged at 3a75e0a

ID:        REQ-41
From:      Agent 1 (review of c238476 and the Dockerfile change, 2026-11-16)
To:        Agent 2
Needs:     (a) auth_routes.get_csrf_token sets the CSRF cookie with secure=(request.url.scheme ==
           "https"); without --proxy-headers the scheme behind Fly is http. Use
           is_connection_secure(request) like the middleware. Also, when the cookie is missing,
           both the route and SecurityMiddleware step 3 set csrf_token with different values in
           the same response (the browser keeps the last, the body returns the first); set it
           once. (b) get_client_ip logs a warning for every request without Fly-Client-IP; Fly's
           own /healthz checks (every 30 s) will hit that path. Skip the warning for /healthz or
           log it once. (c) backend/start.sh still runs uvicorn with --proxy-headers
           --forwarded-allow-ips="*"; nothing uses start.sh since the Dockerfile CMD (and the
           Procfile, if Railway is gone): delete it with the Procfile, or drop the flags.
Why:       (a) cookie flag and double Set-Cookie; (b) log noise; (c) the old trust-all flags
Blocking:  no — the middleware already sets a Secure cookie when COOKIE_SECURE=true (fly.toml)
Status:    open

ID:        REQ-42
From:      Agent 1 (market categories plan, 2026-12-05)
To:        Agent 2
Needs:     The approved migration in DATABASE_CONTRACT §4.5 (one revision on e4a8c2f6b1d3:
           instruments.category and quantity_unit with back-fill and CHECKs, currency and price
           widening, price_history widening, gold_price_snapshots, exchange_rates.source), with the
           §4.5.6 tests. Then the universe files and script of §4.6: backend/data/universe/
           {bist100,sp500,crypto}.csv + MANIFEST.json built from the named sources, the
           `services.universe diff` script, and the instrument sync extended for categories,
           gold (§4.5.1 table) and crypto, with deactivation instead of deletion. Report the symbol
           collisions across categories and the exact list of instruments that become inactive.
Why:       Every other request in this feature depends on the schema and the universe
Blocking:  yes, for REQ-43 to REQ-47
Amended:   D10 (2026-12-05): deactivated instruments are not deleted and keep their category; report them as the "unlisted" set.
Status:    done — `agent/backend` `2043b71` (migration `f5b1d9a3c742` at `b9743e6`, BIST list `047f1a6`), merged into `integration` at `a473980` (2026-12-07). Seed: 762 instruments (101 + 50 unlisted BIST, 503 + 61 unlisted S&P 500, 13 commodities, 9 gold, 25 crypto); collision GRAM (crypto / gold_tr)

ID:        REQ-43
From:      Agent 1 (market categories plan, 2026-12-05)
To:        Agent 3 (provider clients, backend/data_sources/**) and Agent 2 (scheduling, storage)
Needs:     Agent 3: (a) a batched yfinance quote fetch, <= 100 symbols per request (DEPLOYMENT
           §12.3); (b) a Binance client for the keyless public market data at
           https://data-api.binance.vision: /api/v3/ticker/24hr for all pairs in one call and
           /api/v3/klines 1d (UTC days, the unfinished candle dropped), plus the yfinance BTC-USD
           style fallback returning USD, never USDT; (c) bigpara parsing for the four new gold types
           (confirm the pages exist first). Pure fetch-and-parse functions, no DB.
           Agent 2: (d) workers refresh from active instruments (plus inactive ones in use on a
           watchlist or in a ledger), not from the quant.universe lists, which stay only for the
           legacy §1.5 routing; crypto every interval all week; USDT/TRY into exchange_rates with
           source; (e) gold_price_snapshots upsert and the completed-day price_history row (close =
           buying price); crypto klines into price_history; (f) history and enrichment in chunks;
           measure and report the DEPLOYMENT §12.4 checks.
Why:       ~10,000 Yahoo requests per weekday otherwise; crypto and gold data
Blocking:  yes, for real data in REQ-44, REQ-46 and REQ-47
Amended:   D10 (2026-12-05): workers refresh active **and** inactive instruments (not only inactive ones in use); stop only for an inactive instrument with no successful quote for 30 days that is on no watchlist and in no ledger (DATABASE_CONTRACT §4.6).
Amended:   D11 (2026-12-06): (a) is done by Agent 3 (`yf_batch.py`, `515ba2b`), but batching does not reduce Yahoo requests (one per symbol). Agent 2 schedules by market instead, DEPLOYMENT §12.3: S&P 500 every 15 min 09:25–16:30 ET, BIST every 10 min 09:55–18:30 TR, commodities every 15 min while open, each plus one close-of-day refresh; crypto every 5 min all week through Binance; gold and TCMB unchanged. No undocumented Yahoo endpoints. Log the request count per refresh and any 429 (DEPLOYMENT §12.4).
Amended:   D11r (2026-12-07): the schedule is now: held/watched every 15 min, full S&P 500 every 60 min, full BIST 100 every 30 min, commodities every 30 min, unlisted hourly, crypto every 5 min, one close-of-day refresh per market (DEPLOYMENT §12.3). Built by Agent 2 in `services/refresh_schedule.py` on `agent/backend`.
Status:    done — Agent 3 (a)–(c) at `515ba2b`; Agent 2 (d)–(f) at `5750fdd` / `752e1ab`, merged at `a473980` (2026-12-07). The §12.4 measurements can only be taken after a deploy

ID:        REQ-44
From:      Agent 1 (market categories plan, 2026-12-05)
To:        Agent 2
Needs:     GET /api/v1/market and /api/v1/market/categories exactly as API_CONTRACT §8.1 (Pydantic
           schemas, decimal strings, pagination, accent- and Turkish-case-insensitive search,
           freshness rule, crypto fallback labelling). The route for GET /api/ai/lens/{symbol}
           (§8.2: 400/404/409/422, AI rate limit, caching in ai_insights as 'lens:<name>',
           generation once under concurrency) calling Agent 3's builder via asyncio.to_thread.
           Tests including a Postgres run.
Why:       The sidebar UI and the lens panel need these
Blocking:  yes, for REQ-47
Amended:   D10 (2026-12-05): category is optional when q is given; q searches all categories and returns unlisted instruments too, with `listed`; ordering and counts as API_CONTRACT §8.1. Tests: ASML found by q=asml without category, absent from category=sp500 without q.
Status:    done — market `3ecf64e`, lens route `4fc14d9` (its commit message says REQ-45; it is this request), merged at `a473980` (2026-12-07); smoke-tested against a seeded PG16 database: 200/400 market, 400/404/409/422 lens as §8.1–§8.2

ID:        REQ-45
From:      Agent 1 (market categories plan, 2026-12-05)
To:        Agent 2 (API) and Agent 3 (valuation)
Needs:     Crypto and gold in portfolios as API_CONTRACT §8.4: quantity rules per quantity_unit
           (whole pieces, 3-decimal grams, 8-decimal coins), price with 12 decimals, USDT as a
           trade currency (crypto only), DIVIDEND/SPLIT rejected for crypto and gold. Agent 3:
           quant.valuation accepts 3–5 letter codes, gold marked at the buying price, crypto at
           price_usdt × USDT/TRY or missing_fx_rate, holdings rows carry quantity_unit and
           price_basis. Ledger arithmetic stays Decimal and deterministic.
Why:       Users hold gold coins and crypto
Blocking:  no
Status:    done — API rules `68b08c5` (its commit message says REQ-44; it is this request), Agent 3 valuation in `515ba2b` / `521d69a`, merged at `a473980` (2026-12-07)

ID:        REQ-46
From:      Agent 1 (market categories plan, 2026-12-05)
To:        Agent 3
Needs:     Investor lenses (D5 revised). (a) backend/quant/lenses/: the four lenses with the fixed
           parameters, facts, stance rules and applicability of API_CONTRACT §8.3, pure functions
           over DailyClose bars, with tests on synthetic series for every stance and for
           insufficient data (the Minervini swing rule defined and tested). (b) backend/ai/lenses.py:
           fixed method summaries and stance labels, template text for every item, the model only
           rephrasing item text; find_violations extended per item (numbers must match a cited
           fact; the §8.2 rule 3 word list, including "stop" and "target" as instructions; no
           sizing). (c) Use backend/ai/skills/** as reference only; never load or send it.
           Read backend/ai/skills/PROVENANCE.md first: it lists what must not be carried over.
Why:       The user's decision D5 revised, 2026-12-05
Blocking:  yes, for the lens route (REQ-44) and the lens panel (REQ-47)
Amended:   D11 (2026-12-06): `volume_ratio_50` uses the 50 sessions before the latest day (Agent 3's choice, recorded in §8.3). Facts, units and the insufficient-data body as delivered are recorded in API_CONTRACT §8.2.1. Turtle on gold: REQ-48.
Status:    (a) and (b) delivered at `515ba2b` and merged into `integration` 2026-12-06; open only for REQ-48

ID:        REQ-47
From:      Agent 1 (market categories plan, 2026-12-05)
To:        Agent 4
Needs:     (a) Replace the TR/Global switch with a collapsible left sidebar (drawer below 1200 px,
           matching the tab-bar breakpoint) listing the five categories from
           /api/v1/market/categories with counts; each category page uses /api/v1/market with
           search and paging. (b) Gold table: buy and sell per item with the unit (adet / gram /
           ons). (c) Crypto rows: USDT price, TRY price with its basis, 24 h change labelled as
           rolling 24 h. (d) Every price shows as_of and a freshness label; null shows "Not
           available". (e) Lens panel in the instrument modal: lens picker limited to applicable
           lenses, stance label, reasons with their cited facts shown next to them, what would
           change, risks, missing inputs, disclaimer always visible, generated_by and times in local
           time; all text as plain text. (f) Ledger form: quantity step and validation by
           quantity_unit, USDT allowed for crypto. Decimal strings displayed as returned.
Why:       New market navigation and lenses
Blocking:  no
Amended:   D10 (2026-12-05): a global search box over all categories (no category filter); unlisted results show "Not in the <list> list" and can still be opened and added to a watchlist or portfolio.
Amended:   D11 (2026-12-06): no per-price source label. Show freshness only (as_of, "Delayed", "Stale"); `source` is in the API for debugging and is not displayed. One general line in the footer and in the account sheet, exactly: "Prices come from third-party public sources and may be delayed. Not investment advice." The lens panel shows `stance_label` and `missing` as returned (gold + Turtle: "Not available for this asset: needs daily highs and lows").
Amended:   Ready (Agent 1, 2026-12-07): the real endpoints are on `integration` at `a473980` and match API_CONTRACT §8.1, §8.2 and §8.4. Branch from `integration` (or merge it into `agent/frontend`). Build exactly:
           1. Sidebar: replace the TR/Global switch; collapsible left sidebar, drawer below 1200 px;
              items from GET /api/v1/market/categories in the returned order, label + count +
              as_of; a global search box (GET /api/v1/market?q=, no category) above the list.
           2. Category views: GET /api/v1/market?category=<c>&sort=&limit=&offset= with paging
              (limit 1–200, default 50; show `total`), sort symbol | name | change_pct_desc |
              change_pct_asc, in-category search with q. Show a 400 `detail` as text. Empty
              category (items [], as_of null) shows "No prices yet", not an error. Equity rows
              (bist100, sp500, commodity) use the `equity` fields; gold rows `gold.buy` and
              `gold.sell` with the unit (adet / gram / ons); crypto rows `crypto.price_usdt`, `price_try` with
              `try_basis` and `change_pct_basis` "rolling 24 h". `equity`, `gold`, `crypto` and
              every price can be null (seen before the first refresh): show "Not available".
              Unlisted results (`listed: false`) show "Not in the <list> list" and stay openable
              and addable.
           3. Portfolio units: ledger form quantity step and validation by quantity_unit (piece:
              whole numbers ≥ 1; gram: ≤ 3 decimals; coin: ≤ 8; share/unit as today); USDT in the
              currency list only for crypto; no DIVIDEND or SPLIT for crypto and gold_tr; show the
              API's 422 `detail` when it still refuses (API_CONTRACT §8.4). Price input up to 12
              decimals. Holdings show quantity with `quantity_unit` and `price_basis` ("buy" for
              gold, "last" otherwise). Decimal strings as returned.
           4. Lens section in the instrument modal: GET /api/ai/lens/{symbol}?lens=&category=
              (always send category from the market item: GRAM exists in crypto and gold_tr and
              gives 409 without it). Picker limited to the lenses of §8.3 for that category; 422
              lens_not_applicable hides the lens; 429 shows "Try again in N s" from Retry-After;
              500 shows its detail. Show stance_label, reasons with their cited facts beside them,
              what_would_change, risks, missing (gold + Turtle: the returned sentence),
              disclaimer always visible, generated_by and times in local time; plain text only.
           5. Freshness and footer: every price shows as_of (local time) and a label from
              `freshness` (Real-time, Delayed, End of day, Stale); no per-price source label.
              Footer and account sheet, exactly: "Prices come from third-party public sources
              and may be delayed. Not investment advice."
           Tests: node --test for the formatters, unit and quantity rules, and the error mapping;
           update the asset version; check at 1200 px and below.
Amended:   D12 (2026-12-07): the legacy routes the instrument sheet uses (`/api/chart`, `/api/history`, `/api/analyze`, `/api/live-price`, `/api/ai/analyze`) accept `?category=` and resolve through the instruments table (API_CONTRACT §8.5): always pass the market item's category; handle 409 ambiguous_symbol, 422 intraday_not_available (crypto and gold on 1d/5d: offer daily periods only) and 422 analysis_not_available (crypto and gold: no analysis panel); gold charts are close-only (`close_only: true`, draw a line, not candles). The watchlist button is hidden for crypto and gold (REQ-53).
Status:    done — `agent/frontend` `a71970a`, merged at `b819423`; UI approved by the user 2026-12-07; browser smoke test at 1440 and 390 px (TESTING §5)

ID:        REQ-48
From:      Agent 1 (D11, 2026-12-06)
To:        Agent 3
Needs:     Turtle on gold_tr (API_CONTRACT §8.3): history without highs and lows is permanently
           not available, not "not enough history". For category gold_tr, lens_response for
           turtle-trading returns stance insufficient_data, stance_label "Not available for this
           asset: needs daily highs and lows", missing starting with that sentence, a reason
           citing sessions_stored, what_would_change [] (no "once N sessions are stored"), and
           never calls the model. Never build channels or ATR from closes. Tests: gold close-only
           history of 300 sessions gives this body; commodity history with highs and lows is
           unchanged.
Why:       The user's decision D11 (2)
Blocking:  no (the lens route can ship; gold + Turtle is already insufficient_data)
Status:    done — `8b406b9`, merged into `integration` with `521d69a` (2026-12-07)

ID:        REQ-49
From:      Agent 1 (D11r (d), 2026-12-07)
To:        Agent 3
Needs:     ai/facts.py accepts only 3-letter currency codes. Widen it to 3–5 letters (USDT) like
           quant.positions and quant.valuation (5dbc289), with a test, when crypto rows are added
           to the market insight.
Why:       Consistency with API_CONTRACT §8.4; today crypto rows are excluded from the market insight
Blocking:  no — low priority
Status:    open

ID:        REQ-50
From:      Agent 1 (D11r (b), (e), 2026-12-07)
To:        Agent 2
Needs:     (a) Stop reading REFRESH_INTERVAL_MINUTES in main.py and workers.py (it is no longer set in
           fly.toml; the scheduler's intervals are fixed, DEPLOYMENT §12.3); update
           IMPLEMENTATION_STATUS §4. (b) Load the user's 101-code BIST 100 list with
           `python -m services.universe diff`; show the user the diff (added, removed, the 101st code)
           and write nothing until the user approves it; then record source, as_of, count and
           reviewed_by in MANIFEST.json (DATABASE_CONTRACT §4.6).
Why:       The user's decision D11r
Blocking:  no
Status:    done — (a) `4f47ba0`; (b) `047f1a6`, 101 codes reviewed by the user, `MANIFEST.json` notes the extra code to reconcile at the next quarterly update; 50 BIST codes are now unlisted (D10). Merged at `a473980` (2026-12-07)
ID:        REQ-51
From:      Agent 1 (D12, 2026-12-07)
To:        Agent 2
Needs:     Next release. Watchlist support for crypto and gold_tr: watchlist_items.market allows
           only BIST100 | US | GLOBAL | COMMODITY today. Propose the change to Agent 1 first
           (DATABASE_CONTRACT and API_CONTRACT; a migration needs the user's approval): resolve
           watchlist symbols through the instruments table with category (as §8.5), enrich crypto
           from the stored Binance quote and gold from the stored snapshot, never fetch upstream for
           them; `/api/export/portfolio` follows. Tests including a Postgres run.
Why:       The user's decision D12 (deferred from REQ-47)
Blocking:  no — the UI hides the watchlist button for crypto and gold until this ships (REQ-53)
Status:    deferred to the next release

ID:        REQ-52
From:      Agent 1 (D12, 2026-12-07)
To:        Agent 2
Needs:     Next release. Watchlist enrichment looks up stock_data by ticker (plus ticker.IS for
           BIST100), so S&P 500 symbols whose provider symbol differs (BRK.B -> BRK-B) miss the
           stored quote and fall back to a live fetch under the canonical spelling. Look the quote up
           through the instrument's provider_symbol (services.instrument_lookup), with a test for
           BRK.B; also stop the BIST default for unknown symbols in watchlist_symbols.resolve
           (REQ-19 step 4) if the instruments table can answer.
Why:       The user's decision D12; correct stored quotes and fewer Yahoo requests
Blocking:  no
Status:    deferred to the next release

ID:        REQ-53
From:      Agent 1 (D12, 2026-12-07)
To:        Agent 4
Needs:     Now (with REQ-47): hide the watchlist button for crypto and gold_tr instruments (cards,
           search results and the instrument sheet); keep "Add to portfolio" for every category.
           Next release, after REQ-51: show the watchlist button for crypto and gold and display
           their watchlist rows with the §8.1 fields (gold buy/sell with unit, crypto USDT/TRY).
Why:       The user's decision D12
Blocking:  no
Status:    first part done (`c878975`, merged at `b819423`, 2026-12-07); second part open after REQ-51 (next release)
ID:        REQ-54
From:      Agent 1 (release smoke test, 2026-12-07)
To:        Agent 4
Needs:     The exchange ticker opens the old stock sheet for every rate (ui.js openExchangeModal)
           with symbol pair + "=X". For USDT/TRY that is USDTTRY=X, which Yahoo does not know: the
           sheet's live price and chart answer 404 and each open costs 2-3 Yahoo requests. Do not
           open the stock sheet for USDT/TRY (or open the crypto sheet for USDT with category crypto
           if it exists); keep USD/EUR/GBP as today. Test in node --test.
Why:       A broken sheet and wasted Yahoo requests since the USDT/TRY row was added
Blocking:  no — low priority
Status:    open

ID:        REQ-55
From:      Agent 1 (release smoke test, 2026-12-07)
To:        Agent 2
Needs:     WBD (S&P 500 list) gets no quote from Yahoo ("possibly delisted; no price data found").
           Check the symbol at the next S&P 500 list update (sp500.csv via services.universe diff,
           reviewed by the user); until then it shows "Not available".
Why:       One listed instrument without prices
Blocking:  no — low priority
Status:    open

ID:        REQ-56
From:      Agent 1 (R1.2 AI hotfix, 2026-12-08)
To:        Agent 4
Needs:     The lens view (lens-section.js showLens via market-api getJSON) and "Ask Wolfee AI"
           (ui.js askWolfeeAI) fetch without a time limit. Add a client timeout (AbortController,
           about 45 s; the server now answers within about 25 s) that shows a clear message
           ("Wolfee AI did not answer in time. Try again in a moment.") instead of an endless
           "Loading the view". Keep the answer of a lens request that finishes after the user
           switched lens (cache it), so switching back does not fire the same request again
           (production showed 4 identical requests for one lens). When is_fallback is true and
           generated_by is "template", the view may say the rule-based text is shown because the
           AI is unavailable. Bump the asset version; node --test for the timeout path.
Why:       Production 2026-12-08: a 7-minute model wait left the lens loading with no message
Blocking:  no — the server fix (R1.2) bounds the wait; this is the client-side safety net
Status:    open

ID:        REQ-57
From:      Agent 1 (R1.2 AI hotfix, 2026-12-08)
To:        Agent 3
Needs:     `google-generativeai` 0.8.6 is end-of-life (the package warns at import: "All support
           for the google.generativeai package has ended"). Move ai_service to the `google-genai`
           client with the same contract: one model from GEMINI_MODEL, one attempt with
           GEMINI_TIMEOUT_SECONDS and no retry, classify_error (quota / config / transient) and the
           pause, `_new_model` (or an equivalent seam) so tests/api/test_model_failures.py keeps
           faking the SDK. requirements.txt and requirements.lock (with hashes) change; tell
           Agent 1 before merging.
Why:       No fixes or model updates will reach the old SDK
Blocking:  no — next release
Status:    open
```
