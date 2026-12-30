// Language switching (Hebrew / English).
// All user-facing text lives in the translation files public/locales/<lang>.json; this file only
// loads them and looks text up. Static page text uses data-i18n attributes in index.html;
// app.js uses t() for text it builds at runtime.
const LANG_STORAGE_KEY = "portfolio-lang";
const LOCALES_VERSION = 18; // bump when a translation file changes, so browsers load the new one
// Each language's text direction and number/date locale
const LANGS = {
  he: { dir: "rtl", locale: "he-IL" },
  en: { dir: "ltr", locale: "en-US" },
};
const DEFAULT_LANG = "he";
const HEBREW_LETTER = /[\u0590-\u05FF]/; // any Hebrew letter

const translations = {}; // lang -> the parsed translation file
let currentLang = loadLang();

// The saved language, or the default one
function loadLang() {
  try {
    const saved = localStorage.getItem(LANG_STORAGE_KEY);
    if (saved in LANGS) return saved;
  } catch {}
  return DEFAULT_LANG;
}

// Loads every translation file (both are needed: each language button shows its own name)
async function loadTranslations() {
  await Promise.all(Object.keys(LANGS).map(async (lang) => {
    const res = await fetch(`locales/${lang}.json?v=${LOCALES_VERSION}`);
    translations[lang] = await res.json();
  }));
}

// Wraps text such as "SPY (+6.3%)" or "−7.7%" as one left-to-right unit, so it is not
// reordered inside right-to-left sentences
const ltr = (text) => `<bdi dir="ltr">${text}</bdi>`;

// Looks up a translation (falling back to the default language, then to the key itself).
// Placeholders {0}, {1}, ... in the text are replaced with the given arguments.
function t(key, ...args) {
  const value = translations[currentLang]?.[key] ?? translations[DEFAULT_LANG]?.[key] ?? key;
  if (typeof value !== "string") return value; // groups such as assetTypes or analystErrors
  return value.replace(/\{(\d+)\}/g, (match, i) => (i < args.length ? args[i] : match));
}

// The number and date locale of the current language
const locale = () => LANGS[currentLang].locale;

// Display label of an asset type code (e.g. "etf" -> "ETF")
const typeLabel = (type) => t("assetTypes")[type] ?? type;

// Display name of a holding in the current language. Cash holdings have free-text names, often
// in Hebrew; on the English page they are shown with a matching English name from the "cashNames"
// table in en.json. The stored name never changes.
function holdingName(name, type) {
  if (currentLang !== "en" || type !== "cash" || !HEBREW_LETTER.test(name)) return name;
  return t("cashNames")[name.trim()] ?? t("cashDefaultName");
}

// Applies the language to the static page: direction and every data-i18n element.
// (The browser tab title stays "Lior Analyzer", from index.html, in both languages.)
function applyStaticTranslations() {
  const root = document.documentElement;
  root.lang = currentLang;
  root.dir = LANGS[currentLang].dir;
  document.querySelectorAll("[data-i18n]").forEach((el) => { el.textContent = t(el.dataset.i18n); });
  // Lists: one <li> per text in the translation's array
  document.querySelectorAll("[data-i18n-list]").forEach((el) => {
    el.replaceChildren(...t(el.dataset.i18nList).map((text) => Object.assign(document.createElement("li"), { textContent: text })));
  });
  document.querySelectorAll("[data-i18n-placeholder]").forEach((el) => { el.placeholder = t(el.dataset.i18nPlaceholder); });
  document.querySelectorAll("[data-i18n-aria]").forEach((el) => { el.setAttribute("aria-label", t(el.dataset.i18nAria)); });
  // Asset-type options keep their stored code as the value and show a translated label
  document.querySelectorAll("#type option").forEach((opt) => { opt.textContent = typeLabel(opt.value); });
  // Language buttons always show each language's own name
  document.querySelectorAll(".lang-switch button").forEach((btn) => {
    btn.querySelector(".lang-name").textContent = translations[btn.dataset.lang]?.langName ?? btn.dataset.lang;
    btn.setAttribute("aria-pressed", btn.dataset.lang === currentLang);
  });
}

function setLang(lang) {
  if (!(lang in LANGS) || lang === currentLang) return;
  currentLang = lang;
  try { localStorage.setItem(LANG_STORAGE_KEY, lang); } catch {}
  applyStaticTranslations();
  document.dispatchEvent(new CustomEvent("langchange"));
}
