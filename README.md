<div align="center">

# 📊 Lior Analyzer

**Track an investment portfolio, compare it with the market, and ask an AI analyst about it.**

### 🌐 [Open the live site → lior-analyzer.onrender.com](https://lior-analyzer.onrender.com)

Sign in with Google, or click **"Continue as a guest"** to try it without an account.

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![JavaScript](https://img.shields.io/badge/JavaScript-vanilla-F7DF1E?logo=javascript&logoColor=black)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-Neon-4169E1?logo=postgresql&logoColor=white)
![Gemini](https://img.shields.io/badge/AI-Google%20Gemini-8E75B2?logo=googlegemini&logoColor=white)
![Render](https://img.shields.io/badge/Hosted%20on-Render-46E3B7?logo=render&logoColor=black)
![Google OAuth](https://img.shields.io/badge/Sign--in-Google%20OAuth-4285F4?logo=google&logoColor=white)

</div>

![Lior Analyzer - holdings, asset allocation chart and the AI analyst](docs/screenshot.png)

> **Note:** the site runs on Render's free plan, so after 15 minutes without visitors it goes to sleep. The first visit after that takes about a minute to load; after that it is fast.

---

## Highlights

- 📈 **Real-time prices** for stocks, ETFs, funds and crypto from Yahoo Finance, converted to shekels (₪) or dollars ($).
- 🍩 **Allocation chart** by asset or by asset type, with a holdings table you can edit.
- 📊 **Backtest vs. the market:** would today's portfolio have beaten 100% SPY or 100% QQQM over 1 month to 5 years?
- 🤖 **AI analyst (Google Gemini):** ask about risk, diversification or what to change; answers stream in word by word and remember the conversation.
- 🔐 **Google sign-in** with a private portfolio and chat per user, or **guest mode** with temporary data.
- 🌐 **Hebrew and English** (right-to-left and left-to-right), light and dark mode, and a layout for phone, tablet and desktop.
- 🛡️ **Security first:** sessions stored only as hashes, CSRF protection, a strict Content-Security-Policy, per-user data isolation, daily AI quotas, and a public [privacy policy](https://lior-analyzer.onrender.com/privacy).

---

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
| **Hosting** | **Render** web service (free plan, Frankfurt), defined in [`render.yaml`](render.yaml) | Deploys automatically on every merge into `main`; health check at `/healthz` |
| **Sign-in** | **Google OAuth 2.0 / OpenID Connect** (authorization-code flow, written by hand) | No passwords to store; only basic scopes (`openid email profile`) |
| **AI** | **Google Gemini** via `google-genai`: `gemini-3.6-flash` with `gemini-3.5-flash-lite` as fallback | Streaming answers, low "thinking" level for speed, automatic fallback between models |
| **Market data** | Yahoo Finance chart API | Live prices, exchange rates and dividend-adjusted history |

### How the server runs in production

1. **Deploy:** every merge into `main` on GitHub triggers a new deploy on Render. Render installs `requirements.txt` and starts `python -u server.py`, as described in [`render.yaml`](render.yaml).
2. **Settings:** secrets (Gemini key, database URL, Google client) come from Render's environment settings, never from the repository. The server **refuses to start** if Google sign-in, the database or an `https://` address is missing, so the public site can never run without accounts or with data that would be lost.
3. **Startup:** the server applies any new database migrations (numbered, each applied once), cleans up expired sessions and guests, and listens on the port Render gives it.
4. **Serving:** a threaded Python HTTP server answers each request: static files from `public/`, sign-in under `/auth/`, and the JSON API under `/api/`. Render's health check calls `/healthz`, which never touches the database.
5. **Database:** a small connection pool to Neon PostgreSQL (TLS only). Idle connections close after 2 minutes, so Neon can sleep and save free compute hours, and every connection is checked before use, so the server recovers by itself when Neon wakes up.
6. **Shutting down:** on each deploy Render sends `SIGTERM`; the server exits cleanly and closes its database connections.

> **Local development mode:** with no settings at all, the same code also runs on a laptop for development (one built-in user, a local SQLite file, no sign-in). It is never used on the live site, which requires the production settings above. See [Run it yourself](#run-it-yourself).

---

## Security

Security was designed in from the start, and the visitor-facing summary is shown on every screen ("Privacy & security" at the bottom of the page) and in the public [privacy policy](https://lior-analyzer.onrender.com/privacy).

| Area | What the code does |
|------|-------------------|
| **Authentication** | Google OpenID Connect with a one-time `state` (against login CSRF) and `nonce` (against token replay). The ID token is checked for issuer, audience, expiry, nonce and a verified email. No passwords are ever stored. |
| **Sessions** | A random 256-bit token in a cookie that is `HttpOnly`, `Secure` and `SameSite=Lax`. Only its **SHA-256 hash** is stored, so a copy of the database can't be used to sign in. Sessions last 30 days (guests: until the browser closes, at most 24 hours). |
| **Authorization** | Every API request is tied to the signed-in user, and every query is filtered by that user's portfolio. Another user's holding is answered with `404` (covered by the automated test). |
| **CSRF** | Requests that change data (`POST` / `PUT` / `DELETE`) are accepted only when their `Origin` matches the site. |
| **Injection & XSS** | All SQL uses parameters. The analyst's Markdown is rendered by a small renderer that escapes all HTML first. A strict **Content-Security-Policy** allows only the site's own scripts (no inline scripts). |
| **HTTP headers** | HSTS, `X-Frame-Options: DENY`, `frame-ancestors 'none'`, `nosniff`, `Referrer-Policy: same-origin`, `Permissions-Policy`, `Cross-Origin-Opener-Policy`, and a `Server` header without versions. |
| **Input limits** | Request bodies up to 200 KB, validated types and finite non-negative numbers, length limits, at most 200 assets per portfolio, and slow or stuck connections are dropped after 60 seconds. |
| **Abuse & cost limits** | Daily analyst limits per user (100), per guest (50) and for the whole site (480, just under the Gemini free quota); at most 300 live guests. |
| **Data in transit & at rest** | HTTPS only; the database connection always uses TLS (`sslmode=require` is added if missing); Neon encrypts data on disk. |
| **Secrets** | `GEMINI_API_KEY`, `DATABASE_URL` and `GOOGLE_CLIENT_SECRET` live only in Render's environment settings (or a local `.env` that is git-ignored). They never reach the browser, and database passwords are removed from every log line. |
| **Least exposure** | Only the `public/` folder is served (no directory listings); server code and config return `404`. Errors shown to users are short codes, and logs leave out query strings (sign-in codes). |
| **Your data, your choice** | Users can delete holdings, clear the chat, or **delete their whole account** (all data, immediately) with "Delete account" next to "Sign out", confirmed by typing `DELETE`. Guest data is deleted on exit or within a day. |

---

## Features in detail

### 📈 Real-time prices
- Any Yahoo Finance symbol works: US stocks (`AAPL`, `SPY`), Tel Aviv (`TEVA.TA`), crypto (`BTC-USD`) and more.
- Prices are converted to ILS with the live exchange rate. Prices quoted in a minor unit are converted too: TASE agorot, London pence (GBp), Johannesburg cents.
- The asset type (stock, ETF, mutual fund, crypto) is detected automatically from Yahoo's classification, and can be changed.
- **Cash** has its own form (a free-text name and an amount), and assets that are not on Yahoo can be added with a manual price.
- A 60-second server-side cache keeps the load on the data source low.

### 🍩 Allocation chart & holdings
- A donut chart of the portfolio by **asset** or by **asset type** (stocks, bonds, ETFs, mutual funds, crypto, cash, other), with the total value in the center.
- A holdings table with quantity, price, value and share of the portfolio, with edit and delete.
- Types are stored as language-neutral codes (`stocks`, `etf`, ...) and translated only for display.

### 📊 Performance vs. SPY / QQQM
- The **Compare** view answers: *would I have done better with 100% in SPY or in QQQM?* over 1 month, 6 months, 1 year or 5 years, with a line chart and a one-line summary.
- It backtests **today's holdings** over the period, using **dividend-adjusted** prices and the **historical exchange rate** of the selected currency. Cash and assets without history keep a constant value.

### 🤖 The AI analyst (Google Gemini)
- Ask anything about the portfolio, or pick a preset question. The portfolio summary (holdings, values, allocation, in the selected currency) is attached to every question automatically; the user's name and email are never sent.
- Answers **stream** word by word and arrive in the **language of the question**. A Hebrew answer reads right-to-left even on the English page.
- **Conversation memory:** the full chat is saved in the database, and the last **10 turns** are sent with each question as a sliding context window.
- **Two models, because of the free quotas:** Gemini 3.6 Flash allows only 20 requests a day on the free tier and Gemini 3.5 Flash-Lite allows 500 ([AI Studio → Rate limit](https://aistudio.google.com/rate-limit)). Visitors get Flash while its daily quota lasts, then Flash-Lite; the owner gets Flash-Lite, so Flash stays for visitors. Each model is the other's fallback (overload, quota or a 25-second timeout), and a model that ran out of its daily quota is skipped until the quota resets at midnight Pacific time.
- **Daily limits:** 100 questions per signed-in user, 50 per guest, 480 for the whole site (all configurable). A line under the question box appears when 5 or fewer are left. A question that got no answer isn't counted.
- ⚠️ The analysis is for educational purposes only and is not investment advice.

### 🔐 Accounts, guests and sign-in
- **Google sign-in:** each user gets a private portfolio and chat. Only name, email and Google account id are kept.
- **Guest mode:** "Continue as a guest" gives a temporary portfolio linked to one browser. It is deleted on "Exit and delete", or within a day after the browser closes. Signing in with Google from guest mode keeps the guest portfolio if the account is still empty.
- **Delete account:** next to "Sign out", a signed-in user can delete the account and all its data at any time. A dialog asks them to type `DELETE` first, so it can't happen by accident.
- **Open or invite-only:** the live site is open to everyone (`OPEN_SIGNUPS=true`). Without it, only `OWNER_EMAIL` and `ALLOWED_EMAILS` can sign in, and guests aren't offered.

### 🌐 Hebrew / English, ₪ / $
- One click switches the whole site between Hebrew (RTL) and English (LTR): text, number and date formats, chart labels. All text lives in `public/locales/he.json` and `en.json`.
- A ₪ / $ switch shows every amount in shekels or dollars with the live USD/ILS rate; amounts are entered in the selected currency and stored in shekels.
- Both choices are remembered in the browser.

### 📱 Responsive layout
- Wide screens (1280px and up): three columns - holdings, chart and the analyst.
- Tablets: holdings and chart side by side, the analyst below.
- Phones: one column, a compact table, and the page never scrolls sideways.

---

## Database schema

| Table | Columns |
|-------|---------|
| `users` | `id` (PK), `google_sub` (Google's account id, unique; `guest:<random>` for guests), `email`, `name`, `created_at`, `last_login_at`, `is_guest` (1 = temporary guest) |
| `sessions` | `token_hash` (PK, SHA-256 of the cookie token), `user_id` (FK → users), `expires_at` (Unix time) |
| `portfolios` | `id` (PK), `name`, `created_at`, `user_id` (FK → users, one portfolio per user) |
| `holdings` | `id` (PK), `portfolio_id` (FK → portfolios), `symbol`, `asset_type` (type code, e.g. `etf`), `quantity`, `unit_price` |
| `chat_messages` | `id` (PK), `portfolio_id` (FK → portfolios), `role` (`user` \| `assistant`), `content`, `created_at` |
| `analyst_usage` | `day` (`YYYY-MM-DD`, Pacific time, like Gemini's quota), `user_id`, `is_guest`, `count` - analyst questions per user per day, for the daily limits (kept 7 days; no foreign key, so a deleted guest still counts toward the day's totals) |
| `schema_version` | `version` - the schema changes already applied |

The same schema is used in SQLite and PostgreSQL (in PostgreSQL, ids are identity columns, numbers are `DOUBLE PRECISION` and dates are `TIMESTAMPTZ`).

Each user's portfolio is created automatically the first time they use the app. Deleting a user deletes their sessions, portfolio, holdings and chat (`ON DELETE CASCADE`). `unit_price` is the last known price in ILS (from Yahoo Finance or entered manually).

## API

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/auth/login` | Starts Google sign-in (redirects to Google) |
| `GET` | `/auth/callback` | Google returns here; starts the session and redirects to `/` (or to `/?auth_error=...`) |
| `POST` | `/auth/logout` | Sign out (a guest's data is deleted) |
| `POST` | `/auth/guest` | Enter as a guest (only with `OPEN_SIGNUPS=true`): a temporary session cookie that ends when the browser closes, at most 24 hours (`503 guests_busy` when 300 guests are active) |
| `GET` | `/privacy` | The public privacy policy page (no sign-in needed) |
| `GET` | `/healthz` | Health check for the hosting service (`{"ok": true}`, no database access) |
| `GET` | `/api/me` | The signed-in user and their analyst questions left today (`{"user": {...}, "auth": true, "quota": {"limit": 100, "remaining": 97}}`) |
| `GET` | `/api/quote?symbol=AAPL` | Live price from Yahoo Finance, converted to ILS, plus the asset class (`instrumentType`). Also used for the USD/ILS rate (`USDILS=X`) |
| `GET` | `/api/compare?range=1y&currency=ILS` | Portfolio vs. 100% SPY / 100% QQQM returns (`range`: `1mo`, `6mo`, `1y`, `5y`; `currency`: `ILS`, `USD`) |
| `GET` | `/api/portfolio` | The portfolio and its holdings |
| `POST` | `/api/holdings` | Add a holding (at most 200 per portfolio) |
| `PUT` | `/api/holdings/<id>` | Update a holding |
| `DELETE` | `/api/holdings/<id>` | Delete a holding |
| `POST` | `/api/analyze` | Ask the analyst (`{"question": "...", "lang": "he", "currency": "ILS"}`). The answer is streamed as NDJSON lines: `{"delta": "..."}` pieces, then `{"done": true, "quota": {...}}`. A reached daily limit returns `429` with `quota_user`, `quota_guests` or `quota_site` |
| `GET` | `/api/history?limit=100` | Recent chat messages |
| `DELETE` | `/api/history` | Clear the chat history |
| `DELETE` | `/api/account` | Delete the signed-in account and all its data (sessions, portfolio, holdings, chat), and clear the cookie |
| `GET` | `/api/status` | Whether the analyst (API key), Google sign-in and guest entry are available |

---

## Run it yourself

The live site needs nothing from you. To run your own copy (for development, or your own deployment):

**Requirements:** Python 3.10+

```bash
git clone https://github.com/Lior5453/Lior-Analyzer.git
cd Lior-Analyzer
pip install -r requirements.txt
cp .env.example .env          # Windows PowerShell: Copy-Item .env.example .env
python server.py              # then open http://localhost:8000
```

With an empty `.env` the app runs in **local development mode**: no sign-in (one built-in user), data in a local SQLite file (`data/portfolio.db`, git-ignored), and everything except the analyst works. Fill in the sections of `.env` to add each piece:

1. **The AI analyst:** create a free key in [Google AI Studio](https://aistudio.google.com/apikey) and set `GEMINI_API_KEY`.
2. **A cloud database:** a Neon connection string in `DATABASE_URL` (see below).
3. **Google sign-in:** an OAuth client in `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` (see below).

Values go right after `=`, with no spaces or quotes. Restart the server after changing `.env` or `server.py`; changes in `public/` need only a browser refresh.

> Keep `.env` private: it is git-ignored and must never be committed. If a key is ever exposed, delete it and create a new one.

### Settings (environment variables)

All settings are read from environment variables: on Render from the service's **Environment** page, locally from `.env` (variables already set in the environment take precedence).

| Variable | Required | What it does |
|----------|----------|--------------|
| `GEMINI_API_KEY` | For the analyst | Google Gemini API key. Without it, everything except the analyst works |
| `DATABASE_URL` | No | PostgreSQL connection string (e.g. Neon). Empty = local SQLite file `data/portfolio.db` |
| `PORT` | No | The port the server listens on (default `8000`; Render sets it) |
| `HOST` | No | The address the server listens on: `127.0.0.1` (only this computer) by default, `0.0.0.0` on Render (detected automatically) |
| `GEMINI_MODEL` | No | The analyst's main model, used first for visitors (default `gemini-3.6-flash`) |
| `GEMINI_LIGHT_MODEL` | No | The backup model when the main one is out of quota, and the owner's first model (default `gemini-3.5-flash-lite`) |
| `GEMINI_THINKING_LEVEL` | No | `minimal`, `low` (default), `medium` or `high` |
| `GOOGLE_CLIENT_ID` | For sign-in | Google OAuth client id. Without it (and the secret) the server runs in local mode, with no sign-in |
| `GOOGLE_CLIENT_SECRET` | For sign-in | Google OAuth client secret |
| `PUBLIC_URL` | No | The site's address (default: Render's `RENDER_EXTERNAL_URL` on Render, `http://localhost:<PORT>` locally). Google returns to `PUBLIC_URL/auth/callback`, and cookies are HTTPS-only when it starts with `https://` |
| `OWNER_EMAIL` | No | Your Google email: always allowed to sign in, with no daily analyst limit, and answered by Flash-Lite first |
| `ALLOWED_EMAILS` | No | Comma-separated emails allowed to sign in, besides the owner (invite-only) |
| `ANALYST_DAILY_LIMIT` | No | Analyst questions per signed-in user per day (default `100`) |
| `GUEST_DAILY_LIMIT` | No | Analyst questions per guest per day (default `50`) |
| `GUESTS_DAILY_TOTAL` | No | Analyst questions for all guests together per day (default: the same as `ANALYST_DAILY_TOTAL`, i.e. no separate cap for guests) |
| `ANALYST_DAILY_TOTAL` | No | Analyst questions for the whole site per day (default `480`; the owner isn't counted). Keep it a little below the two models' requests per day (RPD) together: Google no longer publishes fixed free-tier numbers, and [AI Studio → Rate limit](https://aistudio.google.com/rate-limit) shows your project's numbers. The quota is per Google Cloud project, not per key |
| `OPEN_SIGNUPS` | No | `true` = anyone with a Google account can sign in, and guests can enter without signing in. Default: only the owner and `ALLOWED_EMAILS` |

### Google sign-in (OAuth client)

Without these settings the app runs in local mode (no sign-in). To turn on sign-in, create a Google OAuth client once (free):

1. Open the [Google Cloud Console](https://console.cloud.google.com/) and create a project (e.g. "Lior Analyzer").
2. Go to **Google Auth Platform** and click **Get started**: enter the app name and your email, choose **External** as the audience, and finish.
3. Under **Audience**, add your own Gmail address as a **test user**. While the app is in "Testing", only test users can sign in; click **Publish app** when the site goes public (see Deploy to Render).
4. Under **Clients**, click **Create client** → application type **Web application**. Under **Authorized redirect URIs** add `http://localhost:8000/auth/callback` (and later the hosted site's `https://.../auth/callback`). Click **Create**.
5. Copy the **Client ID** and **Client secret** into your `.env`, with your email as the owner:

   ```
   GOOGLE_CLIENT_ID=...apps.googleusercontent.com
   GOOGLE_CLIENT_SECRET=...
   OWNER_EMAIL=you@gmail.com
   ```

6. Restart the server (the startup message says `Sign-in: Google`) and open http://localhost:8000. Sign in with your Google account.

> The client secret is private, like an API key: keep it only in `.env`. A new redirect URI can take a few minutes to start working at Google ([Google's guide](https://support.google.com/cloud/answer/15549257)).

### Cloud database (Neon)

By default the data is stored in the local file `data/portfolio.db`. To store it in a free cloud PostgreSQL database instead:

1. Sign up at [Neon](https://neon.com) and create a project. Pick the region **AWS Europe Central 1 (Frankfurt)**, the closest to Israel and the same region as the Render server.
2. On the project dashboard click **Connect** and copy the **direct** connection string (with "Connection pooling" off: the server keeps its own small pool of connections). It looks like `postgresql://user:password@ep-....eu-central-1.aws.neon.tech/neondb?sslmode=require`.
3. Add it to your `.env` file:

   ```
   DATABASE_URL=postgresql://...
   ```

4. Restart the server. The startup message shows which database is used (`Database: PostgreSQL (...)` or `Database: SQLite (...)`), and the tables are created automatically.

> The connection string contains a password: keep it only in `.env` (never committed). Remove the line to go back to the local file. Data saved in the local file isn't copied to the cloud database automatically.

### Deploy to Render

The live site runs on Render's free plan, in Frankfurt next to the Neon database, **open to everyone with the link**: visitors sign in with Google or enter as a guest. `render.yaml` in this repository describes the service (including `OPEN_SIGNUPS=true`), so Render sets it up by itself. Before you start, have the Neon database and the Google OAuth client ready (see above), and your `.env` values at hand.

1. Sign up at [Render](https://render.com) with your GitHub account, and allow it to access this repository.
2. Click **New** → **Blueprint**, pick this repository and click **Apply**. Render reads `render.yaml` and asks for the secret values: paste each one from your `.env` **without quotes** (`GEMINI_API_KEY`, `DATABASE_URL`, `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `OWNER_EMAIL`). The daily analyst limits use their defaults; to change one, add it later under **Environment**.
3. Wait for the first deploy to finish. The site's address appears at the top of the service page, e.g. `https://lior-analyzer.onrender.com`.
4. In the Google Cloud Console, under **Google Auth Platform** → **Clients** → your client, add the redirect URI `https://<your-address>/auth/callback` and save.
5. Under **Google Auth Platform** → **Branding**, fill in what Google needs before publishing: the **App name** (`Lior Analyzer`), a **User support email**, the **Application home page** (`https://<your-address>`), the **Application privacy policy link** (`https://<your-address>/privacy`), under **Authorized domains** your site's full address without `https://` (e.g. `lior-analyzer.onrender.com`; `onrender.com` alone isn't accepted, because every Render site shares it), and a **Developer contact** email. Save.
6. Under **Google Auth Platform** → **Audience**, click **Publish app**, so any Google account can sign in, not only test users. (With only the basic sign-in permissions - name and email - Google doesn't require a review.)
7. Open the site, sign in, and try "Continue as a guest" in a private window.

Every merge into `main` deploys the new version automatically.

**Invite-only instead:** in Render, under **Environment**, set `OPEN_SIGNUPS` to `false` and list the invited emails in `ALLOWED_EMAILS` (comma-separated). Guests are then not offered.

**If the deploy fails:** open the service in Render → **Logs**. The server prints a clear reason when it refuses to start: a missing setting (it lists which), or a database it can't reach (check `DATABASE_URL`). Values pasted with surrounding quotes, or Neon's `psql '...'` snippet instead of the bare connection string, are accepted: the server cleans them up. Database passwords are hidden in the logs.

**How the server behaves on Render:**
- It listens on all addresses (`0.0.0.0`) on the port Render gives it, and takes its public address from Render (`RENDER_EXTERNAL_URL`).
- **It refuses to start** without Google sign-in, `DATABASE_URL` and an `https://` address, so the site is never opened without accounts or with data that would be lost on restart.
- `/healthz` answers Render's health check without touching the database, so it never wakes Neon up.
- Security headers on every response (see [Security](#security)).
- **Free plan limits:** the site sleeps after 15 minutes without visitors, and the first visit after that takes about a minute. The free plan includes 750 hours a month and 5 GB of outgoing traffic, far more than this site needs.

---

## Project structure

```
Lior-Analyzer/
├── server.py            # Python server: static files, REST API, sign-in, data layer (PostgreSQL / SQLite), Gemini & Yahoo Finance
├── public/              # Front end (the only folder served to the browser)
│   ├── index.html       # Page structure (all text comes from the locale files)
│   ├── app.js           # Client logic: sign-in screen, holdings, charts, comparison, currency, analyst chat
│   ├── i18n.js          # Loads the translation files and switches language
│   ├── preload.js       # Sets the page direction before first paint
│   ├── styles.css       # Styling (light and dark mode, responsive layout)
│   ├── privacy.html     # The public privacy policy (served at /privacy)
│   └── locales/
│       ├── en.json      # All English UI text
│       └── he.json      # All Hebrew UI text
├── tests/
│   └── smoke_test.py    # Automated security and flow checks (see Testing)
├── docs/
│   └── screenshot.png   # Screenshot used in this README
├── render.yaml          # Render Blueprint: how the live site is built and run
├── requirements.txt     # Python dependencies
├── .env.example         # Settings template with setup steps (copy to .env, never commit .env)
└── .gitignore
```

## Code conventions

- All code, identifiers and comments are in **English**; Hebrew appears only in the translation file `he.json`.
- Every Python function and class has a docstring, and every main JavaScript function has a comment saying what it does. Comments explain *why* where the code alone isn't clear (security checks, limits, database differences).
- **All user-facing text lives in `public/locales/`.** `index.html` has no text of its own (it uses `data-i18n` attributes), and `app.js` uses `t("key")`. To change a string, edit the same key in both files and bump `LOCALES_VERSION` in `i18n.js`.
- Schema changes are numbered migrations in `server.py` (`MIGRATIONS`), applied once each on startup and recorded in `schema_version`.

## Testing

**Automated:** `python tests/smoke_test.py` starts the server on port 8765 with a fake Google sign-in and a separate SQLite file, and checks:
users can't see, change or delete each other's data; CSRF and forged sign-in protection; input validation (including a negative `Content-Length`); security headers; that `.env` and `server.py` are never served; the guest flow (enter, exit and delete, sign in and keep the portfolio, expiry cleanup, the guest limit); account deletion; and sign-out. It prints `PASS` / `FAIL` per check and ends with `FAILURES: []`. To run it against PostgreSQL: `python tests/smoke_test.py "postgresql://..."` (a **test** database only: the check adds test users).

**By hand:** check the main flows at phone, tablet and desktop widths, in both languages: add a holding by symbol, add cash, edit, delete, switch to "by type", open "Compare", switch ₪ / $, and ask the analyst in Hebrew and in English.

---

<div align="center">

Built by **Lior Rubin** · [Live site](https://lior-analyzer.onrender.com) · [Privacy policy](https://lior-analyzer.onrender.com/privacy)

</div>
