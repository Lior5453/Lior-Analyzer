# Setup and deployment

How to run your own copy of Lior Analyzer, locally or on Render. The [live site](https://lior-analyzer.onrender.com) needs none of this.

## Run it locally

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

## Settings (environment variables)

All settings are read from environment variables: on Render from the service's **Environment** page, locally from `.env` (variables already set in the environment take precedence).

| Variable | Required | What it does |
|----------|----------|--------------|
| `GEMINI_API_KEY` | For the analyst | Google Gemini API key. Without it, everything except the analyst works |
| `DATABASE_URL` | No | PostgreSQL connection string (e.g. Neon). Empty = local SQLite file `data/portfolio.db` |
| `PORT` | No | The port the server listens on (default `8000`; Render sets it) |
| `HOST` | No | The address the server listens on: `127.0.0.1` (only this computer) by default, `0.0.0.0` on Render (detected automatically) |
| `GEMINI_MODEL` | No | The analyst's main model, used first for visitors (default `gemini-3.6-flash`) |
| `GEMINI_LIGHT_MODEL` | No | The backup model when the main one is out of quota, and the owner's first model (default `gemini-3.5-flash-lite`) |
| `GEMINI_BACKUP_MODEL` | No | Asked last, when the other two can't answer (default `gemini-3.1-flash-lite`) |
| `GEMINI_THINKING_LEVEL` | No | `minimal`, `low` (default), `medium` or `high` |
| `GOOGLE_CLIENT_ID` | For sign-in | Google OAuth client id. Without it (and the secret) the server runs in local mode, with no sign-in |
| `GOOGLE_CLIENT_SECRET` | For sign-in | Google OAuth client secret |
| `PUBLIC_URL` | No | The site's address (default: Render's `RENDER_EXTERNAL_URL` on Render, `http://localhost:<PORT>` locally). Google returns to `PUBLIC_URL/auth/callback`, and cookies are HTTPS-only when it starts with `https://` |
| `OWNER_EMAIL` | No | Your Google email: always allowed to sign in, with no daily analyst limit, and answered by Flash-Lite first |
| `ALLOWED_EMAILS` | No | Comma-separated emails allowed to sign in, besides the owner (invite-only) |
| `ANALYST_DAILY_LIMIT` | No | Analyst questions per signed-in user per day (default `100`) |
| `GUEST_DAILY_LIMIT` | No | Analyst questions per guest per day (default `50`) |
| `GUESTS_DAILY_TOTAL` | No | Analyst questions for all guests together per day (default: the same as `ANALYST_DAILY_TOTAL`, i.e. no separate cap for guests) |
| `ANALYST_DAILY_TOTAL` | No | Analyst questions for the whole site per day (default `480`; the owner's questions count too, but the owner is never refused). Keep it a little below the first two models' requests per day (RPD) together: Google no longer publishes fixed free-tier numbers, and [AI Studio → Rate limit](https://aistudio.google.com/rate-limit) shows your project's numbers. The quota is per Google Cloud project, not per key |
| `OPEN_SIGNUPS` | No | `true` = anyone with a Google account can sign in, and guests can enter without signing in. Default: only the owner and `ALLOWED_EMAILS` |

## Google sign-in (OAuth client)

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

## Cloud database (Neon)

By default the data is stored in the local file `data/portfolio.db`. To store it in a free cloud PostgreSQL database instead:

1. Sign up at [Neon](https://neon.com) and create a project. Pick the region **AWS Europe Central 1 (Frankfurt)**, the closest to Israel and the same region as the Render server.
2. On the project dashboard click **Connect** and copy the **direct** connection string (with "Connection pooling" off: the server keeps its own small pool of connections). It looks like `postgresql://user:password@ep-....eu-central-1.aws.neon.tech/neondb?sslmode=require`.
3. Add it to your `.env` file:

   ```
   DATABASE_URL=postgresql://...
   ```

4. Restart the server. The startup message shows which database is used (`Database: PostgreSQL (...)` or `Database: SQLite (...)`), and the tables are created automatically.

> The connection string contains a password: keep it only in `.env` (never committed). Remove the line to go back to the local file. Data saved in the local file isn't copied to the cloud database automatically.

## Deploy to Render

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
- Security headers on every response (see [Security](../README.md#security)).
- **Free plan limits:** by default Render puts the site to sleep after 15 minutes without visitors, and the first visit after that takes about a minute. To avoid that, the live site is monitored by [UptimeRobot](https://uptimerobot.com): a free HTTP monitor visits `https://lior-analyzer.onrender.com` every 5 minutes, so it never goes idle long enough to sleep. The home page is a static file, so these visits don't wake Neon up. Staying awake all month uses at most 744 hours, within the free plan's 750 hours a month; the plan also includes 5 GB of outgoing traffic, far more than this site needs.
- **Keep your own copy awake:** sign up at UptimeRobot, add an **HTTP(s)** monitor with your site's address and a **5 minute** interval.


