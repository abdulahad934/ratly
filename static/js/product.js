/* Product page: photo and video gallery (thumbnails, arrows, swipe, hover zoom, full screen) and the
   price band that follows the quantity typed. Works without this file: photos stay scrollable. */
(() => {
  const $ = (s, el = document) => el.querySelector(s);
  const $$ = (s, el = document) => [...el.querySelectorAll(s)];
  const gallery = $("[data-gallery]");
  const calm = matchMedia("(prefers-reduced-motion: reduce)");
  const behavior = () => (calm.matches ? "auto" : "smooth");

  /* ---------- Main gallery ---------- */
  if (gallery) {
    const track = $("[data-track]", gallery);
    const slides = $$("[data-slide]", track);
    const thumbs = $$("[data-go]", gallery);
    const count = $("[data-pdp-count]", gallery);
    let index = 0;

    const show = (i, smooth = true) => {
      if (!slides.length) return;
      index = (i + slides.length) % slides.length;  // wraps around at both ends
      track.scrollTo({ left: slides[index].offsetLeft, behavior: smooth ? behavior() : "auto" });
      mark();
    };
    const mark = () => {
      thumbs.forEach((t) => {
        const on = Number(t.dataset.go) === index;
        if (on) t.setAttribute("aria-current", "true"); else t.removeAttribute("aria-current");
        if (on) t.scrollIntoView({ block: "nearest", inline: "nearest", behavior: "auto" });
      });
      if (count) count.textContent = slides.length > 1 ? `${index + 1} / ${slides.length}` : "";
      // Pause a playing video when it leaves the screen.
      $$("video", track).forEach((v) => { if (!v.closest("[data-slide]") || slides.indexOf(v.closest("[data-slide]")) !== index) v.pause(); });
    };
    let ticking = false;
    track.addEventListener("scroll", () => {
      if (ticking) return;
      ticking = true;
      requestAnimationFrame(() => {
        ticking = false;
        const i = Math.round(track.scrollLeft / Math.max(1, track.clientWidth));
        if (i !== index && slides[i]) { index = i; mark(); }
      });
    }, { passive: true });
    gallery.addEventListener("click", (e) => {
      const go = e.target.closest("[data-go]"), move = e.target.closest("[data-move]");
      if (go) show(Number(go.dataset.go));
      else if (move) show(index + Number(move.dataset.move));
      else if (e.target.closest("[data-fullscreen]") || e.target.matches("[data-zoom-img]")) openFull(index);  // the photo, or the zoom icon
    });
    track.addEventListener("keydown", (e) => {
      if (e.key === "ArrowLeft" || e.key === "ArrowRight") { e.preventDefault(); show(index + (e.key === "ArrowLeft" ? -1 : 1)); }
      else if (e.key === "Enter") openFull(index);
    });
    // Picking an option with its own photo shows that photo.
    document.addEventListener("shop:photo", (e) => {
      const at = slides.findIndex((s) => s.dataset.full === e.detail.src);
      if (at >= 0) show(at);
    });

    /* Hover zoom on devices with a mouse: the photo is enlarged under the pointer. */
    const fine = matchMedia("(hover: hover) and (pointer: fine)");
    track.addEventListener("pointermove", (e) => {
      const img = e.target.closest("[data-zoom-img]");
      if (!img || !fine.matches || calm.matches) return;
      const box = img.getBoundingClientRect();
      img.style.transformOrigin = `${((e.clientX - box.left) / box.width) * 100}% ${((e.clientY - box.top) / box.height) * 100}%`;
      img.classList.add("is-zoomed");
    });
    track.addEventListener("pointerout", (e) => {
      const img = e.target.closest("[data-zoom-img]");
      if (img) img.classList.remove("is-zoomed");
    });

    /* ---------- Photo preview: a centred box over a dim backdrop (X, Escape or a tap outside closes it) ---------- */
    const dialog = $("[data-full-dialog]");
    const fullTrack = dialog && $("[data-full-track]", dialog);
    const fullSlides = dialog ? $$(".pdp-full__slide", dialog) : [];
    // Full-screen slides follow the photos only (the video stays in the page gallery).
    const photoIndex = (i) => slides.slice(0, i + 1).filter((s) => !s.hasAttribute("data-video")).length - 1;
    let fullIndex = 0, back = null;  // back: where the page was, so closing returns the shopper there
    const fullShow = (i, smooth = true) => {
      if (!fullSlides.length) return;
      fullIndex = (i + fullSlides.length) % fullSlides.length;
      const img = $("img", fullSlides[fullIndex]);
      [fullIndex - 1, fullIndex, fullIndex + 1].forEach((n) => {
        const near = fullSlides[(n + fullSlides.length) % fullSlides.length] && $("img", fullSlides[(n + fullSlides.length) % fullSlides.length]);
        if (near && near.dataset.src && !near.src) near.src = near.dataset.src;
      });
      fullTrack.scrollTo({ left: fullSlides[fullIndex].offsetLeft, behavior: smooth ? behavior() : "auto" });
      $("[data-full-count]", dialog).textContent = `${fullIndex + 1} / ${fullSlides.length}`;
      return img;
    };
    function openFull(i) {
      if (!dialog || dialog.open) return;
      back = { x: scrollX, y: scrollY };
      dialog.showModal();
      fullShow(Math.max(0, photoIndex(i)), false);
      fullTrack.focus({ preventScroll: true });
    }
    if (dialog) {
      dialog.addEventListener("click", (e) => {
        const move = e.target.closest("[data-full-move]");
        if (move) fullShow(fullIndex + Number(move.dataset.fullMove));
        else if (e.target.closest("[data-close]") || e.target === dialog) dialog.close();  // X, or a tap on the backdrop
      });
      dialog.addEventListener("keydown", (e) => {
        if (e.key === "ArrowLeft" || e.key === "ArrowRight") { e.preventDefault(); fullShow(fullIndex + (e.key === "ArrowLeft" ? -1 : 1)); }
      });
      let fullTick = false;
      fullTrack.addEventListener("scroll", () => {
        if (fullTick) return;
        fullTick = true;
        requestAnimationFrame(() => {
          fullTick = false;
          const i = Math.round(fullTrack.scrollLeft / Math.max(1, fullTrack.clientWidth));
          if (i !== fullIndex && fullSlides[i]) {
            fullIndex = i;
            const img = $("img", fullSlides[i]);
            if (img.dataset.src && !img.src) img.src = img.dataset.src;
            const next = fullSlides[i + 1] && $("img", fullSlides[i + 1]);
            if (next && !next.src) next.src = next.dataset.src;
            $("[data-full-count]", dialog).textContent = `${i + 1} / ${fullSlides.length}`;
          }
        });
      }, { passive: true });
      // Closing returns to the same photo in the page gallery.
      // Closing returns to the same photo in the page gallery, at the same place on the page; the chosen size,
      // colour and quantity are untouched (the preview never changes the form).
      dialog.addEventListener("close", () => {
        const at = slides.findIndex((s) => s.dataset.full && s.dataset.full === $("img", fullSlides[fullIndex]).dataset.src);
        if (at >= 0) show(at, false);
        if (back) {
          const { x, y } = back;
          back = null;
          const restore = () => window.scrollTo({ left: x, top: y, behavior: "instant" });
          restore();
          requestAnimationFrame(restore);  // after the browser has moved focus back to the page
        }
      });
    }
    mark();
  }

  /* ---------- Price band and SKU follow the quantity and option chosen ---------- */
  document.addEventListener("shop:priced", (e) => {
    const n = e.detail.quantity;
    $$("[data-band]").forEach((band) => {
      const from = Number(band.dataset.from), to = band.dataset.to ? Number(band.dataset.to) : Infinity;
      band.classList.toggle("is-active", n >= from && n <= to);
    });
    const sku = $("[data-sku]");
    if (sku && e.detail.sku) sku.textContent = e.detail.sku;
    const bar = $("[data-bar-price]");
    if (bar) bar.textContent = e.detail.price;
  });
  // shop.js may have priced the form before this file loaded: ask once more.
  const form = $(".pdp-form");
  if (form) form.dispatchEvent(new Event("change"));
})();

/* Product details as tabs: Specifications, Size Guide, Description, Reviews. Without this, every section shows in turn
   and the tab links jump to it. A link to #reviews or #size-guide anywhere on the page opens that tab. */
(() => {
  const box = document.querySelector("[data-pdp-tabs]");
  if (!box) return;
  const tabs = [...box.querySelectorAll("[data-pdp-tab]")];
  const panels = Object.fromEntries([...box.querySelectorAll("[data-pdp-panel]")].map((p) => [p.dataset.pdpPanel, p]));
  box.classList.add("is-tabbed");
  tabs.forEach((t) => { t.id = `tab-${t.dataset.pdpTab}`; panels[t.dataset.pdpTab]?.setAttribute("aria-labelledby", t.id); });
  function select(name, focus = false) {
    if (!panels[name]) return false;
    tabs.forEach((t) => {
      const on = t.dataset.pdpTab === name;
      t.setAttribute("aria-selected", on);
      t.tabIndex = on ? 0 : -1;
      if (on && focus) t.focus();
    });
    Object.entries(panels).forEach(([key, panel]) => { panel.hidden = key !== name; });
    return true;
  }
  select(panels[location.hash.slice(1)] ? location.hash.slice(1) : tabs[0].dataset.pdpTab);
  box.addEventListener("click", (e) => {
    const tab = e.target.closest("[data-pdp-tab]");
    if (!tab) return;
    e.preventDefault();
    select(tab.dataset.pdpTab);
    history.replaceState(null, "", `#${tab.dataset.pdpTab}`);
  });
  box.addEventListener("keydown", (e) => {  // arrow keys between tabs
    const tab = e.target.closest("[data-pdp-tab]"), at = tabs.indexOf(tab);
    if (at < 0 || !["ArrowLeft", "ArrowRight", "Home", "End"].includes(e.key)) return;
    e.preventDefault();
    const next = { ArrowLeft: at - 1, ArrowRight: at + 1, Home: 0, End: tabs.length - 1 }[e.key];
    select(tabs[(next + tabs.length) % tabs.length].dataset.pdpTab, true);
  });
  // Links elsewhere on the page (the rating, Size guide in the size choice) open their tab and scroll to it.
  document.addEventListener("click", (e) => {
    const link = e.target.closest('a[href^="#"]');
    if (!link || box.contains(link)) return;
    const name = link.getAttribute("href").slice(1);
    if (!select(name)) return;
    e.preventDefault();
    history.replaceState(null, "", `#${name}`);
    box.scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
  });
  addEventListener("hashchange", () => select(location.hash.slice(1)));
})();
