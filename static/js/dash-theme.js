// Runs before the page is drawn, so the saved theme and menu width never flash. Light (the storefront palette) is the default.
(function () {
  var root = document.documentElement, theme = null, collapsed = false;
  try { theme = localStorage.getItem("admin-theme"); collapsed = localStorage.getItem("dash-side") === "collapsed"; } catch (e) {}
  root.setAttribute("data-theme", theme === "dark" ? "dark" : "light");
  if (collapsed) root.classList.add("side-collapsed");
})();
