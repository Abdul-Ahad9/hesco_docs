// Runs before the page is drawn, so a dark page never flashes white.
(function () {
  const dark = matchMedia("(prefers-color-scheme: dark)");
  function show() {
    const want = localStorage.getItem("theme") || "auto";
    document.documentElement.dataset.theme = want === "auto" ? (dark.matches ? "dark" : "light") : want;
  }
  dark.addEventListener("change", show);
  window.setTheme = function (t) { localStorage.setItem("theme", t); show(); };
  show();
})();
