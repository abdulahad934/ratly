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
      else if (e.target.closest("[data-fullscreen]") || (e.target.matches("[data-zoom-img]") && fine.matches)) openFull(index);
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

    /* ---------- Full-screen gallery ---------- */
    const dialog = $("[data-full-dialog]");
    const fullTrack = dialog && $("[data-full-track]", dialog);
    const fullSlides = dialog ? $$(".pdp-full__slide", dialog) : [];
    // Full-screen slides follow the photos only (the video stays in the page gallery).
    const photoIndex = (i) => slides.slice(0, i + 1).filter((s) => !s.hasAttribute("data-video")).length - 1;
    let fullIndex = 0;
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
      if (!dialog) return;
      dialog.showModal();
      fullShow(Math.max(0, photoIndex(i)), false);
      fullTrack.focus();
    }
    if (dialog) {
      dialog.addEventListener("click", (e) => {
        const move = e.target.closest("[data-full-move]");
        if (move) fullShow(fullIndex + Number(move.dataset.fullMove));
        else if (e.target.closest("[data-close]")) dialog.close();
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
      dialog.addEventListener("close", () => {
        const at = slides.findIndex((s) => s.dataset.full && s.dataset.full === $("img", fullSlides[fullIndex]).dataset.src);
        if (at >= 0) show(at, false);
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
