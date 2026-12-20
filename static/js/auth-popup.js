/* The Log In / Sign Up popup. Links marked data-auth-open open it (they stay normal links without JavaScript), and
   shop.js opens it with an "auth:open" event after a guest's item was saved. All checks happen on the server. */
(() => {
  "use strict";
  const pop = document.getElementById("auth-popup");
  if (!pop || !pop.showModal) return;
  const $ = (s, root = pop) => root.querySelector(s), $$ = (s, root = pop) => [...root.querySelectorAll(s)];
  const here = () => location.pathname + location.search;
  const WRONG = "Something went wrong. Please refresh the page and try again.";
  const TOO_MANY = "Too many attempts. Please try again later.";
  let sentFrom = "signup", timer = 0;

  const say = (form, text = "") => {
    $("[data-auth-error]", form).textContent = text;
    $$("input[aria-describedby]", form).forEach((i) => { if (!text) i.removeAttribute("aria-invalid"); });
  };
  const notice = (text = "") => { $("[data-auth-notice]").textContent = text; };
  function focusIn(panel) {
    // A phone keeps its keyboard closed until a field is tapped; the title still tells a screen reader where it is.
    const field = $$("input:not([type=hidden]):not(:disabled)", panel).find((i) => i.offsetParent && !(i.name === "username" && i.value));
    (matchMedia("(hover: hover)").matches && field ? field : $("h2", panel)).focus();
  }
  function show(name, focus = true) {
    $$("[data-auth-panel]").forEach((p) => { p.hidden = p.dataset.authPanel !== name; });
    pop.setAttribute("aria-labelledby", "auth-title-" + name);
    pop.scrollTop = 0;
    if (focus) focusIn($(`[data-auth-panel="${name}"]`));
  }
  function way(name, focus = true) {
    $$("[data-auth-way]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.authWay === name)));
    $("[data-auth-email]").hidden = name !== "email";
    $('[data-auth-phone="login"]').hidden = name !== "phone";
    if (focus) focusIn($('[data-auth-panel="login"]'));
  }
  function open({ panel = "login", next = "", saved = false } = {}) {
    const target = next || here();
    $$('input[name="next"]').forEach((i) => { i.value = target; });
    $$('input[name="popup_back"]').forEach((i) => { i.value = here(); });
    $("[data-auth-email-signup]").href = $("[data-auth-email-signup]").pathname + "?next=" + encodeURIComponent(target);
    $("[data-auth-saved]").hidden = !saved;
    document.querySelectorAll("dialog[open]").forEach((d) => { if (d !== pop) d.close(); });
    show(panel, false);
    if (!pop.open) pop.showModal();
    focusIn($(`[data-auth-panel="${panel}"]`));
    // An old page (Back button, another tab) may not know that this customer is already signed in.
    fetch(pop.dataset.session, { headers: { "X-Requested-With": "fetch" } }).then((r) => r.json())
      .then((r) => { if (r.signed_in && pop.open) go(target); }).catch(() => {});
  }
  const go = (url) => { if (new URL(url, location.href).href === location.href) location.reload(); else location.assign(url); };

  async function post(form) {
    const response = await fetch(form.action, { method: "POST", body: new FormData(form), headers: { "X-Requested-With": "fetch" } });
    if ((response.headers.get("Content-Type") || "").includes("json")) return response.json();
    return { ok: false, message: response.status === 429 ? TOO_MANY : WRONG };
  }
  async function submit(form, done) {
    if (form.dataset.busy) return;
    const button = $(".auth-pop__main", form);
    form.dataset.busy = "1"; button.setAttribute("aria-busy", "true");
    say(form); notice();
    let result;
    try { result = await post(form); } catch { result = { ok: false, message: "No internet connection. Please try again." }; }
    if (result.redirect) { go(result.redirect); return; }  // the button stays busy while the page changes
    delete form.dataset.busy; button.removeAttribute("aria-busy");
    if (!result.ok) {
      say(form, result.message);
      const field = result.field && form.elements[result.field];
      if (field) { field.setAttribute("aria-invalid", "true"); field.focus(); }
    }
    done(result);
  }
  function wait(seconds) {
    const button = $("[data-auth-resend]");
    clearInterval(timer);
    const until = Date.now() + seconds * 1000;
    const tick = () => {
      const left = Math.ceil((until - Date.now()) / 1000);
      button.disabled = left > 0;
      button.textContent = left > 0 ? `Resend code (in ${left}s)` : "Resend code";
      if (left <= 0) clearInterval(timer);
    };
    tick(); timer = setInterval(tick, 500);
  }
  function codeSent(result) {
    if (!result.ok) return;
    const form = $("[data-auth-code]");
    form.elements.code.value = ""; say(form);
    $("[data-auth-number]").textContent = result.phone;
    wait(result.wait);
    show("code");
  }

  $("[data-auth-email]").addEventListener("submit", (e) => { e.preventDefault(); submit(e.target, () => {}); });
  $$("[data-auth-phone]").forEach((form) => form.addEventListener("submit", (e) => {
    e.preventDefault(); sentFrom = form.dataset.authPhone; submit(form, codeSent);
  }));
  $("[data-auth-code]").addEventListener("submit", (e) => {
    e.preventDefault();
    submit(e.target, (result) => {
      if (result.signup) {  // the number is proven but new: accept the terms, then no second SMS is needed
        const form = $('[data-auth-phone="signup"]');
        form.elements.phone.value = $(`[data-auth-phone="${sentFrom}"]`).elements.phone.value;
        show("signup", false); notice(result.message); form.elements.consent.focus();
      }
      if (result.resend) wait(0);
    });
  });
  $("[data-auth-resend]").addEventListener("click", async () => {
    const form = $(`[data-auth-phone="${sentFrom}"]`), box = $("[data-auth-code]");
    $("[data-auth-resend]").disabled = true; say(box);
    let result;
    try { result = await post(form); } catch { result = { ok: false, message: WRONG }; }
    if (result.redirect) return go(result.redirect);
    if (result.ok) codeSent(result); else { say(box, result.message); wait(result.wait || 0); }
  });
  $("[data-auth-change]").addEventListener("click", () => { show(sentFrom, false); if (sentFrom === "login") way("phone", false); focusIn($(`[data-auth-panel="${sentFrom}"]`)); });
  $$("[data-auth-show]").forEach((b) => b.addEventListener("click", () => { notice(); show(b.dataset.authShow); }));
  $$("[data-auth-way]").forEach((b) => b.addEventListener("click", () => way(b.dataset.authWay)));
  $("[data-auth-eye]").addEventListener("click", (e) => {
    const button = e.currentTarget, input = $("#auth-password"), reveal = input.type === "password";
    input.type = reveal ? "text" : "password";
    button.setAttribute("aria-pressed", String(reveal));
    button.setAttribute("aria-label", reveal ? "Hide password" : "Show password");
  });
  pop.addEventListener("input", (e) => { const form = e.target.form; if (form && $("[data-auth-error]", form)) say(form); });
  pop.addEventListener("close", () => { notice(); $("#auth-password").value = ""; });

  document.addEventListener("click", (e) => {
    const link = e.target.closest("[data-auth-open]");
    if (!link || e.ctrlKey || e.metaKey || e.shiftKey) return;
    e.preventDefault();
    open({ panel: link.dataset.authOpen, next: new URL(link.href).searchParams.get("next") || link.dataset.authNext || "" });
  });
  document.addEventListener("auth:open", (e) => open(e.detail));
  if ("openNow" in pop.dataset) open({ next: pop.dataset.next, saved: pop.dataset.next === "/cart/" });
})();
