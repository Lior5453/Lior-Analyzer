# Portfolio Analyzer

A web app for tracking and analyzing a personal investment portfolio: enter your holdings, see the allocation in a chart, compare your performance against 100% SPY / QQQM, and ask an analyst powered by **Google Gemini AI** questions about your portfolio. Available in **Hebrew and English**, with amounts in **shekels or dollars**. Each user **signs in with Google** and gets a private portfolio and chat; on your own computer it also runs with no sign-in at all.

![Portfolio Analyzer - English view with holdings, asset allocation chart and the analyst](docs/screenshot.png)

---

## Features

### 📈 Real-time prices
- Prices for stocks, ETFs, crypto and more are fetched **in real time from the Yahoo Finance API** (`query1.finance.yahoo.com`).
- Any Yahoo symbol is supported: US stocks (`AAPL`, `SPY`), Tel Aviv Stock Exchange (`TEVA.TA`), crypto (`BTC-USD`) and more.
- **Automatic conversion to ILS (₪)** using the latest exchange rate (also from Yahoo). Prices quoted in a currency's minor unit are converted: TASE shares in agorot, London shares in pence (GBp), Johannesburg shares in cents. Prices are stored in ILS and can be displayed in USD (see below).
- 60-second server-side cache to avoid overloading the data source.

### 🧩 Layout
- Three columns side by side on wide screens (1280px and up): **holdings** (add an asset + table, the widest column), **chart**, and **the analyst**.
- Medium screens: holdings and chart side by side, the analyst below at full width.
- The holdings table is compact (stacked edit / delete buttons, long asset and type names wrap), so the edit / delete buttons always stay visible. If it is ever wider than its column it scrolls sideways inside its card - the page itself never does.
- Phones: one column; the holdings table also hides quantity and price (shown when editing), and the page never scrolls sideways.

### 🍩 Portfolio allocation chart
- A donut chart showing the **portfolio allocation in percentages**, with the total value in the center.
- Three views, each with its own title: **Asset allocation** (by asset), **Type allocation** (by asset type) and **Compare** (see below). The title and view buttons stay in place when switching.
- A holdings table with quantity, price, value and percentage of the portfolio, including edit and delete. Cash rows show only their value.
- Holdings are saved in a database (a local **SQLite** file, or a cloud **PostgreSQL** database such as Neon), so they persist across refreshes, browsers and server restarts.

### 🏷️ Asset types
- Supported types: **stocks, bonds, ETFs, mutual funds, crypto, cash** and **other**. The type is used for the "by type" view and by the analyst to assess risk and diversification.
- **Automatic detection:** when a symbol is found, the type is pre-selected from Yahoo's classification (stock, ETF, mutual fund, crypto). It can still be changed manually.
- **Bond funds** such as `BND`, `AGG` or `TLT` are ETFs that hold bonds, so they are detected as ETFs - change the type to "bonds" manually.
- **Cash** has its own form: a free-text name (e.g. a bank account) and a single amount in the selected currency, with no market lookup. It is stored in ILS.
- Assets that are not on Yahoo (e.g. Israeli mutual funds) can be added with a manually entered price.
- Types are stored as codes (`stocks`, `bonds`, `etf`, `mutual_fund`, `crypto`, `cash`, `other`) and translated only for display. Databases from older versions, which stored the Hebrew names, are converted automatically when the server starts.

### 📊 Performance comparison vs. SPY / QQQM
- A **"Compare"** view in the chart card answers: *would I have done better with 100% in SPY or 100% in QQQM?*
- A line chart of cumulative returns for **your portfolio**, **100% SPY** and **100% QQQM**, over **1 month, 6 months, 1 year or 5 years**, with a one-line summary (e.g. *"Over the last year, your portfolio returned +6.1% – less than SPY (+6.9%) and more than QQQM (+4.5%)."*).
- Hover the chart to see all three returns on any date.
- How it is calculated: the **current holdings** are assumed to be held for the whole period, and the same starting amount is put entirely into SPY or QQQM. Prices come from Yahoo Finance history, are **dividend-adjusted** (total return) and calculated in the **selected currency** (ILS or USD) with the historical exchange rate - so the returns are what an investor in that currency would see. Cash, and assets with no price history, keep a constant ILS value (cash names are never looked up on Yahoo).
- This is a backtest of today's allocation, not your actual profit (purchase dates and prices are not tracked yet).

### 🤖 The Analyst - powered by Gemini AI
- The "Analyst" panel lets you ask free-form questions about your portfolio, or pick a preset question (e.g. *"Is my portfolio too risky?"*, *"How can I improve diversification?"*).
- **Portfolio data is attached automatically to every question**: the server summarizes the holdings, values and allocation by type (in the selected currency), and sends them to Gemini together with the question.
- The analyst answers in the **language of your question**, like a normal chat: ask in Hebrew and get a Hebrew answer, ask in English and get an English answer, whatever the site language is. If no question is typed, it answers in the site language.
- The analyst addresses diversification, risk level, currency exposure and liquidity, and ends with practical recommendations.
- **Fast, streamed answers:** the answer appears word by word as Gemini writes it (usually within about a second) instead of after the whole reply is ready. The model runs with **low thinking**, which cut a typical answer from ~12-20 seconds to ~5-10 seconds in testing with similar quality.
- **Two models, because of the free quotas.** On Gemini's free tier the quota is per Google Cloud project, and the two models get very different amounts (as shown in [AI Studio → Rate limit](https://aistudio.google.com/rate-limit), December 2026): **Gemini 3.6 Flash** - 5 requests a minute and only **20 a day**; **Gemini 3.5 Flash-Lite** - 15 a minute and **500 a day**. So visitors (guests and signed-in users) are answered by **Flash while its daily quota lasts, and then by Flash-Lite**. The owner is answered by Flash-Lite, so Flash's few daily requests go to visitors.
- Each model is the other's backup: if the first one is overloaded, out of quota, or doesn't respond within 25 seconds, the server asks the other one. When Flash answers that its **daily** quota is used up, questions skip it until the quota resets (midnight Pacific time), so visitors don't wait for a refusal on every question; after a per-minute refusal it is skipped for a minute.
- **Chat history with a smart context window** - see below.
- **Daily limits:** the analyst runs on the site owner's Gemini key, whose free quota every user shares, so each user has a daily limit, set high enough that a normal visitor never notices it: **100** questions for a signed-in user and **50** for a guest. They only stop one visitor from using up the whole day's quota. The whole site is limited to **480** a day, a little below Flash-Lite's 500 plus Flash's 20 (all adjustable, see Settings). The owner has no limit at all and isn't counted against the site total. When only a few questions are left (5 or fewer), a line under the question box says how many; when a limit is reached the user gets a clear message. A question that gets no answer (the AI service failed or timed out) isn't counted. The limits reset at midnight Pacific time (10:00 or 11:00 in Israel), together with Gemini's own daily quota.
- ⚠️ The analysis is for educational purposes only and is not investment advice.

### 🔐 Accounts & sign-in (Google)
- **Sign in with Google:** visitors see a sign-in screen, and after signing in each user has their **own private portfolio and analyst chat**. Nobody can see or change another user's data: every request is checked against the signed-in user, and a holding of another user is answered with "not found".
- No passwords are stored. The server only keeps the user's Google account id, email and name.
- **Sessions:** after sign-in the browser gets a random session token in a cookie (`HttpOnly`, `SameSite=Lax`, and `Secure` on HTTPS) for **30 days**. Only a SHA-256 hash of the token is stored in the database. **Sign out** (next to your email at the top) ends the session.
- **Protection against cross-site requests (CSRF):** requests that change data are accepted only from the site's own pages (their `Origin` header must match the site), and sign-in uses a one-time `state` and `nonce` checked on Google's reply.
- **The owner's existing data:** the portfolio and chat saved before accounts existed go to the owner (`OWNER_EMAIL`) on their first Google sign-in.
- **Invite-only by default:** only the owner (`OWNER_EMAIL`) and the emails in `ALLOWED_EMAILS` can sign in; others see "invite-only". Setting `OPEN_SIGNUPS=true` lets anyone with a Google account sign in (for when the site goes public).
- **Guest mode (no sign-in):** when the site is open to everyone (`OPEN_SIGNUPS=true`), the sign-in screen also offers **"Continue as a guest"**. A guest gets a temporary portfolio and chat, with a clear notice on the sign-in screen and a banner in the app: the portfolio is linked to this browser only and is deleted on "Exit and delete", or within a day after the browser is closed. How it works: the guest's data is stored on the server like anyone else's, under a temporary guest user. The guest's cookie has no expiry date, so the browser deletes it when it closes and the data can no longer be reached; the guest session itself lasts at most 24 hours, and the server deletes guests whose session has ended, with all their data (checked at most once an hour, while someone uses the site). "Exit and delete" deletes the guest's data right away. **Signing in with Google from guest mode keeps the guest portfolio and chat**, moving them to the account, if the account has no data of its own yet; otherwise the account's data is kept and the guest data is deleted. At most 300 guests can be active at once, so guest entry can't fill the database. Guests aren't offered while the site is invite-only, so they can't get around the invite list.
- **Local mode:** when Google sign-in isn't configured (no `GOOGLE_CLIENT_ID`), there is no sign-in screen and everything belongs to one built-in local user - the way the app always worked on your own computer.

### 🔒 Privacy & security (shown on the site)
The full **privacy policy** is a public page at **`/privacy`** (`public/privacy.html`, Hebrew and English, open without sign-in). Google requires its address to publish the sign-in app. It also states that Google account data (name and email) is used only for sign-in, under Google's API Services User Data Policy, and how to ask for account deletion.

Every screen, including the sign-in screen, also has a **"Privacy & security"** section at the bottom of the page, with a link to the full policy, that explains to users, in Hebrew and English:
- **What is saved:** their assets and analyst chat, plus name and email for Google accounts. No passwords are stored.
- **Where:** the site's cloud database (PostgreSQL), over encrypted connections; the site works only over HTTPS.
- **Who can see it:** only the user. The site's operator has technical access to the database, for maintenance only.
- **The analyst:** questions and a portfolio summary (no name or email) are sent to Google Gemini. On Gemini's **free tier**, Google may use this text to improve its products and people may read it, so users are asked not to type personal details (this note also appears under the analyst).
- **Market prices:** only asset symbols are sent to Yahoo Finance.
- **Cookies:** one `HttpOnly` sign-in cookie; no ads, tracking or analytics.
- **Guests** and **deleting data** (assets and chat at any time; a whole account by contacting the owner, until an account-deletion button is added).

**Security measures in the code:**
- Every API request is tied to the signed-in user; another user's holding is answered with "not found" (tested, see [Testing](#testing)).
- Session tokens are random and stored only as SHA-256 hashes; cookies are `HttpOnly`, `SameSite=Lax` and `Secure` on HTTPS.
- Requests that change data must come from the site's own pages (`Origin` check, against CSRF); Google sign-in uses a one-time `state` and `nonce`.
- All database queries use parameters (no SQL built from user input). Input is validated (asset type, finite non-negative numbers, length limits), request bodies are limited to 200 KB, and a portfolio holds at most 200 assets.
- The analyst's answers are shown through a small Markdown renderer that escapes all HTML, and the Content-Security-Policy allows only the site's own scripts.
- Secrets (`GEMINI_API_KEY`, `DATABASE_URL`, `GOOGLE_CLIENT_SECRET`) are read only from `.env` locally or from Render's environment settings, and are never committed. They never reach the browser, and database passwords are removed from every log line.
- The database is reached only over an encrypted connection: if the connection string doesn't set `sslmode`, the server adds `sslmode=require`. Neon also encrypts the stored data on its disks.
- Only the `public/` folder is served: the server code, `.env`, the database file and the repository files return 404, and folders aren't listed. Response headers: HSTS (HTTPS only), `X-Frame-Options: DENY`, `nosniff`, `Referrer-Policy`, and a `Server` header that doesn't reveal versions.
- Errors shown to users are short codes; details are written only to the server log, without query strings (sign-in codes) or passwords.
- Abuse limits: daily analyst limits per user, guest and site; at most 300 live guests; request bodies, symbols and portfolio size are capped.

### 💾 Database & chat memory (SQLite or PostgreSQL)
- **Two storage options, same features:**
  - **Local (default):** a SQLite file, `data/portfolio.db`, created automatically on first run and never committed. No setup needed.
  - **Cloud:** a **PostgreSQL** database (e.g. a free [Neon](https://neon.com) project), used when `DATABASE_URL` is set. This is what the public, hosted version of the site will use, since a free cloud server loses its local files every time it restarts. See [Use a cloud database](#optional-use-a-cloud-database-neon).
- With PostgreSQL the server keeps a small pool of open connections (a cloud connection takes a few hundred milliseconds to open), closes idle ones after 2 minutes so Neon can sleep and save its free compute hours, and checks each connection before use, so it recovers by itself after Neon wakes up.
- **Schema versions:** the tables are created and upgraded automatically on startup. Each schema change runs once; the applied version is kept in the `schema_version` table.
- **Full chat history** is stored in the database and reloaded on page load, so conversations persist across refreshes.
- **Sliding context window:** only the **last 10 conversation turns** (a turn = a question + its answer) are sent to Gemini, together with the current portfolio. This keeps the analyst aware of earlier context (age, goals, follow-ups) while preventing context bloat and keeping latency low.
- A question and its answer are saved together, only after a successful reply, so the history never contains a question without an answer.
- A **"Clear conversation"** button wipes the chat history.
- Holdings saved in the browser by older versions are **imported automatically** on first load.

### 🌐 Hebrew / English
- A language switcher with **Israeli and US flags** at the top of the page switches the whole site between **Hebrew (right-to-left)** and **English (left-to-right)** in one click.
- Everything is translated: labels, buttons, messages, asset types, chart and comparison texts, number and date formats.
- **The analyst answers in the language of the question** (the site language is used only when no question is typed).
- The choice is remembered in the browser. Asset types are stored as language-neutral codes and only translated for display, so switching never affects saved data.
- The analyst's answer follows its own language's direction: a Hebrew answer reads right-to-left even on the English page, and the other way around.
- Hebrew cash names are shown in English too (e.g. "עו״ש" → "Checking account"); the stored name does not change.

### 💱 Shekels / dollars
- A **₪ / $ switch** under the language switcher shows every amount in **shekels or dollars**: the table, the chart, the totals, the form, price lookups and the comparison.
- Dollar amounts use the **live USD/ILS rate** from Yahoo Finance (hover the $ button to see it).
- In dollar mode, prices and cash amounts are **entered in dollars** and converted to shekels when saved; values typed in the form are converted when switching.
- The **comparison is recalculated in the selected currency**, since returns differ between a shekel and a dollar investor when the exchange rate moves.
- The analyst gets the portfolio values in the selected currency. The choice is remembered in the browser.

---

## Usage

1. **Add an asset** - enter a symbol (e.g. `AAPL`) and the number of units. The price **and the asset type** (stock, ETF, mutual fund, crypto) are filled in automatically from the market; you can still change them or enter a price manually. For **cash**, choose the "Cash" type: the form switches to a free-text name (e.g. a bank account) and a single **amount** field.
2. **View the portfolio** - the chart and table update immediately. Switch between the "by asset" and "by type" views, or open **"Compare"** to see how the portfolio did against 100% SPY / QQQM.
3. **Switch language or currency** - click the Israeli or US flag, or ₪ / $, at the top of the page.
4. **Ask the analyst** - type a question (e.g. *"I'm 30, investing long term – what should I change?"*) and click **Ask the Analyst**.

---

## Installation & Running

Requirements: Python 3.10+

```bash
pip install -r requirements.txt
```

### Set up your Gemini API key

The AI analyst needs a free Gemini API key. Each user creates their own:

1. Go to [Google AI Studio](https://aistudio.google.com/apikey) and sign in with a Google account.
2. Click **Create API key** and copy the key.
3. Copy the template to a new file named `.env` (in the same folder as `server.py`):

   ```bash
   cp .env.example .env          # macOS / Linux
   Copy-Item .env.example .env   # Windows PowerShell
   ```

4. Open `.env` and paste your key after `GEMINI_API_KEY=` (no spaces or quotes):

   ```
   GEMINI_API_KEY=your-key-here
   ```

5. If the server is already running, restart it so it picks up the key.

> Keep your key private: never commit `.env` or paste the key anywhere public. If a key is exposed, delete it in Google AI Studio and create a new one.

Start the server:

```bash
python server.py
```

Then open http://localhost:8000 in your browser.

> Without an API key the app works as usual (prices, charts and comparison); only the analyst is unavailable.

> After updating the code (`git pull`), restart the server. The browser always checks for the latest page files (and the script links carry a version number), so a normal refresh picks up the new version.

- **Another port:** set the `PORT` environment variable (e.g. `PORT=8001 python server.py`).
- **After changing `server.py`**, stop the server (Ctrl+C) and start it again. Changes to files in `public/` only need a browser refresh (Ctrl+Shift+R).

### Settings (environment variables)

All settings are read from environment variables. Locally, put them in the `.env` file: copy `.env.example`, which is grouped into three sections (the analyst, the cloud database, Google sign-in) with setup steps for each. Every section is optional, and values go right after `=` with no spaces or quotes. Variables already set in the environment take precedence over `.env`. On a hosting service, set them in its dashboard.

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
| `OWNER_EMAIL` | No | Your Google email. On your first sign-in you get the data saved before accounts existed |
| `ALLOWED_EMAILS` | No | Comma-separated emails allowed to sign in, besides the owner (invite-only) |
| `ANALYST_DAILY_LIMIT` | No | Analyst questions per signed-in user per day (default `100`) |
| `GUEST_DAILY_LIMIT` | No | Analyst questions per guest per day (default `50`) |
| `GUESTS_DAILY_TOTAL` | No | Analyst questions for all guests together per day (default: the same as `ANALYST_DAILY_TOTAL`, i.e. no separate cap for guests) |
| `ANALYST_DAILY_TOTAL` | No | Analyst questions for the whole site per day (default `480`; the owner isn't counted). Keep it a little below the two models' requests per day (RPD) together: Google no longer publishes fixed free-tier numbers, and [AI Studio → Rate limit](https://aistudio.google.com/rate-limit) shows your project's numbers. The quota is per Google Cloud project, not per key |
| `OPEN_SIGNUPS` | No | `true` = anyone with a Google account can sign in, and guests can enter without signing in. Default: only the owner and `ALLOWED_EMAILS` |

### Optional: Google sign-in

Without these settings the app runs in local mode (no sign-in). To turn on sign-in, create a Google OAuth client once (free):

1. Open the [Google Cloud Console](https://console.cloud.google.com/) and create a project (e.g. "Portfolio Analyzer").
2. Go to **Google Auth Platform** and click **Get started**: enter the app name and your email, choose **External** as the audience, and finish.
3. Under **Audience**, add your own Gmail address as a **test user**. While the app is in "Testing", only test users can sign in (good for now); click **Publish app** when the site goes public.
4. Under **Clients**, click **Create client** → application type **Web application**. Under **Authorized redirect URIs** add `http://localhost:8000/auth/callback` (and later the hosted site's `https://.../auth/callback`). Click **Create**.
5. Copy the **Client ID** and **Client secret** into your `.env`, with your email as the owner:

   ```
   GOOGLE_CLIENT_ID=...apps.googleusercontent.com
   GOOGLE_CLIENT_SECRET=...
   OWNER_EMAIL=you@gmail.com
   ```

6. Restart the server (the startup message says `Sign-in: Google`) and open http://localhost:8000. Sign in with your Google account: your existing portfolio and chat are moved to your account.

> The client secret is private, like an API key: keep it only in `.env`. A new redirect URI can take a few minutes to start working at Google ([Google's guide](https://support.google.com/cloud/answer/15549257)).

### Optional: use a cloud database (Neon)

By default the data is stored in the local file `data/portfolio.db`. To store it in a free cloud PostgreSQL database instead:

1. Sign up at [Neon](https://neon.com) and create a project. Pick the region **AWS Europe Central 1 (Frankfurt)**, the closest to Israel (the hosted server will run in Frankfurt too).
2. On the project dashboard click **Connect** and copy the **direct** connection string (with "Connection pooling" off: the server keeps its own small pool of connections). It looks like `postgresql://user:password@ep-....eu-central-1.aws.neon.tech/neondb?sslmode=require`.
3. Add it to your `.env` file:

   ```
   DATABASE_URL=postgresql://...
   ```

4. Restart the server. The startup message shows which database is used (`Database: PostgreSQL (...)` or `Database: SQLite (...)`), and the tables are created automatically.

> The connection string contains a password: keep it only in `.env` (never committed). Remove the line to go back to the local file. Data saved in the local file isn't copied to the cloud database automatically.

## Deploy to Render (the hosted site)

The site runs on Render's free plan, in Frankfurt next to the Neon database, **open to everyone with the link**: visitors sign in with Google or enter as a guest. `render.yaml` in this repository describes the service (including `OPEN_SIGNUPS=true`), so Render sets it up by itself. Before you start, have the Neon database and the Google OAuth client ready (see above), and your `.env` values at hand.

1. Sign up at [Render](https://render.com) with your GitHub account, and allow it to access this repository.
2. Click **New** → **Blueprint**, pick this repository and click **Apply**. Render reads `render.yaml` and asks for the secret values: paste each one from your `.env` **without quotes** (`GEMINI_API_KEY`, `DATABASE_URL`, `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `OWNER_EMAIL`). The daily analyst limits use their defaults; to change one, add it later under **Environment**.
3. Wait for the first deploy to finish. The site's address appears at the top of the service page, e.g. `https://portfolio-analyzer-xxxx.onrender.com`.
4. In the Google Cloud Console, under **Google Auth Platform** → **Clients** → your client, add the redirect URI `https://<your-address>/auth/callback` and save.
5. Under **Google Auth Platform** → **Branding**, fill in what Google needs before publishing: the **App name** (`Portfolio Analyzer`), a **User support email**, the **Application home page** (`https://<your-address>`), the **Application privacy policy link** (`https://<your-address>/privacy`), under **Authorized domains** your site's full address without `https://` (e.g. `portfolio-analyzer-xxxx.onrender.com`; `onrender.com` alone isn't accepted, because every Render site shares it), and a **Developer contact** email. Save.
6. Under **Google Auth Platform** → **Audience**, click **Publish app**, so any Google account can sign in, not only test users. (With only the basic sign-in permissions - name and email - Google doesn't require a review.)
7. Open the site, sign in, and try "Continue as a guest" in a private window.

Every merge into `main` deploys the new version automatically.

**Invite-only instead:** in Render, under **Environment**, set `OPEN_SIGNUPS` to `false` and list the invited emails in `ALLOWED_EMAILS` (comma-separated). Guests are then not offered.

**If the deploy fails:** open the service in Render → **Logs**. The server prints a clear reason when it refuses to start: a missing setting (it lists which), or a database it can't reach (check `DATABASE_URL`). Values pasted with surrounding quotes, or Neon's `psql '...'` snippet instead of the bare connection string, are accepted: the server cleans them up. Database passwords are hidden in the logs.

**How the server behaves on Render:**
- It listens on all addresses (`0.0.0.0`) on the port Render gives it, and takes its public address from Render (`RENDER_EXTERNAL_URL`).
- **It refuses to start** without Google sign-in, `DATABASE_URL` and an `https://` address, so the site is never opened without accounts or with data that would be lost on restart.
- `/healthz` answers Render's health check without touching the database, so it never wakes Neon up.
- Security headers on every response: a Content-Security-Policy (scripts only from the site itself, no inline scripts), HSTS (HTTPS only), `X-Frame-Options: DENY`, `nosniff` and a same-origin referrer policy. Folder listings are off, and request logs leave out query strings (which can hold sign-in codes).
- **Free plan limits:** the site sleeps after 15 minutes without visitors, and the first visit after that takes about a minute. The free plan includes 750 hours a month and 5 GB of outgoing traffic, far more than this site needs.

---

## Database Schema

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

Every `/api` endpoint except `/api/status` needs a signed-in user (otherwise `401`) and works only on that user's own data. `POST` / `PUT` / `DELETE` requests must come from the site's own pages (otherwise `403`).

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/auth/login` | Starts Google sign-in (redirects to Google) |
| `GET` | `/auth/callback` | Google returns here; starts the session and redirects to `/` (or to `/?auth_error=...`) |
| `POST` | `/auth/logout` | Sign out (a guest's data is deleted) |
| `POST` | `/auth/guest` | Enter as a guest (only with `OPEN_SIGNUPS=true`): a temporary session cookie that ends when the browser closes, at most 24 hours (`503 guests_busy` when 300 guests are active) |
| `GET` | `/privacy` | The public privacy policy page (no sign-in needed) |
| `GET` | `/healthz` | Health check for the hosting service (`{"ok": true}`, no database access) |
| `GET` | `/api/me` | The signed-in user and their analyst questions left today (`{"user": {...}, "auth": true, "quota": {"limit": 10, "remaining": 7}}`) |
| `GET` | `/api/quote?symbol=AAPL` | Live price from Yahoo Finance, converted to ILS, plus the asset class (`instrumentType`). Also used for the USD/ILS rate (`USDILS=X`) |
| `GET` | `/api/compare?range=1y&currency=ILS` | Portfolio vs. 100% SPY / 100% QQQM returns (`range`: `1mo`, `6mo`, `1y`, `5y`; `currency`: `ILS`, `USD`) |
| `GET` | `/api/portfolio` | The portfolio and its holdings |
| `POST` | `/api/holdings` | Add a holding (at most 200 per portfolio) |
| `PUT` | `/api/holdings/<id>` | Update a holding |
| `DELETE` | `/api/holdings/<id>` | Delete a holding |
| `POST` | `/api/holdings/import` | One-time import of browser-saved holdings (only if the portfolio is empty) |
| `POST` | `/api/analyze` | Ask the analyst (`{"question": "...", "lang": "he", "currency": "ILS"}`). The answer is streamed as NDJSON lines: `{"delta": "..."}` pieces, then `{"done": true, "quota": {...}}`. A reached daily limit returns `429` with `quota_user`, `quota_guests` or `quota_site` |
| `GET` | `/api/history?limit=100` | Recent chat messages |
| `DELETE` | `/api/history` | Clear the chat history |
| `GET` | `/api/status` | Whether the analyst (API key), Google sign-in and guest entry are available |

## Project Structure

```
Portfolio-Analyzer/
├── public/              # Front end (the only folder served to the browser)
│   ├── index.html       # Page structure
│   ├── privacy.html     # The public privacy policy (served at /privacy)
│   ├── styles.css       # Styling (light and dark mode)
│   ├── locales/
│   │   ├── he.json      # All Hebrew UI text
│   │   └── en.json      # All English UI text
│   ├── preload.js       # Sets the page direction before it is drawn
│   ├── i18n.js          # Loads the translation files and switches language
│   └── app.js           # Client-side logic: sign-in screen, holdings, charts, currency, API calls
├── docs/
│   └── screenshot.png   # Screenshot used in this README
├── data/                # Created at runtime - local SQLite database portfolio.db (not committed)
├── tests/
│   └── smoke_test.py    # Automated check of sign-in, user isolation, guests and input checks
├── server.py            # Python server: static files, REST API, data layer (SQLite / PostgreSQL), Gemini & Yahoo Finance
├── requirements.txt     # Python dependencies
├── render.yaml          # Render Blueprint: how the hosted site is built and run
├── .env.example         # Template for your .env file, with setup steps for every setting
└── .gitignore
```

> `.env` holds your private API key and is never committed - only `.env.example` (an empty template) is in the repo.

## Code Conventions

- All code, identifiers and comments are in **English**. The code files (`.py`, `.js`, `.html`, `.css`) contain no Hebrew at all.
- Every Python function and class has a short docstring, and every main JavaScript function has a one-line comment saying what it does; comments explain *why* where the code alone isn't clear (security checks, limits, database differences).
- **All user-facing text lives in the translation files** `public/locales/he.json` and `public/locales/en.json`, which hold text only. `index.html` has no text of its own: elements are filled in through `data-i18n` attributes, and `app.js` uses `t("key", ...)` for text it builds at runtime. Placeholders such as `{0}` are replaced with values (e.g. amounts or percentages).
- To add or change a UI string, edit the same key in both files, then bump `LOCALES_VERSION` in `i18n.js` so browsers load the new version.
- Data that has a fixed set of values (asset types, currencies, ranges) is stored as English codes and translated only for display. Old Hebrew asset types saved by earlier versions are upgraded automatically, using the labels in `he.json`.

## Testing

**Automated check:** `python tests/smoke_test.py` starts the server on port 8765 with a fake Google sign-in and checks, against the local SQLite file: that users can't see, change or delete each other's holdings, CSRF and forged sign-in protection, input validation, security headers, that `.env` and `server.py` are never served, the guest flow (enter, exit and delete, sign in and keep the portfolio, expiry cleanup, the guest limit), and sign-out. It prints `PASS` / `FAIL` per check and ends with `FAILURES: []` when all pass. To run it against PostgreSQL too: `python tests/smoke_test.py "postgresql://..."` (use a test database, never the real one: the check adds test users).

**By hand:** After a change, check the main flows in a browser at desktop and phone widths, in both languages: add a holding by symbol (price and type are filled in automatically), add cash, edit, delete, switch to "by type", open "Compare", switch ₪ / $, and ask the analyst a question in Hebrew and in English. With sign-in on, also check that a second Google account sees an empty portfolio of its own, and that signing out returns to the sign-in screen.

## Tech Stack

- **Frontend:** HTML, CSS, JavaScript (no libraries)
- **Backend:** Python (`http.server`)
- **Hosting:** Render (free plan, Frankfurt)
- **Market data:** Yahoo Finance API
- **AI:** Google Gemini (`google-genai`)
- **Database:** SQLite (built into Python, no setup needed) or PostgreSQL, e.g. Neon (`psycopg` + `psycopg-pool`)
