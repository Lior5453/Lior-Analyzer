// Lior Analyzer - the landing page (shown to visitors who are not signed in) and the motion effects.
//
// Everything drawn here uses SAMPLE data defined in this file (a demo portfolio, a demo backtest and
// a demo analyst answer). It never reads or shows a real user's portfolio.
//
// Effects:
//  - the hero dashboard preview is tilted in 3D and straightens as the page scrolls
//  - the backtest chart draws itself week by week, in 2 seconds, when it comes into view
//  - the analyst's sample answer streams in word by word when the section comes into view
//  - sections fade in as they appear, a progress bar tracks the scroll, cards glow under the cursor
// All motion is skipped for visitors who ask their system for reduced motion.
// Text comes from the translation files through t() (i18n.js), so the page follows the language switch.
(() => {
  const $ = (sel) => document.querySelector(sel);
  const $$ = (sel) => [...document.querySelectorAll(sel)];
  const NS = "http://www.w3.org/2000/svg";
  const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const isLanding = () => document.body.classList.contains("is-landing");

  // ---------- Sample data ----------
  const SAMPLE = [
    { sym: "BTC-USD", type: "crypto", qty: 1, price: 241881.53, share: 33.1, day: 2.4 },
    { sym: "SPY", type: "etf", qty: 100, price: 2375.13, share: 32.5, day: 0.4 },
    { sym: "QQQM", type: "etf", qty: 150, price: 888.63, share: 18.2, day: 0.9 },
    { sym: "TEVA", type: "stocks", qty: 500, price: 128.84, share: 8.8, day: -1.2 },
    { sym: "AGG", type: "bonds", qty: 40, price: 302.52, share: 1.7, day: 0.1 },
  ];
  const SAMPLE_TOTAL = 730587;
  const COLORS = ["#f59e0b", "#22d3ee", "#a855f7", "#f472b6", "#34d399", "#818cf8", "#64748b"];
  const ALLOCATION = [["BTC-USD", 33.1], ["SPY", 32.5], ["QQQM", 18.2], ["TEVA", 8.8], ["Cash", 4.1], ["AGG", 1.7], ["VTSAX", 1.6]];

  // A repeatable random walk of 52 weekly points, bent so it ends exactly at `target` (% return)
  function walk(seed, target, vol) {
    let s = seed;
    const rnd = () => { s = (s * 16807) % 2147483647; return s / 2147483647 - 0.5; };
    const w = [0];
    for (let i = 1; i < 52; i++) w.push(w[i - 1] + rnd() * vol);
    const end = w[w.length - 1];
    return w.map((v, i) => v + (target - end) * (i / (w.length - 1)));
  }
  const SERIES = [
    { key: "portfolio", values: walk(7, 21.4, 5.2), color: "#22d3ee", width: 3.2 },
    { key: "SPY", values: walk(42, 14.8, 2.6), color: "#c084fc", width: 2 },
    { key: "QQQM", values: walk(99, 17.9, 3.6), color: "#f472b6", width: 2, dash: "5 5" },
  ];

  const ils = (v, digits = 0) => new Intl.NumberFormat(locale(), { style: "currency", currency: "ILS", maximumFractionDigits: digits, minimumFractionDigits: digits }).format(v);
  const signed = (v) => "‎" + (v >= 0 ? "+" : "−") + Math.abs(v).toFixed(1) + "%";
  const el = (tag, attrs = {}) => { const e = document.createElementNS(NS, tag); for (const k in attrs) e.setAttribute(k, attrs[k]); return e; };
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  // "**bold**" in the sample answer -> <strong>, each word in its own span so it can stream in
  const words = (text) => text.split("**").map((part, i) =>
    part.split(/(\s+)/).map((w) => (w.trim() ? `<span class="w${i % 2 ? " b" : ""}">${esc(w)}</span>` : w)).join("")).join("");

  // ---------- Charts ----------
  // Draws the three sample series into an SVG. Returns the clip rectangle, whose width reveals the lines.
  function lineChart(svg, { W, H, id }) {
    svg.innerHTML = "";
    svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
    const [pt, pr, pb, pl] = [14, 14, 26, 42];
    const all = SERIES.flatMap((s) => s.values);
    const min = Math.floor(Math.min(...all, -2) / 5) * 5, max = Math.ceil(Math.max(...all) / 5) * 5;
    const x = (i) => pl + (W - pl - pr) * i / 51, y = (v) => pt + (H - pt - pb) * (1 - (v - min) / (max - min));
    const defs = el("defs");
    defs.innerHTML = `<linearGradient id="area-${id}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#22d3ee" stop-opacity=".32"/><stop offset="1" stop-color="#22d3ee" stop-opacity="0"/></linearGradient>
      <filter id="glow-${id}" x="-10%" y="-30%" width="120%" height="160%"><feGaussianBlur stdDeviation="3.5" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter>
      <clipPath id="clip-${id}"><rect class="reveal-rect" x="0" y="0" width="${W}" height="${H}"/></clipPath>`;
    svg.appendChild(defs);
    for (let v = min; v <= max; v += 5) {
      svg.appendChild(el("line", { class: "grid-line", x1: pl, x2: W - pr, y1: y(v), y2: y(v) }));
      const label = el("text", { class: "axis-label", x: pl - 8, y: y(v) + 4, "text-anchor": "end" });
      label.textContent = (v > 0 ? "+" : "") + v + "%";
      svg.appendChild(label);
    }
    const g = el("g", { "clip-path": `url(#clip-${id})` });
    svg.appendChild(g);
    const area = SERIES[0].values.map((v, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join("") + `L${x(51)},${H - pb}L${x(0)},${H - pb}Z`;
    g.appendChild(el("path", { d: area, fill: `url(#area-${id})` }));
    [...SERIES].reverse().forEach((s) => {
      const d = s.values.map((v, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join("");
      const attrs = { d, fill: "none", stroke: s.color, "stroke-width": s.width, "stroke-linejoin": "round", "stroke-linecap": "round" };
      if (s.dash) attrs["stroke-dasharray"] = s.dash;
      if (s.key === "portfolio") attrs.filter = `url(#glow-${id})`;
      g.appendChild(el("path", attrs));
    });
    SERIES.forEach((s) => svg.appendChild(el("circle", { class: "end-dot" + (s.key === "portfolio" ? " pulse" : ""), cx: x(51), cy: y(s.values[51]), r: s.key === "portfolio" ? 5 : 3.5, fill: s.color })));
    return { clip: svg.querySelector(".reveal-rect"), W };
  }

  // Sweeps a rectangle's width from 0 to full over `ms` (used for the preview chart)
  function sweep(clip, W, ms, delay) {
    if (reduceMotion) return;
    clip.setAttribute("width", 0);
    setTimeout(() => {
      const t0 = performance.now();
      const step = (now) => { const k = Math.max(0, Math.min(1, (now - t0) / ms)); clip.setAttribute("width", W * (1 - Math.pow(1 - k, 3))); if (k < 1) requestAnimationFrame(step); };
      requestAnimationFrame(step);
    }, delay);
  }

  // Sample allocation donut: one stroked circle per slice, swept in clockwise
  function donut(svg) {
    svg.innerHTML = "";
    const r = 84, width = 18, size = (r + width) * 2 + 8, c = size / 2, C = 2 * Math.PI * r;
    svg.setAttribute("viewBox", `0 0 ${size} ${size}`);
    svg.appendChild(el("circle", { cx: c, cy: c, r, fill: "none", stroke: "rgba(255,255,255,.05)", "stroke-width": width }));
    const g = el("g", { transform: `rotate(-90 ${c} ${c})`, class: "donut-glow" });
    svg.appendChild(g);
    let acc = 0;
    const segs = ALLOCATION.map(([, share], i) => {
      const len = Math.max(0, C * share / 100 - 3);
      const seg = el("circle", { cx: c, cy: c, r, fill: "none", stroke: COLORS[i], "stroke-width": width, "stroke-linecap": "round", "stroke-dasharray": `${reduceMotion ? len : 0} ${C}`, "stroke-dashoffset": -acc });
      g.appendChild(seg);
      const out = { seg, start: acc, len };
      acc += C * share / 100;
      return out;
    });
    if (reduceMotion) return;
    const t0 = performance.now() + 500;
    const step = (now) => {
      const k = Math.max(0, Math.min(1, (now - t0) / 1400)), head = C * (1 - Math.pow(1 - k, 3));
      segs.forEach(({ seg, start, len }) => seg.setAttribute("stroke-dasharray", `${Math.max(0, Math.min(len, head - start))} ${C}`));
      if (k < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }

  // ---------- Landing content ----------
  let btChart = null;
  let btProgress = 0; // how much of the backtest chart is drawn (0..1)

  function renderLanding() {
    $("#lp-stack").innerHTML = t("lpStack").map((s) => `<li>${esc(s)}</li>`).join("");

    // Dashboard preview (sample data)
    const legend = (s) => `<span><i style="background:${s.color}"></i>${s.key === "portfolio" ? esc(t("yourPortfolio")) : s.key}<b>${signed(s.values[51])}</b></span>`;
    $("#lp-preview").innerHTML = `
      <div class="kpis">
        <div class="card kpi"><div class="kpi-label">${esc(t("kpiValue"))}</div><div class="kpi-value num">${ils(SAMPLE_TOTAL)}</div><div class="kpi-sub"><span class="up">▲ ${ils(4812)} (0.66%)</span></div></div>
        <div class="card kpi"><div class="kpi-label">${esc(t("kpiReturn"))}</div><div class="kpi-value num up">${signed(21.4)}</div><div class="kpi-sub">${t("kpiVsSpy", `<bdi dir="ltr">${signed(14.8)}</bdi>`)}</div></div>
        <div class="card kpi"><div class="kpi-label">${esc(t("kpiTop"))}</div><div class="kpi-value" lang="en">BTC-USD</div><div class="kpi-sub">${esc(t("kpiTopShare", "33.1%"))}</div></div>
        <div class="card kpi"><div class="kpi-label">${esc(t("kpiTypes"))}</div><div class="kpi-value">${esc(typeLabel("etf"))}</div><div class="kpi-sub">${esc(t("kpiTopShare", "50.7%"))}</div></div>
      </div>
      <div class="pv-row">
        <div class="card"><div class="pv-head"><h3>${esc(t("comparePerformance"))}</h3><span class="pv-seg"><span>${esc(t("range1mo"))}</span><span>${esc(t("range6mo"))}</span><span class="on">${esc(t("range1y"))}</span><span>${esc(t("range5y"))}</span></span></div>
          <div class="pv-legend">${SERIES.map(legend).join("")}</div><svg id="lp-line" class="line-chart"></svg></div>
        <div class="card"><div class="pv-head"><h3>${esc(t("allocationByAsset"))}</h3></div>
          <div class="pv-donut"><svg id="lp-donut"></svg><div class="pv-donut-c"><b class="num">${ils(SAMPLE_TOTAL)}</b><span>${esc(t("portfolioValue"))}</span></div></div>
          <div class="pv-alloc">${ALLOCATION.map(([n, s], i) => `<span><i style="background:${COLORS[i]}"></i><span lang="en">${n === "Cash" ? esc(typeLabel("cash")) : n}</span><b class="num">${s}%</b></span>`).join("")}</div></div>
      </div>
      <div class="pv-row pv-row-2">
        <div class="card"><div class="pv-head"><h3>${esc(t("myHoldings"))}</h3></div>
          <table><thead><tr><th>${esc(t("colAsset"))}</th><th>${esc(t("colType"))}</th><th class="num">${esc(t("colQty"))}</th><th class="num">${esc(t("colPrice"))}</th><th class="num">${esc(t("colValue"))}</th><th class="num">${esc(t("colShare"))}</th></tr></thead>
          <tbody>${SAMPLE.map((h, i) => `<tr><td><span class="sym" style="--c:${COLORS[i]}">${h.sym.slice(0, 3)}</span><span lang="en">${h.sym}</span></td><td>${esc(typeLabel(h.type))}</td><td class="num">${h.qty}</td><td class="num">${ils(h.price, 2)}</td><td class="num">${ils(h.qty * h.price)}</td><td class="num">${h.share}%</td></tr>`).join("")}</tbody></table></div>
        <div class="card pv-chat"><div class="pv-head"><span class="orb"></span><h3>${esc(t("analyst"))}</h3><span class="model-badge">${esc(t("analystBadge"))}</span></div>
          <div class="bubble-me">${esc(t("lpAiPrevQ"))}</div>
          <div class="bubble-ai">${words(t("lpAiPrevA")).replaceAll('class="w', 'class="w on')}</div>
          <div class="bubble-me">${esc(t("lpAiQuestion"))}</div>
          <div class="bubble-ai"><div class="thinking on"><i></i><i></i><i></i></div></div></div>
      </div>`;
    const preview = lineChart($("#lp-line"), { W: 800, H: 250, id: "pv" });
    sweep(preview.clip, preview.W, 1600, 700);
    donut($("#lp-donut"));

    // Ticker (sample moves)
    const ticks = [["BTC-USD", 2.4], ["SPY", 0.4], ["QQQM", 0.9], ["TEVA", -1.2], ["AGG", 0.1], ["VTSAX", 0.5], ["TA-125", 0.7], ["NVDA", 1.8], ["ETH-USD", 3.1], ["USD/ILS", null]]
      .map(([s, v]) => `<span><b>${s}</b>${v == null ? "<em>3.62</em>" : `<em class="${v < 0 ? "down" : "up"}">${v < 0 ? "▼" : "▲"} ${Math.abs(v)}%</em>`}</span>`).join("");
    $("#lp-marquee").innerHTML = ticks + ticks;

    $("#lp-stats").innerHTML = t("lpStats").map(([v, label], i) => `<div class="stat" data-reveal style="transition-delay:${i * 0.08}s"><div class="stat-v num${i === 0 ? " grad" : ""}"><bdi dir="ltr">${esc(v)}</bdi></div><div class="stat-l">${esc(label)}</div></div>`).join("");
    $("#lp-steps").innerHTML = t("lpBtSteps").map((s, i) => `<li class="step" data-step="${i}"><b>${i + 1}</b><span>${esc(s)}</span></li>`).join("");
    $("#lp-readout").innerHTML = SERIES.map((s, i) => `<div><div class="ro-l"><i style="background:${s.color}"></i>${s.key === "portfolio" ? esc(t("yourPortfolio")) : s.key}</div><div class="ro-v num" id="lp-ro${i}" style="color:${s.color}">+0.0%</div></div>`).join("") + `<div class="ro-date num" id="lp-ro-date"></div>`;
    btChart = lineChart($("#lp-bt"), { W: 760, H: 360, id: "bt" });
    drawBacktest(btProgress); // after a language switch the chart keeps what was already drawn

    $("#lp-features").innerHTML = t("lpAiFeatures").map(([title, text]) => `<div><b>${esc(title)}</b>${esc(text)}</div>`).join("");
    $("#lp-q").textContent = t("lpAiQuestion");
    $("#lp-answer").innerHTML = t("lpAiAnswer").map((p) => `<p>${words(p)}</p>`).join("");
    $("#lp-meta").innerHTML = t("lpAiMeta").map((m) => `<span>${esc(m)}</span>`).join("");
    aiStreamed = false;
    if (reduceMotion) showAnswer();

    drawArchitecture();
    observeReveals();
    if (reduceMotion || !backtestWatcher) drawBacktest(1);
    else if (!btProgress) backtestWatcher.observe($("#lp-bt"));
    onScroll();
  }

  // ---------- Backtest chart: draws itself once, when it comes into view ----------
  const MONTHS = 12, BACKTEST_MS = 2000;

  // Shows the first `q` (0..1) of the year: the lines, the numbers above them, the date and the steps so far
  function drawBacktest(q) {
    btProgress = q;
    btChart.clip.setAttribute("width", btChart.W * q);
    const i = Math.round(q * 51);
    SERIES.forEach((s, k) => { $("#lp-ro" + k).textContent = signed(s.values[i]); });
    const date = new Date(); date.setMonth(date.getMonth() - MONTHS + Math.round(q * MONTHS));
    $("#lp-ro-date").textContent = date.toLocaleDateString(locale(), { month: "short", year: "numeric" });
    $("#lp-bt").classList.toggle("done", q >= 1);
    $$(".step").forEach((s) => s.classList.toggle("on", q > 0 && +s.dataset.step <= Math.floor(q * 3)));
  }
  function playBacktest() {
    const t0 = performance.now();
    const step = (now) => {
      const k = Math.max(0, Math.min(1, (now - t0) / BACKTEST_MS));
      drawBacktest(k * k * (3 - 2 * k)); // starts and ends gently
      if (k < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }
  const backtestWatcher = "IntersectionObserver" in window ? new IntersectionObserver((entries) => {
    if (!entries.some((e) => e.isIntersecting)) return;
    backtestWatcher.disconnect();
    playBacktest();
  }, { threshold: 0.5 }) : null;

  // ---------- Typed tagline ----------
  let typeTimer = null;
  function startTyping() {
    clearTimeout(typeTimer);
    const target = $("#lp-typed"), lines = t("lpTyped");
    if (reduceMotion) { target.textContent = lines[0]; return; }
    let w = 0, c = 0, deleting = false;
    const tick = () => {
      const line = lines[w];
      target.textContent = line.slice(0, c);
      if (!deleting && c < line.length) { c++; typeTimer = setTimeout(tick, 55); }
      else if (!deleting) { deleting = true; typeTimer = setTimeout(tick, 1600); }
      else if (c > 0) { c--; typeTimer = setTimeout(tick, 25); }
      else { deleting = false; w = (w + 1) % lines.length; typeTimer = setTimeout(tick, 300); }
    };
    typeTimer = setTimeout(tick, 800);
  }

  // ---------- The analyst demo: streams when visible ----------
  let aiStreamed = false;
  function showAnswer() {
    $$("#lp-answer .w").forEach((w) => w.classList.add("on"));
    $("#lp-meta").classList.add("on");
  }
  function streamAnswer() {
    if (aiStreamed) return;
    aiStreamed = true;
    const think = $("#lp-think"), wordsEls = $$("#lp-answer .w");
    think.classList.add("on");
    setTimeout(() => {
      think.classList.remove("on");
      let i = 0;
      const tick = () => {
        if (!isLanding()) return;
        if (i < wordsEls.length) { wordsEls[i++].classList.add("on"); setTimeout(tick, 55); }
        else $("#lp-meta").classList.add("on");
      };
      tick();
    }, 1100);
  }

  // ---------- Architecture diagram ----------
  function drawArchitecture() {
    const svg = $("#lp-arch-svg");
    svg.innerHTML = "";
    const nodes = [
      { id: "browser", x: 30, y: 160, w: 220, title: "Browser", sub: "HTML · CSS · vanilla JS · SVG", color: "#22d3ee" },
      { id: "server", x: 430, y: 160, w: 260, title: "Python server", sub: "REST API · sessions · streaming", color: "#a855f7" },
      { id: "db", x: 880, y: 20, w: 270, title: "Neon PostgreSQL", sub: "portfolios · chat memory", color: "#34d399" },
      { id: "ai", x: 880, y: 125, w: 270, title: "Google Gemini", sub: "Flash → Flash-Lite fallback", color: "#f472b6" },
      { id: "yahoo", x: 880, y: 230, w: 270, title: "Yahoo Finance", sub: "live quotes · history · FX", color: "#fbbf24" },
      { id: "oauth", x: 880, y: 335, w: 270, title: "Google OAuth", sub: "OpenID Connect sign-in", color: "#818cf8" },
      { id: "deploy", x: 430, y: 335, w: 260, title: "GitHub → Render", sub: "auto-deploy on merge", color: "#94a3b8" },
    ];
    const at = Object.fromEntries(nodes.map((n) => [n.id, n]));
    // A link: a faint track, an animated dashed line, and a "packet" dot travelling along it
    const link = (from, to, color, reverse, seconds) => {
      const a = at[from], b = at[to];
      const vertical = from === "deploy";
      const [x1, y1] = vertical ? [a.x + a.w / 2, a.y] : [a.x + a.w, a.y + 32];
      const [x2, y2] = vertical ? [b.x + b.w / 2, b.y + 64] : [b.x, b.y + 32];
      const mx = (x1 + x2) / 2;
      const d = vertical ? `M${x1},${y1} L${x2},${y2}` : `M${x1},${y1} C${mx},${y1} ${mx},${y2} ${x2},${y2}`;
      svg.appendChild(el("path", { d, class: "arch-track" }));
      svg.appendChild(el("path", { d, class: "arch-flow", stroke: color }));
      if (reduceMotion) return;
      const dot = el("circle", { r: 5, fill: color, class: "arch-packet", style: `color:${color}` });
      dot.appendChild(el("animateMotion", { dur: `${seconds}s`, repeatCount: "indefinite", path: d, keyPoints: reverse ? "1;0" : "0;1", keyTimes: "0;1", calcMode: "linear" }));
      svg.appendChild(dot);
    };
    link("browser", "server", "#22d3ee", false, 1.6);
    link("browser", "server", "#a855f7", true, 2.1);
    link("server", "db", "#34d399", false, 2.0);
    link("server", "ai", "#f472b6", false, 1.4);
    link("server", "yahoo", "#fbbf24", false, 1.8);
    link("server", "oauth", "#818cf8", false, 2.4);
    link("deploy", "server", "#94a3b8", false, 2.2);
    nodes.forEach((n) => {
      const g = el("g", { class: "arch-node" });
      g.appendChild(el("rect", { x: n.x, y: n.y, width: n.w, height: 64, rx: 16 }));
      g.appendChild(el("rect", { x: n.x, y: n.y, width: 5, height: 64, rx: 2, fill: n.color, class: "arch-accent" }));
      const title = el("text", { x: n.x + 22, y: n.y + 28, class: "arch-title" }); title.textContent = n.title;
      const sub = el("text", { x: n.x + 22, y: n.y + 48, class: "arch-sub" }); sub.textContent = n.sub;
      g.append(title, sub);
      svg.appendChild(g);
    });
  }

  // ---------- Reveal on scroll ----------
  const revealer = "IntersectionObserver" in window ? new IntersectionObserver((entries) => entries.forEach((e) => {
    if (!e.isIntersecting) return;
    e.target.classList.add("in");
    if (e.target.closest("#lp-ai")) streamAnswer();
    revealer.unobserve(e.target);
  }), { threshold: 0.2 }) : null;
  function observeReveals() {
    $$("[data-reveal]").forEach((node) => {
      if (reduceMotion || !revealer) { node.classList.add("in"); if (node.closest("#lp-ai")) showAnswer(); }
      else if (!node.classList.contains("in")) revealer.observe(node);
    });
  }

  // ---------- Scroll-driven effects ----------
  function onScroll() {
    const y = scrollY, vh = innerHeight, max = document.documentElement.scrollHeight - vh;
    $("#scroll-progress").style.transform = `scaleX(${max > 0 ? y / max : 0})`;
    $("#topbar").classList.toggle("solid", y > 30);
    if (!isLanding()) return;

    // The preview straightens over the first ~60% of a screen of scrolling
    const p = reduceMotion ? 1 : Math.min(1, y / (vh * 0.6));
    const tilt = $("#lp-tilt");
    tilt.style.setProperty("--rx", (30 * (1 - p)).toFixed(2) + "deg");
    tilt.style.setProperty("--sc", (0.88 + 0.12 * p).toFixed(3));
    document.body.style.setProperty("--floor", (1 - p * 0.9).toFixed(2));

    // Highlight the section link for the part of the page in view
    let current = "lp-top";
    ["lp-top", "lp-backtest", "lp-ai", "lp-arch"].forEach((id) => { if (document.getElementById(id).getBoundingClientRect().top < vh * 0.4) current = id; });
    $$(".landing-links a").forEach((a) => a.classList.toggle("on", a.getAttribute("href") === "#" + current));
  }
  let ticking = false;
  addEventListener("scroll", () => { if (!ticking) { ticking = true; requestAnimationFrame(() => { ticking = false; onScroll(); }); } }, { passive: true });
  addEventListener("resize", onScroll);

  // Cards light up under the cursor (a radial glow that follows the pointer), on the landing page and the dashboard
  if (!reduceMotion) {
    document.addEventListener("pointermove", (e) => {
      const card = e.target.closest?.(".card");
      if (!card) return;
      const r = card.getBoundingClientRect();
      card.style.setProperty("--mx", e.clientX - r.left + "px");
      card.style.setProperty("--my", e.clientY - r.top + "px");
    }, { passive: true });
  }

  // ---------- Wiring ----------
  // app.js announces which mode the page is in; the landing content is built when it is shown
  document.addEventListener("modechange", (e) => {
    if (e.detail === "landing") { renderLanding(); startTyping(); }
    else { clearTimeout(typeTimer); onScroll(); }
  });
  document.addEventListener("langchange", () => {
    if (isLanding()) { renderLanding(); startTyping(); }
  });
})();
