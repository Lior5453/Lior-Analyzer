<div align="center">

# 📊 Lior Analyzer

**A full-stack web app for tracking an investment portfolio, with an AI analyst that answers questions about it.**

### 🌐 [Try the live site](https://lior-analyzer.onrender.com) · ▶ [Video tour, 1 min, in Hebrew](docs/demo.mp4) · 💼 [LinkedIn](https://www.linkedin.com/in/lior--rubin)

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![JavaScript](https://img.shields.io/badge/JavaScript-vanilla-F7DF1E?logo=javascript&logoColor=black)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-Neon-4169E1?logo=postgresql&logoColor=white)
![Gemini](https://img.shields.io/badge/AI-Google%20Gemini-8E75B2?logo=googlegemini&logoColor=white)
![Render](https://img.shields.io/badge/Hosted%20on-Render-46E3B7?logo=render&logoColor=black)
![Google OAuth](https://img.shields.io/badge/Sign--in-Google%20OAuth-4285F4?logo=google&logoColor=white)

<img src="docs/dashboard-final.png" width="860" alt="The dashboard in English: summary cards, the allocation chart and an AI analyst answer about the portfolio's risk">

<br><sub>The dashboard, shown with sample data.</sub>

</div>

## At a glance

| | |
|---|---|
| **What it is** | A live web app, open to everyone: real market prices, allocation charts, a comparison with the S&P 500 and Nasdaq-100, and an AI analyst |
| **My role** | Personal project, from idea to production, built with AI coding agents ([how I worked](#how-i-built-it)) |
| **Back end** | Python (standard library HTTP server, no web framework), REST API, PostgreSQL |
| **Front end** | JavaScript, HTML and CSS with no framework; SVG charts; Hebrew (RTL) and English (LTR); phone, tablet and desktop |
| **AI** | Google Gemini: streamed answers, conversation memory, automatic fallback between three models |
| **Security** | Google sign-in, private data per user, protection against CSRF and XSS, strict Content-Security-Policy |
| **Testing** | 50+ end-to-end server checks and 100+ checks in a real browser (Playwright) |
| **Hosting** | Render and Neon, deployed automatically on every merge to `main` |

## Try it in one minute

1. Open **[lior-analyzer.onrender.com](https://lior-analyzer.onrender.com)**. The site opens in Hebrew; the **English** button is in the top bar.
2. Click **Continue as a guest**. No account is needed.
3. Click **Load a sample portfolio** to fill the dashboard with stocks, ETFs, bonds, crypto and cash at current prices.
4. Open **Compare** to see the portfolio against the market, then ask the analyst *"Is my portfolio too risky?"*

Guest data is deleted when you click "Exit and delete", or automatically within 24 hours.

## What it does

- 📈 **Live prices** for any Yahoo Finance symbol (US and Tel Aviv stocks, ETFs, funds, crypto), in ₪ or $. Prices update when the dashboard opens and then every minute; a price typed by hand is kept.
- 📊 **Comparison with the market:** would today's portfolio have beaten 100% SPY or 100% QQQM over 1 month to 5 years? Based on dividend-adjusted prices and historical exchange rates.
- 🤖 **AI analyst:** answers questions using the portfolio's real numbers, word by word as they are generated and in the language of the question, and remembers the last 10 exchanges.
- 📋 **Dashboard:** total value, 12-month return, largest holding, allocation by asset or by type, and an editable holdings table.
- 🔐 **Accounts:** Google sign-in with a private portfolio, a guest mode, and full account deletion.
- 👋 **Landing page:** an animated tour of the product with sample data, ending with a short card about me and a link to my LinkedIn.

## How I built it

I built this project by working with **AI coding agents (Claude Code)**. The agents wrote the code; I defined the requirements, guided the design, reviewed the changes and tested the result in the browser.

Work goes through feature branches and pull requests, and the automated tests check the main flows and the security rules.

## Architecture

```mermaid
flowchart LR
    U["Browser<br/>HTML · CSS · vanilla JS<br/>Hebrew / English"] -- "HTTPS (JSON + streamed NDJSON)" --> S

    subgraph Render["Render · Frankfurt (free web service)"]
        S["Python server<br/>server.py<br/>static files · REST API · sessions"]
    end

    S -- "TLS · connection pool" --> DB[("Neon PostgreSQL<br/>Frankfurt")]
    S -- "OAuth 2.0 / OpenID Connect" --> G["Google Sign-In"]
    S -- "streamed answers" --> AI["Google Gemini<br/>3.6 Flash → 3.5 Flash-Lite → 3.1 Flash-Lite"]
    S -- "prices & history" --> Y["Yahoo Finance"]
    GH["GitHub (main)"] -- "auto-deploy on merge" --> Render
```

**How a request flows:** the browser calls the JSON API, and the server checks the session cookie and reads or changes **only that user's** rows in the database. For an analyst question, it adds a summary of the portfolio and the last 10 exchanges, sends them to Gemini, and streams the answer back.

| Choice | Why |
|--------|-----|
| **No web or UI framework** | Routing, sessions and security headers are visible in the code instead of hidden in a library, and there is no build step |
| **PostgreSQL on Neon, SQLite locally** | Managed database in production, zero setup in development, behind one small adapter |
| **Google sign-in only** | No passwords to store or leak |
| **Three Gemini models** | The free plan has small daily quotas and busy hours, so the models back each other up |
| **Render** ([`render.yaml`](render.yaml)) | Automatic deploys and a health check, on a free plan. An [UptimeRobot](https://uptimerobot.com) monitor visits every 5 minutes to keep the site awake |

## Engineering highlights

- **The AI keeps answering when a model fails.** The server waits for the first piece of an answer before replying, so it can switch models without the user seeing an error. If the first model is silent for 4 seconds, the second is asked in parallel and the first to answer is used. When Gemini is overloaded, the server tries again before showing an error, and an answer that breaks off in the middle is started again.
- **Daily limits that parallel requests can't slip past.** Each question is counted and checked in one database transaction, per user, per guest and for the whole site, and a question that got no answer is refunded.
- **One codebase, two databases.** Numbered schema migrations run once on startup, on both PostgreSQL and SQLite.
- **Tests that run offline.** Google, Yahoo Finance and Gemini are replaced with fakes, so the tests need no keys or accounts. They try cross-user access, CSRF and forged sign-in links, and click through the site on desktop, tablet and phone.
- **Safe by default.** The server refuses to start publicly without sign-in, a database and an HTTPS address.

## Security

- **Private by design:** every query is limited to the signed-in user's own portfolio.
- **Sign-in:** Google OpenID Connect with one-time `state` and `nonce` values. The session cookie is `HttpOnly`, and the database stores only its SHA-256 hash.
- **Web attacks:** same-origin checks against CSRF, parameterized SQL, escaped output and a strict Content-Security-Policy.
- **Privacy:** no analytics or trackers, and the user's name and email are never sent to the AI. See the [privacy policy](https://lior-analyzer.onrender.com/privacy).

<details>
<summary><b>Full security details</b></summary>

<br>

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

</details>

## Run it locally

Requires Python 3.10+.

```bash
git clone https://github.com/Lior5453/Lior-Analyzer.git
cd Lior-Analyzer
pip install -r requirements.txt
python server.py              # then open http://localhost:8000
```

This starts **local mode**: one built-in user, no sign-in, and a SQLite file. Everything except the AI analyst works without keys. To add the analyst, Google sign-in or your own deployment, copy `.env.example` to `.env` and follow [docs/SETUP.md](docs/SETUP.md).

## Tests

```bash
python tests/smoke_test.py                              # server: security, data and guest flows

pip install playwright && playwright install chromium   # once
python tests/ui_test.py                                 # the whole site in a real browser
```

<details>
<summary><b>More test options</b></summary>

<br>

```bash
python tests/smoke_test.py "postgresql://..."   # the same checks on an empty TEST PostgreSQL database
python tests/ui_test.py --serve                 # only start the test server, at http://localhost:8766
python tests/capture_media.py                   # record the dashboard screenshot and the demo video (needs ffmpeg)
```

</details>

## Project structure

<details>
<summary><b>Show the files</b></summary>

<br>

```
Lior-Analyzer/
├── server.py            # HTTP server: REST API, Google sign-in, sessions, data layer, Gemini and Yahoo Finance
├── public/              # Front end (the only folder served to the browser)
│   ├── index.html       # Page structure (no text of its own: all text comes from locales/)
│   ├── app.js           # Holdings, summary cards, charts, comparison, currency, analyst chat, account controls
│   ├── landing.js       # The landing page's self-drawing charts and animations (sample data only)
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
│   └── capture_media.py # Makes the README's screenshot and demo video
├── docs/                # SETUP.md (run, deploy), REFERENCE.md (features, schema, API), screenshot, demo.mp4
├── render.yaml          # Render Blueprint: how the live site is built and run
├── requirements.txt     # Python dependencies (Gemini SDK, PostgreSQL driver)
└── .env.example         # Settings template (copy to .env, which is git-ignored)
```

</details>

**More documentation:** [docs/SETUP.md](docs/SETUP.md) covers settings and deployment, and [docs/REFERENCE.md](docs/REFERENCE.md) covers every feature, the database schema and the full API.

## About me

I'm **Lior Rubin**, a Computer Science student at Reichman University, looking for a junior software engineering position.

💼 [LinkedIn](https://www.linkedin.com/in/lior--rubin) · 🐙 [GitHub](https://github.com/Lior5453) · 🌐 [Live site](https://lior-analyzer.onrender.com)

<sub>The AI analysis is for educational purposes only and is not investment advice.</sub>
