<div align="center">

# 📊 Lior Analyzer

**A full-stack investment portfolio tracker with an AI analyst.**
Live market prices, a backtest against the S&P 500 and Nasdaq-100, and Google Gemini answers grounded in your real numbers.

### 🌐 [Live site: lior-analyzer.onrender.com](https://lior-analyzer.onrender.com) · ▶ [1-minute demo video](docs/demo.mp4)

Sign in with Google, or click **"Continue as a guest"** to try it without an account.

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![JavaScript](https://img.shields.io/badge/JavaScript-vanilla-F7DF1E?logo=javascript&logoColor=black)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-Neon-4169E1?logo=postgresql&logoColor=white)
![Gemini](https://img.shields.io/badge/AI-Google%20Gemini-8E75B2?logo=googlegemini&logoColor=white)
![Render](https://img.shields.io/badge/Hosted%20on-Render-46E3B7?logo=render&logoColor=black)
![Google OAuth](https://img.shields.io/badge/Sign--in-Google%20OAuth-4285F4?logo=google&logoColor=white)

<img src="docs/dashboard-final.png" width="760" alt="The dashboard of a signed-in user: summary cards, the allocation chart, an AI analyst answer, the holdings table and the add-asset form">

</div>

## At a glance

| | |
|---|---|
| **What** | A web app for a personal investment portfolio: holdings with live prices, allocation charts, a backtest against the market, and an AI analyst |
| **Scope** | Designed, built, tested and deployed end to end: back end, database, auth, AI integration, front end and hosting |
| **Back end** | Python 3 standard library (`http.server`), hand-written REST API, sessions and Google OpenID Connect; PostgreSQL (Neon) in production, SQLite locally |
| **Front end** | Vanilla JavaScript, HTML and CSS, no framework or build step; hand-drawn SVG charts; Hebrew (RTL) and English (LTR) |
| **AI** | Google Gemini with streamed answers, conversation memory and automatic fallback between two models |
| **Quality** | 50+ end-to-end security checks and 100+ real-browser UI checks (Playwright), strict Content-Security-Policy, deploy on every merge |

> The site runs on Render's free plan, which by default puts a service to sleep after 15 idle minutes. An [UptimeRobot](https://uptimerobot.com) monitor visits the site every 5 minutes, so it stays awake and opens right away.

## What it does

- 📈 **Live prices** for any Yahoo Finance symbol (US and Tel Aviv stocks, ETFs, funds, crypto), in ₪ or $, with the asset type detected automatically. The whole portfolio is updated when the dashboard opens and then every minute; a price typed by hand is kept.
- 📊 **Backtest vs. the market:** would today's portfolio have beaten 100% SPY or 100% QQQM over 1 month to 5 years? Uses dividend-adjusted prices and historical exchange rates.
- 🤖 **AI analyst (Google Gemini):** answers stream in word by word, in the language of the question, and remember the last 10 exchanges.
- 📋 **Dashboard:** summary cards (value, 12-month return vs. the S&P 500, largest holding, leading asset type), an allocation chart by asset or type, and an editable holdings table.
- 🔐 **Accounts:** Google sign-in with a private portfolio per user, a guest mode without an account (with a **one-click sample portfolio**), and account deletion from the ⚙ settings menu.
- ✨ **Landing page** for visitors, with scroll-driven animations built from sample data (and turned off when the system asks to reduce motion).
- 🌐 **Hebrew and English**, a dark "neon glass" design, and a responsive layout for phone, tablet and desktop.

## Architecture

```mermaid
flowchart LR
    U["Browser<br/>HTML · CSS · vanilla JS<br/>Hebrew / English"] -- "HTTPS (JSON + streamed NDJSON)" --> S

    subgraph Render["Render · Frankfurt (free web service)"]
        S["Python server<br/>server.py<br/>static files · REST API · sessions"]
    end

    S -- "TLS · connection pool" --> DB[("Neon PostgreSQL<br/>Frankfurt")]
    S -- "OAuth 2.0 / OpenID Connect" --> G["Google Sign-In"]
    S -- "streamed answers" --> AI["Google Gemini<br/>3.6 Flash → 3.5 Flash-Lite"]
    S -- "prices & history" --> Y["Yahoo Finance"]
    GH["GitHub (main)"] -- "auto-deploy on merge" --> Render
```

**How a request flows:** the browser loads static files from `public/` and calls the JSON API. The server checks the session cookie, reads or changes **only that user's** rows in PostgreSQL, and fetches market data from Yahoo Finance (cached). For the analyst it builds a summary of the portfolio plus the last 10 conversation turns, sends them to Gemini, and streams the answer back to the browser as it is written.

| Layer | Technology | Why |
|-------|------------|-----|
| **Front end** | HTML, CSS, vanilla JavaScript (no frameworks or build step), SVG charts | Small, fast, and every line is understood; the charts are drawn by hand in SVG |
| **Back end** | Python 3 standard library `http.server` (threaded) | No web framework: routing, sessions, security headers and streaming are written explicitly |
| **Database** | **Neon** serverless PostgreSQL (`psycopg` 3 + `psycopg-pool`); SQLite for local development | Managed Postgres in the same region as the server; the pool lets Neon sleep when idle |
| **Hosting** | **Render** web service (free plan, Frankfurt), defined in [`render.yaml`](render.yaml) | Deploys automatically on every merge into `main`; health check at `/healthz`; kept awake by an UptimeRobot ping every 5 minutes |
| **Sign-in** | **Google OAuth 2.0 / OpenID Connect** (authorization-code flow, written by hand) | No passwords to store; only basic scopes (`openid email profile`) |
| **AI** | **Google Gemini** via `google-genai`: `gemini-3.6-flash` with `gemini-3.5-flash-lite` as fallback | Streaming answers, low "thinking" level for speed, automatic fallback between models |
| **Market data** | Yahoo Finance chart API | Live prices, exchange rates and dividend-adjusted history |


## Engineering highlights

- **No framework, on purpose.** The server is the Python standard library's `http.server`, and the front end is vanilla JavaScript with hand-drawn SVG charts. Routing, sessions, the OAuth flow, streaming and security headers are written explicitly, so every line is understood.
- **Streaming AI answers.** The server streams Gemini's answer to the browser as NDJSON while it is generated. It fetches the first piece before replying, so if the main model fails or is out of quota, it falls back to the second model without the user noticing. If the main model is only slow (4 s without a first word), the second one is asked in parallel and the faster answer wins; the slow model is then skipped for 5 minutes. A `Server-Timing` header shows which model answered and how fast.
- **Built around free-tier limits.** Gemini Flash allows 20 requests a day and Flash-Lite 500, so visitors get Flash first and the owner gets Flash-Lite. A model that ran out of its daily quota is skipped until midnight Pacific time. Daily limits per user (100), per guest (50) and for the whole site (480) are counted atomically in the database, and a question that got no answer is refunded.
- **One codebase, two databases.** PostgreSQL (Neon) in production and SQLite for local development, behind a small adapter, with numbered schema migrations applied once on startup. The connection pool closes idle connections so Neon can sleep and save free compute hours.
- **Tested like a product.** `tests/smoke_test.py` attacks the API (cross-user access, CSRF, forged sign-in links, input validation), and `tests/ui_test.py` drives a real Chromium through every button on desktop, tablet and phone, with Google, Yahoo Finance and Gemini faked so it runs offline.
- **Safe to deploy.** The server refuses to start publicly without sign-in, a database and an HTTPS address, so the live site can never run without accounts or with data that would be lost on restart. Every merge into `main` deploys automatically to Render.

## Security

The visitor-facing summary is on every screen ("Privacy & security" at the bottom of the page) and in the public [privacy policy](https://lior-analyzer.onrender.com/privacy).

| Area | What the code does |
|------|--------------------|
| **Sign-in** | Google OpenID Connect (authorization-code flow). A one-time random `state` (against login CSRF) and `nonce` (against replay) are kept in a short-lived cookie and compared in constant time. The ID token is fetched directly from Google over HTTPS with the client secret, and its issuer, audience, expiry, nonce and **verified email** are checked. No passwords are ever stored. |
| **Who may sign in** | The live site is open to everyone; with `OPEN_SIGNUPS` off, only `OWNER_EMAIL` and the emails in `ALLOWED_EMAILS` can sign in, and guest mode is off. |
| **Sessions** | A random 256-bit token in an `HttpOnly`, `SameSite=Lax` cookie (`Secure` over HTTPS), valid for 30 days. Only its **SHA-256 hash** is stored, so a copy of the database can't be used to sign in. "Sign out" deletes the session on the server too, and expired sessions are cleaned up automatically. |
| **Authorization** | Every query is scoped to the signed-in user's own portfolio; asking for another user's holding answers `404`, as if it didn't exist. |
| **CSRF** | `POST` / `PUT` / `DELETE` requests are accepted only when their `Origin` (or `Referer`) is the site itself, on top of the `SameSite` cookie. |
| **Injection & XSS** | Parameterized SQL everywhere. User text (asset names, questions) is inserted with `textContent`, and the analyst's Markdown is rendered only after escaping all HTML. |
| **Browser lockdown** | A strict **Content-Security-Policy**: scripts, styles, fonts, images and connections only from the site itself (`default-src 'self'`, no inline scripts, `object-src 'none'`, `base-uri` and `form-action` limited to the site). No analytics, trackers or outside fonts: the fonts are self-hosted, so visitors' browsers talk to no one else. |
| **HTTP hardening** | HSTS (one year, over HTTPS), `frame-ancestors 'none'` and `X-Frame-Options: DENY` (no clickjacking), `nosniff`, `Referrer-Policy: same-origin`, a `Permissions-Policy` that turns off camera, microphone, location and payments, `Cross-Origin-Opener-Policy`, `Cache-Control: no-store` on private data, no server version header, and only the `public/` folder is served. |
| **Abuse limits** | Request bodies up to 200 KB, input types and lengths validated, at most 200 assets per portfolio and 300 guests at once, slow connections dropped after 60 s, and daily AI question limits (per user, per guest and for the whole site). |
| **Privacy toward the AI** | Only a summary of the portfolio (assets, values, allocation) is sent to Gemini with a question; never the user's name or email. |
| **Secrets** | API keys and the database URL live only in Render's environment settings (or a git-ignored `.env`), never reach the browser, and database passwords are masked in every log line. The database connection always uses TLS. |
| **User control** | Delete any asset, clear the chat, or delete the whole account from the ⚙ menu (confirmed by typing `DELETE`; all the user's data is removed with it). A guest's data is deleted on "Exit and delete", or automatically within 24 hours. |

## Run it locally

**Requirements:** Python 3.10+

```bash
git clone https://github.com/Lior5453/Lior-Analyzer.git
cd Lior-Analyzer
pip install -r requirements.txt
python server.py              # then open http://localhost:8000
```

With no settings, the app runs in **local development mode**: one built-in user, no sign-in, and a local SQLite file. Everything except the AI analyst works. To add the analyst, Google sign-in, a cloud database or your own Render deployment, copy `.env.example` to `.env` and follow [docs/SETUP.md](docs/SETUP.md).

## Testing

```bash
python tests/smoke_test.py                        # SQLite, no accounts or keys needed
python tests/smoke_test.py "postgresql://..."     # the same checks against an empty TEST PostgreSQL database

pip install playwright && playwright install chromium
python tests/ui_test.py                           # clicks through the whole site in a real browser (100+ checks)
python tests/ui_test.py --serve                   # only start the test server, to look around at http://localhost:8766
python tests/capture_media.py                     # remake the dashboard screenshots and docs/demo.mp4 (needs ffmpeg)
```

The smoke test starts the server with a fake Google sign-in and runs 50+ end-to-end checks: users can't read, change or delete each other's data; CSRF and forged sign-in links are rejected; input validation and security headers; `.env` and server code are never served; the full guest flow (enter, exit, sign in and keep the portfolio, expiry cleanup, guest cap); live price updates and the sample portfolio; the race between the two Gemini models; and account deletion (every row of the user is gone, every browser is signed out, other users are untouched). It ends with `FAILURES: []`.

The UI test runs the real server with fake Google sign-in, fake Yahoo Finance prices and a fake Gemini, then uses a real Chromium to click every button: the landing page's animations and language switch, guest mode, the sample portfolio, live price updates, the settings menu (opening, closing with Escape or a click outside, language, currency), adding / editing / deleting assets (including cash), the summary cards, every chart view and comparison range, the analyst (suggested questions, typed questions, history after reload, clearing), signing in with Google, deleting the account, the privacy page, and, on a phone and a tablet with the real Content-Security-Policy, no sideways scrolling and a settings menu that fits the screen. It fails on any JavaScript error.

## Project structure

```
Lior-Analyzer/
├── server.py            # HTTP server: REST API, Google sign-in, sessions, data layer, Gemini and Yahoo Finance
├── public/              # Front end (the only folder served to the browser)
│   ├── index.html       # Page structure (no text of its own: all text comes from locales/)
│   ├── app.js           # Holdings, summary cards, charts, comparison, currency, analyst chat, account controls
│   ├── landing.js       # The landing page's animations (sample data only)
│   ├── i18n.js          # Loads the translation files and switches language and direction
│   ├── preload.js       # Sets the page direction before first paint
│   ├── styles.css       # The dark "neon glass" design, animations, responsive layout
│   ├── fonts/           # Heebo, Space Grotesk and JetBrains Mono, self-hosted (the CSP allows no outside fonts)
│   ├── favicon.svg      # The site icon
│   ├── privacy.html     # Public privacy policy (served at /privacy)
│   └── locales/         # en.json and he.json: every user-facing string
├── tests/
│   ├── smoke_test.py    # End-to-end security and flow checks (no browser)
│   ├── ui_test.py       # Clicks through the whole site in a real browser (Playwright)
│   └── capture_media.py # Makes the README's screenshots and demo video
├── docs/                # SETUP.md (run, deploy), REFERENCE.md (features, schema, API), screenshots, demo.mp4
├── render.yaml          # Render Blueprint: how the live site is built and run
├── requirements.txt     # Python dependencies (Gemini SDK, PostgreSQL driver)
└── .env.example         # Settings template (copy to .env, which is git-ignored)
```

All code and comments are in English; Hebrew appears only in the translation files (and as test data). Every Python function has a docstring, and every main JavaScript function has a comment.

## Documentation

- [docs/SETUP.md](docs/SETUP.md): run locally, all settings, Google OAuth client, Neon database, deploy to Render.
- [docs/REFERENCE.md](docs/REFERENCE.md): every feature in depth, the database schema and the full HTTP API.

---

<div align="center">

Built by **Lior Rubin** · [Live site](https://lior-analyzer.onrender.com) · [Privacy policy](https://lior-analyzer.onrender.com/privacy)

</div>
