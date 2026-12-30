"""Server for the Lior Analyzer web app (hosted on Render; also runs locally for development).

Serves the site's static files (public/) and adds API endpoints:
  GET    /auth/login               sign in with Google (redirects to Google, which returns to /auth/callback)
  GET    /auth/callback            Google returns here after sign-in; starts a session (cookie)
  POST   /auth/logout              sign out (a guest's data is deleted)
  POST   /auth/guest               enter as a guest: no sign-in, data deleted when the browser closes
  GET    /api/status               whether the analyst (Gemini API key) and Google sign-in are available
  GET    /api/me                   the signed-in user
  GET    /api/quote?symbol=AAPL    current market price (Yahoo Finance) and the price in ILS
  GET    /api/compare?range=1y&currency=ILS   portfolio performance vs. 100% SPY / 100% QQQM
                                     (range: 1mo, 6mo, 1y, 5y; currency: ILS or USD)
  GET    /api/portfolio            the user's portfolio and its holdings
  POST   /api/prices/refresh       update the holdings' prices from Yahoo Finance
  POST   /api/portfolio/sample     fill a guest's empty portfolio with a sample one
  POST   /api/holdings             add a holding
  PUT    /api/holdings/<id>        update a holding
  DELETE /api/holdings/<id>        delete a holding
  POST   /api/analyze              ask the analyst a question (daily limits apply); the answer is streamed back as NDJSON
  GET    /api/history?limit=N      recent chat messages (for display after a page refresh)
  DELETE /api/history              clear the chat history
  DELETE /api/account              delete the signed-in user's account and all of its data

Every /api endpoint except /api/status needs a signed-in user, and only reads or changes that
user's own portfolio and chat. With no Google sign-in configured, the server runs in local mode
(one built-in user, no sign-in).

Data is stored in PostgreSQL when DATABASE_URL is set (e.g. Neon), otherwise in a local
SQLite file (data/portfolio.db).
"""
import atexit
import base64
import builtins
import datetime
import hashlib
import hmac
import http.cookies
import itertools
import json
import logging
import math
import os
import queue
import re
import secrets
import signal
import sqlite3
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import contextmanager
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

from google import genai
from google.genai import errors as genai_errors
from google.genai import types as genai_types

HERE = os.path.dirname(os.path.abspath(__file__))
PUBLIC_DIR = os.path.join(HERE, "public")  # only this folder is served to the browser
DB_PATH = os.path.join(HERE, "data", "portfolio.db")
DEFAULT_PORTFOLIO_NAME = "Default Portfolio"

# Asset types, as stored in the database: code -> English name (sent to the analyst).
# The UI shows each type with a translated label (see public/i18n.js).
ASSET_TYPES = {
    "stocks": "Stocks",
    "bonds": "Bonds",
    "etf": "ETF",
    "mutual_fund": "Mutual fund",
    "crypto": "Crypto",
    "cash": "Cash",
    "other": "Other",
}
CASH_ASSET_TYPE = "cash"

# Context window: only the last CONTEXT_TURNS turns are sent to Gemini.
# One turn = one user message + the assistant's reply. The full history stays in the database.
CONTEXT_TURNS = 10
HISTORY_DISPLAY_LIMIT = 100  # default number of messages returned to the UI
MAX_BODY_BYTES = 200_000
MAX_HOLDINGS = 200  # per portfolio
DEFAULT_QUESTION = "Give me a general analysis of my portfolio and what you would recommend doing with it."


def load_env_file():
    """Loads variables from the .env file next to the server (if present).

    Variables that are already set in the environment are not overridden.
    """
    path = os.path.join(HERE, ".env")
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


load_env_file()


def clean_env_values():
    """Forgives the common copy-paste mistakes in hosting settings (e.g. Render's Environment page):
    surrounding quotes or spaces, copied from a .env file, and Neon's "psql '...'" snippet
    instead of the bare connection string."""
    for key in ("GEMINI_API_KEY", "DATABASE_URL", "GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET",
                "OWNER_EMAIL", "ALLOWED_EMAILS", "OPEN_SIGNUPS", "PUBLIC_URL", "GEMINI_MODEL", "GEMINI_LIGHT_MODEL",
                "GEMINI_BACKUP_MODEL"):
        value = os.environ.get(key)
        if value is None:
            continue
        cleaned = value.strip()
        if key == "DATABASE_URL" and cleaned.startswith("psql "):
            cleaned = cleaned[5:].strip()
        while len(cleaned) >= 2 and cleaned[0] == cleaned[-1] and cleaned[0] in "\"'":
            cleaned = cleaned[1:-1].strip()
        if cleaned != value:
            os.environ[key] = cleaned


clean_env_values()

PORT = int(os.environ.get("PORT", 8000))
# On your computer the server listens only to the computer itself (127.0.0.1). On Render (which sets
# RENDER=true) it listens on all addresses, so Render's proxy can reach it. HOST overrides both.
HOST = os.environ.get("HOST") or ("0.0.0.0" if os.environ.get("RENDER") else "127.0.0.1")
IS_PUBLIC = HOST not in ("127.0.0.1", "localhost", "::1")


# ======================================================================
# Sign-in (Google) - settings and helpers
# ======================================================================
# With GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET set, every visitor signs in with Google and
# gets a private portfolio and chat. Without them the server runs in "local mode": no sign-in,
# one built-in user, which is how it works on your own computer with no setup.
GOOGLE_CLIENT_ID = os.environ.get("GOOGLE_CLIENT_ID", "").strip()
GOOGLE_CLIENT_SECRET = os.environ.get("GOOGLE_CLIENT_SECRET", "").strip()
AUTH_ENABLED = bool(GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET)
# The site's public address. Google sends users back to PUBLIC_URL/auth/callback after sign-in,
# so this exact address must also be listed in the Google OAuth client's "Authorized redirect URIs".
# On Render it defaults to the address Render gives the service (RENDER_EXTERNAL_URL).
PUBLIC_URL = (os.environ.get("PUBLIC_URL") or os.environ.get("RENDER_EXTERNAL_URL")
              or f"http://localhost:{PORT}").strip().rstrip("/")
REDIRECT_URI = f"{PUBLIC_URL}/auth/callback"
SECURE_COOKIES = PUBLIC_URL.startswith("https://")  # cookies are sent only over HTTPS on the real site
# The site owner's Google email: always allowed to sign in, and has no daily analyst limit.
OWNER_EMAIL = os.environ.get("OWNER_EMAIL", "").strip().lower()
# Who may sign in: the owner, the emails in ALLOWED_EMAILS (comma-separated), and - only when
# OPEN_SIGNUPS=true - anyone with a Google account. Closed by default, so the site is never
# opened to everyone by mistake.
ALLOWED_EMAILS = {e.strip().lower() for e in os.environ.get("ALLOWED_EMAILS", "").split(",") if e.strip()}
OPEN_SIGNUPS = os.environ.get("OPEN_SIGNUPS", "").strip().lower() in ("1", "true", "yes")
# Guests (no sign-in, temporary data) are allowed only when the site is open to everyone,
# so they can't get around the invite list.
GUESTS_ENABLED = AUTH_ENABLED and OPEN_SIGNUPS

SESSION_COOKIE = "session"
STATE_COOKIE = "oauth_state"
SESSION_DAYS = 30
GUEST_HOURS = 24  # a guest's data is deleted when the browser is closed, and at the latest after this
MAX_LIVE_GUESTS = 300  # at most this many guests at once, so guest entry can't fill the database
CLEANUP_SECONDS = 3600  # expired sessions and guests are deleted at most once an hour (during a visit)
LOCAL_USER_SUB = "local"  # google_sub of the built-in local-mode user
GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_ISSUERS = {"https://accounts.google.com", "accounts.google.com"}


class SignInError(Exception):
    """Sign-in failed; the message is the error code shown to the user (see authErrors in the locales)."""


def google_sign_in_url(state, nonce):
    """The Google page the browser is sent to for signing in."""
    return GOOGLE_AUTH_URL + "?" + urllib.parse.urlencode({
        "client_id": GOOGLE_CLIENT_ID,
        "redirect_uri": REDIRECT_URI,
        "response_type": "code",
        "scope": "openid email profile",
        "state": state,
        "nonce": nonce,
        "prompt": "select_account",
    })


def google_identity(code, nonce):
    """Exchanges the code Google sent back for the user's identity: (google_sub, email, name).

    The ID token comes straight from Google's token endpoint over HTTPS, authenticated with the
    client secret, so its claims can be trusted without checking its signature (OpenID Connect
    Core 3.1.3.7). The issuer, audience, expiry, nonce and email verification are still checked.
    """
    body = urllib.parse.urlencode({
        "code": code,
        "client_id": GOOGLE_CLIENT_ID,
        "client_secret": GOOGLE_CLIENT_SECRET,
        "redirect_uri": REDIRECT_URI,
        "grant_type": "authorization_code",
    }).encode()
    req = urllib.request.Request(GOOGLE_TOKEN_URL, data=body,
                                 headers={"Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            id_token = json.load(r)["id_token"]
        payload = id_token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except Exception as e:  # network error, rejected code, malformed answer
        print(f"[auth] token exchange failed: {type(e).__name__}: {e}")
        raise SignInError("failed")
    if (claims.get("iss") not in GOOGLE_ISSUERS or claims.get("aud") != GOOGLE_CLIENT_ID
            or claims.get("exp", 0) < time.time() or not hmac.compare_digest(str(claims.get("nonce", "")), nonce)):
        print("[auth] the ID token failed validation")
        raise SignInError("failed")
    email = str(claims.get("email", "")).lower()
    if not email or claims.get("email_verified") is not True:
        raise SignInError("failed")
    return str(claims["sub"]), email, str(claims.get("name", ""))[:200]


def is_allowed(email):
    """Whether this email may sign in: open sign-ups, the invite list, or the owner."""
    return OPEN_SIGNUPS or email in ALLOWED_EMAILS or bool(OWNER_EMAIL and email == OWNER_EMAIL)


def check_public_settings():
    """Stops a server that listens publicly (e.g. on Render) unless it is safe to run.

    Without Google sign-in, everyone would share one portfolio; without DATABASE_URL, the data
    would be lost on every restart (a free cloud server has no lasting disk).
    """
    missing = [name for name, ok in [
        ("GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET", AUTH_ENABLED),
        ("DATABASE_URL", bool(os.environ.get("DATABASE_URL", "").strip())),
        ("PUBLIC_URL (https://...)", PUBLIC_URL.startswith("https://")),
    ] if not ok]
    if IS_PUBLIC and missing:
        raise SystemExit(f"Refusing to listen on {HOST}: set {', '.join(missing)} first (see docs/SETUP.md, Deploy to Render).")


# ======================================================================
# Database (PostgreSQL in the cloud, SQLite on your computer)
# ======================================================================
# With DATABASE_URL set (e.g. a Neon connection string) the data is stored in PostgreSQL.
# Without it, the data is stored in a local SQLite file (data/portfolio.db), so running
# locally needs no setup. Queries are written once with "?" placeholders, which are
# turned into PostgreSQL's "%s" when needed; rows come back as dicts in both cases.
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()


def require_tls(url):
    """A database on another machine is always reached over an encrypted connection: if the
    connection string doesn't say how (sslmode=...), sslmode=require is added."""
    host = urllib.parse.urlparse(url).hostname or ""
    if not url or "sslmode=" in url or host in ("localhost", "127.0.0.1", "::1"):
        return url
    return url + ("&" if "?" in url else "?") + "sslmode=require"


DATABASE_URL = require_tls(DATABASE_URL)
USE_POSTGRES = bool(DATABASE_URL)
DIALECT = "postgres" if USE_POSTGRES else "sqlite"

# Schema changes, applied once each and in order. The applied version is kept in the
# schema_version table, so a new change is a new entry here (never edit a released one).
MIGRATIONS = [
    (1, {
        "sqlite": """
            CREATE TABLE IF NOT EXISTS portfolios (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                name       TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT (datetime('now'))
            );
            CREATE TABLE IF NOT EXISTS holdings (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                portfolio_id INTEGER NOT NULL REFERENCES portfolios(id) ON DELETE CASCADE,
                symbol       TEXT NOT NULL,
                asset_type   TEXT NOT NULL,
                quantity     REAL NOT NULL CHECK (quantity >= 0),
                unit_price   REAL NOT NULL DEFAULT 0 CHECK (unit_price >= 0)  -- last known price in ILS
            );
            CREATE TABLE IF NOT EXISTS chat_messages (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                portfolio_id INTEGER NOT NULL REFERENCES portfolios(id) ON DELETE CASCADE,
                role         TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
                content      TEXT NOT NULL,
                created_at   TEXT NOT NULL DEFAULT (datetime('now'))
            );
            CREATE INDEX IF NOT EXISTS idx_holdings_portfolio ON holdings(portfolio_id);
            CREATE INDEX IF NOT EXISTS idx_chat_portfolio ON chat_messages(portfolio_id, id);
        """,
        "postgres": """
            CREATE TABLE IF NOT EXISTS portfolios (
                id         BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
                name       TEXT NOT NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now()
            );
            CREATE TABLE IF NOT EXISTS holdings (
                id           BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
                portfolio_id BIGINT NOT NULL REFERENCES portfolios(id) ON DELETE CASCADE,
                symbol       TEXT NOT NULL,
                asset_type   TEXT NOT NULL,
                quantity     DOUBLE PRECISION NOT NULL CHECK (quantity >= 0),
                unit_price   DOUBLE PRECISION NOT NULL DEFAULT 0 CHECK (unit_price >= 0)  -- last known price in ILS
            );
            CREATE TABLE IF NOT EXISTS chat_messages (
                id           BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
                portfolio_id BIGINT NOT NULL REFERENCES portfolios(id) ON DELETE CASCADE,
                role         TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
                content      TEXT NOT NULL,
                created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
            );
            CREATE INDEX IF NOT EXISTS idx_holdings_portfolio ON holdings(portfolio_id);
            CREATE INDEX IF NOT EXISTS idx_chat_portfolio ON chat_messages(portfolio_id, id);
        """,
    }),
    # User accounts: a users table, sign-in sessions, and an owner for every portfolio.
    # Times in this migration are Unix timestamps (seconds), which both databases handle the same way.
    (2, {
        "sqlite": """
            CREATE TABLE users (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                google_sub    TEXT NOT NULL UNIQUE,  -- Google's permanent account id
                email         TEXT NOT NULL,
                name          TEXT NOT NULL DEFAULT '',
                created_at    TEXT NOT NULL DEFAULT (datetime('now')),
                last_login_at INTEGER
            );
            CREATE TABLE sessions (
                token_hash TEXT PRIMARY KEY,  -- SHA-256 of the cookie token, never the token itself
                user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                expires_at INTEGER NOT NULL
            );
            CREATE INDEX idx_sessions_user ON sessions(user_id);
            ALTER TABLE portfolios ADD COLUMN user_id INTEGER REFERENCES users(id) ON DELETE CASCADE;
            CREATE UNIQUE INDEX idx_portfolios_user ON portfolios(user_id);
        """,
        "postgres": """
            CREATE TABLE users (
                id            BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
                google_sub    TEXT NOT NULL UNIQUE,  -- Google's permanent account id
                email         TEXT NOT NULL,
                name          TEXT NOT NULL DEFAULT '',
                created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
                last_login_at BIGINT
            );
            CREATE TABLE sessions (
                token_hash TEXT PRIMARY KEY,  -- SHA-256 of the cookie token, never the token itself
                user_id    BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                expires_at BIGINT NOT NULL
            );
            CREATE INDEX idx_sessions_user ON sessions(user_id);
            ALTER TABLE portfolios ADD COLUMN user_id BIGINT REFERENCES users(id) ON DELETE CASCADE;
            CREATE UNIQUE INDEX idx_portfolios_user ON portfolios(user_id);
        """,
    }),
    # Guest users: no sign-in, a short session, deleted (with their portfolio and chat) when it ends.
    (3, {
        "sqlite": "ALTER TABLE users ADD COLUMN is_guest INTEGER NOT NULL DEFAULT 0;",
        "postgres": "ALTER TABLE users ADD COLUMN is_guest INTEGER NOT NULL DEFAULT 0;",
    }),
    # Analyst questions per user per day, for the daily limits. No foreign key on purpose:
    # a deleted guest's questions still count toward the day's guest and site totals.
    (4, {
        "sqlite": """
            CREATE TABLE analyst_usage (
                day      TEXT NOT NULL,     -- YYYY-MM-DD (Pacific time, see today())
                user_id  INTEGER NOT NULL,
                is_guest INTEGER NOT NULL DEFAULT 0,
                count    INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (day, user_id)
            );
        """,
        "postgres": """
            CREATE TABLE analyst_usage (
                day      TEXT NOT NULL,     -- YYYY-MM-DD (Pacific time, see today())
                user_id  BIGINT NOT NULL,
                is_guest INTEGER NOT NULL DEFAULT 0,
                count    INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (day, user_id)
            );
        """,
    }),
    # Whether a holding's price follows the market: 1 = yes, 0 = the user typed it by hand,
    # NULL = added before this column existed (decided on the first refresh, see refresh_prices).
    (5, {
        "sqlite": "ALTER TABLE holdings ADD COLUMN auto_price INTEGER;",
        "postgres": "ALTER TABLE holdings ADD COLUMN auto_price INTEGER;",
    }),
]

HOLDING_COLUMNS = "id, portfolio_id, symbol, asset_type, quantity, unit_price, auto_price"


def hide_passwords(text):
    """Removes database passwords from a message before it is logged: the password in
    postgresql://user:PASSWORD@host, and in password=... connection options."""
    text = re.sub(r"(://[^:/@\s\"']*:)[^@\s\"']+@", r"\1***@", str(text))
    return re.sub(r"(password\s*=\s*)\S+", r"\1***", text, flags=re.IGNORECASE)


class _HidePasswords(logging.Filter):
    """Cleans the connection pool's log lines (e.g. "error connecting in 'pool-1': ..."),
    which can quote the whole connection string."""

    def filter(self, record):
        """Rewrites the log record without passwords; every record is kept."""
        record.msg = hide_passwords(record.getMessage())
        record.args = ()
        return True


logging.getLogger("psycopg.pool").addFilter(_HidePasswords())


def print(*args, **kwargs):  # noqa: A001 - every log line of this file goes through here
    """The server's log lines (shown in Render's Logs): database passwords hidden, written at once."""
    builtins.print(*(hide_passwords(a) if isinstance(a, str) else a for a in args), flush=True, **kwargs)


if USE_POSTGRES:
    import psycopg
    from psycopg.rows import dict_row
    from psycopg_pool import ConnectionPool

    DB_ERRORS = (psycopg.Error,)  # also covers the pool's timeout
else:
    DB_ERRORS = (sqlite3.Error,)

_pool = None


def postgres_pool():
    """Returns the shared PostgreSQL connection pool, opened on first use.

    Opening a connection to a cloud database takes a few hundred milliseconds, so open
    connections are reused. Idle connections are closed after 2 minutes (min_size=0), which
    lets Neon's compute sleep while nobody uses the site, so it uses fewer free compute hours.
    Every connection is checked before use, since Neon closes connections when it sleeps.
    """
    global _pool
    if _pool is None:
        _pool = ConnectionPool(
            DATABASE_URL,
            min_size=0,
            max_size=5,
            max_idle=120,
            timeout=30,
            kwargs={"row_factory": dict_row},
            check=ConnectionPool.check_connection,
            open=True,
        )
        atexit.register(_pool.close)  # close the connections cleanly when the server stops
    return _pool


class Connection:
    """The same small interface over a SQLite or a PostgreSQL connection."""

    def __init__(self, raw):
        self.raw = raw

    @staticmethod
    def _sql(sql):
        """The query with the placeholders of the database in use."""
        return sql.replace("?", "%s") if USE_POSTGRES else sql

    def execute(self, sql, params=()):
        """Runs one statement and returns its cursor (fetchone / fetchall / rowcount)."""
        return self.raw.execute(self._sql(sql), params)

    def executemany(self, sql, rows):
        """Runs one statement for each row of parameters."""
        if USE_POSTGRES:
            with self.raw.cursor() as cursor:
                cursor.executemany(self._sql(sql), rows)
        else:
            self.raw.executemany(sql, rows)

    def run_script(self, script):
        """Runs several statements without parameters (used for schema changes)."""
        if USE_POSTGRES:
            self.raw.execute(script)
        else:
            self.raw.executescript(script)


@contextmanager
def get_connection():
    """Yields a connection that commits on success, rolls back on error, and is always released.

    Safe to use from the multi-threaded HTTP server: SQLite opens a new connection per call,
    PostgreSQL borrows one from the pool.
    """
    if USE_POSTGRES:
        # The pool commits when the block succeeds, rolls back on error, and takes the connection back.
        with postgres_pool().connection() as raw:
            yield Connection(raw)
        return
    raw = sqlite3.connect(DB_PATH, timeout=10)
    raw.row_factory = sqlite3.Row
    raw.execute("PRAGMA foreign_keys = ON")
    try:
        yield Connection(raw)
        raw.commit()
    except Exception:
        raw.rollback()
        raise
    finally:
        raw.close()


def init_db():
    """Applies missing schema changes and removes expired sessions and guests."""
    if not USE_POSTGRES:
        os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    with get_connection() as conn:
        conn.run_script("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL)")
        current = conn.execute("SELECT MAX(version) AS version FROM schema_version").fetchone()["version"] or 0
        for version, scripts in MIGRATIONS:
            if version > current:
                conn.run_script(scripts[DIALECT])
                conn.execute("INSERT INTO schema_version (version) VALUES (?)", (version,))
        delete_expired(conn)


def describe_database():
    """A short description of where the data is stored, for the startup message (never the password)."""
    if not USE_POSTGRES:
        return f"SQLite ({os.path.relpath(DB_PATH, HERE)})"
    host = urllib.parse.urlparse(DATABASE_URL).hostname or "?"
    return f"PostgreSQL ({host})"


# ---------- Users & sessions ----------
def save_user(google_sub, email, name):
    """Creates or updates the user who signed in, and returns their id."""
    # One statement (an "upsert"), so two sign-ins at the same moment can't create the user twice
    with get_connection() as conn:
        return conn.execute(
            "INSERT INTO users (google_sub, email, name, last_login_at) VALUES (?, ?, ?, ?) "
            "ON CONFLICT (google_sub) DO UPDATE SET email = excluded.email, name = excluded.name, "
            "last_login_at = excluded.last_login_at RETURNING id",
            (google_sub, email, name, int(time.time())),
        ).fetchone()["id"]


def get_user(user_id):
    """Returns the user's public details, or None."""
    with get_connection() as conn:
        row = conn.execute("SELECT id, email, name, is_guest FROM users WHERE id = ?", (user_id,)).fetchone()
    if not row:
        return None
    return {**dict(row), "is_guest": bool(row["is_guest"])}


def hash_token(token):
    """Session tokens are stored only as a hash, so a database leak doesn't give working sessions."""
    return hashlib.sha256(token.encode()).hexdigest()


def create_session(user_id, lifetime=SESSION_DAYS * 86400):
    """Starts a session for the user and returns its token (sent to the browser as a cookie)."""
    token = secrets.token_urlsafe(32)
    with get_connection() as conn:
        delete_expired(conn, keep_user_id=user_id)
        conn.execute("INSERT INTO sessions (token_hash, user_id, expires_at) VALUES (?, ?, ?)",
                     (hash_token(token), user_id, int(time.time()) + lifetime))
    return token


def delete_expired(conn, keep_user_id=None):
    """Deletes expired sessions, and guests who have no live session left (with all their data).

    A guest created in the last minute is kept: their session may be about to be added.
    """
    now = int(time.time())
    conn.execute("DELETE FROM sessions WHERE expires_at < ?", (now,))
    conn.execute(
        "DELETE FROM users WHERE is_guest = 1 AND id <> ? AND last_login_at < ? AND NOT EXISTS "
        "(SELECT 1 FROM sessions s WHERE s.user_id = users.id AND s.expires_at >= ?)",
        (keep_user_id or 0, now - 60, now),
    )


def create_guest():
    """Creates a guest user (no sign-in) and returns their id."""
    with get_connection() as conn:
        return conn.execute(
            "INSERT INTO users (google_sub, email, name, last_login_at, is_guest) VALUES (?, '', '', ?, 1) RETURNING id",
            (f"guest:{secrets.token_hex(16)}", int(time.time())),
        ).fetchone()["id"]


def count_live_guests():
    """How many guests currently have a live session."""
    with get_connection() as conn:
        return conn.execute(
            "SELECT COUNT(DISTINCT s.user_id) AS n FROM sessions s JOIN users u ON u.id = s.user_id "
            "WHERE u.is_guest = 1 AND s.expires_at >= ?", (int(time.time()),)
        ).fetchone()["n"]


def adopt_guest_portfolio(guest_id, user_id):
    """Moves a guest's portfolio and chat to the account they just signed in with.

    Only when that account's own portfolio is still empty (no holdings, no chat), so signing in
    never overwrites saved data. Returns True if the guest's data was moved.
    """
    with get_connection() as conn:
        guest = conn.execute(
            "SELECT p.id FROM portfolios p JOIN users u ON u.id = p.user_id WHERE u.id = ? AND u.is_guest = 1",
            (guest_id,),
        ).fetchone()
        if not guest:
            return False
        own = conn.execute("SELECT id FROM portfolios WHERE user_id = ?", (user_id,)).fetchone()
        if own:
            if conn.execute(
                "SELECT 1 AS x FROM holdings WHERE portfolio_id = ? "
                "UNION ALL SELECT 1 AS x FROM chat_messages WHERE portfolio_id = ? LIMIT 1",
                (own["id"], own["id"]),
            ).fetchone():
                return False
            conn.execute("DELETE FROM portfolios WHERE id = ?", (own["id"],))
        conn.execute("UPDATE portfolios SET user_id = ? WHERE id = ?", (user_id, guest["id"]))
        return True


_last_cleanup = 0.0
_cleanup_lock = threading.Lock()


def cleanup_if_due():
    """Deletes expired sessions and guests, at most once every CLEANUP_SECONDS.

    Runs during a visit (not on a timer), so an idle site never wakes the database up.
    """
    global _last_cleanup
    with _cleanup_lock:
        if time.time() - _last_cleanup < CLEANUP_SECONDS:
            return
        _last_cleanup = time.time()
    try:
        with get_connection() as conn:
            delete_expired(conn)
    except DB_ERRORS as e:
        print(f"[db] cleanup failed: {type(e).__name__}: {e}")


def delete_guest(user_id):
    """Deletes a guest user; their sessions, portfolio, holdings and chat go with them (ON DELETE CASCADE)."""
    with get_connection() as conn:
        conn.execute("DELETE FROM users WHERE id = ? AND is_guest = 1", (user_id,))


def session_user_id(token):
    """Returns the user id of a valid (unexpired) session token, or None."""
    if not token:
        return None
    with get_connection() as conn:
        row = conn.execute("SELECT user_id FROM sessions WHERE token_hash = ? AND expires_at > ?",
                           (hash_token(token), int(time.time()))).fetchone()
    return row["user_id"] if row else None


def delete_account(user_id):
    """Deletes a user and everything they own: sessions, portfolio, holdings and chat (ON DELETE CASCADE).

    The day's analyst question count is kept (it has no foreign key), so deleting an account
    can't be used to get around the daily limits.
    """
    with get_connection() as conn:
        conn.execute("DELETE FROM users WHERE id = ?", (user_id,))


def delete_session(token):
    """Ends a session (sign out)."""
    if token:
        with get_connection() as conn:
            conn.execute("DELETE FROM sessions WHERE token_hash = ?", (hash_token(token),))


def local_user_id():
    """The built-in user of local mode (no Google sign-in configured), created on first use."""
    return save_user(LOCAL_USER_SUB, OWNER_EMAIL or "local", "")


# ---------- Portfolio & holdings ----------
# Every user has one private portfolio. All the functions below take the signed-in user's id
# and only ever read or change that user's own portfolio.
def portfolio_id_for(conn, user_id):
    """Returns the id of the user's portfolio, creating it on first use."""
    row = conn.execute("SELECT id FROM portfolios WHERE user_id = ?", (user_id,)).fetchone()
    if row:
        return row["id"]
    # The page loads the portfolio and the chat at the same time, so two requests may get here
    # together: ON CONFLICT lets the second one use the portfolio the first one created.
    conn.execute("INSERT INTO portfolios (name, user_id) VALUES (?, ?) ON CONFLICT (user_id) DO NOTHING",
                 (DEFAULT_PORTFOLIO_NAME, user_id))
    return conn.execute("SELECT id FROM portfolios WHERE user_id = ?", (user_id,)).fetchone()["id"]


def get_portfolio(user_id):
    """Returns the user's portfolio with its holdings (in insertion order)."""
    with get_connection() as conn:
        portfolio_id = portfolio_id_for(conn, user_id)
        portfolio = dict(conn.execute(
            "SELECT id, name, created_at FROM portfolios WHERE id = ?", (portfolio_id,)
        ).fetchone())
        portfolio["holdings"] = [dict(r) for r in conn.execute(
            f"SELECT {HOLDING_COLUMNS} FROM holdings WHERE portfolio_id = ? ORDER BY id", (portfolio_id,)
        )]
    return portfolio


def list_holdings(user_id):
    """Returns the holdings of the user's portfolio."""
    return get_portfolio(user_id)["holdings"]


def validate_holding(data):
    """Validates and normalizes holding fields from a request body. Raises ValueError on bad input."""
    if not isinstance(data, dict):
        raise ValueError("holding must be an object")
    asset_type = str(data.get("asset_type", "")).strip()
    if asset_type not in ASSET_TYPES:
        raise ValueError(f"asset_type must be one of: {', '.join(ASSET_TYPES)}")
    symbol = str(data.get("symbol", "")).strip()[:60]
    if asset_type != CASH_ASSET_TYPE:
        symbol = symbol.upper()  # market symbols are uppercase; cash names are free text
    if not symbol:
        raise ValueError("symbol is required")
    try:
        quantity = float(data.get("quantity"))
        unit_price = float(data.get("unit_price", 0) or 0)
    except (TypeError, ValueError):
        raise ValueError("quantity and unit_price must be numbers")
    if not (math.isfinite(quantity) and math.isfinite(unit_price)):  # rejects "nan" and "inf"
        raise ValueError("quantity and unit_price must be finite numbers")
    if quantity < 0 or unit_price < 0:
        raise ValueError("quantity and unit_price must be non-negative")
    # Does the price follow the market? Left out by the caller -> decided on the first refresh
    auto_price = data.get("auto_price")
    auto_price = None if auto_price is None else int(bool(auto_price))
    return {"symbol": symbol, "asset_type": asset_type, "quantity": quantity, "unit_price": unit_price,
            "auto_price": auto_price}


def create_holding(user_id, fields):
    """Adds a holding to the user's portfolio and returns the new row."""
    with get_connection() as conn:
        portfolio_id = portfolio_id_for(conn, user_id)
        count = conn.execute("SELECT COUNT(*) AS n FROM holdings WHERE portfolio_id = ?", (portfolio_id,)).fetchone()["n"]
        if count >= MAX_HOLDINGS:
            raise ValueError(f"a portfolio can hold at most {MAX_HOLDINGS} assets")
        return dict(conn.execute(
            "INSERT INTO holdings (portfolio_id, symbol, asset_type, quantity, unit_price, auto_price) "
            f"VALUES (?, ?, ?, ?, ?, ?) RETURNING {HOLDING_COLUMNS}",
            (portfolio_id, fields["symbol"], fields["asset_type"], fields["quantity"], fields["unit_price"],
             fields["auto_price"]),
        ).fetchone())


def update_holding(user_id, holding_id, fields):
    """Updates one of the user's holdings. Returns the updated row, or None if the user has no such holding."""
    with get_connection() as conn:
        row = conn.execute(
            "UPDATE holdings SET symbol = ?, asset_type = ?, quantity = ?, unit_price = ?, auto_price = ? "
            f"WHERE id = ? AND portfolio_id = ? RETURNING {HOLDING_COLUMNS}",
            (fields["symbol"], fields["asset_type"], fields["quantity"], fields["unit_price"], fields["auto_price"],
             holding_id, portfolio_id_for(conn, user_id)),
        ).fetchone()
        return dict(row) if row else None


def delete_holding(user_id, holding_id):
    """Deletes one of the user's holdings. Returns True if a row was deleted."""
    with get_connection() as conn:
        return conn.execute("DELETE FROM holdings WHERE id = ? AND portfolio_id = ?",
                            (holding_id, portfolio_id_for(conn, user_id))).rowcount > 0


# ---------- Chat messages ----------
def get_recent_messages(user_id, limit):
    """Returns the user's last `limit` chat messages, oldest first."""
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT id, role, content, created_at FROM chat_messages "
            "WHERE portfolio_id = ? ORDER BY id DESC LIMIT ?",
            (portfolio_id_for(conn, user_id), limit),
        ).fetchall()
    return [dict(r) for r in reversed(rows)]


def get_context_window(user_id):
    """Returns the sliding window sent to Gemini: the user's last CONTEXT_TURNS turns (user + assistant)."""
    messages = get_recent_messages(user_id, CONTEXT_TURNS * 2)
    # The window must start with a user message.
    while messages and messages[0]["role"] != "user":
        messages.pop(0)
    return messages


def save_turn(user_id, question, answer):
    """Saves the user's question and the assistant's answer together, in one transaction."""
    with get_connection() as conn:
        portfolio_id = portfolio_id_for(conn, user_id)
        conn.executemany(
            "INSERT INTO chat_messages (portfolio_id, role, content) VALUES (?, ?, ?)",
            [(portfolio_id, "user", question), (portfolio_id, "assistant", answer)],
        )


def clear_chat_history(user_id):
    """Deletes all of the user's chat messages."""
    with get_connection() as conn:
        conn.execute("DELETE FROM chat_messages WHERE portfolio_id = ?", (portfolio_id_for(conn, user_id),))


# ---------- Analyst daily limits ----------
# The analyst runs on the site owner's Gemini key, whose free quota is shared by every user.
# The limits keep any one user (or many guests) from using it all up. They reset at midnight
# Pacific time, together with Gemini's own daily quota (see today()).
def env_int(name, default):
    """A whole-number setting from the environment (the default if missing or invalid)."""
    try:
        return max(0, int(os.environ.get(name, default)))
    except ValueError:
        return default


# The site is mostly visited by guests looking at the project, so guests get a generous share.
# The limits are high enough that a normal visitor never meets them; they only stop one visitor
# from using up the whole day's quota.
ANALYST_DAILY_LIMIT = env_int("ANALYST_DAILY_LIMIT", 100)   # questions per signed-in user per day
GUEST_DAILY_LIMIT = env_int("GUEST_DAILY_LIMIT", 50)        # questions per guest per day
# The whole site, per day. The owner's questions count toward it (they use the same Gemini quota),
# but the owner is never refused. Keep it below the light model's daily quota (500 on the free tier)
# plus Flash's (20), leaving some room for the owner.
ANALYST_DAILY_TOTAL = env_int("ANALYST_DAILY_TOTAL", 480)
# All guests together, per day. By default the same as the site total: no separate cap for guests.
GUESTS_DAILY_TOTAL = env_int("GUESTS_DAILY_TOTAL", ANALYST_DAILY_TOTAL)


class QuotaExceeded(Exception):
    """A daily limit was reached; the message is the error code shown to the user."""


try:
    from zoneinfo import ZoneInfo
    QUOTA_TZ = ZoneInfo("America/Los_Angeles")
except Exception:  # no time zone data on this machine: Pacific standard time is close enough
    QUOTA_TZ = datetime.timezone(datetime.timedelta(hours=-8))


def today():
    """The quota day, in Pacific time: Gemini's daily quota resets at midnight Pacific
    (10:00 or 11:00 in Israel), so the site's daily limits reset together with it."""
    return datetime.datetime.now(QUOTA_TZ).strftime("%Y-%m-%d")


def user_limit(user):
    """The user's daily question limit, or None for no personal limit (the owner and local mode)."""
    if not AUTH_ENABLED or (OWNER_EMAIL and user.get("email") == OWNER_EMAIL):
        return None
    return GUEST_DAILY_LIMIT if user.get("is_guest") else ANALYST_DAILY_LIMIT


def reserve_question(user):
    """Counts one question for the user, or raises QuotaExceeded if a daily limit is reached.

    The count is added first and the limits checked after it, in one transaction: if a limit is
    exceeded the transaction rolls back, so a refused question isn't counted.
    """
    day = today()
    with get_connection() as conn:
        mine = conn.execute(
            "INSERT INTO analyst_usage (day, user_id, is_guest, count) VALUES (?, ?, ?, 1) "
            "ON CONFLICT (day, user_id) DO UPDATE SET count = analyst_usage.count + 1 RETURNING count",
            (day, user["id"], 1 if user.get("is_guest") else 0),
        ).fetchone()["count"]
        limit = user_limit(user)
        if limit is not None and mine > limit:
            raise QuotaExceeded("quota_user")
        if user.get("is_guest"):
            guests = conn.execute("SELECT COALESCE(SUM(count), 0) AS n FROM analyst_usage WHERE day = ? AND is_guest = 1",
                                  (day,)).fetchone()["n"]
            if guests > GUESTS_DAILY_TOTAL:
                raise QuotaExceeded("quota_guests")
        total = conn.execute("SELECT COALESCE(SUM(count), 0) AS n FROM analyst_usage WHERE day = ?", (day,)).fetchone()["n"]
        if limit is not None and total > ANALYST_DAILY_TOTAL:  # the owner can always ask
            raise QuotaExceeded("quota_site")
        # Old days aren't needed any more
        week_ago = datetime.datetime.now(QUOTA_TZ) - datetime.timedelta(days=7)
        conn.execute("DELETE FROM analyst_usage WHERE day < ?", (week_ago.strftime("%Y-%m-%d"),))


def refund_question(user_id):
    """Gives back a question that got no answer (the AI service failed)."""
    with get_connection() as conn:
        conn.execute("UPDATE analyst_usage SET count = count - 1 WHERE day = ? AND user_id = ? AND count > 0",
                     (today(), user_id))


def quota_status(user):
    """The user's limit and how many questions they have left today ({"limit": None} = no personal limit)."""
    limit = user_limit(user)
    if limit is None:
        return {"limit": None, "remaining": None}
    with get_connection() as conn:
        row = conn.execute("SELECT count FROM analyst_usage WHERE day = ? AND user_id = ?",
                           (today(), user["id"])).fetchone()
    used = row["count"] if row else 0
    return {"limit": limit, "remaining": max(0, limit - used)}


# ======================================================================
# Display currency
# ======================================================================
# Prices are stored in ILS. The UI can show them in ILS or USD; USD values use the live rate.
CURRENCIES = {"ILS": "₪", "USD": "$"}
USD_ILS_SYMBOL = "USDILS=X"  # Yahoo symbol for the dollar / shekel exchange rate


def parse_currency(value):
    """Returns a supported display currency code, defaulting to ILS."""
    return value if value in CURRENCIES else "ILS"


def ils_per_unit(currency):
    """How many shekels one unit of the display currency is worth (1 for ILS)."""
    if currency == "ILS":
        return 1.0
    meta = fetch_meta(USD_ILS_SYMBOL)
    if not meta:
        raise RuntimeError("no USD/ILS exchange rate")
    return float(meta["regularMarketPrice"])


# ======================================================================
# Analyst (Google Gemini)
# ======================================================================
# Three models. The first two have very different free quotas (per Google Cloud project, Dec 2026):
#   MODEL (Flash):            5 requests a minute, 20 a day   - the better answers, used first by visitors
#   LIGHT_MODEL (Flash-Lite): 15 requests a minute, 500 a day - takes over when Flash's quota runs out
#   BACKUP_MODEL (an older Flash-Lite)                        - asked last, when the other two can't answer
# Each one is the others' backup: if the first is overloaded, out of quota or times out, the next one answers.
# The site owner gets Flash-Lite first, so Flash's few daily requests go to visitors.
# All can be changed in the .env file / Render's environment settings.
MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.6-flash")
LIGHT_MODEL = os.environ.get("GEMINI_LIGHT_MODEL", "gemini-3.5-flash-lite")
BACKUP_MODEL = os.environ.get("GEMINI_BACKUP_MODEL", "gemini-3.1-flash-lite")
THINKING_LEVEL = os.environ.get("GEMINI_THINKING_LEVEL", "low")
# Max wait for Gemini to respond (or between two streamed pieces) before falling back to the backup model
REQUEST_TIMEOUT_MS = 25_000
# If the first model hasn't started answering by now, the backup is asked too and the faster one is used
HEDGE_SECONDS = 4
# A model that lost that race is skipped for a while, so the next questions don't wait for it again
SLOW_COOLDOWN = 300
RETRYABLE_CODES = {429, 500, 503, 504}
# When no model could answer because Gemini is overloaded (usually for a moment), they are asked again
# after these pauses (seconds) before the user sees an error, unless RETRY_WITHIN seconds have passed
BUSY_CODES = {500, 503, 504}
RETRY_PAUSES = (1, 2)
RETRY_WITHIN = 15
# An answer that breaks off in the middle is started again, up to this many times and within this many seconds
MAX_RESTARTS = 3
RESTART_WITHIN = 40
RESTART = object()  # yielded by analyze_stream: "drop the pieces so far, the answer starts again"
# After a model answers 429 (quota reached), questions skip it: until midnight Pacific time when
# its daily quota ran out (Gemini resets daily quotas then), or for a minute when it was the
# per-minute quota. So once Flash's 20 a day are used, visitors go straight to Flash-Lite.
RATE_LIMIT_COOLDOWN = 60
_model_blocked_until = {}  # model -> time.time() until which it is skipped


def block_model(model, error):
    """Skips a model that answered 429: until its daily quota resets, or for a minute."""
    if "perday" in str(error).lower():  # e.g. quotaId GenerateRequestsPerDayPerProjectPerModel-FreeTier
        now = datetime.datetime.now(QUOTA_TZ)
        midnight = (now + datetime.timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        until = midnight.timestamp()
    else:
        until = time.time() + RATE_LIMIT_COOLDOWN
    _model_blocked_until[model] = until
    print(f"[analyst] {model} quota reached, skipped for {round((until - time.time()) / 60)} min")


ANALYST_SYSTEM = """You are an experienced investment analyst helping a private user understand the state of their investment portfolio.
With every request you receive the current portfolio data (assets, types, values and percentages) and the user's question.

How to answer:
- Write the whole answer, headings included, in {language}, even if asset names or earlier messages are in another language.
  Don't translate or repeat the question.
- Write in simple and clear language.
- Base your analysis on the actual data: cite numbers and percentages from the portfolio.
- Address diversification (concentration in a single asset or asset type), risk level, currency exposure and liquidity, as relevant to the question.
- End with practical, numbered recommendations: what you would consider doing with the portfolio and why.
- If important information is missing (investment horizon, goals, risk tolerance), state which assumptions you made.
- Use short headings (##), lists and **bold** to keep it easy to read. No tables.
- This is an educational analysis, not licensed investment advice; say so in one short sentence at the end.

Earlier messages in the conversation are your recent exchanges with this user. Use them for context
(e.g. the user's age, goals or follow-up questions), but always analyze the portfolio data attached to the
latest question - it is the current state and may differ from earlier ones."""

_client = None


def gemini_client():
    """Returns the shared Gemini client, created on first use."""
    global _client
    if _client is None:
        # The library reads the key from GEMINI_API_KEY (or GOOGLE_API_KEY)
        _client = genai.Client(http_options=genai_types.HttpOptions(timeout=REQUEST_TIMEOUT_MS))
    return _client


def has_api_key():
    """Whether a Gemini API key is configured (the analyst is available)."""
    return bool(os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"))


def portfolio_summary(holdings, currency="ILS"):
    """Turns the holdings list into structured text sent to Gemini (not shown to the user).

    Amounts are shown in the display currency the user selected.
    """
    sign, rate = CURRENCIES[currency], ils_per_unit(currency)
    rows, total = [], 0.0
    for h in holdings:
        qty, price = float(h["quantity"]), float(h["unit_price"]) / rate
        value = qty * price
        total += value
        rows.append((h["symbol"], ASSET_TYPES.get(h["asset_type"], h["asset_type"]), qty, price, value))
    if not rows:
        return "The portfolio is currently empty - it has no assets."

    lines = [f"Currency: {currency}", f"Total value: {sign}{total:,.2f}", "", "Holdings:"]
    for symbol, asset_type, qty, price, value in sorted(rows, key=lambda r: -r[4]):
        share = value / total * 100 if total else 0
        lines.append(f"- {symbol} | type: {asset_type} | quantity: {qty:g} | unit price: {sign}{price:,.2f} "
                     f"| value: {sign}{value:,.2f} | {share:.1f}% of portfolio")

    by_type = {}
    for _, asset_type, _, _, value in rows:
        by_type[asset_type] = by_type.get(asset_type, 0) + value
    lines += ["", "Allocation by asset type:"]
    for asset_type, value in sorted(by_type.items(), key=lambda kv: -kv[1]):
        share = value / total * 100 if total else 0
        lines.append(f"- {asset_type}: {share:.1f}% ({sign}{value:,.2f})")
    return "\n".join(lines)


# UI language code -> the language the analyst answers in when no question was typed
ANSWER_LANGUAGES = {"he": "Hebrew", "en": "English"}


def answer_language(question, lang):
    """The language to answer in, as named in the instructions to Gemini: the question's own language.

    It is decided here because the model, left to choose, sometimes answered English questions in Hebrew.
    Symbols in capitals (SPY, TEVA.TA) don't count as words, so "מה דעתך על SPY" is a Hebrew question.
    """
    hebrew = len(re.findall(r"[\u05d0-\u05ea]+", question))
    other = len(re.findall(r"[^\W\d_\u05d0-\u05ea]*[^\W\d_A-Z\u05d0-\u05ea][^\W\d_\u05d0-\u05ea]*", question))
    if not hebrew and not other:  # nothing typed, or only symbols and numbers
        return ANSWER_LANGUAGES.get(lang, "Hebrew")
    if hebrew >= other:
        return "Hebrew"
    return "the language of the user's latest question (English for a question in English; not Hebrew)"


def build_contents(question, holdings, context_messages, currency="ILS"):
    """Builds the Gemini request: the context window, then the new question with the current portfolio."""
    contents = []
    for message in context_messages:
        role = "model" if message["role"] == "assistant" else "user"
        text = message["content"] or (DEFAULT_QUESTION if role == "user" else "")
        contents.append(genai_types.Content(role=role, parts=[genai_types.Part(text=text)]))
    contents.append(genai_types.Content(role="user", parts=[genai_types.Part(text=(
        f"<portfolio>\n{portfolio_summary(holdings, currency)}\n</portfolio>\n\n"
        f"<question>\n{question or DEFAULT_QUESTION}\n</question>"
    ))]))
    return contents


def analyze_stream(question, holdings, context_messages, lang="he", currency="ILS", light_first=False, info=None):
    """Asks Gemini and yields the answer in pieces as they are generated (streaming).

    The first piece is fetched before anything is yielded, so a failure of the primary model
    (overload / timeout) still falls back to the backup model, and API errors are raised
    before the reply to the browser has started. A model that is only slow doesn't hold the user
    up either: after HEDGE_SECONDS the backup is asked as well, and the first to answer is used.
    If Gemini is overloaded and no model answered, they are asked again after a short pause (RETRY_PAUSES).
    An answer that breaks off in the middle is started again with the next model: RESTART is yielded,
    and then the new answer's pieces.
    `info` (a dict) receives the model that answered and the milliseconds until its first piece.
    Yields nothing if the response was blocked or empty.
    """
    contents = build_contents(question, holdings, context_messages, currency)
    config = genai_types.GenerateContentConfig(
        system_instruction=ANALYST_SYSTEM.replace("{language}", answer_language(question, lang)),
        max_output_tokens=16000,
        # Low thinking: answers 2-3x faster than the default (dynamic) thinking, with similar quality here.
        thinking_config=genai_types.ThinkingConfig(thinking_level=THINKING_LEVEL),
    )
    # Visitors: Flash first while its daily quota lasts, then Flash-Lite.
    # light_first=True (the site owner): Flash-Lite first, so Flash's quota stays for visitors.
    models = [LIGHT_MODEL, MODEL, BACKUP_MODEL] if light_first else [MODEL, LIGHT_MODEL, BACKUP_MODEL]
    models = list(dict.fromkeys(models))  # the same model twice -> once
    begin = time.monotonic()
    for restarts_left in range(MAX_RESTARTS, -1, -1):
        model, first, chunks = first_to_answer(models, contents, config)
        if first is None:  # blocked or empty
            return
        if info is not None and not info:
            info.update(model=model, ms=round((time.monotonic() - begin) * 1000))
        try:
            yield first
            for chunk in chunks:
                if chunk.text:
                    yield chunk.text
            return
        except Exception as e:
            code = getattr(e, "code", None)
            print(f"[analyst] {model} broke off in the middle ({code or type(e).__name__})")
            refused = isinstance(e, genai_errors.APIError) and code not in RETRYABLE_CODES
            if refused or not restarts_left or time.monotonic() - begin > RESTART_WITHIN:
                raise
        models = [m for m in models if m != model] + [model]  # the one that broke off goes last
        yield RESTART


def first_to_answer(models, contents, config):
    """Asks the models in order until one starts answering. Returns (model, first piece, remaining pieces).

    The next model is asked when one fails, or is silent for HEDGE_SECONDS. The first piece is None if
    the response was blocked or empty. Raises the error if no model answered.
    """
    resting = [m for m in models if _model_blocked_until.get(m, 0) > time.time()]
    if len(resting) < len(models):  # if every model is resting, try them anyway
        models = [m for m in models if m not in resting]
    retry_models = models + [m for m in resting if m not in models]  # a retry may use the resting ones too
    pauses = list(RETRY_PAUSES)
    results = queue.Queue()  # (model, seconds, first piece, remaining pieces, error)
    started = {}

    def ask(model):
        """Starts one model in its own thread; its first piece (or error) goes to the queue."""
        started[model] = time.monotonic()

        def run():
            """The thread's work: waits for the model's first piece and reports it."""
            first = chunks = error = None
            try:
                chunks = gemini_client().models.generate_content_stream(model=model, contents=contents, config=config)
                first = next((c.text for c in chunks if c.text), None)
            except Exception as e:
                error = e
            results.put((model, time.monotonic() - started[model], first, chunks, error))
        threading.Thread(target=run, daemon=True).start()

    begin = time.monotonic()
    busy = None  # the last "overloaded" error
    waiting = list(models)
    running = {waiting[0]}  # asked, and no answer or error yet
    ask(waiting.pop(0))
    while True:
        try:
            model, seconds, first, chunks, error = results.get(timeout=HEDGE_SECONDS if waiting or (busy and pauses) else None)
        except queue.Empty:  # slow: ask the backup too, and use whichever answers first
            if not waiting:  # the others were only overloaded: ask them again instead of waiting for the silent one
                pauses.pop(0)
                waiting = [m for m in retry_models if m not in running]
                if not waiting:  # all of them are being asked right now
                    continue
            print(f"[analyst] no answer in {HEDGE_SECONDS}s, asking {waiting[0]} too")
            running.add(waiting[0])
            ask(waiting.pop(0))
            continue
        running.discard(model)
        if error is None:
            break
        print(f"[analyst] {model} failed after {seconds:.1f}s ({getattr(error, 'code', None) or type(error).__name__})")
        if isinstance(error, genai_errors.APIError):
            if error.code == 429:
                block_model(model, error)
            if error.code not in RETRYABLE_CODES:
                raise error
            if error.code in BUSY_CODES:
                busy = error
        if not waiting and not running:
            if not busy or not pauses or time.monotonic() - begin > RETRY_WITHIN:
                raise busy or error
            time.sleep(pauses.pop(0))
            print("[analyst] Gemini is overloaded, asking again")
            waiting = list(retry_models)
        if waiting:
            running.add(waiting[0])
            ask(waiting.pop(0))

    print(f"[analyst] {model} answered after {seconds:.1f}s")
    for slow in running:
        if started[slow] < started[model]:  # it was asked first, and is still silent
            _model_blocked_until[slow] = max(_model_blocked_until.get(slow, 0), time.time() + SLOW_COOLDOWN)
    return model, first, chunks


# ======================================================================
# Market data (Yahoo Finance)
# ======================================================================
YAHOO_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{}"
CACHE_SECONDS = 60
CACHE_MAX_ENTRIES = 2000  # the price caches are emptied when they grow past this, so memory stays small
_cache = {}  # symbol -> (time, data)

# Some exchanges quote prices in a currency's minor unit: code -> (main currency, units per main unit)
MINOR_CURRENCIES = {
    "ILA": ("ILS", 100),  # Tel Aviv: agorot
    "GBp": ("GBP", 100),  # London: pence
    "GBX": ("GBP", 100),
    "ZAc": ("ZAR", 100),  # Johannesburg: cents
}


def normalize_currency(code):
    """Returns (currency, divisor): the main currency and what to divide minor-unit prices by."""
    code = code or "USD"
    if code in MINOR_CURRENCIES:
        return MINOR_CURRENCIES[code]
    return code.upper(), 1


def fetch_chart(symbol, params=None, timeout=10):
    """Calls Yahoo's chart API and returns the first result, or None if the symbol is unknown."""
    url = YAHOO_URL.format(urllib.parse.quote(symbol, safe=""))  # "/" too, so a symbol can't change the path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            result = json.load(r)["chart"]["result"]
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise
    return result[0] if result else None


def fetch_meta(symbol):
    """Returns the asset's meta data from Yahoo (cached), or None if not found."""
    now = time.time()
    hit = _cache.get(symbol)
    if hit and now - hit[0] < CACHE_SECONDS:
        return hit[1]
    chart = fetch_chart(symbol)
    meta = chart["meta"] if chart else None
    if meta and meta.get("regularMarketPrice") is None:
        meta = None
    if len(_cache) >= CACHE_MAX_ENTRIES:
        _cache.clear()
    _cache[symbol] = (now, meta)
    return meta


def quote(symbol):
    """Returns the asset's current price, in its own currency and in ILS, or None if not found."""
    meta = fetch_meta(symbol)
    if not meta:
        return None
    currency, divisor = normalize_currency(meta.get("currency"))
    price = float(meta["regularMarketPrice"]) / divisor
    if currency == "ILS":
        price_ils = price
    else:
        fx = fetch_meta(f"{currency}ILS=X")
        if not fx:
            raise RuntimeError(f"no exchange rate for {currency}")
        price_ils = price * float(fx["regularMarketPrice"])

    return {
        "symbol": meta.get("symbol", symbol),
        "name": meta.get("longName") or meta.get("shortName") or symbol,
        "price": round(price, 4),
        "currency": currency,
        "priceILS": round(price_ils, 4),
        # Yahoo's asset class, e.g. EQUITY, ETF, MUTUALFUND, CRYPTOCURRENCY (used to pre-select the asset type)
        "instrumentType": meta.get("instrumentType"),
    }


# ---------- Live portfolio prices ----------
QUOTE_WORKERS = 8  # quotes fetched at the same time
REFRESH_TIMEOUT = 12  # seconds; whatever has not arrived by then keeps its last known price
LEGACY_PRICE_RATIO = 3  # an older holding follows the market only if its price is within this factor of it
_quote_pool = ThreadPoolExecutor(QUOTE_WORKERS, thread_name_prefix="quote")


def live_quotes(symbols, timeout=REFRESH_TIMEOUT):
    """Fetches several quotes in parallel. Returns {symbol: quote}, without the ones that failed or are unknown."""
    jobs = {_quote_pool.submit(quote, symbol): symbol for symbol in symbols}
    done, late = wait(jobs, timeout=timeout)
    for job in late:
        job.cancel()
    quotes = {}
    for job in done:
        if job.exception():
            print(f"[quote] {jobs[job]} failed: {type(job.exception()).__name__}: {job.exception()}")
        elif job.result():
            quotes[jobs[job]] = job.result()
    return quotes


def refresh_prices(user_id, timeout=REFRESH_TIMEOUT):
    """Updates the user's holdings to the current market prices and saves them.

    Cash and prices typed by hand are left alone. Returns (holdings, stale), where stale lists the
    symbols that should have been updated but had no live price; they keep the last known one.
    """
    holdings = list_holdings(user_id)
    live = [h for h in holdings if h["asset_type"] != CASH_ASSET_TYPE and h["auto_price"] != 0 and len(h["symbol"]) <= 30]
    quotes = live_quotes({h["symbol"] for h in live}, timeout)
    changes, stale = [], []
    for h in live:
        found = quotes.get(h["symbol"])
        if not found:
            if h["auto_price"]:
                stale.append(h["symbol"])
            continue
        price, old = found["priceILS"], h["unit_price"]
        if h["auto_price"] is None:
            # An older holding: we don't know if its price was typed by hand. A price far from the
            # market means its name only happens to match a Yahoo symbol, so it is kept as it is.
            same_asset = not old or 1 / LEGACY_PRICE_RATIO < price / old < LEGACY_PRICE_RATIO
            h["auto_price"] = int(same_asset)
        elif price == old:
            continue
        if h["auto_price"]:
            h["unit_price"] = price
        changes.append((h["unit_price"], h["auto_price"], h["id"], h["symbol"]))
    if changes:
        with get_connection() as conn:
            # The conditions skip a holding the user edited while the prices were on their way
            conn.executemany("UPDATE holdings SET unit_price = ?, auto_price = ? "
                             "WHERE id = ? AND symbol = ? AND COALESCE(auto_price, 1) = 1", changes)
    return holdings, stale


# ---------- Sample portfolio (guests) ----------
# (symbol, asset type, quantity): a mix that shows every part of the dashboard
SAMPLE_HOLDINGS = [("SPY", "etf", 12), ("QQQM", "etf", 20), ("AAPL", "stocks", 15), ("TEVA.TA", "stocks", 120),
                   ("AGG", "bonds", 40), ("BTC-USD", "crypto", 0.05)]
SAMPLE_CASH = ("עו״ש", 15000)  # shown as "Checking account" on the English page (cashNames in en.json)


def add_sample_portfolio(user_id):
    """Fills an empty portfolio with the sample holdings at today's prices. Returns the number added.

    Raises ValueError if the portfolio isn't empty, RuntimeError if there are no market prices.
    """
    quotes = live_quotes({symbol for symbol, _, _ in SAMPLE_HOLDINGS})
    if not quotes:
        raise RuntimeError("no market prices")
    rows = [(symbol, kind, quantity, quotes[symbol]["priceILS"], 1)
            for symbol, kind, quantity in SAMPLE_HOLDINGS if symbol in quotes]
    rows.append((SAMPLE_CASH[0], CASH_ASSET_TYPE, SAMPLE_CASH[1], 1, 0))
    with get_connection() as conn:
        portfolio_id = portfolio_id_for(conn, user_id)
        if conn.execute("SELECT COUNT(*) AS n FROM holdings WHERE portfolio_id = ?", (portfolio_id,)).fetchone()["n"]:
            raise ValueError("the portfolio is not empty")
        conn.executemany("INSERT INTO holdings (portfolio_id, symbol, asset_type, quantity, unit_price, auto_price) "
                         "VALUES (?, ?, ?, ?, ?, ?)", [(portfolio_id, *row) for row in rows])
    return len(rows)


# ---------- Historical comparison (portfolio vs. benchmarks) ----------
BENCHMARKS = ["SPY", "QQQM"]
# range key -> Yahoo "interval" (weekly points keep the 5-year chart light)
COMPARE_RANGES = {"1mo": "1d", "6mo": "1d", "1y": "1d", "5y": "1wk"}
HISTORY_CACHE_SECONDS = 600
_history_cache = {}  # (symbol, range) -> (time, data)


def fetch_history(symbol, range_key):
    """Returns {"times": [...], "prices": [...], "currency": str} from Yahoo, or None if not found.

    Uses dividend-adjusted closes when available, so returns include dividends (total return).
    Prices are in the asset's own currency (agorot are converted to shekels).
    """
    cache_key = (symbol, range_key)
    now = time.time()
    hit = _history_cache.get(cache_key)
    if hit and now - hit[0] < HISTORY_CACHE_SECONDS:
        return hit[1]

    chart = fetch_chart(symbol, {"range": range_key, "interval": COMPARE_RANGES[range_key]}, timeout=15)
    data = None
    if chart and chart.get("timestamp"):
        indicators = chart.get("indicators", {})
        adjusted = (indicators.get("adjclose") or [{}])[0].get("adjclose")
        closes = adjusted or (indicators.get("quote") or [{}])[0].get("close") or []
        currency, divisor = normalize_currency(chart["meta"].get("currency"))
        points = [(t, p / divisor) for t, p in zip(chart["timestamp"], closes) if p is not None]
        if points:
            data = {
                "times": [t for t, _ in points],
                "prices": [p for _, p in points],
                "currency": currency,
            }
    if len(_history_cache) >= CACHE_MAX_ENTRIES:
        _history_cache.clear()
    _history_cache[cache_key] = (now, data)
    return data


def values_on_grid(times, values, grid):
    """Aligns a time series to the grid: each grid time takes the last known value at or before it.

    Grid times before the first data point take the first value (the asset is treated as flat).
    """
    out, j = [], 0
    for t in grid:
        while j + 1 < len(times) and times[j + 1] <= t:
            j += 1
        out.append(values[j])
    return out


def history_in_ils(symbol, range_key, grid):
    """Returns the asset's price in ILS for every grid time, or None if Yahoo has no history for it."""
    history = fetch_history(symbol, range_key)
    if not history:
        return None
    prices = values_on_grid(history["times"], history["prices"], grid)
    if history["currency"] != "ILS":
        fx = fetch_history(f"{history['currency']}ILS=X", range_key)
        if not fx:
            raise RuntimeError(f"no exchange rate history for {history['currency']}")
        rates = values_on_grid(fx["times"], fx["prices"], grid)
        prices = [p * r for p, r in zip(prices, rates)]
    return prices


def compare_portfolio(holdings, range_key, currency="ILS"):
    """Compares the current portfolio, held over the whole period, with 100% in each benchmark.

    Values are calculated in the display currency (ILS or USD), using the historical exchange
    rate, so the returns are what an investor in that currency would see.
    Returns cumulative returns (0.05 = +5%) per grid time.
    Cash, and holdings with no Yahoo history (e.g. manually priced assets), keep a constant ILS value.
    """
    # The first benchmark's trading days form the shared time grid.
    base = fetch_history(BENCHMARKS[0], range_key)
    if not base:
        raise RuntimeError("no benchmark history")
    grid = base["times"]

    portfolio_values = [0.0] * len(grid)
    flat_symbols = []
    for h in holdings:
        # Cash names are free text, so they are never looked up on Yahoo
        prices = None if h["asset_type"] == CASH_ASSET_TYPE else history_in_ils(h["symbol"], range_key, grid)
        if prices is None:
            prices = [h["unit_price"]] * len(grid)
            flat_symbols.append(h["symbol"])
        for i, p in enumerate(prices):
            portfolio_values[i] += h["quantity"] * p

    # ILS -> display currency, per grid time
    if currency == "ILS":
        rates = [1.0] * len(grid)
    else:
        fx = fetch_history(USD_ILS_SYMBOL, range_key)
        if not fx:
            raise RuntimeError("no USD/ILS exchange rate history")
        rates = values_on_grid(fx["times"], fx["prices"], grid)

    def in_currency(values):
        """Values in ILS -> values in the display currency, at each time's own rate."""
        return [v / r for v, r in zip(values, rates)]

    def cumulative_returns(values):
        """The change since the first value, for every value."""
        start = values[0]
        return [round(v / start - 1, 6) if start else 0.0 for v in values]

    portfolio_values = in_currency(portfolio_values)
    series = [{"key": "portfolio", "returns": cumulative_returns(portfolio_values)}]
    for symbol in BENCHMARKS:
        benchmark = in_currency(history_in_ils(symbol, range_key, grid))
        series.append({"key": symbol, "returns": cumulative_returns(benchmark)})

    return {
        "range": range_key,
        "times": grid,
        "series": series,
        "currency": currency,
        "start_value": round(portfolio_values[0], 2),
        "end_value": round(portfolio_values[-1], 2),
        "flat_symbols": flat_symbols,
    }


# ======================================================================
# HTTP handler
# ======================================================================
def json_default(value):
    """Turns values JSON can't hold into text: PostgreSQL returns dates as datetime objects."""
    if isinstance(value, (datetime.date, datetime.datetime)):
        return value.isoformat()
    raise TypeError(f"{type(value).__name__} is not JSON serializable")


def make_cookie(name, value, max_age, path="/"):
    """A Set-Cookie value (max_age None = until the browser closes).

    HttpOnly: page scripts can't read it. SameSite=Lax: other sites can't send it with their requests
    (it is still sent when Google redirects back to us). Secure: HTTPS only.
    """
    parts = [f"{name}={value}", f"Path={path}", "HttpOnly", "SameSite=Lax"]
    if max_age is not None:  # without Max-Age the browser deletes the cookie when it closes
        parts.insert(2, f"Max-Age={max_age}")
    if SECURE_COOKIES:
        parts.append("Secure")
    return "; ".join(parts)


# Sent with every response. The Content-Security-Policy lets the page load scripts, styles and data
# only from this site (no inline or outside scripts), and no other site may show it in a frame.
SECURITY_HEADERS = [
    ("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                                "img-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'self'; "
                                "form-action 'self'; frame-ancestors 'none'"),
    ("X-Content-Type-Options", "nosniff"),
    ("X-Frame-Options", "DENY"),
    ("Referrer-Policy", "same-origin"),
    # The site uses no camera, microphone, location or payment features, so no page may ask for them
    ("Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=(), usb=()"),
    ("Cross-Origin-Opener-Policy", "same-origin"),
]
if SECURE_COOKIES:  # served over HTTPS: browsers must always use HTTPS for this site
    SECURITY_HEADERS.append(("Strict-Transport-Security", "max-age=31536000"))

# Endpoints that work without signing in
PUBLIC_PATHS = {"/api/status", "/auth/logout", "/auth/guest"}

_local_user_id = None
_local_user_lock = threading.Lock()


def local_mode_user_id():
    """The built-in user's id in local mode, looked up once (the lock keeps parallel first requests in step)."""
    global _local_user_id
    with _local_user_lock:
        if _local_user_id is None:
            _local_user_id = local_user_id()
    return _local_user_id


class BadRequest(Exception):
    """Invalid client input; answered with HTTP 400."""


def parse_holding_id(path):
    """Returns the id from /api/holdings/<id>, or None if the path does not match."""
    prefix = "/api/holdings/"
    rest = path[len(prefix):]
    if path.startswith(prefix) and rest.isascii() and rest.isdigit():
        return int(rest)
    return None


class Handler(SimpleHTTPRequestHandler):
    """Handles every request: static files from public/, sign-in under /auth/, and the JSON API under /api/."""

    # The "Server" header doesn't reveal the Python version (less to go on for an attacker)
    server_version = "LiorAnalyzer"
    sys_version = ""
    # A client that stops sending in the middle of a request is dropped after this many seconds,
    # so slow or stuck connections can't hold the server's threads forever
    timeout = 60

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=PUBLIC_DIR, **kwargs)

    def end_headers(self):
        """Adds the caching rule and the security headers to every response."""
        # Static files: the browser must check for a newer version on every load (a cheap 304 if unchanged),
        # so after an update it never runs an old app.js against the new server.
        # (API and sign-in replies set their own Cache-Control.)
        if not self.path.startswith(("/api/", "/auth/")):
            self.send_header("Cache-Control", "no-cache")
        for name, value in SECURITY_HEADERS:
            self.send_header(name, value)
        super().end_headers()

    def list_directory(self, path):
        """Folders under public/ are never listed."""
        self.send_error(404)

    def log_message(self, format, *args):
        """Logs requests without their query strings, which can hold sign-in codes."""
        if args and isinstance(args[0], str):
            args = (args[0].split("?", 1)[0],) + args[1:]
        super().log_message(format, *args)

    # ---------- Routing ----------
    def do_GET(self):
        """Health check, sign-in, API reads, and otherwise a static file from public/."""
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/healthz":
            # Render's health check. It doesn't touch the database, so it never wakes Neon up.
            return self.send_json(200, {"ok": True})
        if parsed.path.startswith("/auth/"):
            return self.handle_auth(parsed)
        if parsed.path == "/privacy":  # open without sign-in, and linked from Google's sign-in screen
            self.path = "/privacy.html"
            return super().do_GET()
        if not parsed.path.startswith("/api/"):
            return super().do_GET()
        self.handle_api(self.api_get, parsed)

    def do_POST(self):
        """Signing out, guest entry and the API's POST endpoints."""
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/auth/logout":
            return self.handle_api(self.auth_logout, parsed)
        if parsed.path == "/auth/guest":
            return self.handle_api(self.auth_guest, parsed)
        self.handle_api(self.api_post, parsed)

    def do_PUT(self):
        """The API's PUT endpoint."""
        self.handle_api(self.api_put, urllib.parse.urlparse(self.path))

    def do_DELETE(self):
        """The API's DELETE endpoints."""
        self.handle_api(self.api_delete, urllib.parse.urlparse(self.path))

    def handle_api(self, method, parsed):
        """Checks the request, finds the signed-in user, runs an API method, and turns common errors into JSON.

        Every endpoint except the public ones needs a signed-in user (self.user_id); requests that
        change data must come from the site's own pages (see same_origin).
        """
        try:
            if self.command != "GET" and not self.same_origin():
                return self.send_json(403, {"error": "bad_origin"})
            self.user_id = None
            if parsed.path not in PUBLIC_PATHS:
                self.user_id = self.current_user_id()
                if self.user_id is None:
                    return self.send_json(401, {"error": "unauthorized"})
            method(parsed)
        except BadRequest as e:
            self.send_json(400, {"error": "bad_request", "detail": str(e)})
        except DB_ERRORS as e:
            print(f"[db] {type(e).__name__}: {e}")
            self.send_json(500, {"error": "database_error"})
        except (BrokenPipeError, ConnectionResetError):
            pass  # the browser closed the connection
        except Exception as e:  # unexpected bug: log it and still answer with JSON
            print(f"[api] {type(e).__name__}: {e}")
            self.send_json(500, {"error": "internal_error"})

    def api_get(self, parsed):
        """GET endpoints (reading data)."""
        path = parsed.path
        if path == "/api/status":
            return self.send_json(200, {"analyst": has_api_key(), "auth": AUTH_ENABLED, "guests": GUESTS_ENABLED})
        if path == "/api/me":
            user = get_user(self.user_id)
            return self.send_json(200, {"user": user, "auth": AUTH_ENABLED, "quota": quota_status(user)})
        if path == "/api/portfolio":
            return self.send_json(200, get_portfolio(self.user_id))
        if path == "/api/history":
            params = urllib.parse.parse_qs(parsed.query)
            try:
                limit = max(1, min(int(params.get("limit", [HISTORY_DISPLAY_LIMIT])[0]), 1000))
            except ValueError:
                raise BadRequest("limit must be a number")
            return self.send_json(200, {"messages": get_recent_messages(self.user_id, limit), "context_turns": CONTEXT_TURNS})
        if path == "/api/quote":
            return self.handle_quote(parsed)
        if path == "/api/compare":
            return self.handle_compare(parsed)
        self.send_json(404, {"error": "not found"})

    def api_post(self, parsed):
        """POST endpoints (adding data and asking the analyst)."""
        path = parsed.path
        if path == "/api/analyze":
            return self.handle_analyze()
        if path == "/api/prices/refresh":
            holdings, stale = refresh_prices(self.user_id)
            return self.send_json(200, {"holdings": holdings, "stale": stale, "updated_at": int(time.time())})
        if path == "/api/portfolio/sample":
            return self.handle_sample()
        if path == "/api/holdings":
            try:
                holding = create_holding(self.user_id, self.read_holding())
            except ValueError as e:
                raise BadRequest(str(e))
            return self.send_json(201, holding)
        self.send_json(404, {"error": "not found"})

    def api_put(self, parsed):
        """PUT /api/holdings/<id>: update one of the user's holdings."""
        holding_id = parse_holding_id(parsed.path)
        if holding_id is None:
            return self.send_json(404, {"error": "not found"})
        holding = update_holding(self.user_id, holding_id, self.read_holding())
        if holding is None:
            return self.send_json(404, {"error": "holding not found"})
        self.send_json(200, holding)

    def api_delete(self, parsed):
        """DELETE endpoints: one holding, the whole chat history, or the whole account."""
        if parsed.path == "/api/history":
            clear_chat_history(self.user_id)
            return self.send_json(200, {"ok": True})
        if parsed.path == "/api/account":
            if not AUTH_ENABLED:  # local mode has one built-in user and no accounts to delete
                return self.send_json(404, {"error": "not found"})
            delete_account(self.user_id)
            return self.send_json(200, {"ok": True}, cookies=[make_cookie(SESSION_COOKIE, "", 0)])
        holding_id = parse_holding_id(parsed.path)
        if holding_id is None:
            return self.send_json(404, {"error": "not found"})
        if not delete_holding(self.user_id, holding_id):
            return self.send_json(404, {"error": "holding not found"})
        self.send_json(200, {"ok": True})

    # ---------- Handlers ----------
    def handle_sample(self):
        """POST /api/portfolio/sample: a guest's empty portfolio is filled with sample holdings."""
        if not get_user(self.user_id)["is_guest"]:
            return self.send_json(403, {"error": "guests_only"})
        try:
            add_sample_portfolio(self.user_id)
        except ValueError:
            return self.send_json(409, {"error": "not_empty"})
        except RuntimeError:
            return self.send_json(502, {"error": "data_unavailable"})
        self.send_json(201, get_portfolio(self.user_id))

    def handle_quote(self, parsed):
        """GET /api/quote?symbol=...: the live price from Yahoo Finance."""
        symbol = urllib.parse.parse_qs(parsed.query).get("symbol", [""])[0].strip().upper()
        if not symbol or len(symbol) > 30:
            raise BadRequest("symbol must be 1-30 characters")
        try:
            data = quote(symbol)
        except Exception as e:  # network / data source error
            print(f"[quote] {symbol} failed: {type(e).__name__}: {e}")
            return self.send_json(502, {"error": "data_unavailable"})
        if not data:
            return self.send_json(404, {"error": "not found"})
        self.send_json(200, data)

    def handle_compare(self, parsed):
        """GET /api/compare: the user's portfolio vs. the benchmarks over a time range."""
        params = urllib.parse.parse_qs(parsed.query)
        range_key = params.get("range", ["1y"])[0]
        currency = parse_currency(params.get("currency", ["ILS"])[0])
        if range_key not in COMPARE_RANGES:
            raise BadRequest(f"range must be one of: {', '.join(COMPARE_RANGES)}")
        holdings = list_holdings(self.user_id)
        if not holdings:
            return self.send_json(409, {"error": "empty_portfolio"})
        try:
            data = compare_portfolio(holdings, range_key, currency)
        except Exception as e:  # network / data source error
            print(f"[compare] failed: {type(e).__name__}: {e}")
            return self.send_json(502, {"error": "data_unavailable"})
        self.send_json(200, data)

    def handle_analyze(self):
        """POST /api/analyze: asks Gemini about the user's portfolio and streams the answer back."""
        if not has_api_key():
            return self.send_json(503, {"error": "no_api_key"})
        body = self.read_json()
        question = str(body.get("question", "")).strip()[:4000]
        lang = body.get("lang") if body.get("lang") in ANSWER_LANGUAGES else "he"
        currency = parse_currency(body.get("currency"))
        user = get_user(self.user_id)
        try:
            reserve_question(user)  # daily limits (see reserve_question)
        except QuotaExceeded as e:
            return self.send_json(429, {"error": str(e), "quota": quota_status(user)})
        # The portfolio and the context window are read from the database (the source of truth).
        holdings, _ = refresh_prices(self.user_id, timeout=4)  # usually instant: prices are cached for a minute
        context_messages = get_context_window(self.user_id)
        info = {}  # filled in by analyze_stream: which model answered, and how fast
        owner = user_limit(user) is None  # the owner (no limit) gets Flash-Lite first
        stream = analyze_stream(question, holdings, context_messages, lang, currency, light_first=owner, info=info)
        try:
            first = next(stream, None)  # errors before the answer starts get a normal JSON error reply
        except genai_errors.APIError as e:
            refund_question(self.user_id)  # no answer: the question isn't counted
            if e.code in (400, 401, 403) and "key" in str(e).lower():
                return self.send_json(401, {"error": "bad_api_key"})
            if e.code == 429:
                return self.send_json(429, {"error": "rate_limited"})
            return self.send_json(502, {"error": f"api_error {e.code}"})
        except Exception as e:  # timeout / network error
            refund_question(self.user_id)
            print(f"[analyst] failed: {type(e).__name__}: {e}")
            return self.send_json(504, {"error": "timeout"})
        if first is None:
            refund_question(self.user_id)
            return self.send_json(422, {"error": "refused"})

        # The answer is streamed to the browser as NDJSON: one {"delta": "..."} line per piece,
        # {"restart": true} if the answer broke off and starts again (the pieces so far are dropped),
        # then {"done": true}, or {"error": "..."} if the answer broke off in the middle.
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Accel-Buffering", "no")
        if info:  # visible in the browser's developer tools (Network -> Timing)
            self.send_header("Server-Timing", f'gemini;desc="{info["model"]}";dur={info["ms"]}')
        self.end_headers()
        self.close_connection = True  # no Content-Length: the end of the reply is marked by closing the connection
        parts = []
        try:
            for piece in itertools.chain([first], stream):
                if piece is RESTART:
                    parts.clear()
                    self.write_line({"restart": True})
                    continue
                parts.append(piece)
                self.write_line({"delta": piece})
        except (BrokenPipeError, ConnectionResetError):
            return  # the browser went away; don't save a half answer
        except Exception as e:  # the model stopped in the middle
            print(f"[analyst] stream broke: {type(e).__name__}: {e}")
            refund_question(self.user_id)  # an answer that broke off isn't counted
            return self.write_line({"error": "timeout"})
        # Saved only after a complete answer, so the history never has a question without a reply.
        save_turn(self.user_id, question, "".join(parts).strip())
        self.write_line({"done": True, "quota": quota_status(user)})

    # ---------- Sign-in ----------
    def handle_auth(self, parsed):
        """GET /auth/login and /auth/callback: the two steps of signing in with Google."""
        try:
            if parsed.path == "/auth/login":
                return self.auth_login()
            if parsed.path == "/auth/callback":
                return self.auth_callback(parsed)
            self.send_json(404, {"error": "not found"})
        except SignInError as e:
            self.redirect(f"/?auth_error={e}", [make_cookie(STATE_COOKIE, "", 0, "/auth/")])
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:  # database or unexpected error: back to the sign-in screen
            print(f"[auth] {type(e).__name__}: {e}")
            self.redirect("/?auth_error=failed", [make_cookie(STATE_COOKIE, "", 0, "/auth/")])

    def auth_login(self):
        """Sends the browser to Google's sign-in page, remembering a one-time state and nonce in a cookie."""
        if not AUTH_ENABLED:
            raise SignInError("not_configured")
        state, nonce = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
        self.redirect(google_sign_in_url(state, nonce), [make_cookie(STATE_COOKIE, f"{state}.{nonce}", 600, "/auth/")])

    def auth_callback(self, parsed):
        """Google sends the browser back here: check it, find or create the user, and start a session."""
        if not AUTH_ENABLED:
            raise SignInError("not_configured")
        params = urllib.parse.parse_qs(parsed.query)
        if "error" in params:  # e.g. the user closed Google's consent screen
            raise SignInError("cancelled")
        expected_state, _, nonce = self.cookies().get(STATE_COOKIE, "").partition(".")
        state, code = params.get("state", [""])[0], params.get("code", [""])[0]
        # The state must match the cookie set in auth_login: this blocks forged sign-in links (login CSRF)
        if not (expected_state and code and hmac.compare_digest(state, expected_state)):
            raise SignInError("failed")
        google_sub, email, name = google_identity(code, nonce)
        if not is_allowed(email):
            raise SignInError("not_allowed")
        user_id = save_user(google_sub, email, name)
        # A guest who signs in keeps the guest portfolio and chat, if the account has no data of its own yet
        guest_id = self.guest_user_id()
        if guest_id is not None:
            adopt_guest_portfolio(guest_id, user_id)
            delete_guest(guest_id)
        token = create_session(user_id)
        self.redirect("/", [make_cookie(SESSION_COOKIE, token, SESSION_DAYS * 86400),
                            make_cookie(STATE_COOKIE, "", 0, "/auth/")])

    def auth_logout(self, parsed):
        """POST /auth/logout: ends the session and removes the cookie. A guest's data is deleted."""
        self.end_guest_session()
        delete_session(self.cookies().get(SESSION_COOKIE))
        self.send_json(200, {"ok": True}, cookies=[make_cookie(SESSION_COOKIE, "", 0)])

    def auth_guest(self, parsed):
        """POST /auth/guest: enter without signing in, with a temporary guest portfolio.

        The cookie has no expiry date, so the browser deletes it when it closes; the server
        deletes the guest's data when the session ends (at the latest after GUEST_HOURS).
        """
        if not GUESTS_ENABLED:
            return self.send_json(403, {"error": "guests_closed"})
        self.end_guest_session()
        delete_session(self.cookies().get(SESSION_COOKIE))  # a signed-in user who enters as a guest is signed out
        if count_live_guests() >= MAX_LIVE_GUESTS:
            return self.send_json(503, {"error": "guests_busy"})
        token = create_session(create_guest(), lifetime=GUEST_HOURS * 3600)
        self.send_json(200, {"ok": True}, cookies=[make_cookie(SESSION_COOKIE, token, None)])

    def guest_user_id(self):
        """The guest's user id if the request's session belongs to a guest, otherwise None."""
        user_id = session_user_id(self.cookies().get(SESSION_COOKIE))
        user = get_user(user_id) if user_id is not None else None
        return user_id if user and user["is_guest"] else None

    def end_guest_session(self):
        """If the request's session belongs to a guest, deletes that guest and their data."""
        guest_id = self.guest_user_id()
        if guest_id is not None:
            delete_guest(guest_id)

    def current_user_id(self):
        """The signed-in user's id (or the built-in user in local mode), or None."""
        if not AUTH_ENABLED:
            return local_mode_user_id()
        cleanup_if_due()
        return session_user_id(self.cookies().get(SESSION_COOKIE))

    def cookies(self):
        """The request's cookies as a dict (empty if the header is missing or malformed)."""
        try:
            jar = http.cookies.SimpleCookie(self.headers.get("Cookie", ""))
        except http.cookies.CookieError:
            return {}
        return {key: morsel.value for key, morsel in jar.items()}

    def same_origin(self):
        """Whether a data-changing request was sent by the site's own pages.

        Browsers add an Origin header to every POST / PUT / DELETE request, and another site
        can't fake it, so comparing it with our own host blocks cross-site request forgery (CSRF).
        Together with SameSite=Lax cookies, this means only our own pages can change data.
        """
        origin = self.headers.get("Origin") or self.headers.get("Referer")
        return bool(origin) and urllib.parse.urlparse(origin).netloc == self.headers.get("Host")

    def redirect(self, location, cookies=()):
        """Sends the browser to another address, setting the given cookies."""
        self.send_response(302)
        self.send_header("Location", location)
        for cookie in cookies:
            self.send_header("Set-Cookie", cookie)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", "0")
        self.end_headers()

    # ---------- Helpers ----------
    def read_json(self):
        """Reads and parses the JSON request body. Raises BadRequest on invalid input."""
        try:
            length = int(self.headers.get("Content-Length", 0))
        except ValueError:
            raise BadRequest("invalid Content-Length")
        if length < 0 or length > MAX_BODY_BYTES:  # a negative length would read until the client closes
            raise BadRequest("request body too large")
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise BadRequest("invalid JSON")
        if not isinstance(body, dict):
            raise BadRequest("JSON body must be an object")
        return body

    def read_holding(self):
        """Reads and validates a holding from the request body."""
        try:
            return validate_holding(self.read_json())
        except ValueError as e:
            raise BadRequest(str(e))

    def write_line(self, body):
        """Writes one NDJSON line of a streamed reply and sends it right away."""
        self.wfile.write(json.dumps(body, ensure_ascii=False, default=json_default).encode("utf-8") + b"\n")
        self.wfile.flush()

    def send_json(self, status, body, cookies=()):
        """Sends a complete JSON response, setting the given cookies."""
        payload = json.dumps(body, ensure_ascii=False, default=json_default).encode("utf-8")
        self.send_response(status)
        for cookie in cookies:
            self.send_header("Set-Cookie", cookie)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(payload)


if __name__ == "__main__":
    check_public_settings()
    try:
        init_db()
    except DB_ERRORS as e:
        # A clear message instead of a long traceback, e.g. for a mistyped DATABASE_URL
        raise SystemExit(f"Could not open the database {describe_database()}: {hide_passwords(e)}\n"
                         "Check DATABASE_URL in your .env file, or in Render's Environment settings "
                         "(or remove it to use the local SQLite file).")
    print(f"Database: {describe_database()}")
    print("Sign-in: Google" if AUTH_ENABLED else "Sign-in: off (local mode - one user, no sign-in)")
    print(f"Serving on {PUBLIC_URL}" + (f" (listening on {HOST}:{PORT})" if IS_PUBLIC else ""))
    # Render stops the server with SIGTERM on every deploy: exit cleanly (closing database connections)
    signal.signal(signal.SIGTERM, lambda signum, frame: sys.exit(0))
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
