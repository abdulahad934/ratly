(() => {
  "use strict";
  const $ = (s, root = document) => root.querySelector(s);
  const $$ = (s, root = document) => [...root.querySelectorAll(s)];

  /* ---------- Messages ---------- */
  function toast(text, isError = false) {
    if (!text) return;
    const item = document.createElement("div");
    item.className = "message" + (isError ? " error" : "");
    item.textContent = text;
    // An open dialog covers the page, so show the message inside it.
    const open = $("dialog[open]");
    let box = open ? $(".messages", open) : $("body > .messages");
    if (!box) {
      box = document.createElement("div");
      box.className = "messages";
      box.setAttribute("role", "status");
      (open || document.body).append(box);
    }
    box.append(item);
    setTimeout(() => item.remove(), 5000);
  }
  $$(".message").forEach((m) => m.classList.contains("error") || setTimeout(() => m.remove(), 7000));

  /* ---------- Dialogs ---------- */
  const bag = $("#bag"), quick = $("#quick-view");
  $$("dialog").forEach((d) => d.addEventListener("click", (e) => { if (e.target === d) d.close(); }));
  function closeDialogs() { $$("dialog[open]").forEach((d) => d.close()); }

  async function openBag(html) {
    const body = $("[data-bag-body]");
    if (!html) {
      const response = await fetch(body.dataset.url, { headers: { "X-Requested-With": "fetch" } });
      if (!response.ok) { location.href = body.dataset.page; return; }
      html = await response.text();
    }
    body.innerHTML = html;
    if (!bag.open) { closeDialogs(); bag.showModal(); }
  }

  async function post(form, submitter) {
    const data = new FormData(form);
    if (submitter && submitter.name) data.set(submitter.name, submitter.value);
    const response = await fetch(form.action, { method: "POST", body: data, headers: { "X-Requested-With": "fetch" } });
    if (!response.ok) throw new Error("Request failed");
    return response.json();
  }

  function setCount(name, n) {
    $$(`[data-count="${name}"]`).forEach((c) => { c.textContent = n; c.hidden = !n; });
  }

  document.addEventListener("click", async (e) => {
    const el = e.target.closest("button, a");
    if (!el) return;
    if (el.matches("[data-close]")) el.closest("dialog").close();
    else if (el.matches("[data-open]")) { e.preventDefault(); closeDialogs(); $(el.dataset.open).showModal(); }
    else if (el.matches("[data-open-bag]") && !$("[data-cart-page]")) {
      e.preventDefault();
      openBag().catch(() => { location.href = el.href; });
    } else if (el.matches("[data-quick]")) {
      e.preventDefault();
      try {
        const response = await fetch(el.dataset.quick);
        if (!response.ok) throw new Error();
        $("[data-quick-body]").innerHTML = await response.text();
        $$("form[data-buy]", quick).forEach(setupOptions);
        quick.showModal();
      } catch { location.href = el.dataset.href; }
    } else if (el.matches("[data-step]")) {
      const input = $("input", el.parentElement);
      const next = Math.min(Number(input.max), Math.max(Number(input.min), Number(input.value) + Number(el.dataset.step)));
      if (next !== Number(input.value)) {
        input.value = next;
        input.dispatchEvent(new Event("change", { bubbles: true }));
      }
    } else if (el.matches("[data-photo]")) {
      const main = $("[data-main-photo]");
      main.src = el.dataset.photo;
      main.alt = $("img", el).alt;
      $$("[data-photo]").forEach((b) => b.setAttribute("aria-pressed", b === el));
    }
  });

  /* ---------- Bag and wishlist forms ---------- */
  document.addEventListener("submit", async (e) => {
    const form = e.target;
    if (form.dataset.confirm && !confirm(form.dataset.confirm)) { e.preventDefault(); return; }
    if (!form.matches("[data-cart], [data-wish]")) return;
    e.preventDefault();
    if (form.matches("[data-buy]") && !form.elements.variant.value) {
      toast("Please choose a size first.", true);
      return;
    }
    if (form.dataset.busy) return;
    form.dataset.busy = "1";
    try {
      const result = await post(form, e.submitter);
      if (form.matches("[data-wish]")) {
        $$(`[data-wish="${form.dataset.wish}"] button`).forEach((b) => b.setAttribute("aria-pressed", result.saved));
        setCount("wishlist", result.count);
        if ($("[data-wishlist-page]") && !result.saved) {
          form.closest(".card").remove();
          if (!$("[data-wishlist-page] .card")) location.reload();
        }
        toast(result.message);
        return;
      }
      setCount("cart", result.count);
      if (result.ok && form.dataset.cart === "add") {
        // Lets a section animate first (the clothes rail flies the garment into the bag).
        const added = new CustomEvent("shop:added", { bubbles: true, detail: { waits: [] } });
        form.dispatchEvent(added);
        await Promise.allSettled(added.detail.waits);
      }
      const page = $("[data-cart-page]");
      if (page) page.innerHTML = result.page;
      else if (form.dataset.cart === "checkout") { location.reload(); return; }
      else if (result.ok || bag.open) await openBag(result.drawer);
      if (!result.ok || form.dataset.cart !== "add") toast(result.message, !result.ok);
    } catch {
      toast("Something went wrong. Please refresh the page and try again.", true);
    } finally {
      delete form.dataset.busy;
    }
  });
  document.addEventListener("change", (e) => {
    if (e.target.matches("[data-line-qty]")) e.target.form.requestSubmit();
    if (e.target.matches("[data-auto-submit]")) e.target.form.submit();
  });

  /* ---------- Size and colour selection ---------- */
  // Content loaded later (the clothes rail's opened piece) asks for its size and colour pickers here.
  document.addEventListener("shop:setup", (e) => $$("form[data-buy]", e.target).forEach(setupOptions));
  function setupOptions(form) {
    const variants = JSON.parse(form.dataset.variants);
    const note = $("[data-stock-note]", form), button = $("[data-add]", form);
    const picked = (name) => { const r = $(`input[name="${name}"]:checked`, form); return r ? Number(r.value) : null; };
    const has = (name) => Boolean($(`input[name="${name}"]`, form));
    function refresh() {
      const color = picked("pick_color");
      $$('input[name="pick_size"]', form).forEach((r) => {
        r.disabled = !variants.some((v) => v.size === Number(r.value) && (color === null || v.color === color) && v.stock > 0);
        if (r.disabled) r.checked = false;
      });
      const size = picked("pick_size");
      const complete = (!has("pick_color") || color !== null) && (!has("pick_size") || size !== null);
      const match = complete && variants.find((v) => v.size === size && v.color === color);
      const sold = complete && (!match || match.stock < 1);
      form.elements.variant.value = match && match.stock > 0 ? match.id : "";
      form.elements.quantity.max = match ? Math.max(1, Math.min(10, match.stock)) : 10;
      if (Number(form.elements.quantity.value) > Number(form.elements.quantity.max)) form.elements.quantity.value = form.elements.quantity.max;
      button.disabled = Boolean(sold);
      button.textContent = sold ? "Out of stock" : "Add to bag";
      note.textContent = match && match.stock > 0 && match.stock <= 5 ? `Only ${match.stock} left in this option` : "";
    }
    form.addEventListener("change", refresh);
    refresh();
  }
  $$("form[data-buy]").forEach(setupOptions);

  /* ---------- Homepage ---------- */
  const tabs = $$("[data-tab]");
  function showTab(name) {
    let shown = 0;
    $$("[data-tabbed] .card").forEach((c) => {
      c.hidden = (name && c.dataset.category !== name) || shown >= 12;
      if (!c.hidden) shown++;
    });
    tabs.forEach((t) => t.setAttribute("aria-pressed", t.dataset.tab === name));
    const rail = $("[data-tabbed]");
    rail.scrollLeft = 0;
    rail.dispatchEvent(new Event("scroll"));
  }
  tabs.forEach((t) => t.addEventListener("click", () => showTab(t.dataset.tab)));

  /* ---------- Hero slideshow: wipe between slides; the progress bar sets the pace ---------- */
  const hero = $("[data-hero]");
  const slides = hero ? $$(".slide", hero) : [];
  if (slides.length > 1) {
    const calm = matchMedia("(prefers-reduced-motion: reduce)");
    const progress = $("[data-hero-progress]", hero), index = $("[data-hero-index]", hero), pause = $("[data-pause]", hero);
    let current = 0, leaveTimer = null, playing = false;
    $("[data-hero-bar]", hero).hidden = false;
    // The other photos load only after the page itself has finished loading.
    const wake = () => slides.forEach((s) => s.classList.add("is-ready"));
    if (document.readyState === "complete") wake(); else window.addEventListener("load", wake, { once: true });
    const restart = () => { progress.style.animation = "none"; void progress.offsetWidth; progress.style.animation = ""; };
    const go = (step) => {
      const next = (current + step + slides.length) % slides.length;
      if (next === current) return;
      wake();
      clearTimeout(leaveTimer);
      slides.forEach((s) => s.classList.remove("is-leaving"));
      hero.dataset.dir = step < 0 ? "-1" : "1";
      void slides[next].offsetWidth; // start the wipe from the correct side
      const old = slides[current];
      old.classList.replace("is-active", "is-leaving");
      old.setAttribute("aria-hidden", "true");
      old.inert = true;
      slides[next].classList.add("is-active");
      slides[next].removeAttribute("aria-hidden");
      slides[next].inert = false;
      current = next;
      index.textContent = String(next + 1).padStart(2, "0");
      leaveTimer = setTimeout(() => old.classList.remove("is-leaving"), 1300);
      restart();
    };
    const play = (on, first = false) => {
      playing = on;
      hero.classList.toggle("is-playing", on);
      pause.setAttribute("aria-pressed", String(!on));
      pause.setAttribute("aria-label", on ? "Pause slideshow" : "Play slideshow");
      if (!first) restart();
    };
    progress.addEventListener("animationend", () => { if (playing) go(1); });
    $$("[data-slide]", hero).forEach((b) => b.addEventListener("click", () => go(Number(b.dataset.slide))));
    pause.addEventListener("click", () => play(!playing));
    // Swipe on touch screens
    let touchX = null;
    hero.addEventListener("touchstart", (e) => { touchX = e.touches[0].clientX; }, { passive: true });
    hero.addEventListener("touchend", (e) => {
      if (touchX === null) return;
      const dx = e.changedTouches[0].clientX - touchX;
      touchX = null;
      if (Math.abs(dx) > 50) go(dx < 0 ? 1 : -1);
    }, { passive: true });
    // No movement while the slideshow is off screen
    if ("IntersectionObserver" in window) {
      new IntersectionObserver(([entry]) => hero.classList.toggle("is-offscreen", !entry.isIntersecting)).observe(hero);
    }
    pause.hidden = calm.matches;
    play(!calm.matches, true);
  }

  /* ---------- Sideways rows: drag with the mouse (touch screens scroll natively) ---------- */
  $$(".rail").forEach((rail) => {
    let id = null, startX = 0, startLeft = 0, moved = false;
    rail.addEventListener("pointerdown", (e) => {
      if (e.pointerType !== "mouse" || e.button !== 0) return;
      id = e.pointerId; startX = e.clientX; startLeft = rail.scrollLeft; moved = false;
    });
    rail.addEventListener("pointermove", (e) => {
      if (e.pointerId !== id) return;
      const dx = e.clientX - startX;
      if (!moved && Math.abs(dx) > 6) { moved = true; rail.classList.add("is-dragging"); rail.setPointerCapture(id); }
      if (moved) rail.scrollLeft = startLeft - dx;
    });
    const end = (e) => { if (e.pointerId === id) { id = null; rail.classList.remove("is-dragging"); } };
    rail.addEventListener("pointerup", end);
    rail.addEventListener("pointercancel", end);
    // A drag is not a click on the card underneath.
    rail.addEventListener("click", (e) => { if (moved) { e.preventDefault(); e.stopPropagation(); moved = false; } }, true);
    rail.addEventListener("dragstart", (e) => e.preventDefault());
  });

  /* ---------- Sideways rows ---------- */
  $$("[data-rail]").forEach((box) => {
    const rail = $(".rail", box), buttons = $$("[data-scroll]", box);
    const update = () => {
      buttons[0].disabled = rail.scrollLeft < 8;
      buttons[1].disabled = rail.scrollLeft + rail.clientWidth > rail.scrollWidth - 8;
    };
    const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
    buttons.forEach((b) => b.addEventListener("click", () =>
      rail.scrollBy({ left: Number(b.dataset.scroll) * rail.clientWidth * 0.8, behavior: calm ? "auto" : "smooth" })));
    rail.addEventListener("scroll", update, { passive: true });
    window.addEventListener("resize", update);
    requestAnimationFrame(update);
  });

  /* ---------- Announcements: moving line with a pause button ---------- */
  const news = $("[data-news]");
  if (news) {
    const track = $(".marquee__track", news), toggle = $("[data-marquee-toggle]", news);
    const calmMotion = matchMedia("(prefers-reduced-motion: reduce)");
    // About 60 pixels a second, whatever the length of the text.
    const pace = () => news.style.setProperty("--marquee-time", Math.max(16, track.scrollWidth / 60) + "s");
    const sync = () => { toggle.hidden = calmMotion.matches; };
    toggle.addEventListener("click", () => {
      const paused = news.classList.toggle("is-paused");
      toggle.setAttribute("aria-pressed", String(paused));
      toggle.setAttribute("aria-label", paused ? "Play announcements" : "Pause announcements");
    });
    // Keyboard users: pause while focus is inside the bar.
    news.addEventListener("focusin", () => news.classList.add("is-focused"));
    news.addEventListener("focusout", () => news.classList.remove("is-focused"));
    calmMotion.addEventListener("change", sync);
    sync();
    requestAnimationFrame(pace);
    document.fonts && document.fonts.ready.then(() => requestAnimationFrame(pace));
  }

  /* ---------- Header: slimmer with a shadow once scrolled; on phones it hides while scrolling down ---------- */
  const header = $(".header");
  if (header) {
    const phone = matchMedia("(max-width: 860px)");
    let lastY = window.scrollY, ticking = false, start = 0;
    // Where the header starts to stick: just below the announcement bar (and the preview notice).
    const measure = () => { const bar = $(".topbar"); start = bar ? bar.getBoundingClientRect().bottom + window.scrollY : 0; };
    const update = () => {
      ticking = false;
      const y = window.scrollY;
      header.classList.toggle("is-stuck", y > start);
      const down = y > lastY + 4, up = y < lastY - 4;
      if (phone.matches && down && y > start + 160 && !header.contains(document.activeElement)) header.classList.add("is-hidden");
      else if (up || y <= start || !phone.matches) header.classList.remove("is-hidden");
      if (down || up) lastY = y;
    };
    window.addEventListener("scroll", () => { if (!ticking) { ticking = true; requestAnimationFrame(update); } }, { passive: true });
    header.addEventListener("focusin", () => header.classList.remove("is-hidden"));
    window.addEventListener("resize", () => { measure(); update(); }, { passive: true });
    requestAnimationFrame(() => { measure(); update(); });
  }

  /* ---------- Mega menu: Escape closes it ---------- */
  const nav = $("[data-nav]");
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") nav.classList.add("is-closed"); });
  nav.addEventListener("mouseleave", () => nav.classList.remove("is-closed"));
  nav.addEventListener("focusout", (e) => { if (!nav.contains(e.relatedTarget)) nav.classList.remove("is-closed"); });

  /* ---------- Search suggestions ---------- */
  const finder = $("[data-finder]"), list = $("[data-suggest]");
  const box = $("input[name=q]", finder), dept = $("select", finder);
  let wait, latest = 0;
  function look() {
    clearTimeout(wait);
    const term = box.value.trim(), ticket = ++latest;
    if (term.length < 2) { list.hidden = true; return; }
    wait = setTimeout(async () => {
      try {
        const response = await fetch(`${finder.dataset.finder}?${new URLSearchParams({ q: term, cat: dept.value })}`);
        const html = response.ok ? await response.text() : "";
        if (ticket !== latest) return;
        list.innerHTML = html;
        list.hidden = !html || !finder.contains(document.activeElement);
      } catch { list.hidden = true; }
    }, 220);
  }
  box.addEventListener("input", look);
  dept.addEventListener("change", look);
  finder.addEventListener("keydown", (e) => { if (e.key === "Escape") { list.hidden = true; box.focus(); } });
  document.addEventListener("click", (e) => { if (!finder.contains(e.target)) list.hidden = true; });
  finder.addEventListener("focusout", (e) => { if (e.relatedTarget && !finder.contains(e.relatedTarget)) list.hidden = true; });

  /* ---------- Photo zoom ---------- */
  const zoom = $("#zoom");
  if (zoom) {
    document.addEventListener("click", (e) => {
      if (e.target.closest("[data-zoom]")) {
        const main = $("[data-main-photo]"), large = $("[data-zoom-photo]");
        large.src = main.src;
        large.alt = main.alt;
        zoom.showModal();
      } else if (e.target.matches("[data-zoom-photo]")) zoom.close();
    });
  }

  /* ---------- Listing filters start open on large screens ---------- */
  const filters = $("details.filters");
  if (filters) {
    const wide = matchMedia("(min-width: 1121px)");
    const sync = () => { filters.open = wide.matches; };
    wide.addEventListener("change", sync);
    sync();
  }

  /* ---------- Checkout: live delivery charge (the server recalculates it) ---------- */
  const checkout = $("[data-checkout]");
  if (checkout) {
    const district = checkout.elements.district;
    const money = (n) => "৳" + Number(n).toLocaleString("en-IN", { maximumFractionDigits: 2 });
    const update = () => {
      const inside = district.value === "Dhaka";
      const charge = Number(inside ? checkout.dataset.dhaka : checkout.dataset.outside);
      $("[data-delivery]").textContent = charge ? money(charge) : "Free";
      $("[data-total]").textContent = money(Number(checkout.dataset.goods) + charge);
      $("[data-days]").textContent = inside ? checkout.dataset.dhakaDays : checkout.dataset.outsideDays;
    };
    district.addEventListener("change", update);
    update();
    checkout.addEventListener("submit", () => { $("[data-place]").disabled = true; });
    window.addEventListener("pageshow", () => { $("[data-place]").disabled = false; });
  }
})();
