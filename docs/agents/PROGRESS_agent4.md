# Agent 4 (frontend) progress

Branch `agent/frontend`, worktree `Wolfee-frontend`, rebased onto `integration` `f9e64d2` (redesign merged as `10318c3`).
Tests run in WSL only (`docs/agents/TESTING.md` §2), with Agent 4's own SQLite files under `~/wolfee-test/`.

## Task: Portfolio page and REQ-34 fixes (2026-11-16)

Order from the user, one commit each: 1 REQ-32 Portfolio page, 2 REQ-34 (a) AI badge, 3 REQ-34 (c) readable validation errors, 4 REQ-34 (d) watchlist change at 2 decimals, 5 registration without CAPTCHA plus "Invite code" (`invite_code`), 6 dim the page behind the mobile filter sheet. Then tests and a browser check at 1440 and 390 px in WSL, review page screenshots of the Portfolio page. No merge, no push.

## Done
- [x] 1. REQ-32 Portfolio page on `/api/v1/portfolios` (API_CONTRACT §5.1.1, §5.2.1), commit `7e61301`.
  - Modules: `js/ledger/ledger-api.js` (requests via `authFetch`, CSRF on writes), `ledger-render.js` (escaped markup), `ledger-page.js` (controller, ES module); `js/core/ledger-format.js` (display rounding with BigInt and strings, no float arithmetic; per-type transaction rules and body builder); `js/core/api-errors.js` (422 detail to per-field messages); `css/ledger.css`.
  - Create and select a portfolio (TRY only, D3; 409 shown on the name field); add transactions with type-driven fields (labels above, errors below, decimal strings sent); void with an inline confirmation, voided and reversal rows marked; holdings, summary and realised P/L in TRY as the API returns them.
  - Partial state: "Partial total, N positions not valued" plus the unvalued symbols. A null figure shows "Not available" with the reason (`missing_fx_rate` reads "No exchange rate to TRY"; a trade without a stored rate gives no TRY cost basis). The API's own figure in the instrument currency is shown under it, never converted by the frontend.
  - Empty states: signed out, no portfolio, no positions, no transactions. Errors inline with "Try again".
  - Desktop tab "Portfolio" and a fifth mobile tab; `switchTab('ledger')` fires `wolfee_tab_changed`. Asset version 16.1.
  - Tests: `ledger-format`, `ledger-render`, `api-errors` (67 frontend tests on Windows node). Browser smoke at 1440 and 390 against the smoke DB (instruments seeded with `python -m services.instrument_service`, TESTING §3.3).
- [x] 2. REQ-34 (a), `21ffc67`: the market insight badge comes from the response (`aiSourceLabel`, tested): "AI generated" only for model text, "Template" when `is_fallback` or `generated_by == "template"`, hidden without text. The stock analysis shows the same label in its provenance line.
- [x] 3. REQ-34 (c), `92fbcf3`: `readableApiError` bridged as `window.WolfeeApiErrors`; auth forms show each 422 message under its field (`data-api-field`, `aria-invalid`), body-level text in the alert, never "[object Object]". Also export errors. Fixed the resend-verification form (it called a function out of scope) and the forgot-password form (showed success on an error).
- [x] 4. REQ-34 (d), `1b7394e`: watchlist pills at 2 decimals like the mover, average and cards.
- [x] 5. Registration, `29a3414`: no CAPTCHA token or markup (D1); "Invite code" field sent as `invite_code` (empty caught before the request). The current backend ignores the key until Agent 2's check lands (`RegisterRequest` does not forbid extra fields). Signing in from the dialog now fires `wolfee_auth_changed`, so the Portfolio page loads without a reload.
- [x] 6. Filter sheet backdrop: below 768px the page (header and tab bar too) dims behind the open filter sheet; a tap on it closes the sheet. CSS sibling rule, no new JS state; no animation with reduced motion.

- [x] 6 committed as `8c734ac`.
- [x] Verified 2026-11-16 in WSL per TESTING.md §2 (Agent 4 DB `~/wolfee-test/agent4-frontend-test.db`): frontend 68 passed (also with TZ=America/New_York), backend 598 passed. Browser check at 1440 and 390 px on the smoke DB: Market, Opportunities, Portfolio and Watchlist with no horizontal scroll, no console errors, no "[object Object]", every asset at v=16.1, 5 mobile tabs. Review page updated with Portfolio screenshots (the partial-total shot is the test fixture rendered by the real module, labelled as such).

## Task: REQ-37 remainder (2026-11-16)
- [x] 1. `GET /api/auth/config` on load (`js/auth-features.js`, parsing in `js/core/auth-config.js`, tested). It sets `data-email-enabled` / `data-registration-open` on `<html>`; `css/auth.css` hides every `[data-needs-email]` (Forgot password tab, the "Forgot password?" and "Resend verification email" links, both forms) unless email is `true`, and swaps the register fields for "Registration is closed" when registration is `false`. Before the answer and on any failure: email features hidden, register visible. Only a JSON `true` turns email on and only a JSON `false` closes registration. The auth tab group now sizes to the visible tabs.
- [x] 2. `frontend/worker.js` deleted (nothing referenced it; `wrangler.jsonc` only names `frontend` as the Pages output dir). The mentions in `TEAM_STRUCTURE.md` and `IMPLEMENTATION_STATUS.md` are Agent 1's to update.
- [x] 3. Asset version 16.2 (`index.html`, `globals.js`, the new module).
- Verified in WSL: frontend 72 passed (also TZ=America/New_York). Browser at 1440 and 390 px: with the endpoint not yet in this backend (404) the safe state applies; the all-on and closed states checked by setting the same attributes; no horizontal scroll; all assets v=16.2.

## In progress
- Nothing. Ready for the user to review; not merged or pushed.

## Next
- Agent 2: `GET /api/auth/config` (until it lands the page logs one 404 and a warning and shows the safe state) and the `invite_code` check on `POST /api/auth/register`.
- Possible follow-up: the Portfolio page uses the default weighted-average cost basis; a FIFO switch (`cost_basis_method`) and realised lots (`realized_lots`) are in the API but not shown yet.

## Notes
- Smoke DB: `POST /api/v1/portfolios` returned 500 "database is locked" once while the start-up stock fill was writing to SQLite; it worked on retry. Local SQLite only; for Agent 2 if it shows up elsewhere.
- For Agent 2: `GET /api/watchlist/summary` still turns a null change_pct into 0.0 and counts it as flat (REQ-31).
- For Agent 3: the market insight template text contains an em-dash. AI text is shown as sent.

## Earlier: UI redesign phase B (merged as `10318c3`)
Pages 1 to 5 (shell and market, stock modal, Opportunities, Watchlist and export, account dialog), tokens and self-hosted IBM Plex, asset version 16.0. Verified 2026-11-15: frontend 41 passed, backend 583 passed, every page at 1440 and 390 px.

## REQ-47 (2026-12-07) — on integration fd588d6
- Part 1 3226f8d sidebar + drawer + cross-category search; part 2 88f3d96 category views; part 3 9b22f23 portfolio units/market/422 per field; part 4 492676d lens section; part 5 35c33a5 freshness + data notice; then CSS polish commit. Assets v16.4.
- Tests: frontend 107 passed (WSL node); backend 969 passed, 7 skipped (agent4-frontend-test.db).
- Browser (real backend, agent4-smoke.db, seeded + 3 BIST back-filled): all 5 categories, cross-category search (GRAM in both, unlisted A badge), crypto + gold portfolio buys, lens at 1440 and 390. No horizontal scroll at 390.
- Review page updated with 12 screenshots: https://claude.ai/artifact/3N9Jgma4opbEetKYmquB3Q
- Open for Agent 1: /api/exchange-rates, /api/watchlist, /api/opportunities send no freshness (watchlist/opportunities no time): UI shows "Price time not available". Legacy /api/chart and /api/analyze append .IS, so the sheet has no chart for S&P 500, crypto, gold; AI analysis only for BIST 100. Watchlist cannot hold crypto/gold (hidden there).

## REQ-47 amended / §8.5 / REQ-53 (2026-12-07) — on integration 2334601 (merge 286823c)
- 1 d6ab79b: sheet calls /api/live-price, /api/chart, /api/ai/analyze with ?category= and encoded symbol; live price (§8.1 item) redraws the figures; chartSymbolFor removed. Assets v16.5.
- 2 9ef7205: crypto/gold daily periods only (1 Day hidden); 404 / 409 / 422 intraday_not_available shown as text; latest request only draws.
- 3 b68ab44: analysis panel for bist100, sp500, commodity only; 422 analysis_not_available hides it.
- 4 c878975: REQ-53 watchlist button hidden for crypto and gold (test pinned); Add to portfolio for all.
- 5 eae6492: freshness on exchange rates, watchlist, opportunities (already read via priceTimeText; test added, browser-verified).
- 8ddc0ba: lens "Inputs as of" date-only value no longer shows an invented 03:00.
- Tests: frontend 114 passed; backend 1017 passed, 7 skipped (agent4-frontend-test.db).
- Browser (agent4-smoke.db, commodities back-filled): AEFES, A, GC=F, GRAM crypto, GRAM gold, BTC at 1440 and 390; request URLs carry category; no console errors, no horizontal scroll. GRAM gold has no stored history (404 empty state). Smoke server stopped.
- Review page: https://claude.ai/artifact/3N9Jgma4opbEetKYmquB3Q (section "Instrument sheet by category").

## Task: v16.6 hotfix and UI changes (2026-12-07)

Order from the user: on `agent/frontend` from main `6a48733`, one commit per item; tests in WSL; browser check at 1440 and 390 px; review page; no merge, no push.

- [x] 1. Hotfix, `953ff79`. Cause: five modules (`ledger-format`, `market-format`, `ledger-api`, `ledger-page`, `ledger-render`) imported siblings without `?v=`. The backend serves static files with `max-age=86400, stale-while-revalidate=604800`, so a browser kept an old `ledger-format.js` without `MARKET_EXCHANGES`. The export itself existed. All 11 imports stamped; version 16.6 everywhere. New `tests/module-graph.test.js` walks the graph from index.html and fails on a missing export or a missing stamp. Gold verified: `/api/v1/market?category=gold_tr` returns items (ATA buy 40911.68, sell 41954.55, end_of_day) and the view shows them.
- [x] 2. BIST 100 and S&P 500 as a card grid (`marketCard`, `usesCards`), paging, sort and search above, `951a24a`.
- [x] 3. Permanent sidebar removed; menu button before the logo opens a full-height overlay panel (5 categories and cross-category search); closes on selection, backdrop and Escape; same at all widths, `5a11f7f`.
- [x] 4. Portfolio and Watchlist for signed-in users only (`js/core/tab-access.js`, tested; `js/member-tabs.js`). Tabs hidden signed out; `#portfolio` / `#watchlist` links open the sign-in dialog with a reason, and the tab opens after sign-in, `c207578`.
- [x] 5. Insight collapsed by default; Show/Hide insight button on the right of the header; choice in localStorage `wolfee_insight_open`, `2bde04a`.
- [x] 6. Chart 404 or empty series: "No price history yet for this period"; Turkish gold: "History builds up daily after launch" (`noHistoryText`, tested), `60cdeab`.
- [x] Mobile card stats top-aligned, `20a71aa`.
- [x] Verified in WSL: frontend 124 passed, backend 1017 passed, 7 skipped. Browser on the smoke DB at 1440 and 390: all 5 categories, signed out and signed in, insight collapsed then expanded and remembered after reload, no horizontal scroll; console only the expected 401 (session check signed out) and 404 (chart with no history). Review page updated (v16.6 sections).
- Note for Agent 1: the 1-day cache plus 7-day SWR on static files makes any unversioned asset risky; suggest `no-cache` for `index.html`.

## Task: mobile markets panel below the top bar (2026-12-07)
- [x] Panel and backdrop start under the top bar below 1200px (measured `--panel-top`, safe-area aware); menu button toggles hamburger/X; page scroll locked (html and body overflow hidden); menu button no longer overlaps the logo (margin fixed for the 12px mobile gap); desktop unchanged. Asset version 16.7. Frontend tests 124 passed (WSL).
- [x] Browser check on the smoke DB (one uvicorn worker) at 360/390/430/1440, panel open and closed, page scrolled: top bar and logo stay visible and on top, panel and backdrop start at 56px, X toggles, no scroll behind, 8px button-logo gap, desktop unchanged; console only the expected 401. Review page updated (#panel168).
- [x] Fix found in the check, `314ede0`: overflow hidden on body made body the sticky top bar's scroll box, so with the page scrolled the bar left the screen. Only html is locked now; scrollbar-gutter: stable stops the desktop shift. Asset version 16.8. Frontend 124 passed.
