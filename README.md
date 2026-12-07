<p align="center">
  <img src="docs/images/wolfee-logo.png" alt="Wolfee." width="320">
</p>

# Wolfee Analytics

**Live app:** [https://wolfee-analytic.fly.dev/](https://wolfee-analytic.fly.dev/) (alpha)

Wolfee Analytics is a market tracker, portfolio ledger and investment explainer for Turkish and US investors. It covers five markets, about 760 instruments in all:

| Market | Instruments |
|--------|-------------|
| BIST 100 | the 101 codes of the current list |
| S&P 500 | the 503 shares of the current list |
| Commodities | 13 metals, energy and grain futures (gold, silver, oil, natural gas, wheat and others) |
| Turkish gold | 9 (gram gold and gold coins such as Çeyrek) |
| Crypto | 25 coins, priced in USDT |

Shares that leave the BIST 100 or the S&P 500 stay searchable and keep their prices, marked "not in the list". That keeps the total near 760: 762 instruments today.

Market pages are open to everyone. Portfolio and Watchlist need an account, and registration needs an invite code.

<p align="center">
  <img src="docs/images/market-cards.png" alt="BIST 100 market cards with price, change, volume, RSI and trend" width="900">
</p>

## Features

**Markets.** The menu button next to the logo opens the markets panel: the five categories and a search across all of them. BIST 100 and S&P 500 show as cards with price, day change, volume, RSI (with its date) and the day's trend. Commodities, gold and crypto show as rows. Every price states its freshness: real-time, delayed or end of day, with its time. The exchange-rate strip shows USD/TRY, EUR/TRY, GBP/TRY and USDT/TRY.

**Asset sheet.** Selecting an instrument opens its sheet:
- the live price;
- a price chart for 1 day, 1 month, 1 year or 5 years, where history is stored, with a plain message when it is not yet;
- indicators: RSI, 20-day average and volatility, each shown as "not available" when there is not enough history, never estimated;
- an AI analysis on request;
- the investor lenses that apply to that market.

<p align="center">
  <img src="docs/images/asset-sheet-lens.png" alt="Asset sheet with the Seykota trend lens: stance, reasons, facts used and the disclaimer" width="900">
</p>

**Portfolio** (signed-in users):
- **Ledger.** Transactions are the record: buys, sells, dividends, fees, deposits, withdrawals and splits. Holdings are worked out from them, and a mistaken entry is voided by a reversal, never erased.
- **Valuation.** Cost basis uses the weighted average. Every portfolio is valued in TRY with the exchange rate stored on each trade; realised and unrealised profit and loss are separate.
- **Units.** Shares are counted in shares, crypto in coins (priced in USDT), gold coins in whole pieces and gram gold in grams. Each price shows its basis, for example "Dealer buy price" for gold.
- **Missing prices.** A figure without a usable price or rate is left out and the total is marked partial, never filled in.
- Every portfolio is visible only to its owner.

<p align="center">
  <img src="docs/images/portfolio.png" alt="Portfolio valued in TRY with a BIST share, bitcoin and gold coins" width="900">
</p>

**Watchlist** (signed-in users). A watchlist of shares and commodities for now, with a daily summary and an Excel export. Crypto and gold can't be watched yet; the watch button is hidden for them. "Add to portfolio" works for every market.

**Market insight.** A short AI summary of the day's market figures. It starts collapsed ("Show insight") and the choice is remembered.

**Opportunities.** Shares whose computed indicators match fixed rules, for example RSI below 30. The labels describe the indicators; they are not buy or sell advice.

## AI

Wolfee uses an AI model only to put verified figures into words. It never calculates and never sees anything it may not repeat.

- **Facts in, text out.** Deterministic Python code (`backend/quant/`) computes every figure. The model receives only those figures, formatted the same way every time, and may only explain them. Portfolio arithmetic and risk figures never come from the model.
- **Investor lenses.** Four published trading methods describe how an instrument's price history reads: Darvas Box, Turtle Trading, Seykota systematic trend and Minervini VCP.
  - Code computes each method's facts and its stance (aligned, not aligned, mixed or insufficient data), plus the reasons, what would change the view and the risks. The model may only rephrase that text.
  - Darvas Box and Minervini VCP apply to BIST 100 and S&P 500 shares; Turtle Trading and Seykota also to commodities, crypto and gold.
  - Gold history builds up daily from launch, so gold lenses show "insufficient data" for months.
  - A lens is a description, not a recommendation, and is the same for every viewer.
- **Guardrails.** Every answer is checked before it is shown. It is rejected if it:
  - states a number that was not supplied;
  - spells a number out in words;
  - reads as advice, a prediction or a guarantee;
  - contains markup.

  Rejected text is never shown. Text is displayed as plain text.
- **Template fallback.** Without a model, after a provider error or after a rejected answer, a fixed template writes the same content. It is labelled "Template".
- **Provenance.** Each answer shows when it was generated and the date of its inputs. Lenses also name their method source: the pinned commit of the method descriptions and its license.
- **Disclaimer.** Every AI surface ends with a disclaimer naming the inputs it used and stating that the text is general information, not investment advice or a guarantee.
- **Optional key.** Set `GEMINI_API_KEY` to use Google Gemini. Without it every AI surface uses the template.

The method descriptions in `backend/ai/skills/` are reference material for the people writing the rules. They are never loaded at runtime or sent to the model (see [PROVENANCE.md](backend/ai/skills/PROVENANCE.md)).

## Data

Prices come from public market data providers and may be delayed. Every price shows its freshness and time. A value that could not be fetched is shown as "Not available", never invented.

## Architecture

- **Backend:** Python 3.11, FastAPI, async SQLAlchemy, PostgreSQL 16, Alembic migrations. Business logic lives in `backend/services/` and `backend/quant/`, and the routes in `backend/routers/` stay thin.
- **Frontend:** plain HTML, CSS and JavaScript modules (no framework, no build step) in `frontend/`, served by the same FastAPI app. Every asset URL carries a version stamp (`?v=`). The page itself is always revalidated, so a deploy reaches browsers at once.
- **Hosting:** Fly.io, app `wolfee-analytic` in Frankfurt (`fra`), one always-on 512 MB machine (`min_machines_running = 1`) and Fly PostgreSQL 16.
  - Each deploy first runs the release command: `alembic upgrade head`, then the instrument universe sync.
  - The background refresh runs inside the app, so the machine must stay running.
- **Refresh schedule** (local market hours, weekdays):

  | Market | Interval |
  |--------|----------|
  | S&P 500 | hourly in the US session |
  | BIST 100 | every 30 minutes in the Borsa Istanbul session |
  | Commodities | every 30 minutes while futures trade |
  | Held or watched shares | every 15 minutes in their session |
  | Turkish gold and exchange rates | every 30 minutes, 09:00–19:00 Türkiye time |
  | Crypto | every 5 minutes, around the clock |

  Each market also gets a close-of-day price and history bar. Details: [DEPLOYMENT.md §12.3](docs/agents/DEPLOYMENT.md).

## Local development

Tests and local runs use WSL (Ubuntu) with a Python 3.11 venv, Node 24 and a local PostgreSQL 16 cluster. The one-time setup is in [docs/agents/TESTING.md §1](docs/agents/TESTING.md).

```bash
# backend suite (SQLite) and frontend tests
env -u GEMINI_API_KEY DATABASE_URL="sqlite+aiosqlite:///$HOME/wolfee-test/test.db" \
    ~/venvs/wolfee/bin/python -m pytest backend/tests -q -p no:cacheprovider
cd frontend && ~/.local/opt/node/bin/node --test
```

The PostgreSQL 16 API tests, the migration chain, the instrument seed and the browser smoke test are in [TESTING.md](docs/agents/TESTING.md) §3.

Run the app against a local PostgreSQL database:

```bash
cd backend
export DATABASE_URL=postgresql+asyncpg://postgres@127.0.0.1:55432/wolfee_dev
export REGISTRATION_INVITE_CODE=local-only COOKIE_SECURE=false REQUIRE_EMAIL_VERIFICATION=false
alembic upgrade head
python -m services.instrument_service       # instrument universe sync (762 instruments)
python -m services.history_backfill --dry-run
python -m services.history_backfill         # one year of daily history for BIST 100, S&P 500 and commodities
uvicorn main:app --port 8000
```

The history back-fill can be resumed: run it again and finished symbols are skipped. `--category bist100|sp500|commodity`, `--days` and `--limit` narrow it. Crypto history comes from its own daily job; gold history builds up daily.

## Deployment

On a push to `main`, the GitHub Actions workflow (`.github/workflows/deploy.yml`) runs the tests. It deploys only if they pass and the `FLY_API_TOKEN` repository secret is set; otherwise deploy by hand:

```bash
fly deploy -c fly.toml -a wolfee-analytic
```

- **Secrets:** `DATABASE_URL`, `REGISTRATION_INVITE_CODE` and, optionally, `GEMINI_API_KEY`. Names only; values live in Fly secrets.
- **Registration is invite-only.** Without `REGISTRATION_INVITE_CODE`, registration is closed.
- **No email provider yet.** Email verification and password reset are built but stay off until a provider is configured.
- **Release runbook:** release command output, history back-fill and the first-day checks are in [DEPLOYMENT.md §10](docs/agents/DEPLOYMENT.md).

Health check: [https://wolfee-analytic.fly.dev/healthz](https://wolfee-analytic.fly.dev/healthz)

## Security

- Passwords are hashed with bcrypt (cost 12). The server requires at least 10 characters and refuses common passwords.
- Server-side sessions in PostgreSQL in `HttpOnly`, `SameSite=Lax` cookies, `Secure` in production. Nothing sensitive is kept in `localStorage`.
- Double-submit CSRF tokens on every state-changing request.
- Per-IP rate limits:
  - auth endpoints: 10 requests per minute;
  - wrong invite codes: 5 per hour.
- Per-account lockout after 5 failed sign-ins: 1, 5, then 15 minutes.
- Generic auth responses that don't reveal whether an account exists.
- On Fly the client address comes only from `Fly-Client-IP`. Putting another proxy in front of the app requires changing that first.

These controls protect against targeted brute force, not against large volumetric attacks.

## How it is built

Four Claude Code agents build Wolfee, each on its own branch and worktree:
1. Architect and integration lead.
2. Backend.
3. Quantitative finance and AI.
4. Frontend.

Agent 1 reviews each branch, merges it into `integration`, runs the full verification and fast-forwards `main`. File ownership, API and database contracts, decisions and the verification log are in [docs/agents/](docs/agents/):
- [TEAM_STRUCTURE.md](docs/agents/TEAM_STRUCTURE.md)
- [COORDINATION.md](docs/agents/COORDINATION.md)
- [API_CONTRACT.md](docs/agents/API_CONTRACT.md)
- [DATABASE_CONTRACT.md](docs/agents/DATABASE_CONTRACT.md)
- [TESTING.md](docs/agents/TESTING.md)

## License

[MIT](LICENSE).

- `backend/ai/skills/` holds four method descriptions from [questflowai/investorskills](https://github.com/questflowai/investorskills), vendored unchanged at commit `2844d78`. They are under their own MIT license: [backend/ai/skills/LICENSE](backend/ai/skills/LICENSE), Copyright (c) 2026 Bob Xu.
- The IBM Plex fonts in `frontend/fonts/` are under the SIL Open Font License 1.1 ([OFL.txt](frontend/fonts/OFL.txt)).

Wolfee Analytics shows general information, not investment advice.
