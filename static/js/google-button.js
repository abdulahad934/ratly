// Google buttons: show a loading state while the browser goes to Google, and stop double submits.
(function () {
  document.addEventListener("submit", function (event) {
    var form = event.target;
    if (!form.matches || !form.matches("[data-google]")) return;
    var button = form.querySelector("button");
    if (button.disabled) { event.preventDefault(); return; }
    var text = button.querySelector(".gsi__text");
    button.dataset.label = text.textContent;
    text.textContent = text.dataset.busyText || "Opening Google…";
    button.classList.add("is-loading");
    button.setAttribute("aria-busy", "true");
    setTimeout(function () { button.disabled = true; }, 0);  // after the form has been sent
  });
  // Coming back with the browser's Back button: make the button usable again.
  window.addEventListener("pageshow", function () {
    document.querySelectorAll("[data-google] button.is-loading").forEach(function (button) {
      button.disabled = false;
      button.classList.remove("is-loading");
      button.removeAttribute("aria-busy");
      button.querySelector(".gsi__text").textContent = button.dataset.label;
    });
  });
})();
