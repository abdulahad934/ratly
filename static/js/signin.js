/* Customer sign-in: Show/Hide password and the Clear email button. Without JavaScript both stay hidden and the
   form works as a plain form. */
(() => {
  document.querySelectorAll("[data-reveal]").forEach((button) => {
    const input = document.getElementById(button.dataset.reveal);
    if (!input) return;
    button.hidden = false;
    button.addEventListener("click", () => {
      const show = input.type === "password";
      input.type = show ? "text" : "password";
      button.setAttribute("aria-pressed", String(show));
      button.setAttribute("aria-label", show ? "Hide password" : "Show password");
    });
  });
  // The password is masked again before the form is sent, so the browser never stores it as plain text.
  document.querySelectorAll("form").forEach((form) => form.addEventListener("submit", () => {
    form.querySelectorAll("[data-reveal]").forEach((button) => {
      const input = document.getElementById(button.dataset.reveal);
      if (input) input.type = "password";
    });
  }));
  document.querySelectorAll("[data-clear]").forEach((button) => {
    const input = document.getElementById(button.dataset.clear);
    if (!input) return;
    const sync = () => { button.hidden = !input.value; };
    input.addEventListener("input", sync);
    button.addEventListener("click", () => { input.value = ""; sync(); input.focus(); });
    sync();
  });
})();
