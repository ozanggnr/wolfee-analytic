# Wolfee Analytics

**Live app:** [https://wolfee-analytic.fly.dev/](https://wolfee-analytic.fly.dev/)

The server sleeps when idle, so the first visit can take a few seconds. Market pages are open to everyone; creating an account needs an invite code.

Wolfee Analytics is a sophisticated financial data analysis platform designed to provide market insights, comprehensive market tracking, and intelligent stock evaluation for both BIST (Borsa Istanbul) and Global markets.

The system bridges the gap between raw market data and actionable financial intelligence, offering a unified dashboard for tracking stocks, commodities, Turkish Gold, and Exchange Rates. It now leverages AI to provide daily market insights and deep stock analysis.

## 🚀 Key Features

### 1. Comprehensive Market Tracking
-   **Dual Market Coverage**: Seamlessly tracks top liquid stocks from both **BIST 100** (Turkish Market) and **Global Markets** (US Tech, Pharma, Energy, etc.).
-   **Live & Cached Data**: Utilizes a smart hybrid caching system to deliver instant "Quick View" data while updating full market statistics in the background.
-   **Commodities Monitoring**: Tracking of essential commodities like Gold, Silver, Copper, and Crude Oil.

### 2. Intelligent Technical Analysis
-   **Automated Indicators**: Calculates key technical indicators; a value without enough data is shown as not available, never estimated:
    -   **RSI (Relative Strength Index)**: Identifies Overbought/Oversold conditions.
    -   **SMA (Simple Moving Averages)**: Tracks 20-day trends.
    -   **Volatility Analysis**: categorization of price movement risks.
-   **Opportunity Scanner**: A built-in logic engine that scans the market for favorable conditions (e.g., Oversold + Uptrend) and highlights potential buy opportunities.
-   **AI-Driven Insights**: Market summaries written from calculated figures. Without a Gemini key, a template produces the text and is labelled "Template". Generated text is general information, not investment advice.

### 3. Data Visualization & Reporting
-   **Interactive Dashboard**: A responsive, card-based UI that provides at-a-glance metrics (Price, Change %, Volume, High/Low).
-   **Dynamic Charting**: Integrated interactive charts for visualizing historical price performance over 1M, 1Y, and 5Y periods.
-   **Professional Reporting**:
    -   **Market Export**: Generates detailed Excel reports (Daily, Weekly, Monthly) with full technical breakdowns.
    -   **Portfolio Export**: Allows users to select specific stocks and export a snapshot report matching professional market standards.

## 🛠 Technical Architecture

Wolfee Analytics runs on a modern, high-performance architecture designed for speed and reliability.

### Backend Core (Python & FastAPI)
The backbone of the system is a robust **FastAPI** application that serves as the central data aggregator.
-   **Multi-Source Data Router**: A resilient scraping engine that fetches data from multiple financial providers, automatically falling back between sources (Yahoo Finance, yfinance, Google Finance) to ensure data continuity.
-   **Background Task Processing**: Utilizes asynchronous background workers to fetch and process heavy datasets without freezing the user interface.
-   **Smart Caching**: Implements time-based caching (TTL) to instantly serve frequent requests while keeping data fresh.

### Frontend Experience
A lightweight, high-performance interface built for clarity and speed.
-   **Dynamic Search & Filtering**: Client-side filtering allowing instant access to any stock.
-   **Responsive Design**: Desktop header from 1200px; below that (phones in both orientations, tablets) a bottom tab bar that hides while the on-screen keyboard is open.
-   **Asynchronous Loading**: Features a progressive loading system that displays critical data immediately (`Quick Load`) while populating deeper analytics incrementally.

### Data Integrity & Safety
-   **Rate Limit Protection**: Advanced throttling and delay mechanisms to respect third-party API limits.
-   **Error Resilience**: graceful error handling for missing charts or delisted assets, ensuring the platform remains stable even during partial data outages.

### 4. Secure Authentication, Portfolios & Watchlist
-   **Enterprise-Grade Authentication**:
    -   Password hashing using **bcrypt with cost factor 12** (`rounds=12`) with built-in salting.
    -   Invite-only registration. Email verification and password reset are implemented, but off in production until an email provider is configured.
    -   Strict **server-side password policy**: minimum 10 characters with common password blocklist validation.
    -   Complete **anti-enumeration protection**: generic responses that do not reveal whether an account exists.
-   **Brute-Force & Bot Defense**:
    -   Per-IP sliding-window rate limiting (10 req/min) on sensitive authentication endpoints.
    -   Per-account lockout with exponential backoff cooldowns: 1 min after 5 failures, 5 min after 6 failures, 15 min after 7+ failures.
    -   Invite-only registration: an invite code (`REGISTRATION_INVITE_CODE`) is required, with at most 5 rejected codes per IP per hour.
    -   Security audit logs recording failed attempts, source IPs, and timestamps.
-   **Session Security**:
    -   Server-side sessions stored in PostgreSQL `user_sessions` table for instant multi-device revocation.
    -   Stored strictly in `HttpOnly`, `Secure`, `SameSite=Strict` cookies (zero credentials in `localStorage` or `sessionStorage`).
    -   Double-Submit Cookie CSRF protection on all state-changing endpoints (`POST`, `PUT`, `DELETE`).
-   **Portfolio Ledger**:
    -   Transactions are the source of truth for holdings; entries are voided with a reversal, never erased.
    -   Every portfolio is visible only to its owner.
-   **Portfolio Watchlist & Performance Snapshot**:
    -   Persistent watchlist items mapped to authenticated accounts (`BIST100` and `US` stocks).
    -   Multi-tier market data enrichment from PostgreSQL cache and live provider fallbacks.
    -   **Analytical Summary Card**: Breakdown of Up/Down/Flat ticker counts, highlighted single biggest daily mover, overall portfolio daily % change, and individual ticker movement pills.
    -   60-second TTL server/client cache with live countdown timer and manual instant refresh.

## 🧪 Tests

```bash
# backend (Python 3.11, from the repository root)
python -m pytest backend/tests -q

# frontend (Node 24)
cd frontend && node --test
```

The full setup, including the PostgreSQL 16 tests, is in [docs/agents/TESTING.md](docs/agents/TESTING.md).

## 🚀 Deployment

The app runs on [Fly.io](https://fly.io) (`wolfee-analytic`, region `fra`) with PostgreSQL 16. One container serves the API and the frontend. Each deploy runs the database migrations and the instrument seed first.

On a push to `main`, the GitHub Actions workflow in `.github/workflows/deploy.yml` runs the tests and deploys only if they pass. Without the `FLY_API_TOKEN` repository secret the deploy is skipped with a warning; deploy by hand with `fly deploy --remote-only -c fly.toml -a wolfee-analytic`. Details: [docs/agents/DEPLOYMENT.md](docs/agents/DEPLOYMENT.md).

Health check: [https://wolfee-analytic.fly.dev/healthz](https://wolfee-analytic.fly.dev/healthz)

## 🛡️ Security Note

Rate limiting and account lockout protect against targeted brute-force attacks, not large volumetric DDoS attacks. On Fly, the client address comes only from `Fly-Client-IP`; `CF-Connecting-IP` and `X-Forwarded-For` are never trusted. Putting another proxy in front of the app requires changing that first.

---
*Wolfee Analytics is built for analysts, traders, and finance enthusiasts who require reliable, aggregated market data at their fingertips.*
