"""End-to-end browser test of the whole site: every page, button and flow, in a real (headless) Chromium.

Run from the repository folder:
    pip install playwright && playwright install chromium     (once)
    python tests/ui_test.py              run all the checks, print PASS / FAIL for each
    python tests/ui_test.py --serve      only start the test server (http://localhost:8766) to look around
    CHROMIUM_PATH=/path/to/chrome python tests/ui_test.py    use a Chromium that is already installed

Nothing here touches the internet or your real data:
  - Google sign-in is faked: the "Sign in" button comes straight back as the test user lior@example.com
  - Yahoo Finance is faked: fixed prices and a repeatable price history for a few symbols
  - Gemini is faked: the analyst streams a canned answer, word by word
  - the database is a separate SQLite file (data/ui_test.db), deleted at the start
"""
import math, os, sys, time, threading, urllib.parse

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORT = 8766
BASE = f"http://localhost:{PORT}"
os.environ.update(GOOGLE_CLIENT_ID="cid", GOOGLE_CLIENT_SECRET="sec", OPEN_SIGNUPS="true",
                  OWNER_EMAIL="owner@example.com", PORT=str(PORT), DATABASE_URL="", GEMINI_API_KEY="")
sys.path.insert(0, REPO)
import server  # noqa: E402

server.DB_PATH = os.path.join(REPO, "data", "ui_test.db")
if os.path.exists(server.DB_PATH):
    os.remove(server.DB_PATH)

# ---------- Fake Google sign-in: the sign-in link comes straight back to our own callback ----------
server.google_sign_in_url = lambda state, nonce: "/auth/callback?" + urllib.parse.urlencode({"state": state, "code": "lior"})
server.google_identity = lambda code, nonce: ("sub-lior", "lior@example.com", "Lior")

# ---------- Fake Yahoo Finance ----------
# symbol -> (price in its own currency, currency, asset class, yearly drift, volatility)
MARKET = {
    "SPY": (652.0, "USD", "ETF", 0.15, 0.010), "QQQM": (245.0, "USD", "ETF", 0.18, 0.013),
    "TEVA": (35.6, "USD", "EQUITY", 0.05, 0.020), "BTC-USD": (67000.0, "USD", "CRYPTOCURRENCY", 0.45, 0.035),
    "AGG": (83.5, "USD", "ETF", 0.02, 0.003), "VTSAX": (157.0, "USD", "MUTUALFUND", 0.14, 0.010),
    "AAPL": (342.0, "USD", "EQUITY", 0.20, 0.016), "TEVA.TA": (131.8, "ILS", "EQUITY", 0.10, 0.020),
    "USDILS=X": (3.62, "ILS", "CURRENCY", -0.02, 0.004),
}
POINTS = {"1mo": (22, 86400), "6mo": (126, 86400), "1y": (252, 86400), "5y": (260, 7 * 86400)}


def fake_chart(symbol, params=None, timeout=10):
    """Answers like Yahoo's chart API: meta for a quote, or a repeatable price history for a range."""
    if symbol not in MARKET:
        return None
    price, currency, kind, drift, vol = MARKET[symbol]
    meta = {"symbol": symbol, "longName": f"{symbol} (test)", "regularMarketPrice": price, "currency": currency, "instrumentType": kind}
    if not params:
        return {"meta": meta}
    n, step = POINTS[params["range"]]
    now = int(time.time()) // 86400 * 86400
    # A repeatable random walk (same symbol -> same history) that ends at today's price
    seed = sum(map(ord, symbol)) * 7919 + n
    logs, level = [], 0.0
    for _ in range(n):
        seed = (seed * 16807) % 2147483647
        level += drift * step / 31536000 + vol * math.sqrt(step / 86400) * (seed / 2147483647 - 0.5) * 2.4
        logs.append(level)
    closes = [price * math.exp(v - logs[-1]) for v in logs]
    return {"meta": meta, "timestamp": [now - (n - 1 - i) * step for i in range(n)],
            "indicators": {"adjclose": [{"adjclose": closes}]}}


server.fetch_chart = fake_chart

# ---------- Fake Gemini ----------
CANNED = {
    "he": "### בקצרה: רמת הסיכון בתיק בינונית-גבוהה\n\n"
          "**כשליש מהתיק בביטקוין** – נכס שיכול לרדת בעשרות אחוזים בתוך חודשים. יחד עם SPY ו-QQQM, רוב התיק חשוף למניות אמריקאיות ולקריפטו.\n\n"
          "**מה הייתי שוקל:**\n"
          "- להוריד את הקריפטו ל-10%–15% מהתיק.\n"
          "- להגדיל אג״ח (כמו AGG) לכ-15%, כדי לרכך ירידות.\n"
          "- להוסיף חשיפה לשווקים מחוץ לארה״ב.\n\n"
          "הניתוח לצורכי לימוד בלבד, ואינו ייעוץ השקעות.",
    "en": "### In short: the risk is medium-high\n\n"
          "**About a third is in Bitcoin**, which can fall by tens of percent within months. Together with SPY and QQQM, most of the portfolio is in US stocks and crypto.\n\n"
          "- Consider cutting crypto to 10–15%.\n- Consider bonds for diversification.\n\nFor educational purposes only.",
}


def fake_analyze(question, holdings, context_messages, lang="he", currency="ILS", light_first=False, info=None):
    """Streams a canned answer in pieces, like the real model."""
    text = CANNED["en" if question and question[0].isascii() else lang]
    if question == "Is this risky?":  # this answer breaks off once, and starts again
        yield "A broken piece "
        time.sleep(0.05)
        yield server.RESTART
    for word in text.split(" "):
        time.sleep(float(os.environ.get("FAKE_AI_DELAY", "0.015")))
        yield word + " "


server.has_api_key = lambda: True
server.analyze_stream = fake_analyze


def start_server():
    """Starts the site with all the fakes, in the background, and returns the server."""
    server.init_db()
    srv = server.ThreadingHTTPServer(("127.0.0.1", PORT), server.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


# ======================================================================
# The checks
# ======================================================================
fails = []


def check(name, cond):
    """Prints PASS / FAIL for one check and remembers the failures."""
    print(("PASS " if cond else "FAIL ") + name, flush=True)
    if not cond:
        fails.append(name)


def run_checks():
    """Clicks through the whole site in a real browser, from the landing page to account deletion."""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        # CHROMIUM_PATH: an already-installed Chromium to use instead of Playwright's own download (optional)
        browser = pw.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH") or None)
        # bypass_csp lets the test's own waiting code run in the page; the phone / tablet pages below
        # run with the site's real security policy and fail on any blocked script, style or font.
        ctx = browser.new_context(viewport={"width": 1440, "height": 900}, bypass_csp=True)
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(f"page error: {e}"))
        # The sign-in check (/api/me) answers 401 to a visitor who is not signed in: that one is expected
        page.on("console", lambda m: m.type == "error" and "401" not in m.text and errors.append(f"console: {m.text}"))
        page.on("dialog", lambda d: d.accept())  # the site's confirm() questions are answered "OK"

        # ---------- Landing page ----------
        page.goto(BASE + "/")
        page.wait_for_selector("html.ready")
        check("landing: shown to a visitor who is not signed in", page.is_visible("#login-screen") and not page.is_visible("#app"))
        check("landing: body is in landing mode", page.evaluate("document.body.classList.contains('is-landing')"))
        check("landing: hero title filled from the Hebrew translations", "תיק ההשקעות" in page.inner_text(".hero-title"))
        page.wait_for_function("document.querySelectorAll('[data-guest]:not([hidden])').length === 2")
        check("landing: both guest buttons shown (server allows guests)", True)
        check("landing: sign-in links point to /auth/login", page.eval_on_selector_all("a.btn-google", "els => els.every(a => a.getAttribute('href') === '/auth/login')"))
        check("landing: 3 Google sign-in buttons", page.locator("a.btn-google").count() == 3)
        check("landing: GitHub link", page.get_attribute(".cta a[href*='github.com']", "href") == "https://github.com/Lior5453/Lior-Analyzer")
        page.wait_for_timeout(1500)
        check("landing: tagline is being typed", len(page.inner_text("#lp-typed")) > 0)
        check("landing: dashboard preview drawn (KPIs, chart, donut, table)",
              page.locator("#lp-preview .kpi").count() == 4 and page.locator("#lp-line path").count() >= 4
              and page.locator("#lp-donut circle").count() >= 7 and page.locator("#lp-preview tbody tr").count() == 5)
        tilt_before = page.evaluate("getComputedStyle(document.getElementById('lp-tilt')).getPropertyValue('--rx')")
        page.mouse.wheel(0, 700)
        page.wait_for_timeout(500)
        tilt_after = page.evaluate("getComputedStyle(document.getElementById('lp-tilt')).getPropertyValue('--rx')")
        check("landing: preview straightens while scrolling", tilt_before.strip() != tilt_after.strip() and tilt_after.strip().startswith("0"))
        check("landing: top bar becomes solid after scrolling", "solid" in page.get_attribute("#topbar", "class"))
        check("landing: architecture diagram has 7 parts", page.locator("#lp-arch-svg .arch-node").count() == 7)
        check("landing: 4 stats and 3 backtest steps", page.locator("#lp-stats .stat").count() == 4 and page.locator("#lp-steps .step").count() == 3)
        # Backtest: the chart waits, then draws itself once when it comes into view, without holding the page
        check("landing: backtest chart waits until it is in view", float(page.get_attribute("#lp-bt .reveal-rect", "width")) == 0)
        check("landing: backtest section is no taller than the screen", page.evaluate("document.getElementById('lp-backtest').offsetHeight <= innerHeight"))
        page.locator("#lp-bt").scroll_into_view_if_needed()
        page.wait_for_selector("#lp-bt.done", timeout=10000)
        check("landing: backtest chart draws itself when in view", float(page.get_attribute("#lp-bt .reveal-rect", "width")) == 760)
        check("landing: backtest readout ends on the full-year return", "21.4%" in page.inner_text("#lp-ro0"))
        # Section links scroll to their sections
        for link in ["#lp-ai", "#lp-arch", "#lp-backtest", "#lp-top"]:
            check(f"landing: section {link} exists for its nav link", page.locator(link).count() == 1)
        page.click(".landing-links a[href='#lp-ai']")
        page.wait_for_timeout(1500)
        page.locator("#lp-ai").scroll_into_view_if_needed()
        page.wait_for_function("document.querySelectorAll('#lp-answer .w.on').length > 20", timeout=10000)
        check("landing: the analyst demo streams its answer when in view", True)
        page.evaluate("scrollTo(0, document.body.scrollHeight)")
        page.wait_for_timeout(800)
        check("landing: sign-in card visible at the bottom", page.is_visible(".login-card") and page.is_visible("#guest-btn"))
        check("landing: about section with the developer's name", "ליאור רובין" in page.inner_text("#lp-about"))
        check("landing: about section links to LinkedIn only",
              page.eval_on_selector_all("#lp-about a", "els => els.map(a => a.href)") == ["https://www.linkedin.com/in/lior--rubin"])
        check("landing: one GitHub button, to the project's code",
              page.eval_on_selector_all("a[href*='github.com']", "els => els.map(a => a.href)") == ["https://github.com/Lior5453/Lior-Analyzer"])
        # Language switch
        page.click(".lang-switch [data-lang=en]")
        check("language: about section translated", "Lior Rubin" in page.inner_text("#lp-about"))
        check("language: English switches the page to left-to-right", page.get_attribute("html", "dir") == "ltr")
        check("language: landing text translated", "Your investment portfolio" in page.inner_text(".hero-title"))
        check("language: preview rebuilt in English", "Portfolio value" in page.inner_text("#lp-preview"))
        page.click(".lang-switch [data-lang=he]")
        check("language: back to Hebrew, right-to-left", page.get_attribute("html", "dir") == "rtl")
        check("the browser tab title is the site name in both languages", page.title() == "Lior Analyzer")
        check("landing: currency switch hidden on the landing page", not page.is_visible(".currency-switch"))
        check("landing: privacy section in the footer", page.is_visible("#privacy summary"))

        # ---------- Guest ----------
        page.evaluate("scrollTo(0, 0)")
        page.click(".hero [data-guest]")
        page.wait_for_selector("#app:not([hidden])")
        page.wait_for_selector("body.is-app")
        check("guest: the hero button opens the dashboard", page.is_visible("#app") and not page.is_visible("#login-screen"))
        check("guest: guest banner shown", page.is_visible("#guest-banner"))
        check("guest: user box says Guest, with Exit and delete", page.inner_text("#user-email") == "אורח" and "יציאה" in page.inner_text("#logout-btn"))
        check("app: language and currency are not in the top bar", not page.is_visible(".lang-switch") and not page.is_visible(".currency-switch"))
        # The settings menu (gear): language and currency; no account deletion for a guest
        page.click("#settings-btn")
        check("settings: the gear opens the menu", page.is_visible("#settings-menu") and page.get_attribute("#settings-btn", "aria-expanded") == "true")
        check("settings: language and currency inside", page.is_visible("#settings-menu .lang-switch") and page.is_visible("#settings-menu .currency-switch"))
        check("guest: no delete-account button for guests", not page.is_visible("#delete-account"))
        page.keyboard.press("Escape")
        check("settings: Escape closes the menu", not page.is_visible("#settings-menu") and page.get_attribute("#settings-btn", "aria-expanded") == "false")
        page.click("#settings-btn")
        page.click(".app-head h1")
        check("settings: a click outside closes the menu", not page.is_visible("#settings-menu"))
        check("app: four blocks in the layout (chart, analyst, holdings, add)", all(page.is_visible(s) for s in [".chart-card", ".analyst-card", ".holdings-card", ".add-card"]))
        check("app: empty portfolio message", page.is_visible("#empty-msg"))
        check("app: 4 summary cards", page.locator(".kpis .kpi").count() == 4 and page.inner_text("#kpi-value") == "—")

        # The sample portfolio: one click fills an empty guest portfolio
        check("sample: offered to a guest with an empty portfolio", page.is_visible("#sample-offer"))
        page.click("#sample-btn")
        page.wait_for_function("document.querySelectorAll('#holdings-table tbody tr').length === 7")
        check("sample: one click adds 7 holdings and the offer goes away", not page.is_visible("#sample-offer"))
        check("sample: donut and largest holding filled in", page.locator("#donut path").count() == 7 and page.inner_text("#kpi-top") != "—")
        check("prices: the update time is shown", "המחירים עודכנו" in page.inner_text("#prices-status"))
        # Live prices: the market moves, and the dashboard follows without a page reload
        spy_row = "#holdings-table tbody tr:has-text('SPY')"
        before = page.inner_text(spy_row)
        real = MARKET["SPY"]
        MARKET["SPY"] = (real[0] * 1.1, *real[1:])
        server._cache.clear()
        page.evaluate("refreshPrices()")
        page.wait_for_function("(old) => document.querySelector('#holdings-table tbody tr').innerText !== old", arg=before)
        check("prices: a market move updates the table", "2,596" in page.inner_text(spy_row))
        page.wait_for_function("document.getElementById('kpi-value').textContent === document.getElementById('total-cell').textContent")
        check("prices: the summary card follows the new total", True)
        MARKET["SPY"] = real
        server._cache.clear()
        page.reload()
        page.wait_for_function("document.querySelector('#holdings-table tbody tr')?.innerText.includes('2,360')")
        check("prices: opening the dashboard updates them too", True)
        # A price typed by hand is marked and never replaced
        page.click("#holdings-table [data-edit] >> nth=0")
        page.fill("#price", "50")
        page.click("#submit-btn")
        page.wait_for_selector(".manual-tag")
        page.evaluate("refreshPrices()")
        page.wait_for_timeout(500)
        check("prices: a price typed by hand is kept", "50.00" in page.inner_text(spy_row) and "ידני" in page.inner_text(spy_row))
        while page.locator("#holdings-table [data-del]").count():
            n = page.locator("#holdings-table [data-del]").count()
            page.click("#holdings-table [data-del] >> nth=0")
            page.wait_for_function("(n) => document.querySelectorAll('#holdings-table [data-del]').length < n", arg=n)

        # Add SPY: the price and type are filled in from the (fake) market data
        page.fill("#name", "spy")
        page.wait_for_selector("#quote-status.ok", timeout=5000)
        check("form: live price looked up and filled in", float(page.input_value("#price")) > 2000)
        check("form: asset type detected (ETF)", page.input_value("#type") == "etf")
        page.fill("#quantity", "10")
        page.click("#submit-btn")
        page.wait_for_selector("#holdings-table tbody tr")
        check("form: holding added to the table", "SPY" in page.inner_text("#holdings-table tbody"))
        # Add BTC and cash
        page.fill("#name", "BTC-USD")
        page.wait_for_selector("#quote-status.ok", timeout=5000)
        page.fill("#quantity", "0.5")
        page.click("#submit-btn")
        page.wait_for_function("document.querySelectorAll('#holdings-table tbody tr').length === 2")
        page.select_option("#type", "cash")
        check("form: cash shows a single amount field", page.is_visible("#amount-field") and not page.is_visible("#units-row"))
        page.fill("#name", "עו״ש")
        page.fill("#amount", "30000")
        page.click("#submit-btn")
        page.wait_for_function("document.querySelectorAll('#holdings-table tbody tr').length === 3")
        check("form: cash holding added", "עו״ש" in page.inner_text("#holdings-table tbody"))
        check("kpi: portfolio value filled in", "₪" in page.inner_text("#kpi-value"))
        check("kpi: holdings and types count", "3 נכסים" in page.inner_text("#kpi-value-sub"))
        check("kpi: largest holding", page.inner_text("#kpi-top") in ("BTC-USD", "SPY"))
        page.wait_for_function("document.getElementById('kpi-return').textContent.includes('%')", timeout=10000)
        check("kpi: 12-month return vs. S&P 500 calculated", "S&P 500" in page.inner_text("#kpi-return-sub"))
        check("chart: donut has a slice per holding", page.locator("#donut path").count() == 3)
        check("chart: legend has a row per holding", page.locator("#legend li").count() == 3)
        # Edit
        page.click("#holdings-table [data-edit]:first-of-type >> nth=0")
        check("edit: form filled with the holding", page.input_value("#name") == "SPY" and page.is_visible("#cancel-edit"))
        page.fill("#quantity", "20")
        page.click("#submit-btn")
        page.wait_for_function("!document.getElementById('cancel-edit').checkVisibility()")
        check("edit: saved (quantity 20)", "20" in page.inner_text("#holdings-table tbody tr:first-child"))
        page.click("#holdings-table [data-edit] >> nth=0")
        page.click("#cancel-edit")
        check("edit: cancel clears the form", page.input_value("#name") == "" and not page.is_visible("#cancel-edit"))
        # Delete
        page.fill("#name", "TEVA")
        page.wait_for_selector("#quote-status.ok", timeout=5000)
        page.fill("#quantity", "5")
        page.click("#submit-btn")
        page.wait_for_function("document.querySelectorAll('#holdings-table tbody tr').length === 4")
        page.click("#holdings-table tbody tr:last-child [data-del]")
        page.wait_for_function("document.querySelectorAll('#holdings-table tbody tr').length === 3")
        check("delete: holding removed", "TEVA" not in page.inner_text("#holdings-table tbody"))
        # Chart views
        page.click(".view-toggle [data-group=type]")
        check("chart: by type", page.inner_text("#chart-title") == "חלוקה לפי סוגים")
        page.click(".view-toggle [data-view=compare]")
        page.wait_for_selector("#compare-svg .cmp-line", timeout=10000)
        check("compare: 3 lines drawn (portfolio, SPY, QQQM)", page.locator("#compare-svg .cmp-line").count() == 3)
        check("compare: summary sentence", "SPY" in page.inner_text("#compare-summary"))
        for rng in ["1mo", "6mo", "5y", "1y"]:
            page.click(f".range-toggle [data-range=\"{rng}\"]")
            page.wait_for_function(f"document.querySelector('.range-toggle [data-range=\"{rng}\"]').getAttribute('aria-pressed') === 'true' && document.querySelectorAll('#compare-svg .cmp-line').length === 3", timeout=10000)
        check("compare: every range button works", True)
        # The end-of-line labels stay inside the chart, in both languages (the English ones are longer)
        labels_fit = "() => { const s = document.querySelector('#compare-svg').getBoundingClientRect(); return [...document.querySelectorAll('#compare-svg .end-label')].every((e) => e.getBoundingClientRect().right <= s.right); }"
        fit = page.evaluate(labels_fit)
        page.evaluate("setLang('en')")
        fit_en = page.evaluate(labels_fit)
        page.evaluate("setLang('he')")
        check("compare: the labels aren't cut off", fit and fit_en)
        box = page.locator("#compare-svg").bounding_box()
        page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        check("compare: hover tooltip", page.is_visible("#compare-tooltip"))
        page.click(".view-toggle [data-group=name]")
        check("chart: back to by asset", page.is_visible("#donut") and page.inner_text("#chart-title") == "חלוקה לפי נכסים")
        page.hover("#legend li >> nth=0")
        check("chart: legend hover shows the tooltip", page.is_visible("#tooltip"))
        # Currency (in the settings menu)
        page.click("#settings-btn")
        page.click(".currency-switch [data-currency=USD]")
        page.wait_for_function("document.getElementById('total-cell').textContent.includes('$')")
        check("currency: dollars everywhere", "$" in page.inner_text("#kpi-value") and "$" in page.inner_text("#center-value"))
        page.click(".currency-switch [data-currency=ILS]")
        page.wait_for_function("document.getElementById('total-cell').textContent.includes('₪')")
        check("currency: back to shekels, menu still open", page.is_visible("#settings-menu"))
        page.click("#settings-btn")
        check("settings: the gear closes the menu", not page.is_visible("#settings-menu"))
        # Analyst
        page.click("#chips .chip >> nth=0")
        page.wait_for_selector("#thread .answer:not(.loading) strong", timeout=10000)
        page.wait_for_function("!document.getElementById('ask-btn').disabled", timeout=10000)
        check("analyst: a preset question streams an answer", "הסיכון" in page.inner_text("#thread"))
        check("analyst: the question is shown above the answer", page.locator("#thread .answer .q").count() == 1)
        check("analyst: conversation memory line", page.is_visible("#history-head"))
        page.fill("#question", "Is this risky?")
        page.click("#ask-btn")
        page.wait_for_function("document.querySelectorAll('#thread .answer:not(.loading)').length === 2 && !document.getElementById('ask-btn').disabled", timeout=10000)
        check("analyst: a typed English question gets an English answer", "the risk is medium-high" in page.inner_text("#thread"))
        check("analyst: an answer that starts again replaces the broken one", "A broken piece" not in page.inner_text("#thread"))
        page.reload()
        page.wait_for_selector("#thread .answer")
        check("analyst: the chat is still there after a refresh", page.locator("#thread .answer").count() == 2)
        page.click("#clear-history")
        page.wait_for_function("document.getElementById('thread').children.length === 0")
        check("analyst: clear chat", True)
        # Language in the app (in the settings menu)
        page.click("#settings-btn")
        page.click(".lang-switch [data-lang=en]")
        check("language: dashboard in English", page.inner_text(".app-head h1") == "My Investment Portfolio" and "holdings" in page.inner_text("#kpi-value-sub"))
        check("language: the menu is translated", page.inner_text("#settings-title") == "Settings")
        page.click(".lang-switch [data-lang=he]")
        page.keyboard.press("Escape")
        # Exit guest
        page.click("#logout-btn")
        page.wait_for_selector("body.is-landing")
        check("guest: exit returns to the landing page", page.is_visible("#login-screen"))
        check("landing: the language switch is back in the top bar", page.is_visible(".topbar .header-controls .lang-switch"))

        # ---------- Google sign-in (faked) ----------
        page.click(".topbar a.btn-google")
        page.wait_for_selector("body.is-app")
        check("sign-in: the top bar button signs in", page.inner_text("#user-email") == "lior@example.com")
        check("sign-in: email, initial and sign-out next to each other", page.inner_text("#user-avatar") == "L" and page.is_visible("#logout-btn") and page.inner_text("#logout-btn") == "יציאה")
        page.click("#settings-btn")
        check("sign-in: delete-account button in the settings menu", page.is_visible("#settings-menu #delete-account"))
        check("sign-in: no sample portfolio offer in a real account", not page.is_visible("#sample-offer"))
        check("sign-in: no guest banner", not page.is_visible("#guest-banner"))
        page.click("#delete-account")
        check("delete account: the menu closes and the dialog opens with the button disabled", not page.is_visible("#settings-menu") and page.is_visible("#delete-dialog") and page.is_disabled("#delete-submit"))
        page.fill("#delete-confirm-input", "delete")
        check("delete account: typing DELETE enables the button", page.is_enabled("#delete-submit"))
        page.click("#delete-cancel")
        check("delete account: cancel closes the dialog", not page.is_visible("#delete-dialog"))
        page.click("#logout-btn")
        page.wait_for_selector("body.is-landing")
        check("sign-out: back to the landing page", True)
        page.click(".login-card a.btn-google")
        page.wait_for_selector("body.is-app")
        page.click("#settings-btn")
        page.click("#delete-account")
        page.fill("#delete-confirm-input", "DELETE")
        page.click("#delete-submit")
        page.wait_for_selector("body.is-landing")
        check("delete account: the account is deleted and the landing page shown", True)

        # ---------- Phones and tablets: nothing scrolls sideways ----------
        for w, h in [(390, 844), (820, 1180)]:
            m = browser.new_context(viewport={"width": w, "height": h})
            mp = m.new_page()
            mp.on("pageerror", lambda e: errors.append(f"page error ({w}px): {e}"))
            mp.on("console", lambda msg: msg.type == "error" and "401" not in msg.text and errors.append(f"console ({w}px): {msg.text}"))
            mp.goto(BASE + "/")
            mp.wait_for_selector("html.ready")
            mp.wait_for_timeout(500)
            overflow = mp.evaluate("document.documentElement.scrollWidth - innerWidth")
            check(f"{w}px: landing page doesn't scroll sideways", overflow <= 1)
            mp.click(".hero [data-guest]")
            mp.wait_for_selector("body.is-app")
            mp.wait_for_timeout(500)
            overflow = mp.evaluate("document.documentElement.scrollWidth - innerWidth")
            check(f"{w}px: dashboard doesn't scroll sideways", overflow <= 1)
            mp.click("#settings-btn")
            box = mp.locator("#settings-menu").bounding_box()
            check(f"{w}px: the settings menu fits on the screen", box and box["x"] >= 0 and box["x"] + box["width"] <= w)
            m.close()

        # ---------- Privacy page ----------
        page.goto(BASE + "/privacy")
        check("privacy page loads", "Privacy Policy" in page.inner_text("h1"))

        check("no JavaScript errors or blocked resources", not errors)
        for e in errors:
            print("   ", e)
        browser.close()


if __name__ == "__main__":
    srv = start_server()
    if "--serve" in sys.argv:
        print(f"Test server running at {BASE} (Ctrl+C to stop)")
        try:
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            pass
    else:
        run_checks()
        print("FAILURES:", fails)
        srv.shutdown()
        sys.exit(1 if fails else 0)
