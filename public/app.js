// Lior Analyzer - client-side logic: holdings form and table, allocation chart,
// performance comparison, display currency and the analyst chat.
// Holdings and chat history are stored on the server (in the signed-in user's private portfolio)
// and loaded through the /api endpoints. Until the user signs in, only the sign-in screen is shown.
// All user-facing text comes from the translation files, through i18n.js (t(), typeLabel(), holdingName()).
const CURRENCY_STORAGE_KEY = "portfolio-currency";
const MAX_SLICES = 8; // beyond this, the smallest assets are grouped into "Other"
const OTHER_SLICE = "__other__"; // key of the grouped "Other" slice

const state = {
  holdings: [],
  loaded: false, // the portfolio has arrived from the server
  groupBy: "name",
  editingId: null,
  // Display currency. Prices are stored in ILS; USD amounts are converted with the live rate.
  currency: "ILS",
  usdIls: null, // shekels per dollar
};

const $ = (sel) => document.querySelector(sel);
const form = $("#holding-form");
const tbody = $("#holdings-table tbody");
const svg = $("#donut");
const tooltip = $("#tooltip");

// ILS <-> display currency
const toDisplay = (ils) => (state.currency === "USD" ? ils / state.usdIls : ils);
const fromDisplay = (amount) => (state.currency === "USD" ? amount * state.usdIls : amount);
// The display currency's sign, for the form labels
const currencySign = () => (state.currency === "USD" ? "$" : "₪");

// Number formatters follow the current language and currency (rebuilt when either changes).
// money / money2 take an ILS amount and show it in the display currency;
// moneyRaw shows an amount that is already in the display currency.
let money, money2, moneyRaw, number;
function makeFormatters() {
  const whole = new Intl.NumberFormat(locale(), { style: "currency", currency: state.currency, maximumFractionDigits: 0 });
  const cents = new Intl.NumberFormat(locale(), { style: "currency", currency: state.currency, maximumFractionDigits: 2 });
  money = { format: (ils) => whole.format(toDisplay(ils)) };
  money2 = { format: (ils) => cents.format(toDisplay(ils)) };
  moneyRaw = whole;
  number = new Intl.NumberFormat(locale(), { maximumFractionDigits: 4 });
}
// A share as text: 0.123 -> "12.3%"
const pct = (v) => (v * 100).toFixed(1) + "%";

// ---------- Server API (holdings) ----------
// The server uses symbol / asset_type / unit_price; the UI uses name / type / price.
const fromApi = (h) => ({ id: String(h.id), name: h.symbol, type: h.asset_type, quantity: h.quantity, price: h.unit_price, auto: h.auto_price });
const toApi = (h) => ({ symbol: h.name, asset_type: h.type, quantity: h.quantity, unit_price: h.price, auto_price: h.auto });

// Calls a JSON API endpoint. Throws an Error with .status and .data when the response is not OK.
async function api(method, url, body) {
  const res = await fetch(url, {
    method,
    headers: body ? { "Content-Type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (res.status === 401) showLogin(); // not signed in, or the session expired
  if (!res.ok) throw Object.assign(new Error(data.error || `HTTP ${res.status}`), { status: res.status, data });
  return data;
}

// ---------- Sign-in ----------
// After a failed sign-in the server sends the browser to /?auth_error=<code>; the code is kept
// (so the message follows a language switch) and removed from the address bar.
const authError = new URLSearchParams(location.search).get("auth_error");
if (authError) history.replaceState(null, "", location.pathname);

// The page has two modes: the landing page with the sign-in card ("is-landing") and the dashboard
// ("is-app"). The body class lets the CSS and landing.js show the parts that belong to each mode.
function setMode(mode) {
  document.body.classList.toggle("is-landing", mode === "landing");
  document.body.classList.toggle("is-app", mode === "app");
  placeLangSwitch(mode);
  if (mode !== "app") closeSettings();
  document.dispatchEvent(new CustomEvent("modechange", { detail: mode }));
}

// Shows the landing page with the sign-in card (no user, or the session expired)
function showLogin() {
  $("#app").hidden = true;
  $("#user-box").hidden = true;
  $("#login-screen").hidden = false;
  setMode("landing"); // after the landing page is visible, so landing.js can measure it
  updateLoginError();
  showGuestEntry();
}

// Shows why the last sign-in failed, in the current language
function updateLoginError() {
  const el = $("#login-error");
  el.hidden = !authError;
  if (authError) el.textContent = t("authErrors")[authError] || t("authErrors").failed;
}

// Shows the app. `me` comes from /api/me; in local mode (auth: false) there is no user box.
// Guests see "Guest" instead of an email, a banner saying their data is temporary, and "Exit and delete".
let isGuest = false;
function showApp(me) {
  isGuest = Boolean(me.user?.is_guest);
  $("#login-screen").hidden = true;
  $("#app").hidden = false;
  setMode("app");
  $("#user-box").hidden = !(me.auth && me.user);
  $("#guest-banner").hidden = !isGuest;
  $("#settings-account").hidden = !(me.auth && me.user && !isGuest);
  updateQuota(me.quota);
  if (me.user && !isGuest) {
    $("#user-email").textContent = me.user.email;
    $("#user-avatar").textContent = (me.user.name || me.user.email || "?").trim().charAt(0).toUpperCase();
  }
  updateUserBox();
}

// The top bar's user name and sign-out button, in the current language
function updateUserBox() {
  if ($("#user-box").hidden) return;
  if (isGuest) {
    $("#user-email").textContent = t("guestLabel");
    $("#user-avatar").textContent = "👤";
  }
  $("#logout-btn").textContent = t(isGuest ? "guestExit" : "signOut");
}

// The guest buttons (in the sign-in card, the top bar and the hero) are shown only when the server allows guests
async function showGuestEntry() {
  try {
    const guests = (await api("GET", "/api/status")).guests;
    $("#guest-entry").hidden = !guests;
    document.querySelectorAll("[data-guest]").forEach((btn) => { btn.hidden = !guests; });
  } catch {}
}

// ---------- Settings menu (the gear in the dashboard's top bar) ----------
// The landing page shows the language switch in the top bar; the dashboard keeps it, with the
// currency switch and account deletion, in the settings menu. The same element is moved between
// the two places, so its click handlers (i18n.js and below) keep working.
const settingsBtn = $("#settings-btn");
const settingsMenu = $("#settings-menu");

function placeLangSwitch(mode) {
  const target = mode === "app" ? $("#settings-lang-slot") : $(".header-controls");
  const langSwitch = $(".lang-switch");
  if (langSwitch.parentElement !== target) target.append(langSwitch);
}

function openSettings() {
  settingsMenu.hidden = false;
  settingsBtn.setAttribute("aria-expanded", "true");
}

function closeSettings() {
  settingsMenu.hidden = true;
  settingsBtn.setAttribute("aria-expanded", "false");
}

settingsBtn.addEventListener("click", () => (settingsMenu.hidden ? openSettings() : closeSettings()));
// Closes on a click outside the menu, and on Escape (focus goes back to the gear)
document.addEventListener("click", (e) => {
  if (!settingsMenu.hidden && !e.target.closest(".settings")) closeSettings();
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && !settingsMenu.hidden) {
    closeSettings();
    settingsBtn.focus();
  }
});

$("#logout-btn").addEventListener("click", async () => {
  if (isGuest && !confirm(t("guestExitConfirm"))) return;
  try { await api("POST", "/auth/logout"); } catch {}
  location.replace("/");
});

// Delete account, with a double check: the button opens a dialog, and the account is deleted only
// after the user types DELETE (in any letter case) and confirms. Then back to the sign-in screen.
const DELETE_WORD = "DELETE";
const deleteDialog = $("#delete-dialog");
const deleteInput = $("#delete-confirm-input");

$("#delete-account").addEventListener("click", () => {
  closeSettings();
  deleteInput.value = "";
  $("#delete-submit").disabled = true;
  $("#delete-error").hidden = true;
  deleteDialog.showModal();
  deleteInput.focus();
});

deleteInput.addEventListener("input", () => {
  $("#delete-submit").disabled = deleteInput.value.trim().toUpperCase() !== DELETE_WORD;
});

$("#delete-cancel").addEventListener("click", () => deleteDialog.close());

$("#delete-form").addEventListener("submit", async (e) => {
  e.preventDefault(); // keep the dialog open until the server answers
  if (deleteInput.value.trim().toUpperCase() !== DELETE_WORD) return;
  $("#delete-submit").disabled = true;
  try {
    await api("DELETE", "/api/account");
    location.replace("/");
  } catch {
    $("#delete-error").textContent = t("deleteAccountFailed");
    $("#delete-error").hidden = false;
    $("#delete-submit").disabled = false;
  }
});

// Starts a guest session. On failure the reason is shown in the sign-in card, which is scrolled into view.
async function startGuest() {
  try { await api("POST", "/auth/guest"); location.replace("/"); }
  catch (err) {
    const el = $("#login-error");
    el.hidden = false;
    el.textContent = t("authErrors")[err.data?.error] || t("authErrors").failed;
    el.scrollIntoView({ behavior: "smooth", block: "center" });
  }
}
$("#guest-btn").addEventListener("click", startGuest);
document.querySelectorAll("[data-guest]").forEach((btn) => btn.addEventListener("click", startGuest));

// Loads the signed-in user's portfolio from the server and draws the table and chart
async function loadPortfolio() {
  try {
    state.holdings = (await api("GET", "/api/portfolio")).holdings.map(fromApi);
  } catch {
    setQuoteStatus(t("loadFailed"), "error");
    return render();
  }
  state.loaded = true;
  render();
  refreshPrices();
}

// ---------- Live prices ----------
// The server updates the saved prices from Yahoo Finance when the dashboard opens and then once a
// minute, while the page is on screen and in use (so a forgotten tab doesn't keep the database awake).
const REFRESH_MS = 60_000;
const IDLE_MS = 15 * 60_000; // no mouse, touch, key or scroll for this long = not in use
const live = { busy: false, last: 0, updatedAt: null, stale: [], activeAt: Date.now() };

// Asks the server for current prices and redraws; on failure the last known prices stay
async function refreshPrices() {
  if (live.busy || !state.holdings.length) return;
  live.busy = true;
  live.last = Date.now();
  try {
    const data = await api("POST", "/api/prices/refresh");
    const fresh = new Map(data.holdings.map((h) => [String(h.id), fromApi(h)]));
    // Only prices are taken from the answer: the user may have edited or deleted a holding meanwhile
    state.holdings = state.holdings.map((h) => {
      const f = fresh.get(h.id);
      return f && f.name === h.name && h.auto !== 0 ? { ...h, price: f.price, auto: f.auto } : h;
    });
    live.updatedAt = data.updated_at;
    live.stale = data.stale;
    render();
  } catch {
    live.stale = [...new Set(state.holdings.filter((h) => h.auto === 1).map((h) => h.name))];
    renderPriceStatus();
  } finally {
    live.busy = false;
  }
}

// The line next to the holdings title: when the prices were updated, and which ones could not be
function renderPriceStatus() {
  const el = $("#prices-status");
  el.hidden = !state.holdings.length || (!live.updatedAt && !live.stale.length);
  if (el.hidden) return;
  const parts = [];
  if (live.updatedAt) parts.push(t("pricesUpdated", new Date(live.updatedAt * 1000).toLocaleTimeString(locale(), { hour: "2-digit", minute: "2-digit" })));
  if (live.stale.length) parts.push(t("pricesStale", live.stale.join(", ")));
  el.textContent = parts.join(" · ");
  el.classList.toggle("warn", live.stale.length > 0);
}

// Runs every few seconds: refreshes when a minute has passed and the page is in use
function refreshIfDue() {
  const inUse = !document.hidden && Date.now() - live.activeAt < IDLE_MS;
  if (inUse && !$("#app").hidden && Date.now() - live.last >= REFRESH_MS) refreshPrices();
}
setInterval(refreshIfDue, 5000);
document.addEventListener("visibilitychange", () => { live.activeAt = Date.now(); refreshIfDue(); });
["pointermove", "pointerdown", "keydown", "scroll"].forEach((type) =>
  document.addEventListener(type, () => { live.activeAt = Date.now(); }, { passive: true }));

// ---------- Sample portfolio ----------
// A guest with an empty portfolio is offered a ready-made one, to see the whole dashboard at work
const sampleBtn = $("#sample-btn");
sampleBtn.addEventListener("click", async () => {
  sampleBtn.disabled = true;
  $("#sample-error").hidden = true;
  try {
    state.holdings = (await api("POST", "/api/portfolio/sample")).holdings.map(fromApi);
    live.updatedAt = Math.floor(Date.now() / 1000);
    live.last = Date.now();
    render();
  } catch (err) {
    if (err.status === 409) return loadPortfolio(); // already filled, e.g. in another tab
    $("#sample-error").hidden = false;
  } finally {
    sampleBtn.disabled = false;
  }
});

// A holding's value and the whole portfolio's value, in ILS
const valueOf = (h) => h.quantity * h.price;
const total = () => state.holdings.reduce((s, h) => s + valueOf(h), 0);

// ---------- Form ----------
form.addEventListener("submit", async (e) => {
  e.preventDefault();
  const data = new FormData(form);
  const cash = isCash();
  const holding = {
    // Cash names are free text (e.g. a bank account), so they keep their original case
    name: cash ? data.get("name").trim() : data.get("name").trim().toUpperCase(),
    type: data.get("type"),
    // Amounts are entered in the display currency and stored in ILS.
    // Cash is stored as quantity = amount in ILS, unit price = ₪1.
    quantity: cash ? fromDisplay(parseFloat(data.get("amount"))) : parseFloat(data.get("quantity")),
    price: cash ? 1 : fromDisplay(parseFloat(data.get("price"))),
    auto: !cash && priceIsLive ? 1 : 0,
  };
  if (!holding.name || !(holding.quantity >= 0) || !(holding.price >= 0)) return;

  const submitBtn = $("#submit-btn");
  submitBtn.disabled = true;
  try {
    if (state.editingId) {
      const saved = fromApi(await api("PUT", `/api/holdings/${state.editingId}`, toApi(holding)));
      state.holdings = state.holdings.map((h) => (h.id === saved.id ? saved : h));
    } else {
      state.holdings.push(fromApi(await api("POST", "/api/holdings", toApi(holding))));
    }
    resetForm();
    render();
  } catch {
    setQuoteStatus(t("saveFailed"), "error");
  } finally {
    submitBtn.disabled = false;
  }
});

$("#cancel-edit").addEventListener("click", resetForm);

// ---------- Automatic market price ----------
const quoteStatus = $("#quote-status");
let quoteTimer = null;
let priceIsLive = false; // the price in the form is the market's, not one typed by hand
let quoteSeq = 0; // ignore stale responses if the user kept typing

// Shows a short message under the symbol field (kind: "", "ok" or "error")
function setQuoteStatus(text, kind = "") {
  quoteStatus.textContent = text;
  quoteStatus.className = "quote-status" + (kind ? " " + kind : "");
}

// ---------- Asset type ----------
// Asset types are stored as codes (see ASSET_TYPES in server.py); labels come from i18n.js
const CASH_TYPE = "cash";
// Yahoo's asset class -> the matching asset type code
const TYPE_BY_INSTRUMENT = {
  EQUITY: "stocks",
  ETF: "etf",
  MUTUALFUND: "mutual_fund",
  CRYPTOCURRENCY: "crypto",
};

const isCash = () => form.type.value === CASH_TYPE;

// Cash gets a name + amount; every other type gets symbol + quantity + unit price
function applyTypeMode() {
  const cash = isCash();
  $("#amount-field").hidden = !cash;
  $("#units-row").hidden = cash;
  form.amount.required = cash;
  form.quantity.required = !cash;
  form.price.required = !cash;
  $("#name-label").textContent = t(cash ? "cashNameLabel" : "nameLabel");
  form.name.placeholder = t(cash ? "cashNamePlaceholder" : "namePlaceholder");
  form.name.dir = cash ? "auto" : "ltr";
  if (cash) {
    // No market lookup for cash
    clearTimeout(quoteTimer);
    quoteTimer = null;
    quoteSeq++;
    setQuoteStatus("");
  }
}

form.type.addEventListener("change", () => {
  form.type.classList.remove("auto-filled");
  applyTypeMode();
});

// Looks up the typed symbol's live price and fills in the price and asset type.
// quoteSeq makes sure only the answer to the latest lookup is used.
async function lookupPrice() {
  const symbol = form.name.value.trim();
  const seq = ++quoteSeq;
  priceIsLive = false;
  form.price.classList.remove("auto-filled");
  if (!symbol || isCash()) { setQuoteStatus(""); return; }

  setQuoteStatus(t("quoteSearching"));
  try {
    const q = await api("GET", `/api/quote?symbol=${encodeURIComponent(symbol)}`);
    if (seq !== quoteSeq) return;

    form.price.value = +toDisplay(q.priceILS).toFixed(2);
    form.price.classList.add("auto-filled");
    priceIsLive = true;
    // Pre-select the asset type from Yahoo's classification (the user can still change it)
    const detectedType = TYPE_BY_INSTRUMENT[q.instrumentType];
    if (detectedType) {
      form.type.value = detectedType;
      form.type.classList.add("auto-filled");
    }
    const original = q.currency === state.currency ? "" :
      ` (${new Intl.NumberFormat(locale(), { style: "currency", currency: q.currency }).format(q.price)})`;
    setQuoteStatus(`${q.name}: ${money2.format(q.priceILS)}${original}${detectedType ? ` · ${typeLabel(detectedType)}` : ""}`, "ok");
  } catch (err) {
    if (seq !== quoteSeq) return;
    setQuoteStatus(t(err.status === 404 ? "quoteNotFound" : "quoteFailed"), "error");
  }
}

form.name.addEventListener("input", () => {
  priceIsLive = false;
  clearTimeout(quoteTimer);
  quoteTimer = setTimeout(lookupPrice, 700);
});
form.name.addEventListener("blur", () => {
  if (quoteTimer) { clearTimeout(quoteTimer); quoteTimer = null; lookupPrice(); }
});
form.price.addEventListener("input", () => {
  priceIsLive = false;
  form.price.classList.remove("auto-filled");
});

// "Add to portfolio", or "Save changes" while editing
const updateSubmitLabel = () => { $("#submit-btn").textContent = t(state.editingId ? "saveChanges" : "addToPortfolio"); };

// Clears the form and leaves edit mode
function resetForm() {
  form.reset();
  clearTimeout(quoteTimer);
  quoteTimer = null;
  quoteSeq++;
  priceIsLive = false;
  setQuoteStatus("");
  form.price.classList.remove("auto-filled");
  form.type.classList.remove("auto-filled");
  state.editingId = null;
  updateSubmitLabel();
  $("#cancel-edit").hidden = true;
  applyTypeMode();
}

// Fills the form with a holding, so it can be edited and saved
function startEdit(id) {
  const h = state.holdings.find((x) => x.id === id);
  if (!h) return;
  state.editingId = id;
  priceIsLive = h.auto === 1;
  form.name.value = h.name;
  form.type.value = h.type;
  form.type.classList.remove("auto-filled");
  applyTypeMode();
  form.quantity.value = h.quantity;
  form.price.value = +toDisplay(h.price).toFixed(2);
  form.amount.value = +toDisplay(h.quantity * h.price).toFixed(2);
  updateSubmitLabel();
  $("#cancel-edit").hidden = false;
  // The form is in its own card (below the table on a phone): bring it into view first
  form.closest(".card").scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "nearest" });
  form.name.focus({ preventScroll: true });
}

// Deletes a holding on the server and redraws
async function remove(id) {
  try {
    await api("DELETE", `/api/holdings/${id}`);
  } catch (err) {
    if (err.status !== 404) { setQuoteStatus(t("deleteFailed"), "error"); return; }
  }
  state.holdings = state.holdings.filter((h) => h.id !== id);
  if (state.editingId === id) resetForm();
  render();
}

// ---------- Summary cards (KPIs) ----------
// Four cards above the dashboard: total value, 12-month return vs. the S&P 500, the largest
// holding and the largest asset type. The return comes from the same /api/compare data as the
// Compare view (range 1y), so opening Compare → 1 year afterwards reuses it from the cache.
const kpiState = { seq: 0, animated: false };

// Counts a number up from 0 the first time the cards are filled (skipped when the user prefers less motion)
function countUp(el, target, format) {
  const reduce = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
  if (reduce) { el.textContent = format(target); return; }
  const run = (kpiState.run = {}); // a newer value stops an older count
  const start = performance.now(), ms = 1100;
  const step = (now) => {
    if (kpiState.run !== run) return;
    const k = Math.min(1, (now - start) / ms);
    el.textContent = format(target * (1 - Math.pow(1 - k, 3)));
    if (k < 1) requestAnimationFrame(step);
    else kpiState.run = null;
  };
  requestAnimationFrame(step);
}

// Sums the holdings by a key ("name" or "type") and returns the largest group as [key, value]
function largestBy(key) {
  const sums = new Map();
  for (const h of state.holdings) sums.set(h[key], (sums.get(h[key]) || 0) + valueOf(h));
  return [...sums.entries()].sort((a, b) => b[1] - a[1])[0];
}

// Fills the four cards
function renderKpis() {
  const sum = total();
  const n = state.holdings.length;
  const valueEl = $("#kpi-value");
  if (n && !kpiState.animated) { kpiState.animated = true; countUp(valueEl, sum, (v) => money.format(v)); }
  else if (kpiState.run && kpiState.target === sum) { /* the same value is still counting up */ }
  else { kpiState.run = null; valueEl.textContent = n ? money.format(sum) : "—"; }
  kpiState.target = sum;
  const types = new Set(state.holdings.map((h) => h.type)).size;
  $("#kpi-value-sub").textContent = n ? t("kpiHoldings", n, types) : "";

  const top = n ? largestBy("name") : null;
  const topHolding = top && state.holdings.find((h) => h.name === top[0]);
  $("#kpi-top").textContent = top ? holdingName(topHolding.name, topHolding.type) : "—";
  $("#kpi-top-sub").textContent = top && sum ? t("kpiTopShare", pct(top[1] / sum)) : "";

  const topType = n ? largestBy("type") : null;
  $("#kpi-type").textContent = topType ? typeLabel(topType[0]) : "—";
  $("#kpi-type-sub").textContent = topType && sum ? t("kpiTopShare", pct(topType[1] / sum)) : "";

  loadKpiReturn();
}

// Fills the 12-month return card (portfolio vs. SPY) from the comparison data
async function loadKpiReturn() {
  const el = $("#kpi-return"), sub = $("#kpi-return-sub");
  const seq = ++kpiState.seq;
  el.classList.remove("up", "down");
  if (!state.holdings.length) { el.textContent = "—"; sub.textContent = ""; return; }
  let data;
  try {
    data = await fetchComparison("1y");
  } catch {
    if (seq === kpiState.seq) { el.textContent = "—"; sub.textContent = t("kpiNoData"); }
    return;
  }
  if (seq !== kpiState.seq || !data) return; // the holdings changed meanwhile, or it is still loading
  const last = (key) => data.series.find((s) => s.key === key)?.returns.at(-1);
  const mine = last("portfolio"), spy = last("SPY");
  el.innerHTML = ltr(signedPct(mine));
  el.classList.add(mine >= 0 ? "up" : "down");
  sub.innerHTML = t("kpiVsSpy", ltr(signedPct(spy)));
}

// ---------- Chart grouping ----------
// Color is tied to the entity (name/type) by insertion order, so it stays stable when values change
function slices() {
  const key = state.groupBy;
  const order = [];
  const sums = new Map();
  for (const h of state.holdings) {
    const k = h[key];
    if (!sums.has(k)) { sums.set(k, 0); order.push(k); }
    sums.set(k, sums.get(k) + valueOf(h));
  }
  const sum = total();
  let items = order.map((label, i) => ({ label, value: sums.get(label), color: `var(--series-${i + 1})`, order: i }));

  if (items.length > MAX_SLICES) {
    const sorted = [...items].sort((a, b) => b.value - a.value);
    const keep = new Set(sorted.slice(0, MAX_SLICES - 1).map((s) => s.label));
    const kept = items.filter((s) => keep.has(s.label)).map((s, i) => ({ ...s, color: `var(--series-${i + 1})` }));
    const otherValue = items.filter((s) => !keep.has(s.label)).reduce((a, s) => a + s.value, 0);
    items = [...kept, { label: OTHER_SLICE, value: otherValue, color: "var(--series-other)" }];
  }
  return items
    .filter((s) => s.value > 0)
    .map((s) => ({ ...s, share: sum ? s.value / sum : 0 }));
}

// Text shown for a slice: asset types and "Other" are translated, asset names are shown as-is
function sliceLabel(s) {
  if (s.label === OTHER_SLICE) return t("other");
  if (state.groupBy === "type") return typeLabel(s.label);
  const h = state.holdings.find((x) => x.name === s.label);
  return h ? holdingName(h.name, h.type) : s.label;
}

// The chart color of a holding's slice (grouped holdings use the "Other" color)
function colorForHolding(h, list) {
  const k = h[state.groupBy];
  const s = list.find((x) => x.label === k);
  return s ? s.color : "var(--series-other)";
}

// ---------- Rendering ----------
// Redraws everything that depends on the holdings
function render() {
  renderTable();
  renderChart();
  renderKpis();
  renderPriceStatus();
  $("#sample-offer").hidden = !(isGuest && state.loaded && !state.holdings.length);
  if (!$("#compare").hidden) loadComparison(); // holdings changed while the comparison is open
}

// Draws the holdings table. Names come from the user, so they are set with textContent (never as HTML).
function renderTable() {
  const sum = total();
  const list = slices();
  tbody.innerHTML = "";
  for (const h of state.holdings) {
    const tr = document.createElement("tr");
    const v = valueOf(h);
    tr.innerHTML = `
      <td><span class="swatch" style="background:${colorForHolding(h, list)}"></span><span class="n"></span></td>
      <td class="t"></td>
      <td class="num">${h.type === CASH_TYPE ? "—" : number.format(h.quantity)}</td>
      <td class="num">${h.type === CASH_TYPE ? "—" : money2.format(h.price)}${h.auto === 0 && h.type !== CASH_TYPE ? `<span class="manual-tag">${t("manualPrice")}</span>` : ""}</td>
      <td class="num">${money.format(v)}</td>
      <td class="num">${sum ? pct(v / sum) : "—"}</td>
      <td><div class="row-actions">
        <button type="button" class="icon-btn" data-edit="${h.id}">${t("edit")}</button>
        <button type="button" class="icon-btn delete" data-del="${h.id}">${t("delete")}</button>
      </div></td>`;
    tr.querySelector(".n").textContent = holdingName(h.name, h.type);
    tr.querySelector(".t").textContent = typeLabel(h.type);
    tbody.appendChild(tr);
  }
  $("#total-cell").textContent = money.format(sum);
  $("#empty-msg").hidden = state.holdings.length > 0;
  $("#holdings-table tfoot").hidden = state.holdings.length === 0;
}

tbody.addEventListener("click", (e) => {
  const edit = e.target.closest("[data-edit]");
  const del = e.target.closest("[data-del]");
  if (edit) startEdit(edit.dataset.edit);
  if (del) remove(del.dataset.del);
});

// Donut geometry (SVG units): center, outer and inner radius
const CX = 120, CY = 120, R_OUT = 110, R_IN = 74;
const GAP = 0.012; // small gap between slices (in radians)

// SVG path of one donut slice, from angle a0 to a1 (radians, clockwise from 12 o'clock)
function arcPath(a0, a1) {
  const large = a1 - a0 > Math.PI ? 1 : 0;
  const p = (r, a) => [CX + r * Math.sin(a), CY - r * Math.cos(a)];
  const [x0, y0] = p(R_OUT, a0), [x1, y1] = p(R_OUT, a1);
  const [x2, y2] = p(R_IN, a1), [x3, y3] = p(R_IN, a0);
  return `M${x0},${y0} A${R_OUT},${R_OUT} 0 ${large} 1 ${x1},${y1} L${x2},${y2} A${R_IN},${R_IN} 0 ${large} 0 ${x3},${y3} Z`;
}

// Draws the allocation donut chart and its legend
function renderChart() {
  const list = slices();
  const sum = total();
  svg.innerHTML = "";
  $("#center-value").textContent = money.format(sum);

  if (!list.length) {
    svg.innerHTML = `<circle cx="${CX}" cy="${CY}" r="${(R_OUT + R_IN) / 2}" fill="none" stroke="var(--border)" stroke-width="${R_OUT - R_IN}"/>`;
  } else if (list.length === 1) {
    svg.innerHTML = `<circle cx="${CX}" cy="${CY}" r="${(R_OUT + R_IN) / 2}" fill="none" stroke="${list[0].color}" stroke-width="${R_OUT - R_IN}"/>`;
  } else {
    let a = 0;
    list.forEach((s, i) => {
      const span = s.share * Math.PI * 2;
      const gap = span > GAP * 3 ? GAP : 0;
      const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
      path.setAttribute("d", arcPath(a + gap / 2, a + span - gap / 2));
      path.setAttribute("fill", s.color);
      path.dataset.index = i;
      svg.appendChild(path);
      a += span;
    });
  }

  // Legend
  const legend = $("#legend");
  legend.innerHTML = "";
  list.forEach((s, i) => {
    const li = document.createElement("li");
    li.dataset.index = i;
    li.innerHTML = `<span class="swatch" style="background:${s.color}"></span>
      <span class="label"></span><span class="pct">${pct(s.share)}</span><span class="val">${money.format(s.value)}</span>`;
    li.querySelector(".label").textContent = sliceLabel(s);
    legend.appendChild(li);
  });
  renderChart.list = list;
}

// ---------- Hover (tooltip) ----------
// Highlights slice i and shows its tooltip, at the cursor (evt) or at the top of the chart; -1 = none
function highlight(i, evt) {
  const list = renderChart.list || [];
  const s = list[i];
  svg.querySelectorAll("path").forEach((p) => p.classList.toggle("active", +p.dataset.index === i));
  svg.classList.toggle("hovering", s != null && list.length > 1);
  if (!s) { tooltip.hidden = true; return; }
  tooltip.innerHTML = `<strong></strong><span>${pct(s.share)} · ${money.format(s.value)}</span>`;
  tooltip.querySelector("strong").textContent = sliceLabel(s);
  tooltip.hidden = false;
  const box = svg.parentElement.getBoundingClientRect();
  if (evt) {
    tooltip.style.left = evt.clientX - box.left + "px";
    tooltip.style.top = evt.clientY - box.top + "px";
  } else {
    tooltip.style.left = box.width / 2 + "px";
    tooltip.style.top = "20px";
  }
}
function clearHighlight() { highlight(-1); }

svg.addEventListener("mousemove", (e) => {
  const p = e.target.closest("path");
  p ? highlight(+p.dataset.index, e) : clearHighlight();
});
svg.addEventListener("mouseleave", clearHighlight);
$("#legend").addEventListener("mouseover", (e) => {
  const li = e.target.closest("li");
  if (li) highlight(+li.dataset.index);
});
$("#legend").addEventListener("mouseleave", clearHighlight);

// ---------- View toggle: allocation (by asset / by type) or comparison ----------
const updateChartTitle = () => {
  const key = !$("#compare").hidden ? "comparePerformance" : state.groupBy === "type" ? "allocationByType" : "allocationByAsset";
  $("#chart-title").textContent = t(key);
};
const viewButtons = document.querySelectorAll(".chart-head .toggle button");
viewButtons.forEach((btn) => {
  btn.addEventListener("click", () => {
    viewButtons.forEach((b) => b.setAttribute("aria-pressed", b === btn));
    const comparing = btn.dataset.view === "compare";
    if (!comparing) state.groupBy = btn.dataset.group;
    $("#compare").hidden = !comparing;
    $(".chart-area").hidden = comparing;
    $("#legend").hidden = comparing;
    updateChartTitle();
    comparing ? loadComparison() : render();
  });
});

// ---------- Performance comparison (portfolio vs. 100% SPY / QQQM) ----------
const compareSvg = $("#compare-svg");
const compareTooltip = $("#compare-tooltip");
const COMPARE_SERIES = {
  portfolio: { color: "var(--series-1)", width: 2.5 },
  SPY: { color: "var(--series-2)", width: 2 },
  QQQM: { color: "var(--series-3)", width: 2 },
};
const seriesLabel = (key) => (key === "portfolio" ? t("yourPortfolio") : `100% ${key}`);
// Chart geometry (SVG units); the right margin holds the end-of-line labels and grows when they are longer
const CMP = { w: 400, h: 230, left: 44, right: 62, top: 12, bottom: 26 };

const compareState = { range: "1y", data: null, cache: {}, seq: 0 };
// The left-to-right mark keeps the sign in front of the number inside Hebrew text
const signedPct = (v) => "\u200E" + (v >= 0 ? "+" : "−") + Math.abs(v * 100).toFixed(1) + "%";
// Dates for the chart's axis and tooltip
const shortDate = (t, withYear) =>
  new Date(t * 1000).toLocaleDateString(locale(), withYear ? { month: "short", year: "numeric" } : { day: "numeric", month: "short" });

const fullDate = (t) => new Date(t * 1000).toLocaleDateString(locale(), { day: "numeric", month: "short", year: "numeric" });

// Cached data is reused only while the holdings stay the same (a live price update doesn't change
// the history, so it doesn't reload the comparison every minute)
const holdingsKey = () => JSON.stringify(state.holdings.map((h) => [h.name, h.quantity, h.auto === 1 ? null : h.price]));

// Returns the comparison data for a range, from the cache when the holdings and currency are unchanged.
// Requests already on their way are shared, so the KPI card and the Compare view never ask twice.
const pendingCompare = {};
async function fetchComparison(range) {
  const cacheKey = range + state.currency + holdingsKey();
  if (compareState.cache[cacheKey]) return compareState.cache[cacheKey];
  if (!pendingCompare[cacheKey]) {
    pendingCompare[cacheKey] = api("GET", `/api/compare?range=${range}&currency=${state.currency}`)
      .then((data) => (compareState.cache[cacheKey] = data))
      .finally(() => delete pendingCompare[cacheKey]);
  }
  return pendingCompare[cacheKey];
}

// Loads and draws the portfolio vs. SPY / QQQM comparison for the selected range
async function loadComparison() {
  const range = compareState.range;
  const seq = ++compareState.seq;
  const summary = $("#compare-summary");
  if (!state.holdings.length) {
    compareSvg.innerHTML = "";
    $("#compare-legend").innerHTML = "";
    $("#compare-note").textContent = "";
    summary.textContent = t("compareEmpty");
    return;
  }
  let data = compareState.cache[range + state.currency + holdingsKey()];
  if (!data) {
    summary.textContent = t("compareLoading");
    compareSvg.classList.add("loading");
    try {
      data = await fetchComparison(range);
    } catch {
      if (seq === compareState.seq) summary.textContent = t("compareFailed");
      compareSvg.classList.remove("loading");
      return;
    }
  }
  if (seq !== compareState.seq) return; // the user switched range meanwhile
  compareSvg.classList.remove("loading");
  compareState.data = data;
  renderComparison();
}

// Draws the comparison chart, summary sentence, legend and note from compareState.data
function renderComparison() {
  const data = compareState.data;
  const n = data.times.length;
  const finals = Object.fromEntries(data.series.map((s) => [s.key, s.returns[n - 1]]));

  // Headline: how the portfolio did vs. each benchmark
  const mine = finals.portfolio;
  // e.g. "more than SPY (+6.9%)" - each benchmark's own return is shown next to it
  const verdicts = ["SPY", "QQQM"].map((k) => {
    const diff = mine - finals[k];
    const kind = Math.abs(diff) < 0.0005 ? "verdictSame" : diff > 0 ? "verdictMore" : "verdictLess";
    return t(kind, ltr(`${k} (${signedPct(finals[k])})`));
  });
  $("#compare-summary").innerHTML = t("compareSummary", t("rangeSentence")[data.range], ltr(signedPct(mine)), verdicts[0], verdicts[1]);

  // Scales
  const all = data.series.flatMap((s) => s.returns);
  let lo = Math.min(0, ...all), hi = Math.max(0, ...all);
  const pad = (hi - lo) * 0.08 || 0.01;
  lo -= pad; hi += pad;
  // The end-of-line labels ("Portfolio +7.5%") are measured first, so the margin always fits the longest one
  const endLabel = (key) => `${key === "portfolio" ? t("portfolioShort") : key} ${signedPct(finals[key])}`;
  compareSvg.innerHTML = data.series.map((s) => `<text class="end-label" visibility="hidden">${endLabel(s.key)}</text>`).join("");
  const labelW = Math.max(...[...compareSvg.children].map((el) => el.getComputedTextLength()));
  const right = Math.max(CMP.right, labelW + 10);
  const plotW = CMP.w - CMP.left - right, plotH = CMP.h - CMP.top - CMP.bottom;
  const x = (i) => CMP.left + (n > 1 ? (i / (n - 1)) * plotW : plotW / 2);
  const y = (v) => CMP.top + (1 - (v - lo) / (hi - lo)) * plotH;

  // "Nice" gridline step: 1, 2 or 5 × 10^k, about 4 lines
  const raw = (hi - lo) / 4;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 5, 10].map((m) => m * mag).find((s) => s >= raw);
  let out = "";
  for (let v = Math.ceil(lo / step) * step; v <= hi; v += step) {
    const isZero = Math.abs(v) < step / 2;
    out += `<line class="${isZero ? "zero-line" : "grid-line"}" x1="${CMP.left}" x2="${CMP.left + plotW}" y1="${y(v)}" y2="${y(v)}"/>`;
    out += `<text class="axis-label" x="${CMP.left - 6}" y="${y(v) + 3.5}" text-anchor="end">${isZero ? "0%" : signedPct(v).replace(".0%", "%")}</text>`;
  }
  // X axis: start, middle, end dates
  const withYear = data.range === "1y" || data.range === "5y";
  [0, Math.floor((n - 1) / 2), n - 1].forEach((i, k) => {
    const anchor = ["start", "middle", "end"][k];
    out += `<text class="axis-label" x="${x(i)}" y="${CMP.h - 8}" text-anchor="${anchor}">${shortDate(data.times[i], withYear)}</text>`;
  });

  // Lines (portfolio drawn last, so it sits on top)
  const order = [...data.series].sort((a, b) => (a.key === "portfolio") - (b.key === "portfolio"));
  for (const s of order) {
    const st = COMPARE_SERIES[s.key];
    const d = s.returns.map((v, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join("");
    // data-key lets the stylesheet give the portfolio line its glow
    out += `<path class="cmp-line" data-key="${s.key}" d="${d}" stroke="${st.color}" stroke-width="${st.width}"/>`;
  }

  // End-of-line labels, nudged apart so they never overlap
  const ends = data.series.map((s) => ({ key: s.key, y: y(finals[s.key]) })).sort((a, b) => a.y - b.y);
  for (let i = 1; i < ends.length; i++) ends[i].y = Math.max(ends[i].y, ends[i - 1].y + 14);
  for (const e of ends) {
    out += `<text class="end-label" x="${CMP.left + plotW + 6}" y="${e.y + 4}">${endLabel(e.key)}</text>`;
  }

  // Hover layer: crosshair + one dot per line
  out += `<line class="crosshair" id="cmp-cross" y1="${CMP.top}" y2="${CMP.top + plotH}" visibility="hidden"/>`;
  data.series.forEach((s) => {
    out += `<circle class="cmp-dot" data-key="${s.key}" r="4" fill="${COMPARE_SERIES[s.key].color}" visibility="hidden"/>`;
  });
  out += `<rect class="hit-area" x="${CMP.left}" y="${CMP.top}" width="${plotW}" height="${plotH}"/>`;
  compareSvg.innerHTML = out;
  compareState.geo = { x, y, n, plotW };

  // Legend (always present, so identity never relies on color alone)
  $("#compare-legend").innerHTML = data.series.map((s) => `
    <li><span class="swatch line-swatch" style="background:${COMPARE_SERIES[s.key].color}"></span>
      <span class="label">${seriesLabel(s.key)}</span>
      <span class="pct">${signedPct(finals[s.key])}</span>
      <span class="val">${moneyRaw.format(data.start_value * (1 + finals[s.key]))}</span></li>`).join("");

  let note = t("compareNote", moneyRaw.format(data.start_value), t(data.currency === "USD" ? "inUSD" : "inILS"));
  if (data.flat_symbols.length) {
    const names = data.flat_symbols.map((name) => {
      const h = state.holdings.find((x) => x.name === name);
      return h ? holdingName(h.name, h.type) : name;
    });
    note += t("compareFlat", names.join(", "));
  }
  $("#compare-note").textContent = note;
}

// Shows the crosshair, dots and tooltip for the date under the cursor
function compareHover(evt) {
  const g = compareState.geo, data = compareState.data;
  if (!g || !data) return;
  const box = compareSvg.getBoundingClientRect();
  const svgX = ((evt.clientX - box.left) / box.width) * CMP.w;
  const i = Math.max(0, Math.min(g.n - 1, Math.round(((svgX - CMP.left) / g.plotW) * (g.n - 1))));
  const cross = $("#cmp-cross");
  cross.setAttribute("x1", g.x(i)); cross.setAttribute("x2", g.x(i)); cross.setAttribute("visibility", "visible");
  compareSvg.querySelectorAll(".cmp-dot").forEach((dot) => {
    const s = data.series.find((s) => s.key === dot.dataset.key);
    dot.setAttribute("cx", g.x(i)); dot.setAttribute("cy", g.y(s.returns[i])); dot.setAttribute("visibility", "visible");
  });
  const rows = [...data.series]
    .sort((a, b) => b.returns[i] - a.returns[i])
    .map((s) => `<div class="tt-row"><span class="swatch line-swatch" style="background:${COMPARE_SERIES[s.key].color}"></span>${seriesLabel(s.key)}<b>${signedPct(s.returns[i])}</b></div>`)
    .join("");
  compareTooltip.innerHTML = `<strong>${fullDate(data.times[i])}</strong>${rows}`;
  compareTooltip.hidden = false;
  // Keep the tooltip inside the chart: show it on the side away from the cursor
  const px = (g.x(i) / CMP.w) * box.width;
  compareTooltip.style.left = px + "px";
  compareTooltip.style.top = "8px";
  compareTooltip.classList.toggle("flip", px < box.width / 2);
}

// Hides the comparison crosshair and tooltip when the cursor leaves the chart
function compareLeave() {
  compareTooltip.hidden = true;
  const cross = $("#cmp-cross");
  if (cross) cross.setAttribute("visibility", "hidden");
  compareSvg.querySelectorAll(".cmp-dot").forEach((d) => d.setAttribute("visibility", "hidden"));
}

compareSvg.addEventListener("mousemove", compareHover);
compareSvg.addEventListener("mouseleave", compareLeave);

document.querySelectorAll(".range-toggle button").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".range-toggle button").forEach((b) => b.setAttribute("aria-pressed", b === btn));
    compareState.range = btn.dataset.range;
    loadComparison();
  });
});

// ---------- Analyst (Google Gemini) ----------
const analystForm = $("#analyst-form");
const questionEl = $("#question");
const askBtn = $("#ask-btn");
const threadEl = $("#thread");

// Makes text safe to insert as HTML
const escapeHtml = (s) => s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

// Converts basic Markdown (headings, lists, bold, italics) to safe HTML.
// Every block gets dir="auto", so an answer in Hebrew reads right-to-left even on the English page
// (and the other way around): the analyst answers in the question's language.
function renderMarkdown(md) {
  const inline = (t) => escapeHtml(t).replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>").replace(/(^|[^*])\*([^*]+)\*/g, "$1<em>$2</em>");
  const out = [];
  let list = null, para = [];
  const flushPara = () => { if (para.length) { out.push(`<p dir="auto">${inline(para.join(" "))}</p>`); para = []; } };
  const flushList = () => { if (list) { out.push(`<${list.tag} dir="auto">${list.items.map((i) => `<li>${inline(i)}</li>`).join("")}</${list.tag}>`); list = null; } };

  for (const raw of md.split("\n")) {
    const line = raw.trim();
    let m;
    if (!line) { flushPara(); flushList(); }
    else if ((m = line.match(/^(#{1,4})\s+(.*)$/))) {
      flushPara(); flushList();
      const tag = m[1].length <= 2 ? "h3" : "h4";
      out.push(`<${tag} dir="auto">${inline(m[2])}</${tag}>`);
    }
    else if ((m = line.match(/^[-*•]\s+(.*)$/)) || (m = line.match(/^\d+[.)]\s+(.*)$/))) {
      flushPara();
      const tag = /^\d/.test(line) ? "ol" : "ul";
      if (!list || list.tag !== tag) { flushList(); list = { tag, items: [] }; }
      list.items.push(m[1]);
    }
    else if (/^(-{3,}|\*{3,})$/.test(line)) { flushPara(); flushList(); }
    else { flushList(); para.push(line); }
  }
  flushPara(); flushList();
  return out.join("");
}

// ---------- Chat history ----------
// The server stores every message; the analyst only "sees" the last `contextTurns` turns.
let turnCount = 0;
let contextTurns = 10;

// The question keeps its own direction (<bdi dir="auto">), so an English question on the Hebrew
// page shows "Is it risky?" and not "?Is it risky"
const questionLine = (question) => `${t("youAsked")} <bdi dir="auto">${escapeHtml(question || t("generalAnalysis"))}</bdi>`;

// HTML of one question and its answer. Both are escaped: the answer goes through renderMarkdown.
function exchangeHtml(question, answer) {
  return `<div class="q" data-question="${escapeHtml(question || "")}">${questionLine(question)}</div>` + renderMarkdown(answer);
}

// Daily analyst limit: "N of M questions left today". `quota` comes from /api/me and each answer.
// The limits are high, so the line appears only when few questions are left (QUOTA_SHOW_BELOW);
// limit null = no personal limit (the site owner, local mode), so nothing is shown.
const QUOTA_SHOW_BELOW = 5;
let quota = null;
function updateQuota(next) {
  if (next) quota = next;
  const el = $("#quota-note");
  el.hidden = !quota || quota.limit == null || quota.remaining > QUOTA_SHOW_BELOW;
  if (!el.hidden) {
    el.textContent = t("quotaLeft", quota.remaining, quota.limit);
    el.classList.toggle("empty", quota.remaining === 0);
  }
}

// Updates the line above the chat that says how many exchanges the analyst remembers
function updateHistoryHead() {
  $("#history-head").hidden = turnCount === 0;
  $("#history-count").textContent =
    t("historyLine", contextTurns, Math.min(turnCount, contextTurns));
}

// Groups role-based messages into question/answer pairs for display
function toTurns(messages) {
  const turns = [];
  for (const m of messages) {
    if (m.role === "user") turns.push({ question: m.content, answer: "" });
    else if (turns.length && !turns[turns.length - 1].answer) turns[turns.length - 1].answer = m.content;
  }
  return turns.filter((t) => t.answer);
}

// Adds a message block to the thread and scrolls it into view
function addBlock(className, content, isHtml = false) {
  const el = document.createElement("div");
  el.className = className;
  el[isHtml ? "innerHTML" : "textContent"] = content;
  threadEl.appendChild(el);
  threadEl.scrollTop = threadEl.scrollHeight;
  return el;
}

// Removes a leftover error message, if any
function clearTransient() {
  threadEl.querySelectorAll(".answer.error").forEach((el) => el.remove());
}

// Loads the saved chat from the server (shown after a page refresh)
async function loadHistory() {
  try {
    const data = await api("GET", "/api/history");
    contextTurns = data.context_turns;
    const turns = toTurns(data.messages);
    turnCount = turns.length;
    threadEl.innerHTML = "";
    turns.forEach((t) => addBlock("answer", exchangeHtml(t.question, t.answer), true));
    updateHistoryHead();
  } catch {}
}

// Sends a question to the analyst and shows the answer as it streams in (NDJSON lines)
async function askAnalyst(question) {
  askBtn.disabled = true;
  clearTransient();
  const block = addBlock("answer loading", t("analyzing"));
  try {
    const res = await fetch("/api/analyze", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      // The server reads the portfolio from the database, so only the question is sent.
      // The analyst answers in the question's language; `lang` is used only when no question was typed.
      body: JSON.stringify({ question, lang: currentLang, currency: state.currency }),
    });
    if (res.status === 401) showLogin();
    if (!res.ok) {
      const data = await res.json().catch(() => ({}));
      if (data.quota) updateQuota(data.quota);
      throw new Error(t("analystErrors")[data.error] || t("analystGeneric"));
    }
    // The answer arrives as NDJSON lines ({"delta"}, then {"done"} or {"error"}; {"restart"} drops the text so far) and is shown while it is written
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "", answer = "", done = false;
    const atBottom = () => threadEl.scrollHeight - threadEl.scrollTop - threadEl.clientHeight < 40;
    while (!done) {
      const chunk = await reader.read();
      if (chunk.done) break;
      buffer += decoder.decode(chunk.value, { stream: true });
      const lines = buffer.split("\n");
      buffer = lines.pop();
      for (const line of lines) {
        if (!line.trim()) continue;
        const msg = JSON.parse(line);
        if (msg.error) throw new Error(t("analystErrors")[msg.error] || t("analystGeneric"));
        if (msg.done) done = true;
        if (msg.quota) updateQuota(msg.quota);
        if (msg.restart) answer = ""; // it broke off in the middle, and is written again
        if (msg.delta) answer += msg.delta;
      }
      const follow = atBottom();
      block.className = answer ? "answer" : "answer loading";
      if (answer) block.innerHTML = exchangeHtml(question, answer);
      else block.textContent = t("analyzing");
      if (follow) threadEl.scrollTop = threadEl.scrollHeight;
    }
    if (!done) throw new Error(t("analystGeneric"));
    questionEl.value = "";
    turnCount++;
    updateHistoryHead();
  } catch (err) {
    block.className = "answer error";
    block.textContent = err.message;
  } finally {
    askBtn.disabled = false;
    threadEl.scrollTop = threadEl.scrollHeight;
  }
}

$("#clear-history").addEventListener("click", async () => {
  if (!confirm(t("confirmClear"))) return;
  try {
    await api("DELETE", "/api/history");
    threadEl.innerHTML = "";
    turnCount = 0;
    updateHistoryHead();
  } catch {
    clearTransient();
    addBlock("answer error", t("clearFailed"));
  }
});

analystForm.addEventListener("submit", (e) => {
  e.preventDefault();
  if (!state.holdings.length) {
    clearTransient();
    addBlock("answer error", t("analystEmpty"));
    return;
  }
  askAnalyst(questionEl.value.trim());
});

// Preset questions: clicking one asks it right away
$("#chips").addEventListener("click", (e) => {
  const chip = e.target.closest(".chip");
  if (!chip) return;
  questionEl.value = chip.textContent;
  analystForm.requestSubmit();
});

// ---------- Language switch ----------
document.querySelectorAll(".lang-switch button").forEach((btn) => {
  btn.addEventListener("click", () => setLang(btn.dataset.lang));
});

// Updates the text that app.js builds itself (static text is handled by i18n.js)
function refreshDynamicText() {
  $("#price-label").textContent = `${t("unitPrice")} (${currencySign()})`;
  $("#amount-label").textContent = `${t("amount")} (${currencySign()})`;
  // Hovering the $ button shows the exchange rate in use
  if (state.usdIls) $(".currency-switch [data-currency=USD]").title = t("rateTitle", state.usdIls.toFixed(3));
  updateSubmitLabel();
  updateChartTitle();
  applyTypeMode();
  updateHistoryHead();
  threadEl.querySelectorAll(".q[data-question]").forEach((q) => { q.innerHTML = questionLine(q.dataset.question); });
  updateLoginError();
  updateUserBox();
  updateQuota();
}

document.addEventListener("langchange", () => {
  makeFormatters();
  setQuoteStatus("");
  refreshDynamicText();
  render();
  if (!$("#compare").hidden && compareState.data) renderComparison();
});

// ---------- Currency switch ----------
// Loads the live USD/ILS rate used to show amounts in dollars
async function loadUsdRate() {
  const q = await api("GET", "/api/quote?symbol=USDILS%3DX");
  state.usdIls = q.priceILS;
}

// Switches the display currency (ILS / USD) and redraws everything
async function setCurrency(currency) {
  if (currency === state.currency) return;
  if (currency === "USD") {
    try { await loadUsdRate(); }
    catch { setQuoteStatus(t("fxFailed"), "error"); return; }
  }
  // Keep whatever is typed in the form: convert it to the new currency
  const typed = [form.price, form.amount].map((input) => [input, parseFloat(input.value)]);
  typed.forEach(([input, v]) => { if (!isNaN(v)) input.value = fromDisplay(v); });
  state.currency = currency;
  typed.forEach(([input, v]) => { if (!isNaN(v)) input.value = +toDisplay(+input.value).toFixed(2); });

  try { localStorage.setItem(CURRENCY_STORAGE_KEY, currency); } catch {}
  document.querySelectorAll(".currency-switch button").forEach((b) => b.setAttribute("aria-pressed", b.dataset.currency === currency));
  makeFormatters();
  refreshDynamicText();
  render(); // also reloads the comparison if it is open
}

document.querySelectorAll(".currency-switch button").forEach((btn) => {
  btn.addEventListener("click", () => setCurrency(btn.dataset.currency));
});

// ---------- Startup ----------
// Loads the texts, checks who is signed in, and shows the landing page or the dashboard
async function start() {
  try { await loadTranslations(); }
  catch { console.error("Couldn't load the translation files"); }
  applyStaticTranslations();
  makeFormatters();
  refreshDynamicText();
  render();
  // Signed in (or local mode)? Otherwise api() has already shown the sign-in screen.
  try { showApp(await api("GET", "/api/me")); }
  catch (err) {
    if (err.status === 401) { document.documentElement.classList.add("ready"); return; }
    showApp({ auth: false }); // server problem: show the app, which reports what fails to load
  }
  document.documentElement.classList.add("ready"); // the page is shown once its text is in place
  // Restore the saved currency (needs the exchange rate first)
  try { if (localStorage.getItem(CURRENCY_STORAGE_KEY) === "USD") setCurrency("USD"); } catch {}
  loadPortfolio();
  loadHistory();
}

start();
