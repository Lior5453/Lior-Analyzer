"""Automated check of sign-in, user isolation, guest mode, account deletion and input validation.

Run from the repository folder:  python tests/smoke_test.py  [postgresql://... of an empty TEST database]
Starts the server on port 8765 with a fake Google sign-in (no Google account or API key needed).
Without an argument it uses a separate SQLite file (data/smoke_test.db), so your real data is untouched.
"""

import http.cookies
import json
import os
import sys
import threading
import time
import types
import urllib.error
import urllib.request

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DBURL = sys.argv[1] if len(sys.argv) > 1 else ""
os.environ.update(
    GOOGLE_CLIENT_ID="cid",
    GOOGLE_CLIENT_SECRET="sec",
    OPEN_SIGNUPS="true",
    OWNER_EMAIL="owner@x.com",
    PORT="8765",
    DATABASE_URL=DBURL,
    GEMINI_API_KEY="",
)
sys.path.insert(0, REPO)
import server  # noqa: E402

if not DBURL:  # a separate SQLite file, deleted first, so the real data/portfolio.db is never touched
    server.DB_PATH = os.path.join(REPO, "data", "smoke_test.db")
    if os.path.exists(server.DB_PATH):
        os.remove(server.DB_PATH)
# Fake Google: the sign-in "code" picks a test user
server.google_identity = lambda code, nonce: {"a": ("sub-a", "a@x.com", "A"), "b": ("sub-b", "b@x.com", "B")}[code]
server.init_db()
srv = server.ThreadingHTTPServer(("127.0.0.1", 8765), server.Handler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
HOST = "127.0.0.1:8765"  # not "localhost": Windows tries IPv6 first, which adds 2 seconds to every request
B = f"http://{HOST}"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """Keeps redirects as they are, so the test can read their Location and cookies."""

    def redirect_request(self, *a, **k):
        """None = don't follow the redirect."""
        return None


opener = urllib.request.build_opener(NoRedirect)
fails = []


def check(name, cond):
    """Prints PASS / FAIL for one check and remembers the failures."""
    print(("PASS " if cond else "FAIL ") + name)
    if not cond:
        fails.append(name)


def req(method, path, body=None, cookies=None, origin=True):
    """Sends one request like the browser would. Returns (status, JSON body, cookies set, headers)."""
    h = {"Host": HOST}
    if origin:
        h["Origin"] = B
    if body is not None:
        h["Content-Type"] = "application/json"
    if cookies:
        h["Cookie"] = "; ".join(f"{k}={v}" for k, v in cookies.items())
    r = urllib.request.Request(
        B + path, data=json.dumps(body).encode() if body is not None else None, method=method, headers=h
    )
    try:
        resp = opener.open(r)
    except urllib.error.HTTPError as e:
        resp = e
    set_c = {}
    for v in resp.headers.get_all("Set-Cookie") or []:
        c = http.cookies.SimpleCookie(v.split(";")[0])
        set_c.update({k: m.value for k, m in c.items()})
    raw = resp.read()
    try:
        data = json.loads(raw)
    except Exception:
        data = raw
    return resp.status, data, set_c, resp.headers


def login(code, cookies=None):
    """Signs in through /auth/login and /auth/callback (Google is faked). Returns the session token."""
    s, _, c, h = req("GET", "/auth/login", origin=False)
    state = c["oauth_state"]
    st = state.split(".")[0]
    jar = dict(cookies or {})
    jar["oauth_state"] = state
    s, _, c, h = req("GET", f"/auth/callback?state={st}&code={code}", cookies=jar, origin=False)
    return c.get("session")


# ---------- Signed-in users can only reach their own data ----------
check("unauth portfolio 401", req("GET", "/api/portfolio")[0] == 401)
check("status public", req("GET", "/api/status")[1]["guests"] is True)
check("security headers", "frame-ancestors 'none'" in req("GET", "/")[3]["Content-Security-Policy"])
a = login("a")
b = login("b")
check("login a", bool(a))
check("login b", bool(b))
s, h1, _, _ = req(
    "POST",
    "/api/holdings",
    {"symbol": "aapl", "asset_type": "stocks", "quantity": 2, "unit_price": 100},
    {"session": a},
)
check("a creates holding", s == 201 and h1["symbol"] == "AAPL")
check("b can't see a's holding", req("GET", "/api/portfolio", cookies={"session": b})[1]["holdings"] == [])
check(
    "b can't edit a's holding",
    req("PUT", f"/api/holdings/{h1['id']}", {"symbol": "X", "asset_type": "stocks", "quantity": 1}, {"session": b})[0]
    == 404,
)
check("b can't delete a's holding", req("DELETE", f"/api/holdings/{h1['id']}", cookies={"session": b})[0] == 404)
check("a still has holding", len(req("GET", "/api/portfolio", cookies={"session": a})[1]["holdings"]) == 1)
check(
    "csrf: no origin rejected",
    req("POST", "/api/holdings", {"symbol": "x", "asset_type": "stocks", "quantity": 1}, {"session": a}, origin=False)[
        0
    ]
    == 403,
)
check(
    "bad input nan",
    req("POST", "/api/holdings", {"symbol": "x", "asset_type": "stocks", "quantity": "nan"}, {"session": a})[0] == 400,
)
check(
    "bad type",
    req("POST", "/api/holdings", {"symbol": "x", "asset_type": "zzz", "quantity": 1}, {"session": a})[0] == 400,
)
check("odd holding id 404 not 500", req("DELETE", "/api/holdings/%C2%B2", cookies={"session": a})[0] == 404)
check("fake session 401", req("GET", "/api/portfolio", cookies={"session": "nope"})[0] == 401)
check(
    "forged callback state rejected",
    "auth_error=failed"
    in (req("GET", "/auth/callback?state=x&code=a", cookies={"oauth_state": "y.z"}, origin=False)[3]["Location"] or ""),
)
check("long quote symbol 400", req("GET", "/api/quote?symbol=" + "A" * 40, cookies={"session": a})[0] == 400)
check("dir traversal blocked", req("GET", "/../server.py", origin=False)[0] in (400, 404))
check("no .env served", req("GET", "/.env", origin=False)[0] == 404)

# ---------- Live prices (Yahoo is faked; DOWN has no price right now) ----------
prices = {"LIVE": 110.0, "HAND": 999.0, "OLD": 105.0, "NAMESAKE": 5000.0}


def fake_quote(symbol):
    """A fixed price per symbol, None for an unknown one, and a network error for DOWN."""
    if symbol == "DOWN":
        raise OSError("no network")
    return {"priceILS": prices[symbol]} if symbol in prices else None


real_quote, server.quote = server.quote, fake_quote
server.google_identity = lambda code, nonce: ("sub-p", "p@x.com", "P")
p = {"session": login("p")}
for symbol, auto in [("LIVE", 1), ("HAND", 0), ("OLD", None), ("NAMESAKE", None), ("DOWN", 1), ("UNKNOWN", None)]:
    req(
        "POST",
        "/api/holdings",
        {"symbol": symbol, "asset_type": "stocks", "quantity": 1, "unit_price": 100, "auto_price": auto},
        p,
    )
req("POST", "/api/holdings", {"symbol": "LIVE", "asset_type": "cash", "quantity": 5, "unit_price": 1}, p)
s, r1, _, _ = req("POST", "/api/prices/refresh", cookies=p)
saved = [(h["symbol"], h["unit_price"]) for h in req("GET", "/api/portfolio", cookies=p)[1]["holdings"]]
check(
    "prices refreshed and saved; manual, unknown, namesake and cash kept",
    s == 200
    and saved
    == [
        ("LIVE", 110.0),
        ("HAND", 100.0),
        ("OLD", 105.0),
        ("NAMESAKE", 100.0),
        ("DOWN", 100.0),
        ("UNKNOWN", 100.0),
        ("LIVE", 1.0),
    ],
)
check("a price that could not be fetched is reported", r1["stale"] == ["DOWN"])
prices["OLD"] = 400.0  # a real move of a known holding is followed, however large
check(
    "later refresh follows the market",
    [h["unit_price"] for h in req("POST", "/api/prices/refresh", cookies=p)[1]["holdings"] if h["symbol"] == "OLD"]
    == [400.0],
)
check("refresh needs same origin", req("POST", "/api/prices/refresh", cookies=p, origin=False)[0] == 403)
check("refresh needs sign-in", req("POST", "/api/prices/refresh")[0] == 401)

# Sample portfolio: guests only, and only into an empty portfolio
prices.update({symbol: 10.0 for symbol, _, _ in server.SAMPLE_HOLDINGS})
sg = {"session": req("POST", "/auth/guest")[2]["session"]}
s, sample, _, _ = req("POST", "/api/portfolio/sample", cookies=sg)
check("sample portfolio for a guest", s == 201 and len(sample["holdings"]) == 7)
check("sample portfolio only when empty", req("POST", "/api/portfolio/sample", cookies=sg)[0] == 409)
check("sample portfolio not for accounts", req("POST", "/api/portfolio/sample", cookies=p)[0] == 403)
server.quote = real_quote


# ---------- The analyst's models (Gemini is faked) ----------
def race(slow, fail=None):
    """Asks with fake models that take slow[model] seconds. Returns (answer, model that answered, seconds)."""

    def stream(model, contents, config):
        """A fake model: waits, then answers with its own name (or fails)."""
        time.sleep(slow.get(model, 9))  # the third model is not needed here
        if model == fail:
            raise server.genai_errors.ServerError(503, {"error": {"message": "overloaded"}})
        yield types.SimpleNamespace(text=model)

    server.gemini_client = lambda: types.SimpleNamespace(models=types.SimpleNamespace(generate_content_stream=stream))
    info, start = {}, time.monotonic()
    answer = "".join(server.analyze_stream("q", [], [], info=info))
    return answer, info["model"], time.monotonic() - start


server.HEDGE_SECONDS = 0.3
M, L = server.MODEL, server.LIGHT_MODEL
check("analyst: a fast main model answers", race({M: 0, L: 0})[1] == M)
answer, model, took = race({M: 3, L: 0.1})
check("analyst: a slow main model doesn't hold the answer up", (answer, model) == (L, L) and took < 1)
check("analyst: the slow model is skipped next time", race({M: 3, L: 0})[2] < 0.3)
server._model_blocked_until.clear()
check("analyst: a failing model falls back at once", race({M: 0, L: 0}, fail=M)[1] == L)
server._model_blocked_until.clear()
check(
    "analyst: slower than the limit but still first", race({M: 0.5, L: 3})[1] == M and not server._model_blocked_until
)



def overloaded(failures, code=503):
    """Asks with fake models whose first `failures` requests fail. Returns (answer or error code, requests sent)."""
    calls = []

    def stream(model, contents, config):
        """A fake model: fails with `code` until enough requests were sent."""
        calls.append(model)
        if len(calls) <= failures:
            raise server.genai_errors.APIError(code, {"error": {"message": "overloaded"}})
        yield types.SimpleNamespace(text="ok")

    server.gemini_client = lambda: types.SimpleNamespace(models=types.SimpleNamespace(generate_content_stream=stream))
    try:
        return "".join(server.analyze_stream("q", [], [])), len(calls)
    except server.genai_errors.APIError as e:
        return e.code, len(calls)
    finally:
        server._model_blocked_until.clear()


server.RETRY_PAUSES = (0.05, 0.05)
check("analyst: the third model answers when two are overloaded", overloaded(2) == ("ok", 3))
check("analyst: every model overloaded, asked again", overloaded(3) == ("ok", 4))
server._model_blocked_until[M] = time.time() + 60
check("analyst: a retry works while a model is resting", overloaded(2) == ("ok", 3))
check("analyst: gives up after two retries", overloaded(99) == (503, 9))
check("analyst: a quota error isn't retried", overloaded(99, code=429) == (429, 3))



def silent_backup(again=0):
    """Asks when the light model is overloaded once and the backup never answers. Returns (answer, seconds).

    `again`: how many seconds the light model takes the second time.
    """
    calls = []

    def stream(model, contents, config):
        """A fake model: the backup hangs, the light one fails only the first time, the main one always fails."""
        calls.append(model)
        if model == server.BACKUP_MODEL:
            time.sleep(5)
        if model == M or calls.count(L) == 1:
            raise server.genai_errors.APIError(503, {"error": {"message": "overloaded"}})
        time.sleep(again)
        yield types.SimpleNamespace(text=model)

    server.gemini_client = lambda: types.SimpleNamespace(models=types.SimpleNamespace(generate_content_stream=stream))
    start = time.monotonic()
    answer = "".join(server.analyze_stream("q", [], []))
    server._model_blocked_until.clear()
    return answer, time.monotonic() - start


answer, took = silent_backup()
check("analyst: an overloaded model is asked again while the backup is silent", answer == L and took < 2)
server._model_blocked_until[M] = time.time() + 60  # only two models left, and both are silent for a while
check("analyst: waits when every model was already asked", silent_backup(again=1.5)[0] == L)


def breaking(breaks):
    """Asks with fake models whose first `breaks` answers break off after one piece. Returns the answer, or None."""
    calls = []

    def stream(model, contents, config):
        """A fake model: one piece, then an error or the rest of the answer."""
        calls.append(model)
        yield types.SimpleNamespace(text=f"{len(calls)}a ")
        if len(calls) <= breaks:
            raise server.genai_errors.APIError(503, {"error": {"message": "overloaded"}})
        yield types.SimpleNamespace(text=f"{len(calls)}b")

    server.gemini_client = lambda: types.SimpleNamespace(models=types.SimpleNamespace(generate_content_stream=stream))
    answer = ""
    try:
        for piece in server.analyze_stream("q", [], []):
            answer = "" if piece is server.RESTART else answer + piece
    except server.genai_errors.APIError:
        return None
    return answer if len(set(calls)) == len(calls) else "the same model was asked twice"


check("analyst: an answer that breaks off starts again with the next model", breaking(1) == "2a 2b")
check("analyst: broken off four times, an error", breaking(4) is None)

# The answer's language follows the question, not the site's language or the symbols in it
language = server.answer_language
check("analyst: an English question gets English", "English" in language("Is my portfolio too risky?", "he"))
check("analyst: a Hebrew question gets Hebrew", language("מה דעתך על SPY, QQQM ו-TEVA.TA?", "en") == "Hebrew")
check("analyst: no question, the site's language", (language("", "en"), language("", "he")) == ("English", "Hebrew"))

# ---------- Guest mode ----------
# Two guests entering together: starting one's session must not clean up the other, who has no session yet
first, second = server.create_guest(), server.create_guest()
server.create_session(second)
try:
    server.create_session(first)
    entered = True
except server.DB_ERRORS:
    entered = False
check("two guests can enter at the same moment", entered)
s, _, c, _ = req("POST", "/auth/guest")
g = c.get("session")
check("guest created", s == 200 and bool(g))
check("guest cookie has no Max-Age", "Max-Age" not in req("POST", "/auth/guest")[3]["Set-Cookie"])
me = req("GET", "/api/me", cookies={"session": g})[1]["user"]
check("guest is_guest", me["is_guest"] is True)
req(
    "POST", "/api/holdings", {"symbol": "msft", "asset_type": "stocks", "quantity": 1, "unit_price": 10}, {"session": g}
)
check(
    "guest sees own only",
    [h["symbol"] for h in req("GET", "/api/portfolio", cookies={"session": g})[1]["holdings"]] == ["MSFT"],
)
s, _, c, _ = req("POST", "/auth/logout", cookies={"session": g})
check("guest exit", s == 200 and req("GET", "/api/portfolio", cookies={"session": g})[0] == 401)
with server.get_connection() as conn:
    check(
        "guest user deleted",
        conn.execute("SELECT COUNT(*) AS n FROM users WHERE is_guest = 1 AND id = ?", (me["id"],)).fetchone()["n"] == 0,
    )

# guest -> sign in to an empty account keeps the guest portfolio
s, _, c, _ = req("POST", "/auth/guest")
g2 = c["session"]
req(
    "POST",
    "/api/holdings",
    {"symbol": "nvda", "asset_type": "stocks", "quantity": 3, "unit_price": 50},
    {"session": g2},
)
server.google_identity = lambda code, nonce: ("sub-c", "c@x.com", "C")
cs = login("c", {"session": g2})
check(
    "guest->new account keeps holdings",
    [h["symbol"] for h in req("GET", "/api/portfolio", cookies={"session": cs})[1]["holdings"]] == ["NVDA"],
)
check("old guest session gone", req("GET", "/api/portfolio", cookies={"session": g2})[0] == 401)

# guest -> sign in to account with data: account data kept
s, _, c, _ = req("POST", "/auth/guest")
g3 = c["session"]
req(
    "POST", "/api/holdings", {"symbol": "tsla", "asset_type": "stocks", "quantity": 1, "unit_price": 1}, {"session": g3}
)
server.google_identity = lambda code, nonce: ("sub-a", "a@x.com", "A")
a2 = login("a", {"session": g3})
check(
    "guest->account with data keeps account data",
    [h["symbol"] for h in req("GET", "/api/portfolio", cookies={"session": a2})[1]["holdings"]] == ["AAPL"],
)

# expiry cleanup
s, _, c, _ = req("POST", "/auth/guest")
g4 = c["session"]
gid = req("GET", "/api/me", cookies={"session": g4})[1]["user"]["id"]
with server.get_connection() as conn:
    conn.execute("UPDATE sessions SET expires_at = 1 WHERE user_id = ?", (gid,))
with server.get_connection() as conn:
    conn.execute("UPDATE users SET last_login_at = last_login_at - 86400 WHERE is_guest = 1")  # they came a day ago
server._last_cleanup = 0
req("GET", "/api/portfolio", cookies={"session": a})
with server.get_connection() as conn:
    check(
        "expired guest cleaned up",
        conn.execute("SELECT COUNT(*) AS n FROM users WHERE id = ?", (gid,)).fetchone()["n"] == 0,
    )

# max holdings
server.MAX_HOLDINGS = 2
req("POST", "/api/holdings", {"symbol": "x", "asset_type": "stocks", "quantity": 1}, {"session": a})
check(
    "max holdings",
    req("POST", "/api/holdings", {"symbol": "y", "asset_type": "stocks", "quantity": 1}, {"session": a})[0] == 400,
)

# guest cap
server.MAX_LIVE_GUESTS = 0
check("guest cap", req("POST", "/auth/guest")[1].get("error") == "guests_busy")
check("history ok", req("GET", "/api/history", cookies={"session": a})[0] == 200)
check("clear history", req("DELETE", "/api/history", cookies={"session": a})[0] == 200)
check("analyze without key 503", req("POST", "/api/analyze", {"question": "hi"}, {"session": a})[0] == 503)

# ---------- Account deletion ----------
# The user and all their data are gone, and the cookie is cleared
server.google_identity = lambda code, nonce: ("sub-d", "d@x.com", "D")
d = login("d")
req("POST", "/api/holdings", {"symbol": "amzn", "asset_type": "stocks", "quantity": 1, "unit_price": 1}, {"session": d})
d_id = req("GET", "/api/me", cookies={"session": d})[1]["user"]["id"]
d_portfolio = req("GET", "/api/portfolio", cookies={"session": d})[1]["id"]
server.save_turn(d_id, "question", "answer")  # a saved chat, without calling Gemini
d_second = login("d")  # a second signed-in browser of the same account
check("delete account needs same origin", req("DELETE", "/api/account", cookies={"session": d}, origin=False)[0] == 403)
s, _, c, _ = req("DELETE", "/api/account", cookies={"session": d})
check(
    "delete account",
    s == 200 and c.get("session") == "" and req("GET", "/api/portfolio", cookies={"session": d})[0] == 401,
)
check("delete account signs out every browser", req("GET", "/api/portfolio", cookies={"session": d_second})[0] == 401)
with server.get_connection() as conn:
    left = {
        table: conn.execute(f"SELECT COUNT(*) AS n FROM {table} WHERE {column} = ?", (value,)).fetchone()["n"]
        for table, column, value in [
            ("users", "id", d_id),
            ("sessions", "user_id", d_id),
            ("portfolios", "id", d_portfolio),
            ("holdings", "portfolio_id", d_portfolio),
            ("chat_messages", "portfolio_id", d_portfolio),
        ]
    }
    check(f"deleted account has no data left {left}", not any(left.values()))
check("other users untouched", len(req("GET", "/api/portfolio", cookies={"session": a})[1]["holdings"]) >= 1)

# a negative Content-Length is refused (it would otherwise read until the client closes)
r = urllib.request.Request(
    B + "/api/holdings",
    data=b"",
    method="POST",
    headers={"Host": HOST, "Origin": B, "Cookie": f"session={a}", "Content-Length": "-1"},
)
try:
    status = opener.open(r).status
except urllib.error.HTTPError as e:
    status = e.code
check("negative Content-Length 400", status == 400)
check("security headers: permissions policy", "camera=()" in req("GET", "/")[3]["Permissions-Policy"])
check("privacy page public", req("GET", "/privacy", origin=False)[0] == 200)
check(
    "logout",
    req("POST", "/auth/logout", cookies={"session": a})[0] == 200
    and req("GET", "/api/portfolio", cookies={"session": a})[0] == 401,
)
print("FAILURES:", fails)
srv.shutdown()
sys.exit(1 if fails else 0)
