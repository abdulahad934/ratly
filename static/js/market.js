/* Marketplace: All categories flyout, homepage search tabs and the Load more grid. */
(() => {
  const $ = (s, root = document) => root.querySelector(s);
  const $$ = (s, root = document) => [...root.querySelectorAll(s)];

  /* ---------- All categories: opens on hover (desktop) or click; the left list scrolls the right panel ---------- */
  const all = $("[data-allcats]");
  if (all) {
    const button = $("[data-allcats-button]", all);
    const set = (open) => { all.classList.toggle("is-open", open); button.setAttribute("aria-expanded", open); };
    button.addEventListener("click", () => set(!all.classList.contains("is-open")));
    document.addEventListener("keydown", (e) => { if (e.key === "Escape" && all.classList.contains("is-open")) { set(false); button.focus(); } });
    document.addEventListener("click", (e) => { if (!all.contains(e.target)) set(false); });
    all.addEventListener("mouseleave", () => set(false));
  }
  /* ---------- Account & Lists: click or keyboard to open; Escape, outside click or tabbing away closes ---------- */
  const acct = $("[data-acct]");
  if (acct) {
    const button = $("[data-acct-button]", acct), panel = $("[data-acct-panel]", acct);
    const items = () => $$("[data-acct-item]", panel);
    const isOpen = () => acct.classList.contains("is-open");
    const set = (open) => { acct.classList.toggle("is-open", open); button.setAttribute("aria-expanded", open); };
    const focusItem = (i) => { const list = items(); if (list.length) list[(i + list.length) % list.length].focus(); };
    button.addEventListener("click", () => set(!isOpen()));
    button.addEventListener("keydown", (e) => {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault(); set(true); focusItem(e.key === "ArrowDown" ? 0 : -1);
      }
    });
    panel.addEventListener("keydown", (e) => {
      const list = items(), at = list.indexOf(document.activeElement);
      if (e.key === "ArrowDown") { e.preventDefault(); focusItem(at + 1); }
      else if (e.key === "ArrowUp") { e.preventDefault(); focusItem(at - 1); }
      else if (e.key === "Home") { e.preventDefault(); focusItem(0); }
      else if (e.key === "End") { e.preventDefault(); focusItem(-1); }
    });
    document.addEventListener("keydown", (e) => { if (e.key === "Escape" && isOpen()) { set(false); button.focus(); } });
    document.addEventListener("click", (e) => { if (isOpen() && !acct.contains(e.target)) set(false); });
    acct.addEventListener("focusout", (e) => { if (isOpen() && e.relatedTarget && !acct.contains(e.relatedTarget)) set(false); });
  }

  $$("[data-cats]").forEach((cats) => {
    const panel = $("[data-cat-panel]", cats), links = $$("[data-cat-go]", cats);
    const show = (link) => {
      const target = document.getElementById(link.dataset.catGo);
      if (!target) return;
      links.forEach((l) => l.classList.toggle("is-active", l === link));
      panel.scrollTo({ top: target.offsetTop - panel.offsetTop - 12, behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
    };
    links.forEach((link) => {
      link.addEventListener("mouseenter", () => show(link));
      link.addEventListener("focus", () => show(link));
    });
  });

  /* ---------- Photo slider in every product card ----------
     Each card keeps its own position: the state lives on that card's track, never shared between cards.
     Only the first photo loads with the page; the others load the first time a visitor reaches for the slider. */
  document.documentElement.classList.add("mk-js");
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  const sliders = new WeakSet();
  const hydrate = (slider) => $$("img[data-src]", slider).forEach((img) => { img.src = img.dataset.src; delete img.dataset.src; });
  const position = (track) => Math.round(track.scrollLeft / Math.max(track.clientWidth, 1));
  const show = (slider, index) => {
    const count = Number(slider.dataset.count);
    $$("[data-slide-to]", slider).forEach((dot, i) => dot.classList.toggle("is-active", i === index));
    const status = $("[data-slider-status]", slider);
    if (status && slider.contains(document.activeElement)) status.textContent = `Photo ${index + 1} of ${count}`;
  };
  const setup = (slider) => {
    if (!slider || sliders.has(slider) || !slider.dataset.count) return;
    sliders.add(slider);
    hydrate(slider);
    const track = $("[data-slider-track]", slider);
    let ticking = false;
    track.addEventListener("scroll", () => {
      if (ticking) return;
      ticking = true;
      requestAnimationFrame(() => { ticking = false; show(slider, position(track)); });
    }, { passive: true });
  };
  const go = (slider, index) => {
    setup(slider);
    const count = Number(slider.dataset.count), track = $("[data-slider-track]", slider);
    const next = (index + count) % count;  // wraps around at both ends
    track.scrollTo({ left: next * track.clientWidth, behavior: reduced.matches ? "auto" : "smooth" });
    show(slider, next);
  };
  ["pointerover", "focusin", "touchstart"].forEach((type) => document.addEventListener(type, (e) => {
    setup(e.target.closest?.("[data-slider]"));
  }, { passive: true }));
  document.addEventListener("click", (e) => {
    const button = e.target.closest("[data-slide], [data-slide-to]");
    const slider = button && button.closest("[data-slider]");
    if (!slider) return;
    e.preventDefault();
    const track = $("[data-slider-track]", slider);
    go(slider, button.dataset.slideTo !== undefined ? Number(button.dataset.slideTo) : position(track) + Number(button.dataset.slide));
  });
  document.addEventListener("keydown", (e) => {
    if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
    const slider = e.target.closest?.("[data-slider]");
    if (!slider || !slider.dataset.count) return;
    e.preventDefault();
    go(slider, position($("[data-slider-track]", slider)) + (e.key === "ArrowRight" ? 1 : -1));
  });
  // Optional (off unless the site setting is on): on desktop, hovering a card steps through its photos.
  if (document.body.dataset.cardAutoplay === "on" && !reduced.matches && matchMedia("(hover: hover)").matches) {
    let timer, current;
    document.addEventListener("pointerover", (e) => {
      const slider = e.target.closest("[data-slider][data-count]");
      if (slider === current) return;
      clearInterval(timer);
      current = slider;
      if (slider) timer = setInterval(() => go(slider, position($("[data-slider-track]", slider)) + 1), 1600);
    });
  }

  /* ---------- Photo galleries: product cards (manual) and collection tiles (take turns) ----------
     Every [data-loop] has its own track, so one never moves another. A swipe (or a drag with the mouse) moves only that
     track. Product cards ([data-loop="manual"]) move only when the shopper asks: their arrows, shown when there are two
     or more photos, or a swipe. Collection tiles scroll by themselves at their own pace (data-loop-every, 5 seconds by default). A copy of the first photo at the
     end lets the gallery go round without running back. Nothing moves by itself while the pointer, a finger or keyboard
     focus is on it, while the size picker is open, out of view, in a hidden tab, or with reduced motion. */
  const EVERY = 5000;
  // The pace staff set in Banners & Sliders (milliseconds on the element), kept between 2 and 30 seconds.
  const pace = (value) => { const ms = Number(value); return ms >= 2000 && ms <= 30000 ? ms : EVERY; };
  const clocks = new Set();
  let picking = false;
  const inView = new IntersectionObserver((entries) => entries.forEach((e) => e.target.seen(e.isIntersecting)), { threshold: 0.4 });
  function loopPhotos(box) {
    const track = $("[data-loop-track]", box);
    if (!track || track.seen || track.children.length < 2) return;
    const manual = box.dataset.loop === "manual", steps = $$("[data-loop-step]", box), every = pace(box.dataset.loopEvery);
    let timer = 0, settling = 0, seen = false, hover = false, focus = false, touch = false, own = false, drag = null;
    const copy = track.firstElementChild.cloneNode(true);
    $("img", copy)?.removeAttribute("loading");
    track.append(copy);
    const at = () => Math.round(track.scrollLeft / Math.max(track.clientWidth, 1));
    const move = (index) => track.scrollTo({ left: index * track.clientWidth, behavior: reduced.matches ? "instant" : "smooth" });
    const photos = () => track.children.length - (copy.isConnected ? 1 : 0);
    const arrows = () => steps.forEach((b) => { b.hidden = photos() < 2; });
    const sync = () => {
      clearTimeout(timer);
      if (!manual && seen && !hover && !focus && !touch && !picking && !document.hidden && !reduced.matches) timer = setTimeout(step, every);
    };
    steps.forEach((b) => b.addEventListener("click", (e) => {
      e.preventDefault();
      track.seen(true);  // load the other photos now if they are not loaded yet
      let i = at();
      if (Number(b.dataset.loopStep) > 0) return move(i + 1 >= photos() && !copy.isConnected ? 0 : i + 1);
      if (i === 0) {  // from the first photo back to the last: jump to the copy of the first, then step back
        if (!copy.isConnected) return move(photos() - 1);
        i = photos();
        track.scrollTo({ left: i * track.clientWidth, behavior: "instant" });
      }
      move(i - 1);
    }));
    function step() {
      const img = $("img", track.children[at() + 1] || copy);
      if (img && img.complete && img.naturalWidth) { own = true; move(at() + 1); }  // a photo still loading waits a turn
      sync();
    }
    const settle = () => {
      if (drag || touch) return;
      if (track.children[at()] === copy) track.scrollTo({ left: 0, behavior: "instant" });
      track.classList.remove("is-dragging");
      if (!own) sync();  // a swipe starts the 5 seconds again
      own = false;
    };
    const soon = () => { clearTimeout(settling); settling = setTimeout(settle, 160); };
    track.addEventListener("scroll", soon, { passive: true });
    track.seen = (now) => {
      seen = now;
      if (now) $$("img[data-src]", track).forEach((img) => {
        img.addEventListener("error", () => { img.closest(".loop__slide").remove(); if (track.children.length < 3) copy.remove(); arrows(); });
        img.src = img.dataset.src;
        delete img.dataset.src;
      });
      sync();
    };
    box.addEventListener("pointerenter", (e) => { if (e.pointerType === "mouse") { hover = true; sync(); } });
    box.addEventListener("pointerleave", () => { hover = false; sync(); });
    box.addEventListener("focusin", (e) => { focus = e.target.matches(":focus-visible"); sync(); });
    box.addEventListener("focusout", () => { focus = false; sync(); });
    box.addEventListener("touchstart", () => { touch = true; sync(); }, { passive: true });
    ["touchend", "touchcancel"].forEach((type) => box.addEventListener(type, () => { touch = false; soon(); sync(); }, { passive: true }));
    // Mouse: drag the photos sideways; a drag is not a click on the link
    let dragged = false;
    track.addEventListener("pointerdown", (e) => {
      dragged = false;
      if (e.pointerType === "mouse" && e.button === 0) drag = { id: e.pointerId, x: e.clientX, left: track.scrollLeft, from: at() };
    });
    track.addEventListener("pointermove", (e) => {
      if (!drag || e.pointerId !== drag.id) return;
      const dx = e.clientX - drag.x;
      if (!dragged && Math.abs(dx) > 6) { dragged = true; track.classList.add("is-dragging"); track.setPointerCapture(drag.id); }
      if (dragged) track.scrollLeft = drag.left - dx;
    });
    const drop = (e) => {
      if (!drag || e.pointerId !== drag.id) return;
      const dx = e.clientX - drag.x, from = drag.from;
      drag = null;
      if (dragged) { move(Math.max(0, from + (Math.abs(dx) > 40 ? -Math.sign(dx) : 0))); soon(); }
    };
    track.addEventListener("pointerup", drop);
    track.addEventListener("pointercancel", drop);
    box.addEventListener("click", (e) => { if (dragged) { e.preventDefault(); dragged = false; } }, true);
    clocks.add(sync);
    inView.observe(track);
    arrows();
  }
  $$("[data-loop]").forEach(loopPhotos);
  const syncAll = () => clocks.forEach((sync) => sync());
  document.addEventListener("shop:pause", (e) => { picking = e.detail; syncAll(); });
  document.addEventListener("visibilitychange", syncAll);
  reduced.addEventListener("change", syncAll);

  /* ---------- Load more (works as a normal link without JavaScript) ----------
     The next page is added to this section's own grid. A product already on the page is never added twice.
     Their photos start taking turns too; Add to Cart, Buy Now and wishlist work through the document-wide
     listeners in shop.js. */
  document.addEventListener("click", async (e) => {
    const more = e.target.closest("[data-more]");
    if (!more) return;
    e.preventDefault();
    if (more.getAttribute("aria-busy") === "true") return;
    const section = more.closest("section") || document;
    const grid = $("[data-grid]", section), status = $("[data-more-status]", section);
    const label = more.innerHTML;
    more.setAttribute("aria-busy", "true");
    more.firstChild.textContent = "Loading…";
    try {
      const response = await fetch(more.href, { headers: { "X-Requested-With": "fetch" } });
      if (!response.ok) throw new Error(response.status);
      const holder = document.createElement("div");
      holder.innerHTML = await response.text();
      const next = $("[data-next]", holder);
      const shown = new Set($$("[data-product]", grid).map((card) => card.dataset.product));
      const cards = $$(":scope > [data-product]", holder).filter((card) => !shown.has(card.dataset.product));
      const y = scrollY;
      grid.append(...cards);
      if (status) status.textContent = `${cards.length} more product${cards.length === 1 ? "" : "s"} loaded.`;
      cards.forEach((card) => $$("[data-loop]", card).forEach(loopPhotos));
      if (cards[0]) $("h3 a", cards[0])?.focus({ preventScroll: true });
      if (next) { more.href = next.getAttribute("href"); more.innerHTML = label; more.removeAttribute("aria-busy"); }
      else {
        const end = $("[data-more-end]", section);
        if (end) { end.hidden = false; more.remove(); } else more.parentElement.hidden = true;
      }
      scrollTo({ top: y, behavior: "instant" });  // the new row appears below; the page itself does not move
    } catch { location.href = more.href; }
  });

  /* ---------- Rows that scroll sideways (Recommended categories): the arrow buttons ---------- */
  $$("[data-scroller]").forEach((scroller) => {
    const track = $("[data-scroll-track]", scroller), buttons = $$("[data-scroll]", scroller), bar = $("[data-scroll-bar]", scroller);
    const update = () => {
      const end = track.scrollWidth - track.clientWidth - 2;
      buttons.forEach((b) => { b.disabled = Number(b.dataset.scroll) < 0 ? track.scrollLeft <= 2 : track.scrollLeft >= end; });
      if (bar) {
        bar.hidden = end <= 0;
        bar.firstElementChild.style.transform = `translateX(${(track.scrollLeft / track.scrollWidth) * 100}%) scaleX(${track.clientWidth / track.scrollWidth})`;
      }
    };
    const clock = "rowAutoplay" in scroller.dataset ? rowClock(scroller, track) : () => {};
    buttons.forEach((b) => b.addEventListener("click", () => {
      track.scrollBy({ left: Number(b.dataset.scroll) * track.clientWidth * 0.8, behavior: reduced.matches ? "auto" : "smooth" });
      clock();  // the 5 seconds start again after a press
    }));
    track.addEventListener("keydown", (e) => {  // arrow keys on the focused row
      if (e.target !== track || e.altKey || e.ctrlKey || e.metaKey) return;
      const page = track.clientWidth * 0.8;
      const to = { ArrowLeft: track.scrollLeft - page, ArrowRight: track.scrollLeft + page, Home: 0, End: track.scrollWidth }[e.key];
      if (to === undefined) return;
      e.preventDefault();
      track.scrollTo({ left: to, behavior: reduced.matches ? "auto" : "smooth" });
    });
    track.addEventListener("scroll", update, { passive: true });
    addEventListener("resize", update);
    update();
  });

  /* ---------- A row that moves by itself (New Arrivals and Offers, [data-row-autoplay]) ----------
     At the pace staff set (data-row-autoplay, in milliseconds; 5 seconds by default) the row moves on by one card; after the last card it goes back to the first. It waits while the
     pointer is over the row, keyboard focus is in it, a finger is on it, the size picker is open, the row is out of
     view or the tab is hidden, and never moves by itself with reduced motion. Returns the function that restarts it. */
  function rowClock(section, track) {
    const every = pace(section.dataset.rowAutoplay);
    let timer = 0, seen = false, hover = false, focus = false, touch = false;
    const step = () => {
      const card = track.firstElementChild;
      if (card) {
        const width = card.getBoundingClientRect().width + (parseFloat(getComputedStyle(track).columnGap) || 0);
        const end = track.scrollWidth - track.clientWidth;
        const next = track.scrollLeft >= end - 2 ? 0 : Math.min(end, (Math.round(track.scrollLeft / width) + 1) * width);
        track.scrollTo({ left: next, behavior: "smooth" });
      }
      sync();
    };
    function sync() {
      clearTimeout(timer);
      if (seen && !hover && !focus && !touch && !picking && !document.hidden && !reduced.matches
          && track.scrollWidth > track.clientWidth + 2) timer = setTimeout(step, every);
    }
    section.addEventListener("pointerenter", (e) => { if (e.pointerType === "mouse") { hover = true; sync(); } });
    section.addEventListener("pointerleave", () => { hover = false; sync(); });
    section.addEventListener("focusin", (e) => { focus = e.target.matches(":focus-visible"); sync(); });
    section.addEventListener("focusout", () => { focus = false; sync(); });
    track.addEventListener("touchstart", () => { touch = true; sync(); }, { passive: true });
    ["touchend", "touchcancel"].forEach((type) => track.addEventListener(type, () => { touch = false; sync(); }, { passive: true }));
    new IntersectionObserver(([e]) => { seen = e.isIntersecting; sync(); }, { threshold: 0.3 }).observe(track);
    clocks.add(sync);
    return sync;
  }
})();

/* ---------- Messages: the unread number in the header and the account menu (the open chat itself is chat.js) ---------- */
(() => {
  const badge = document.querySelector("[data-unread-badge]");
  if (!badge) return;
  const show = (unread) => {
    document.querySelectorAll("[data-unread-badge], [data-unread-nav]").forEach((el) => { el.textContent = unread; el.hidden = !unread; });
    badge.closest("a").setAttribute("aria-label", unread ? `Messages, ${unread} new` : "Messages");
  };
  document.addEventListener("unread:change", (e) => show(e.detail));
  setInterval(async () => {
    if (document.visibilityState !== "visible" || document.querySelector("[data-chat]")) return;  // an open chat brings it
    try {
      const r = await fetch(badge.dataset.counts, { headers: { "X-Requested-With": "fetch" } });
      if (r.ok && !r.redirected) show((await r.json()).unread);
    } catch { /* ignore */ }
  }, document.querySelector("[data-live-list]") ? 8000 : 30000);
})();
