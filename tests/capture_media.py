"""Records docs/demo.mp4, the video tour of the README, from the real site on the test server.

Run from the repository folder (needs Playwright, like tests/ui_test.py, and ffmpeg):
    python tests/capture_media.py
The tour (about a minute, in English): the whole landing page, entering as a guest, the sample portfolio,
the allocation, the comparison with the market, an answer from the AI analyst, adding an asset, and the
switch to dollars and to Hebrew.

Like the UI test, it uses fake market data and a prepared analyst answer (see tests/ui_test.py),
so the numbers are sample data. The cursor and the captions are added only for the recording.

GitHub plays a video inside a README only when it was uploaded through its website, so after recording,
upload the file there (at most 10 MB) and put the new link in README.md.
"""
import base64, os, shutil, subprocess, sys, tempfile, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ui_test  # noqa: E402  (sets up the test server with its fakes)
from playwright.sync_api import sync_playwright  # noqa: E402

BASE = ui_test.BASE
OUT = os.path.join(ui_test.REPO, "docs", "demo.mp4")
VIEW = {"width": 1280, "height": 800}
FPS = 30
QUESTION = "Is my portfolio too risky?"


def sample_answer(question, holdings, context_messages, lang="he", currency="ILS", light_first=False, info=None):
    """Stands in for Gemini: streams a short answer whose percentages are worked out from the holdings shown."""
    values = {h["symbol"]: float(h["quantity"]) * float(h["unit_price"]) for h in holdings}
    total = sum(values.values())

    def share(*symbols):
        """The part of the portfolio that these symbols make up, e.g. "54%"."""
        return f"{sum(values[s] for s in symbols) / total:.0%}"

    text = (f"### In short: medium-high risk\n\n**{share('SPY', 'QQQM', 'AAPL')} is in US stocks**, so one market drives "
            f"most of your return. Bitcoin adds {share('BTC-USD')}, and it can swing sharply.\n\n"
            f"**What I would consider:**\n1. Raise bonds above today's {share('AGG')}.\n"
            "2. Add a fund from outside the US.\n\nEducational analysis, not investment advice.")
    for word in text.split(" "):
        time.sleep(0.04)
        yield word + " "


def named_chart(symbol, params=None, timeout=10):
    """The UI test's fake market data, with a real name for the asset that the tour adds."""
    data = ui_test.fake_chart(symbol, params, timeout)
    if data and symbol == "VTSAX":
        data["meta"]["longName"] = "Vanguard Total Stock Market Index"
    return data


ui_test.server.analyze_stream = sample_answer
ui_test.server.fetch_chart = named_chart

# Added to every page for the recording: a visible cursor, a caption and smooth scrolling.
# Entering as a guest reloads the page, so the cursor's place and the caption are remembered.
OVERLAY_JS = """document.addEventListener('DOMContentLoaded', () => {
  const cursor = document.createElement('div');
  cursor.innerHTML = '<svg width="26" height="26" viewBox="0 0 24 24"><path d="M4 2l15 11.5-6.6.9L9 21z" fill="#fff" stroke="#111" stroke-width="1.4"/></svg>';
  cursor.style.cssText = 'position:fixed;left:0;top:0;z-index:99999;pointer-events:none';
  const place = (x, y) => { cursor.style.transform = `translate(${x - 4}px, ${y - 2}px)`; };
  place(sessionStorage.cursorX ?? 0, sessionStorage.cursorY ?? 0);
  document.addEventListener('mousemove', (e) => {
    place(e.clientX, e.clientY);
    sessionStorage.cursorX = e.clientX;
    sessionStorage.cursorY = e.clientY;
  });
  const caption = document.createElement('div');
  caption.dir = 'ltr';
  caption.style.cssText = 'position:fixed;left:50%;bottom:26px;transform:translateX(-50%);z-index:99998;pointer-events:none;'
    + 'padding:12px 26px;border-radius:999px;background:#0b0b18;border:1px solid #8b5cf6;color:#fff;'
    + 'font:600 22px Heebo,sans-serif;white-space:nowrap';
  document.body.append(cursor, caption);
  window.setCaption = (text) => { caption.textContent = sessionStorage.caption = text; };
  setCaption(sessionStorage.caption ?? '');
  window.glide = (to, ms) => new Promise((done) => {
    const y0 = scrollY, t0 = performance.now();
    const step = (now) => {
      const t = Math.min(1, (now - t0) / ms), e = t < .5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2;
      scrollTo(0, y0 + (to - y0) * e);
      t < 1 ? requestAnimationFrame(step) : done();
    };
    requestAnimationFrame(step);
  });
});"""


def tour(page):
    """Walks through the site at a pace that is easy to follow."""
    def caption(text):
        page.evaluate("(text) => setCaption(text)", text)

    def click(selector, steps=16):
        """Moves the cursor to the element, like a person would, and clicks it."""
        box = page.locator(selector).first.bounding_box()
        page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2, steps=steps)
        page.wait_for_timeout(200)
        page.mouse.down()
        page.mouse.up()

    def glide(selector, ms=1100, offset=90):
        """Scrolls smoothly until the element is `offset` pixels below the top of the window."""
        page.evaluate("([sel, ms, offset]) => glide(document.querySelector(sel).getBoundingClientRect().top + scrollY - offset, ms)",
                      [selector, ms, offset])

    # The landing page, from top to bottom
    caption("Track your investments, with an AI analyst")
    page.wait_for_timeout(2200)
    glide("#lp-preview", 1800, 110)
    page.wait_for_timeout(1300)
    glide("#lp-stats", 1300, 330)
    page.wait_for_timeout(900)
    caption("Compare any portfolio with the S&P 500")
    glide("#lp-backtest", 1100, 120)
    page.wait_for_timeout(3000)
    caption("An AI analyst that knows your numbers")
    glide("#lp-ai", 1200, 130)
    page.wait_for_timeout(5200)
    caption("Python, PostgreSQL, Google Gemini and OAuth")
    glide("#lp-arch", 1200, 130)
    page.wait_for_timeout(2800)
    caption("Built by Lior Rubin")
    glide("#lp-about", 1300, 420)
    page.wait_for_timeout(2000)
    # Into the dashboard as a guest, with the sample portfolio
    caption("Try it as a guest, no sign-up")
    glide("#lp-login", 700, 110)
    click("#guest-btn", steps=22)
    page.wait_for_selector("#sample-offer:not([hidden])")
    caption("One click loads a sample portfolio")
    page.wait_for_timeout(1100)
    click("#sample-btn")
    page.wait_for_selector("#holdings-table tbody tr")
    page.wait_for_function("document.getElementById('kpi-return').textContent.includes('%')")
    caption("Live prices, value and 12-month return")
    page.wait_for_timeout(2600)
    # The chart and the analyst fill the screen
    caption("Allocation by asset or by type")
    glide(".chart-card", 800, 88)
    page.wait_for_timeout(1000)
    click(".view-toggle [data-group=type]")
    page.wait_for_timeout(1500)
    caption("Would you have beaten the S&P 500?")
    click(".view-toggle [data-view=compare]", steps=8)
    page.wait_for_selector("#compare-svg .cmp-line")
    box = page.locator("#compare-svg").bounding_box()
    page.mouse.move(box["x"] + box["width"] * 0.2, box["y"] + box["height"] * 0.45, steps=10)
    page.mouse.move(box["x"] + box["width"] * 0.75, box["y"] + box["height"] * 0.45, steps=70)
    page.wait_for_timeout(400)
    click(".range-toggle [data-range='5y']")
    page.wait_for_timeout(1700)
    caption("Ask the AI analyst (Google Gemini)")
    click(f"#chips .chip:has-text('{QUESTION}')")
    page.wait_for_selector("#thread .answer:not(.loading)")
    page.wait_for_function("!document.getElementById('ask-btn').disabled", timeout=30000)
    page.wait_for_timeout(2600)
    # The holdings: add an asset, whose price is filled in automatically
    caption("Add any asset: the price fills in by itself")
    glide(".holdings-card", 1000, 88)
    click("#name")
    page.keyboard.type("VTSAX", delay=110)
    page.wait_for_function("document.getElementById('price').value !== ''")
    page.wait_for_timeout(700)
    click("#quantity", steps=10)
    page.keyboard.type("10", delay=140)
    click("#submit-btn", steps=12)
    page.wait_for_function("document.querySelector('#holdings-table tbody').textContent.includes('VTSAX')")
    page.wait_for_timeout(1800)
    # Dollars, then Hebrew
    caption("Shekels or dollars, English or Hebrew")
    page.evaluate("glide(0, 1000)")
    click("#settings-btn")
    page.wait_for_timeout(400)
    click(".currency-switch [data-currency=USD]", steps=10)
    page.wait_for_timeout(1300)
    click(".lang-switch [data-lang=he]", steps=10)
    page.wait_for_timeout(900)
    page.keyboard.press("Escape")
    page.wait_for_timeout(2200)


def record(browser, frames_dir):
    """Records the tour with Chrome's screencast. Returns the time stamp of every frame."""
    ctx = browser.new_context(viewport=VIEW, bypass_csp=True)
    ctx.add_init_script("if (!localStorage.getItem('portfolio-lang')) localStorage.setItem('portfolio-lang', 'en')")
    ctx.add_init_script(OVERLAY_JS)
    page = ctx.new_page()
    cdp = ctx.new_cdp_session(page)
    stamps = []

    def on_frame(f):
        """Saves one frame and asks Chrome for the next."""
        with open(os.path.join(frames_dir, f"f{len(stamps):05d}.jpg"), "wb") as out:
            out.write(base64.b64decode(f["data"]))
        stamps.append(f["metadata"]["timestamp"])
        cdp.send("Page.screencastFrameAck", {"sessionId": f["sessionId"]})

    page.goto(BASE + "/")
    page.wait_for_selector("body.is-landing")
    page.mouse.move(760, 560)
    page.wait_for_timeout(1200)  # the headline has finished animating in
    cdp.on("Page.screencastFrame", on_frame)
    cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 95, "maxWidth": VIEW["width"], "maxHeight": VIEW["height"]})
    tour(page)
    cdp.send("Page.stopScreencast")
    page.request.post(BASE + "/auth/logout", headers={"Origin": BASE})
    ctx.close()
    return stamps


def write_video(frames_dir, stamps):
    """Joins the frames into a video, each shown for as long as it was on screen."""
    frames = os.path.join(frames_dir, "list.txt")
    with open(frames, "w") as lst:
        for i, t in enumerate(stamps):
            d = stamps[i + 1] - t if i + 1 < len(stamps) else 1.0
            lst.write(f"file 'f{i:05d}.jpg'\nduration {d:.4f}\n")
        lst.write(f"file 'f{len(stamps) - 1:05d}.jpg'\n")
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", frames,
                    "-vf", f"fps={FPS},format=yuv420p", "-c:v", "libx264", "-crf", "21", "-preset", "medium",
                    "-movflags", "+faststart", OUT], check=True)


if __name__ == "__main__":
    if not shutil.which("ffmpeg"):
        sys.exit("ffmpeg is needed to make the video")
    srv = ui_test.start_server()
    frames_dir = tempfile.mkdtemp()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH") or None)
        stamps = record(browser, frames_dir)
        browser.close()
    srv.shutdown()
    write_video(frames_dir, stamps)
    shutil.rmtree(frames_dir)
    print(f"Wrote docs/demo.mp4 ({os.path.getsize(OUT) / 1e6:.1f} MB, {stamps[-1] - stamps[0]:.0f} seconds)")
