// Runs before the page is drawn: sets the saved language's direction, so an English page
// doesn't flash right-to-left. (A separate file, because the site's security policy blocks inline scripts.)
try {
  if (localStorage.getItem("portfolio-lang") === "en") {
    document.documentElement.lang = "en";
    document.documentElement.dir = "ltr";
  }
} catch {}
