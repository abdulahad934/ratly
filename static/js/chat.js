/* Messages, for the customer's page and the dashboard: one polling loop brings new, edited and deleted messages, read
   receipts and unread counts; the composer sends without leaving the page; each message has a Copy / Edit / Delete menu;
   a photo opens over the page.
   Updates never touch the composer or an open editor, and they leave a reader who scrolled up where they were. */
(() => {
  "use strict";
  const $ = (s, el = document) => el.querySelector(s), $$ = (s, el = document) => [...el.querySelectorAll(s)];
  const visible = () => document.visibilityState === "visible";
  const headers = { "X-Requested-With": "fetch" };
  const parse = (html) => { const t = document.createElement("template"); t.innerHTML = html; return t.content; };

  /* ---------- Conversation list, unread numbers ---------- */
  const list = $("[data-live-list]");
  const shown = new Map();
  function swap(box, html) {
    if (!box || shown.get(box) === html) return;
    const focus = box.contains(document.activeElement) && document.activeElement.getAttribute("href"), top = box.scrollTop;
    box.innerHTML = html;
    shown.set(box, html);
    box.scrollTop = top;
    if (focus) $$("a", box).find((a) => a.getAttribute("href") === focus)?.focus({ preventScroll: true });
  }
  function showWaiting(part) {  // the number on Messages in the dashboard menu
    const link = $(`.side__nav a[href="${part.dataset.href}"]`), n = Number(part.textContent);
    if (!link) return;
    let badge = $(".side__badge", link.parentElement);  // it sits beside the link
    if (!n) { badge?.remove(); return; }
    if (!badge) { badge = document.createElement("b"); badge.className = "side__badge"; link.after(badge); }
    badge.innerHTML = `${n}<span class="sr-only"> waiting</span>`;
    badge.title = n + " waiting";
  }
  let listRequest = 0;
  async function refreshList() {
    if (!list || !visible()) return;
    const mine = ++listRequest;
    try {
      const r = await fetch(list.dataset.liveList, { headers });
      if (!r.ok || r.redirected) return;
      const html = await r.text();
      if (mine !== listRequest) return;  // a newer answer is on its way
      const parts = $$("[data-live]", parse(html));
      if (!parts.length) swap(list, html);
      parts.forEach((p) => { if (p.dataset.live === "waiting") showWaiting(p); else swap($(`[data-live="${p.dataset.live}"]`), p.innerHTML); });
    } catch { /* offline for a moment: try again next time */ }
  }
  if (list) setInterval(refreshList, 8000);

  const chat = $("[data-chat]");
  document.addEventListener("visibilitychange", () => { if (visible()) { refreshList(); if (chat) poll(); } });
  if (!chat) return;
  chat.classList.add("is-live");

  /* ---------- Applying updates ---------- */
  const jump = $("[data-chat-jump]"), toast = $("[data-chat-toast]"), viewer = $("[data-chat-viewer]");
  let editing = null, menu = null, busy = false, toastTimer = 0, touched = false;
  const item = (id) => $(`li[data-message="${id}"]`, chat);
  const atBottom = () => chat.scrollHeight - chat.scrollTop - chat.clientHeight < 80;
  const toBottom = () => { chat.scrollTop = chat.scrollHeight; jump.hidden = true; };
  const say = (text) => {
    toast.textContent = text;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { toast.textContent = ""; }, 2500);
  };

  function replace(li, next) {
    const focus = li.contains(document.activeElement);
    if (menu?.li === li) closeMenu(false);
    li.replaceWith(next);
    if (focus) ($("[data-dots]", next) || next).focus({ preventScroll: true });
  }
  function apply(data, { sent = false } = {}) {
    const stay = !sent && (viewer.open || !atBottom()), edge = chat.getBoundingClientRect().top;
    const anchor = stay && $$(":scope > li", chat).find((li) => li.getBoundingClientRect().bottom > edge);
    const anchorId = anchor && anchor.dataset.message, before = anchor && anchor.getBoundingClientRect().top;
    data.changed.forEach(({ id, html }) => {
      const li = item(id), next = $("li", parse(html));
      if (!li || !next || Number(next.dataset.revision) <= Number(li.dataset.revision)) return;  // an answer that came late
      if (editing?.li === li) {
        if (!next.classList.contains("is-deleted")) { editing.next = next; return; }  // shown when the editor closes
        editing = null;
        say("This message was deleted.");
      }
      if (viewer.open && viewer.dataset.message === id + "" && next.classList.contains("is-deleted")) {
        viewer.close();
        say("This message was deleted.");
      }
      replace(li, next);
    });
    const added = $$("li", parse(data.html)).filter((li) => !item(li.dataset.message));
    chat.append(...added);
    if (!stay) added.forEach((li) => $$("img", li).forEach((img) => img.addEventListener("load", () => {  // it pushed the text down
      if (!viewer.open && chat.scrollHeight - chat.scrollTop - chat.clientHeight < 80 + img.offsetHeight) toBottom();
    }, { once: true })));
    chat.dataset.last = Math.max(Number(chat.dataset.last), data.last);
    chat.dataset.revision = Math.max(Number(chat.dataset.revision), data.revision);
    const upto = data.read_upto[0];
    if (upto) $$("li.is-mine [data-receipt]", chat).forEach((el) => {
      if (Number(el.closest("li").dataset.message) <= upto) el.textContent = "Read";
    });
    const status = $("[data-thread-status]");
    if (status && status.textContent !== data.status_label) status.textContent = data.status_label;
    document.dispatchEvent(new CustomEvent("unread:change", { detail: data.unread }));
    if (!stay) { if ((added.length || data.changed.length) && !editing) toBottom(); return; }
    const kept = item(anchorId);
    if (kept) chat.scrollTop += kept.getBoundingClientRect().top - before;
    if (added.length) jump.hidden = false;
  }
  async function poll() {
    if (busy || !visible()) return;
    busy = true;
    try {
      const url = new URL(chat.dataset.updates, location.href);
      url.searchParams.set("after", chat.dataset.last);
      url.searchParams.set("since", chat.dataset.revision);
      const r = await fetch(url, { headers });
      if (r.ok && (r.headers.get("Content-Type") || "").includes("json")) {
        const data = await r.json();
        apply(data);
        if (data.html.trim() || data.changed.length) refreshList();
      }
    } catch { /* offline for a moment: try again next time */ }
    busy = false;
  }
  async function post(url, body) {
    body.set("after", chat.dataset.last);
    body.set("since", chat.dataset.revision);
    if (!body.has("csrfmiddlewaretoken")) body.set("csrfmiddlewaretoken", $("[data-composer] [name=csrfmiddlewaretoken]").value);
    let r;
    try {
      r = await fetch(url, { method: "POST", body, headers });
      if ((r.headers.get("Content-Type") || "").includes("json")) return await r.json();
    } catch { return { ok: false, message: "No internet connection. Please try again." }; }
    if (r.status === 429) return { ok: false, message: "Too many messages in a short time. Please wait a little and try again." };
    if (r.status === 403 || r.redirected) return { ok: false, message: "You are not allowed to do this, or you were signed out. Please reload the page." };
    return { ok: false, message: "Something went wrong. Please try again." };
  }
  chat.addEventListener("scroll", () => { if (atBottom()) jump.hidden = true; closeMenu(false); }, { passive: true });
  jump.addEventListener("click", () => { toBottom(); chat.focus({ preventScroll: true }); });
  toBottom();
  // Photos load later and push the text down: stay at the newest message until the reader scrolls.
  $$("img", chat).forEach((img) => img.addEventListener("load", () => { if (!touched) toBottom(); }, { once: true }));
  ["wheel", "touchmove", "keydown", "pointerdown"].forEach((type) => chat.addEventListener(type, () => { touched = true; }, { passive: true }));
  setInterval(poll, 4000);

  /* ---------- Writing ---------- */
  const grow = (area) => { area.style.height = "auto"; area.style.height = Math.min(area.scrollHeight + 2, 190) + "px"; };
  const sendOnKeys = (area, send) => area.addEventListener("keydown", (e) => {
    // Never while a Bangla (or other) keyboard is still composing a letter
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey) && !e.isComposing) { e.preventDefault(); send(); }
  });
  const form = $("[data-composer]");
  if (form) {
    const area = $("textarea[name=body]", form), file = $("[data-file]", form), chip = $("[data-file-chip]", form);
    const error = $("[data-composer-error]", form), button = $(".chat-send", form);
    const showFile = () => { chip.hidden = !file.files[0]; $("span", chip).textContent = file.files[0]?.name || ""; error.textContent = ""; };
    area.addEventListener("input", () => { grow(area); error.textContent = ""; });
    file.addEventListener("change", showFile);
    $("[data-file-clear]", form).addEventListener("click", () => { file.value = ""; showFile(); area.focus(); });
    sendOnKeys(area, () => form.requestSubmit());
    grow(area);
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (button.getAttribute("aria-busy")) return;
      const text = area.value, picked = file.files[0];
      error.textContent = "";
      if (!text.trim() && !picked) { error.textContent = "Write a message or attach a file."; area.focus(); return; }
      button.setAttribute("aria-busy", "true");
      const result = await post(form.action, new FormData(form));
      button.removeAttribute("aria-busy");
      if (!result.ok) { error.textContent = result.message; return; }  // the text stays in the box
      if (area.value.startsWith(text)) area.value = area.value.slice(text.length).trimStart();  // keep what was typed meanwhile
      if (file.files[0] === picked) { file.value = ""; showFile(); }
      grow(area);
      apply(result, { sent: true });
      refreshList();
    });
  }

  /* ---------- Copy, edit, delete ---------- */
  function closeMenu(focus = true) {
    if (!menu) return;
    const { el, button } = menu;
    menu = null;
    el.remove();
    button.setAttribute("aria-expanded", "false");
    if (focus) button.focus({ preventScroll: true });
  }
  function openMenu(button) {
    const li = button.closest("li"), el = $("[data-chat-menu]").content.firstElementChild.cloneNode(true);
    if (!("body" in li.dataset)) $("[data-do=copy]", el).remove();
    if (!li.dataset.edit) $("[data-do=edit]", el).remove();
    if (!li.dataset.delete) $("[data-do=delete]", el).remove();
    document.body.append(el);
    const b = button.getBoundingClientRect(), m = el.getBoundingClientRect();
    const x = li.classList.contains("is-mine") ? b.right - m.width : b.left;
    el.style.left = Math.max(8, Math.min(x, innerWidth - m.width - 8)) + "px";
    el.style.top = Math.max(8, b.bottom + m.height + 6 > innerHeight ? b.top - m.height - 4 : b.bottom + 4) + "px";
    button.setAttribute("aria-expanded", "true");
    menu = { el, button, li };
    $("button", el).focus({ preventScroll: true });
    el.addEventListener("keydown", (e) => {
      const all = $$("button", el), i = all.indexOf(document.activeElement);
      const to = { ArrowDown: (i + 1) % all.length, ArrowUp: (i - 1 + all.length) % all.length, Home: 0, End: all.length - 1 }[e.key];
      if (to !== undefined) { e.preventDefault(); all[to].focus(); }
      if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); closeMenu(); }
      if (e.key === "Tab") closeMenu();
    });
    el.addEventListener("click", (e) => {
      const what = e.target.closest("[data-do]")?.dataset.do;
      if (!what) return;
      closeMenu();
      if (what === "copy") copy(li);
      if (what === "edit") edit(li);
      if (what === "delete") ask(li);
    });
  }
  async function copy(li) {
    const text = li.dataset.body, back = document.activeElement;
    try { await navigator.clipboard.writeText(text); } catch {  // plain http on another device has no clipboard access
      const area = document.createElement("textarea");
      area.value = text;
      area.style.cssText = "position:fixed;opacity:0";
      document.body.append(area);
      area.select();
      const ok = document.execCommand("copy");
      area.remove();
      back?.focus({ preventScroll: true });
      if (!ok) { say("Could not copy. Please select the text instead."); return; }
    }
    say("Copied");
  }
  function stopEditing() {
    if (!editing) return;
    const { li, el, next } = editing;
    editing = null;
    el.remove();
    li.classList.remove("is-editing");
    if (next) li.replaceWith(next);
    $("[data-dots]", next || li)?.focus({ preventScroll: true });
  }
  function edit(li) {
    stopEditing();
    const el = $("[data-chat-editor]").content.firstElementChild.cloneNode(true);
    const area = $("textarea", el), error = $(".chat-error", el), save = $("[data-save]", el);
    area.value = li.dataset.body || "";
    li.append(el);
    li.classList.add("is-editing");
    editing = { li, el, next: null };
    grow(area);
    area.focus();
    el.scrollIntoView({ block: "nearest" });
    area.addEventListener("input", () => { grow(area); error.textContent = ""; });
    area.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && !e.isComposing) { e.preventDefault(); e.stopPropagation(); stopEditing(); }
    });
    sendOnKeys(area, () => el.requestSubmit());
    $("[data-cancel]", el).addEventListener("click", stopEditing);
    el.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (save.getAttribute("aria-busy")) return;
      save.setAttribute("aria-busy", "true");
      const body = new FormData();
      body.set("body", area.value);
      const result = await post(li.dataset.edit, body);
      save.removeAttribute("aria-busy");
      if (!result.ok && !result.gone) { error.textContent = result.message; return; }  // the editor stays open
      if (editing?.el === el) stopEditing();
      apply(result);
      refreshList();
      if (result.gone) say(result.message);
    });
  }
  const dialog = $("[data-chat-delete]");
  let deleting = null;
  function ask(li) {
    deleting = li.dataset.message;
    $(".chat-error", dialog).textContent = "";
    dialog.showModal();
    $("[data-cancel]", dialog).focus();
  }
  $("[data-cancel]", dialog).addEventListener("click", () => dialog.close());
  dialog.addEventListener("close", () => { const li = item(deleting); if (li) ($("[data-dots]", li) || li).focus({ preventScroll: true }); });
  $("[data-confirm]", dialog).addEventListener("click", async (e) => {
    const button = e.currentTarget, li = item(deleting);
    if (button.getAttribute("aria-busy")) return;
    if (!li?.dataset.delete) { dialog.close(); return; }  // already gone
    button.setAttribute("aria-busy", "true");
    const result = await post(li.dataset.delete, new FormData());
    button.removeAttribute("aria-busy");
    if (!result.ok) { $(".chat-error", dialog).textContent = result.message; return; }
    apply(result);
    refreshList();
    dialog.close();
  });
  /* ---------- Photo viewer ---------- */
  const photo = $("[data-photo]", viewer), note = $("[data-note]", viewer);
  chat.addEventListener("click", (e) => {  // on the list, so photos that arrive later open too
    const link = e.target.closest("[data-chat-photo]");
    if (!link || e.button || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;  // those still open a tab
    e.preventDefault();
    closeMenu(false);
    touched = true;
    viewer.dataset.message = link.closest("li").dataset.message;
    viewer.classList.add("is-waiting");
    note.textContent = "Loading photo…";
    photo.alt = $("img", link).alt;
    photo.src = link.href;
    viewer.showModal();
  });
  photo.addEventListener("load", () => { viewer.classList.remove("is-waiting"); note.textContent = ""; });
  photo.addEventListener("error", () => { if (viewer.open) note.textContent = "This photo could not be opened. Please close it and try again."; });
  viewer.addEventListener("click", (e) => { if (e.target !== photo) viewer.close(); });  // the × or the dark area
  // The page behind keeps its place: no wheel or key scrolling through the popup (Ctrl + wheel still zooms)
  viewer.addEventListener("wheel", (e) => { if (!e.ctrlKey) e.preventDefault(); }, { passive: false });
  viewer.addEventListener("keydown", (e) => { if (["ArrowUp", "ArrowDown", "PageUp", "PageDown", "Home", "End"].includes(e.key)) e.preventDefault(); });
  viewer.addEventListener("close", () => {
    photo.removeAttribute("src");
    const li = item(viewer.dataset.message);
    if (li) ($("[data-chat-photo]", li) || li).focus({ preventScroll: true });
  });

  document.addEventListener("click", (e) => {
    const button = e.target.closest("[data-dots]");
    if (button && menu?.button === button) { closeMenu(); return; }
    if (menu && !menu.el.contains(e.target)) closeMenu(false);
    if (button) openMenu(button);
  });
  addEventListener("resize", () => closeMenu(false));
})();
