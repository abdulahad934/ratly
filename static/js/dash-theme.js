// Runs before the page is drawn, so the saved theme and menu width never flash.
(function () {
  var root = document.documentElement, theme = null, collapsed = false;
  try { theme = localStorage.getItem("dash-theme"); collapsed = localStorage.getItem("dash-side") === "collapsed"; } catch (e) {}
  if (theme !== "light" && theme !== "dark") {
    theme = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  }
  root.setAttribute("data-theme", theme);
  if (collapsed) root.classList.add("side-collapsed");
})();
