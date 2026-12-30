# Technical reference

Details behind the [README](../README.md): the features in depth, the database schema and the HTTP API.

## Features in detail

### 📈 Real-time prices
- Any Yahoo Finance symbol works: US stocks (`AAPL`, `SPY`), Tel Aviv (`TEVA.TA`), crypto (`BTC-USD`) and more.
- Prices are converted to ILS with the live exchange rate. Prices quoted in a minor unit are converted too: TASE agorot, London pence (GBp), Johannesburg cents.
- The asset type (stock, ETF, mutual fund, crypto) is detected automatically from Yahoo's classification, and can be changed.
- **Cash** has its own form (a free-text name and an amount), and assets that are not on Yahoo can be added with a manual price.
- **The saved holdings follow the market:** their prices are updated when the dashboard opens and then every minute while the page is on screen and in use (it pauses after 15 idle minutes, so a forgotten tab doesn't keep the database awake), and before every analyst question. The time of the last update is shown above the table, with the symbols that could not be updated.
- **A price typed by hand is never replaced.** It is marked "manual" in the table; typing the symbol again in the edit form goes back to the live price. A holding from before this feature is updated only if its saved price is within 3 times the market price; otherwise its name is assumed to only resemble a Yahoo symbol.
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
- Answers **stream** word by word and arrive in the **language of the question**, which the server detects (`answer_language` in `server.py`) and names in the instructions to Gemini. A Hebrew answer reads right-to-left even on the English page.
- **Conversation memory:** the full chat is saved in the database, and the last **10 turns** are sent with each question as a sliding context window.
- **Three models, because of the free quotas and overloads:** Gemini 3.6 Flash allows only 20 requests a day on the free tier and Gemini 3.5 Flash-Lite allows 500 ([AI Studio → Rate limit](https://aistudio.google.com/rate-limit)). Visitors get Flash while its daily quota lasts, then Flash-Lite; the owner gets Flash-Lite, so Flash stays for visitors. Gemini 3.1 Flash-Lite is asked last. Each model is the others' fallback (overload, quota or a timeout). When none can answer because Gemini is overloaded, the server asks again after 1 second and once more after 2, and only then shows an error. An answer that breaks off in the middle is started again with the next model, up to three times. If the first one hasn't started answering within 4 seconds, the next is asked too, the first to answer is used, and the slow one is skipped for 5 minutes. The `Server-Timing` response header names the model that answered and the milliseconds until its first piece. Also, a model that ran out of its daily quota is skipped until the quota resets at midnight Pacific time.
- **Daily limits:** 100 questions per signed-in user, 50 per guest, 480 for the whole site (all configurable). A line under the question box appears when 5 or fewer are left. A question that got no answer isn't counted.
- ⚠️ The analysis is for educational purposes only and is not investment advice.

### 🔐 Accounts, guests and sign-in
- **Google sign-in:** each user gets a private portfolio and chat. Only name, email and Google account id are kept.
- **Guest mode:** "Continue as a guest" gives a temporary portfolio linked to one browser. It stays in that browser until it is closed, and is deleted on "Exit and delete", or automatically within 24 hours. While a guest's portfolio is empty, **Load a sample portfolio** fills it in one click with stocks, ETFs, bonds, crypto and cash at today's prices. Signing in with Google from guest mode keeps the guest portfolio if the account is still empty.
- **Delete account:** in the ⚙ settings menu (next to "Sign out"), a signed-in user can delete the account and all its data at any time. A dialog asks them to type `DELETE` first, so it can't happen by accident.
- **Open or invite-only:** the live site is open to everyone (`OPEN_SIGNUPS=true`). Without it, only `OWNER_EMAIL` and `ALLOWED_EMAILS` can sign in, and guests aren't offered.

### 🌐 Hebrew / English, ₪ / $
- One click (in the top bar of the landing page, or in the dashboard's ⚙ menu) switches the whole site between Hebrew (RTL) and English (LTR): text, number and date formats, chart labels. All text lives in `public/locales/he.json` and `en.json`.
- A ₪ / $ switch shows every amount in shekels or dollars with the live USD/ILS rate; amounts are entered in the selected currency and stored in shekels.
- Both choices are remembered in the browser.

### ✨ Landing page and design
- Visitors who aren't signed in see a landing page (`public/landing.js`) built from **sample data only** (no API calls): a dashboard preview that straightens as you scroll, a backtest chart that draws itself in 2 seconds when it comes into view, an AI analyst demo that types its answer, and an architecture diagram with data flowing through it. The sign-in card is near the bottom, followed by a short "about the developer" card with a LinkedIn link, and the top bar has Google sign-in and guest buttons all the way down.
- The look is a dark "neon glass" design: glass cards with a light that follows the cursor, gradient text, and self-hosted fonts (Heebo, Space Grotesk, JetBrains Mono in `public/fonts/`, because the Content-Security-Policy allows no outside fonts). The site has one, dark, theme.
- Every animation is off when the system asks to **reduce motion**. In local development mode (no Google sign-in configured) the landing page is skipped and the dashboard opens directly.

### 📋 Dashboard layout and settings
- **Info row:** four cards at the top of the dashboard: the portfolio's total value (counting up), its **12-month return** next to the S&P 500's (from the same backtest as the Compare view, shared through one cache), the largest holding and the leading asset type, each with its share of the portfolio.
- **Four blocks** under it: the allocation chart (donut with its legend, or the Compare view) next to the AI analyst, and under them the holdings table next to the add-asset form. Blocks in the same row are the same height; every card lights up under the mouse.
- **Top bar:** the signed-in user's initial and email with a visible **Sign out** button (a guest sees "Guest" and **Exit and delete**), and a **⚙ settings** button. The settings menu holds the language, the currency and, for a Google account, **Delete my account and all data**. It closes on a second click, a click outside or Escape. On the landing page the language switch stays in the top bar; app.js moves the same element into the menu when the dashboard opens.

### 📱 Responsive layout
- Wide screens (1180px and up): the info row across the top, then the four blocks in two columns.
- Tablets and phones: one column (info row, chart, analyst, holdings, add-asset), a compact table, a settings menu that spans the screen width, and the page never scrolls sideways (checked by `tests/ui_test.py` at 390px and 820px).

---

## Database schema

| Table | Columns |
|-------|---------|
| `users` | `id` (PK), `google_sub` (Google's account id, unique; `guest:<random>` for guests), `email`, `name`, `created_at`, `last_login_at`, `is_guest` (1 = temporary guest) |
| `sessions` | `token_hash` (PK, SHA-256 of the cookie token), `user_id` (FK → users), `expires_at` (Unix time) |
| `portfolios` | `id` (PK), `name`, `created_at`, `user_id` (FK → users, one portfolio per user) |
| `holdings` | `id` (PK), `portfolio_id` (FK → portfolios), `symbol`, `asset_type` (type code, e.g. `etf`), `quantity`, `unit_price`, `auto_price` (1 = follows the market, 0 = typed by hand, null = not decided yet) |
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
| `POST` | `/api/prices/refresh` | Update the holdings to the current market prices and save them (`{"holdings": [...], "stale": ["XYZ"], "updated_at": 1767100000}`; `stale` = no live price right now) |
| `POST` | `/api/portfolio/sample` | Fill a guest's empty portfolio with the sample holdings (`403` for accounts, `409` if not empty) |
| `POST` | `/api/holdings` | Add a holding (at most 200 per portfolio). `auto_price: true` makes its price follow the market, `false` keeps it |
| `PUT` | `/api/holdings/<id>` | Update a holding |
| `DELETE` | `/api/holdings/<id>` | Delete a holding |
| `POST` | `/api/analyze` | Ask the analyst (`{"question": "...", "lang": "he", "currency": "ILS"}`). The answer is streamed as NDJSON lines: `{"delta": "..."}` pieces, then `{"done": true, "quota": {...}}`. `{"restart": true}` means the answer broke off and starts again, so the pieces so far are dropped. A reached daily limit returns `429` with `quota_user`, `quota_guests` or `quota_site` |
| `GET` | `/api/history?limit=100` | Recent chat messages |
| `DELETE` | `/api/history` | Clear the chat history |
| `DELETE` | `/api/account` | Delete the signed-in account and all its data (sessions, portfolio, holdings, chat), and clear the cookie |
| `GET` | `/api/status` | Whether the analyst (API key), Google sign-in and guest entry are available |


