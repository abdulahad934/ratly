/* AVENZO marketplace: All categories flyout, homepage search tabs and the Load more grid. */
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

  /* ---------- Load more (works as a normal link without JavaScript) ----------
     The next page is added to this section's own grid. A product already on the page is never added twice.
     Their photo sliders, Add to cart, options and wishlist work through the
     document-wide listeners above and in shop.js. */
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
      cards.forEach((card) => $$("[data-card-buy]", card).forEach((form) => { form.noValidate = true; }));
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
    buttons.forEach((b) => b.addEventListener("click", () => {
      track.scrollBy({ left: Number(b.dataset.scroll) * track.clientWidth * 0.8, behavior: reduced.matches ? "auto" : "smooth" });
    }));
    track.addEventListener("scroll", update, { passive: true });
    addEventListener("resize", update);
    update();
  });
})();

/* ---------- Messages: new messages appear while a conversation is open; the header badge stays current ---------- */
(() => {
  const chat = document.querySelector("[data-chat]");
  const visible = () => document.visibilityState === "visible";
  if (chat) {
    chat.lastElementChild?.scrollIntoView({ block: "nearest" });
    const poll = async () => {
      if (!visible()) return;
      try {
        const r = await fetch(`${chat.dataset.updates}?after=${chat.dataset.last}`, { headers: { "X-Requested-With": "fetch" } });
        if (!r.ok) return;
        const data = await r.json();
        if (data.html.trim()) {
          chat.insertAdjacentHTML("beforeend", data.html);
          chat.lastElementChild.scrollIntoView({ block: "nearest", behavior: "smooth" });
        }
        chat.dataset.last = data.last;
        // Read receipts: everything of mine up to the last read message is read.
        const upto = data.read_upto[0];
        if (upto) chat.querySelectorAll("li.is-mine [data-receipt]").forEach((el) => {
          if (Number(el.closest("li").dataset.message) <= upto) el.textContent = "Read";
        });
        const status = document.querySelector("[data-thread-status]");
        if (status && data.status) status.textContent = data.status === "open" ? "Open" : "Resolved";
      } catch { /* offline for a moment: try again next time */ }
    };
    setInterval(poll, 8000);
  }
  const badge = document.querySelector("[data-unread-badge]");
  if (badge) {
    setInterval(async () => {
      if (!visible()) return;
      try {
        const r = await fetch(badge.dataset.counts, { headers: { "X-Requested-With": "fetch" } });
        if (!r.ok) return;
        const { unread } = await r.json();
        badge.textContent = unread;
        badge.hidden = !unread;
      } catch { /* ignore */ }
    }, 60000);
  }
})();
