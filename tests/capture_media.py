"""Makes the README's pictures and demo video from the real site, running on the test server.

Run from the repository folder (needs Playwright, like tests/ui_test.py, and ffmpeg for the video):
    python tests/capture_media.py
Writes:
    docs/dashboard-final.png                the dashboard of a signed-in user, with a sample portfolio and an analyst answer
    docs/dashboard-final-settings-open.png  the same, with the settings menu (gear) open
    docs/landing.png                        the top of the landing page
    docs/demo.mp4         a ~45-second tour: the landing page scrolled top to bottom, then signing in,
                          the dashboard, an analyst answer streaming in, and the market comparison

Like the UI test, it uses fake Google sign-in, market data and analyst answers (see tests/ui_test.py),
so the numbers in the pictures are a SAMPLE portfolio, not real data.
"""
import json, os, shutil, subprocess, sys, tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("FAKE_AI_DELAY", "0.06")  # a natural streaming speed for the video
import ui_test  # noqa: E402  (sets up the test server with its fakes)
from playwright.sync_api import sync_playwright  # noqa: E402

# Real-looking names in the pictures, instead of the test's "SPY (test)"
NAMES = {"SPY": "SPDR S&P 500 ETF", "QQQM": "Invesco NASDAQ 100 ETF", "TEVA": "Teva Pharmaceutical",
         "BTC-USD": "Bitcoin USD", "AGG": "iShares Core US Aggregate Bond ETF", "VTSAX": "Vanguard Total Stock Market Index"}


def named_chart(symbol, params=None, timeout=10):
    data = ui_test.fake_chart(symbol, params, timeout)
    if data and symbol in NAMES:
        data["meta"]["longName"] = NAMES[symbol]
    return data


ui_test.server.fetch_chart = named_chart

DOCS = os.path.join(ui_test.REPO, "docs")
BASE = ui_test.BASE
# The sample portfolio shown in the pictures: (symbol, type, quantity, unit price in ILS)
SAMPLE = [("BTC-USD", "crypto", 1, 241881.53), ("SPY", "etf", 100, 2375.13), ("QQQM", "etf", 150, 888.63),
          ("TEVA", "stocks", 500, 128.84), ("עו״ש", "cash", 30000, 1), ("AGG", "bonds", 40, 302.52),
          ("VTSAX", "mutual_fund", 20, 568.88)]


# Smooth scrolling done inside the page (eased), so the video doesn't jump
GLIDE_JS = """window.glide = (to, ms) => new Promise((done) => {
        const y0 = scrollY, t0 = performance.now();
        const step = (now) => { const t = Math.min(1, (now - t0) / ms), e = t < .5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2;
          scrollTo(0, y0 + (to - y0) * e); t < 1 ? requestAnimationFrame(step) : done(); };
        requestAnimationFrame(step); })"""


def sign_in_with_sample(page):
    """Signs in (fake Google) and fills the account with the sample portfolio."""
    page.goto(BASE + "/auth/login")
    page.wait_for_selector("body.is-app")
    for symbol, kind, qty, price in SAMPLE:
        r = page.request.post(BASE + "/api/holdings", headers={"Content-Type": "application/json", "Origin": BASE},
                              data=json.dumps({"symbol": symbol, "asset_type": kind, "quantity": qty, "unit_price": price}))
        assert r.ok, r.text()


def screenshots(browser):
    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, bypass_csp=True)
    page = ctx.new_page()
    # The landing page
    page.goto(BASE + "/")
    page.wait_for_selector("body.is-landing")
    page.wait_for_timeout(3200)
    page.screenshot(path=os.path.join(DOCS, "landing.png"))
    # The dashboard, with an answer from the analyst
    sign_in_with_sample(page)
    page.reload()
    page.wait_for_selector("#holdings-table tbody tr")
    page.click("#chips .chip >> nth=2")
    page.wait_for_function("document.querySelectorAll('#thread .answer:not(.loading)').length === 1 && !document.getElementById('ask-btn').disabled", timeout=30000)
    page.wait_for_function("document.getElementById('kpi-return').textContent.includes('%')")
    # A viewport as tall as the page, so the sticky top bar and the fixed background sit where they belong
    height = page.evaluate("document.documentElement.scrollHeight")
    page.set_viewport_size({"width": 1440, "height": height})
    page.mouse.move(0, 0)
    page.wait_for_timeout(1200)
    page.screenshot(path=os.path.join(DOCS, "dashboard-final.png"))
    page.click("#settings-btn")
    page.wait_for_timeout(400)
    page.screenshot(path=os.path.join(DOCS, "dashboard-final-settings-open.png"))
    # Clean up for the video: a fresh account
    page.request.delete(BASE + "/api/account", headers={"Origin": BASE})
    ctx.close()


def video(browser):
    """Records the tour with Chrome's screencast (sharper than Playwright's built-in recorder)."""
    if not shutil.which("ffmpeg"):
        print("ffmpeg not found: skipping docs/demo.mp4")
        return
    frames_dir = tempfile.mkdtemp()
    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, bypass_csp=True)
    page = ctx.new_page()
    cdp = ctx.new_cdp_session(page)
    stamps = []

    def on_frame(f):
        path = os.path.join(frames_dir, f"f{len(stamps):05d}.jpg")
        with open(path, "wb") as out:
            import base64
            out.write(base64.b64decode(f["data"]))
        stamps.append(f["metadata"]["timestamp"])
        try:
            cdp.send("Page.screencastFrameAck", {"sessionId": f["sessionId"]})
        except Exception:
            pass

    cdp.on("Page.screencastFrame", on_frame)
    page.goto(BASE + "/")
    page.wait_for_selector("body.is-landing")
    page.evaluate(GLIDE_JS)
    glide = lambda to, ms: page.evaluate("([to, ms]) => glide(to, ms)", [to, ms])
    top = lambda sel: page.evaluate(f"document.querySelector('{sel}').getBoundingClientRect().top + scrollY")
    cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 90, "maxWidth": 1440, "maxHeight": 900, "everyNthFrame": 1})
    page.mouse.move(900, 300)
    page.wait_for_timeout(3200)                    # the hero animates in, the tagline types
    glide(560, 2600)                               # the dashboard preview straightens
    for x, y in [(1150, 250), (1000, 420), (700, 520), (380, 600), (300, 300)]:
        page.mouse.move(x, y, steps=14)            # cards light up under the cursor
    glide(1500, 1800)                              # ticker and stats
    page.wait_for_timeout(1000)
    bt = top("#lp-backtest")
    bt_height = page.evaluate("document.getElementById('lp-backtest').offsetHeight")
    glide(bt, 1200)
    glide(bt + bt_height - 900, 5200)              # the backtest draws while scrolling
    page.wait_for_timeout(600)
    glide(top("#lp-ai") - 110, 1600)
    page.wait_for_timeout(5500)                    # the analyst demo streams
    glide(top("#lp-arch") - 60, 1600)
    page.wait_for_timeout(3000)                    # data flows through the architecture
    glide(top("#lp-login") - 120, 1500)
    page.wait_for_timeout(1000)
    box = page.locator(".login-card a.btn-google").bounding_box()
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2, steps=25)
    page.wait_for_timeout(700)
    # Sign in, with the sample portfolio already in the account
    sign_in_with_sample(page)
    page.goto(BASE + "/")
    page.evaluate(GLIDE_JS)  # a new page: set up the smooth scroll again
    page.wait_for_selector("#holdings-table tbody tr")
    page.wait_for_timeout(2500)
    page.click("#chips .chip >> nth=2")
    page.wait_for_function("!document.getElementById('ask-btn').disabled && document.querySelector('#thread .answer:not(.loading)')", timeout=30000)
    page.wait_for_timeout(1200)
    page.click(".view-toggle [data-view=compare]")
    page.wait_for_selector("#compare-svg .cmp-line")
    box = page.locator("#compare-svg").bounding_box()
    page.mouse.move(box["x"] + 40, box["y"] + box["height"] / 2)
    page.mouse.move(box["x"] + box["width"] - 70, box["y"] + box["height"] / 2, steps=40)
    page.wait_for_timeout(1200)
    # The settings menu: language, currency, account
    gear = page.locator("#settings-btn").bounding_box()
    page.mouse.move(gear["x"] + gear["width"] / 2, gear["y"] + gear["height"] / 2, steps=25)
    page.click("#settings-btn")
    page.wait_for_timeout(900)
    page.click(".currency-switch [data-currency=USD]")
    page.wait_for_timeout(1500)
    page.click(".currency-switch [data-currency=ILS]")
    page.wait_for_timeout(700)
    page.click("#settings-btn")
    # Down to the holdings and the add-asset form
    glide(top(".holdings-card") - 120, 1800)
    page.wait_for_timeout(1500)
    cdp.send("Page.stopScreencast")
    page.request.delete(BASE + "/api/account", headers={"Origin": BASE})
    ctx.close()

    # Each frame is shown for as long as it was on screen
    with open(os.path.join(frames_dir, "list.txt"), "w") as lst:
        for i, t in enumerate(stamps):
            d = stamps[i + 1] - t if i + 1 < len(stamps) else 0.5
            lst.write(f"file 'f{i:05d}.jpg'\nduration {d:.4f}\n")
        lst.write(f"file 'f{len(stamps) - 1:05d}.jpg'\n")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", os.path.join(frames_dir, "list.txt"),
                    "-vf", "fps=30,scale=1280:-2,format=yuv420p", "-c:v", "libx264", "-crf", "23", "-preset", "slow",
                    "-movflags", "+faststart", os.path.join(DOCS, "demo.mp4")], check=True)
    shutil.rmtree(frames_dir)


if __name__ == "__main__":
    srv = ui_test.start_server()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH") or None)
        screenshots(browser)
        video(browser)
        browser.close()
    srv.shutdown()
    print("Wrote docs/dashboard-final.png, docs/dashboard-final-settings-open.png, docs/landing.png and docs/demo.mp4")
