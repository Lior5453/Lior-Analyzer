"""Records docs/demo.gif, the short tour at the top of the README, from the real site on the test server.

Run from the repository folder (needs Playwright, like tests/ui_test.py, and ffmpeg):
    python tests/capture_media.py
The tour (about 20 seconds, in English): the landing page, entering as a guest, loading the sample portfolio,
the comparison with the market, an answer from the AI analyst, and the switch to Hebrew.

Like the UI test, it uses fake market data and a prepared analyst answer (see tests/ui_test.py),
so the numbers are sample data. The cursor and the captions are added only for the recording.
"""
import base64, os, shutil, subprocess, sys, tempfile, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ui_test  # noqa: E402  (sets up the test server with its fakes)
from playwright.sync_api import sync_playwright  # noqa: E402

BASE = ui_test.BASE
OUT = os.path.join(ui_test.REPO, "docs", "demo.gif")
VIEW = {"width": 1280, "height": 800}
GIF_WIDTH, GIF_FPS = 960, 10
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


ui_test.server.analyze_stream = sample_answer

# Added to every page for the recording: a visible cursor, a caption, smooth scrolling, and a background
# that stands still (its slow movement would repaint every frame and make the GIF several times larger).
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
  const still = document.createElement('style');
  still.textContent = '.blob, .floor, .orb, .live-dot i, .pill i, .kpi::before { animation: none !important; }';
  document.head.append(still);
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

    caption("Track your investments, with an AI analyst")
    page.wait_for_timeout(1700)
    click(".btn-primary[data-guest]")
    page.wait_for_selector("#sample-offer:not([hidden])")
    caption("No sign-up: one click loads a sample portfolio")
    page.wait_for_timeout(700)
    click("#sample-btn")
    page.wait_for_selector("#holdings-table tbody tr")
    page.wait_for_function("document.getElementById('kpi-return').textContent.includes('%')")
    caption("Live prices, allocation and 12-month return")
    page.wait_for_timeout(2300)
    # Scroll until the chart and the analyst fill the screen
    top = page.evaluate("document.querySelector('.chart-card').getBoundingClientRect().top + scrollY - 88")
    page.evaluate("(to) => glide(to, 700)", top)
    caption("Would you have beaten the S&P 500?")
    click(".view-toggle [data-view=compare]")
    page.wait_for_selector("#compare-svg .cmp-line")
    box = page.locator("#compare-svg").bounding_box()
    page.mouse.move(box["x"] + box["width"] * 0.2, box["y"] + box["height"] * 0.45, steps=8)
    page.mouse.move(box["x"] + box["width"] * 0.75, box["y"] + box["height"] * 0.45, steps=45)
    page.wait_for_timeout(500)
    caption("Ask the AI analyst (Google Gemini)")
    click(f"#chips .chip:has-text('{QUESTION}')")
    page.wait_for_selector("#thread .answer:not(.loading)")
    page.wait_for_function("!document.getElementById('ask-btn').disabled", timeout=30000)
    page.wait_for_timeout(1900)
    caption("Hebrew and English, right-to-left included")
    click("#settings-btn")
    page.wait_for_timeout(250)
    click(".lang-switch [data-lang=he]", steps=8)
    page.wait_for_timeout(400)
    page.keyboard.press("Escape")
    page.evaluate("glide(0, 600)")
    page.wait_for_timeout(1500)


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


def write_gif(frames_dir, stamps):
    """Joins the frames, each shown for as long as it was on screen, into a looping GIF."""
    frames = os.path.join(frames_dir, "list.txt")
    with open(frames, "w") as lst:
        for i, t in enumerate(stamps):
            d = stamps[i + 1] - t if i + 1 < len(stamps) else 1.0
            lst.write(f"file 'f{i:05d}.jpg'\nduration {d:.4f}\n")
        lst.write(f"file 'f{len(stamps) - 1:05d}.jpg'\n")
    filters = (f"fps={GIF_FPS},scale={GIF_WIDTH}:-2:flags=lanczos,split[a][b];[a]palettegen=stats_mode=full[p];"
               "[b][p]paletteuse=dither=bayer:bayer_scale=5:diff_mode=rectangle")
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", frames,
                    "-filter_complex", filters, "-loop", "0", OUT], check=True)


if __name__ == "__main__":
    if not shutil.which("ffmpeg"):
        sys.exit("ffmpeg is needed to make the GIF")
    srv = ui_test.start_server()
    frames_dir = tempfile.mkdtemp()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH") or None)
        stamps = record(browser, frames_dir)
        browser.close()
    srv.shutdown()
    write_gif(frames_dir, stamps)
    shutil.rmtree(frames_dir)
    print(f"Wrote docs/demo.gif ({os.path.getsize(OUT) / 1e6:.1f} MB, {stamps[-1] - stamps[0]:.0f} seconds)")
