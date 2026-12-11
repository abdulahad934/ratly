/* Scroll animations for the shop.
   - Reveals (rise, stagger, letters, photo wipes, badge pops) need no library: an IntersectionObserver
     adds "is-in" and CSS transitions do the rest (see "Scroll reveals" in shop.css).
   - On desktop only, GSAP + ScrollTrigger (pinned collections, parallax) and Lenis (smooth scrolling)
     load after the page has finished loading, so phones never download or run them.
   Without JavaScript, or with "reduce motion" switched on, everything simply shows. Only transform,
   opacity and clip-path are animated. */
(() => {
  "use strict";
  const root = document.documentElement;
  const $$ = (s, el = document) => [...el.querySelectorAll(s)];
  const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const mouse = matchMedia("(hover: hover) and (pointer: fine)").matches;
  const desktop = matchMedia("(min-width: 1024px)").matches;

  if (calm || !("IntersectionObserver" in window)) {
    root.classList.add("motion-off"); // shows anything the stylesheet was holding back
    return;
  }

  /* ---------- Reveals ---------- */
  // Delays come from the stylesheet and the template (--i, --w, --c), so nothing is measured or written here.
  const watch = new IntersectionObserver((entries) => entries.forEach((entry) => {
    if (!entry.isIntersecting) return;
    entry.target.classList.add("is-in");
    watch.unobserve(entry.target);
  }), { rootMargin: "0px 0px -10% 0px" });
  $$("[data-reveal], [data-stagger], [data-chars], [data-clip], [data-sale]").forEach((el) => watch.observe(el));
  root.classList.add("motion-ready");

  /* ---------- Outline word bands speed up while the page scrolls ---------- */
  const bands = $$("[data-band] .band__track, .saleband__track");
  if (bands.length && "getAnimations" in Element.prototype) {
    let visible = 0, running = false, lastY = window.scrollY, speed = 1;
    const tick = () => {
      const y = window.scrollY;
      speed += (1 + Math.min(Math.abs(y - lastY) / 6, 6) - speed) * 0.08;
      lastY = y;
      bands.forEach((t) => t.getAnimations().forEach((a) => { a.playbackRate = speed; }));
      running = visible > 0;
      if (running) requestAnimationFrame(tick);
    };
    const seen = new IntersectionObserver((entries) => {
      entries.forEach((e) => { visible += e.isIntersecting ? 1 : -1; });
      visible = Math.max(0, visible);
      if (visible && !running) { running = true; lastY = window.scrollY; requestAnimationFrame(tick); }
    });
    bands.forEach((t) => seen.observe(t.parentElement));
  }

  /* ---------- Magnetic round buttons (mouse only) ---------- */
  if (mouse) {
    $$("[data-magnetic]").forEach((btn) => {
      btn.addEventListener("pointermove", (e) => {
        const r = btn.getBoundingClientRect();
        btn.style.transform = `translate(${(e.clientX - r.left - r.width / 2) * 0.35}px, ${(e.clientY - r.top - r.height / 2) * 0.35}px)`;
      });
      btn.addEventListener("pointerleave", () => { btn.style.transform = ""; });
    });
  }

  /* ---------- Desktop extras, loaded once the page is ready ---------- */
  if (!desktop) return;
  const files = document.body.dataset;
  const load = (src) => new Promise((ok, fail) => {
    const tag = document.createElement("script");
    tag.src = src; tag.onload = ok; tag.onerror = fail;
    document.head.append(tag);
  });
  const later = (fn) => ("requestIdleCallback" in window ? requestIdleCallback(fn, { timeout: 1500 }) : setTimeout(fn, 200));
  const start = () => later(async () => {
    try {
      await load(files.gsap);
      await load(files.scrolltrigger);
    } catch { return; }
    const gsap = window.gsap, ScrollTrigger = window.ScrollTrigger;
    if (!gsap || !ScrollTrigger) return;
    gsap.registerPlugin(ScrollTrigger);

    // Photos drift inside their frames
    $$("[data-parallax]").forEach((img) => {
      gsap.fromTo(img, { yPercent: -7 }, {
        yPercent: 7, ease: "none",
        scrollTrigger: { trigger: img.parentElement, start: "top bottom", end: "bottom top", scrub: true },
      });
    });

    // "Shop the collections": the section holds still while its cards slide across
    const pin = document.querySelector("[data-pin]");
    if (pin) {
      const track = pin.querySelector("[data-pin-track]");
      const header = document.querySelector(".header");
      gsap.matchMedia().add("(min-width: 1024px)", () => {
        pin.classList.add("is-pinned");
        const distance = () => Math.max(0, track.scrollWidth - track.parentElement.clientWidth);
        gsap.to(track, {
          x: () => -distance(), ease: "none",
          scrollTrigger: {
            trigger: pin, pin: true, scrub: 0.6, invalidateOnRefresh: true,
            start: () => "top " + Math.max(0, header ? header.offsetHeight - 14 : 0) + "px",
            end: () => "+=" + distance(),
          },
        });
        return () => pin.classList.remove("is-pinned"); // GSAP undoes the movement itself
      });
    }

    // Smooth scrolling with a mouse wheel
    if (mouse && files.lenis) {
      try { await load(files.lenis); } catch { return; }
      if (!window.Lenis) return;
      const lenis = new window.Lenis({ lerp: 0.1 }); // in-page links (like "Skip to content") keep native jumps and focus
      lenis.on("scroll", ScrollTrigger.update);
      gsap.ticker.add((t) => lenis.raf(t * 1000));
      gsap.ticker.lagSmoothing(0);
      // Stop the page behind an open bag, menu or quick view from scrolling.
      const sync = () => (document.querySelector("dialog[open]") ? lenis.stop() : lenis.start());
      $$("dialog").forEach((d) => new MutationObserver(sync).observe(d, { attributes: true, attributeFilter: ["open"] }));
      window.shopLenis = lenis;
    }
    // Sections below the fold are laid out only when they come near (content-visibility), which changes
    // the page height: measure again when it does.
    let wait;
    new ResizeObserver(() => { clearTimeout(wait); wait = setTimeout(() => ScrollTrigger.refresh(), 250); }).observe(document.body);
    ScrollTrigger.refresh();
  });
  if (document.readyState === "complete") start(); else window.addEventListener("load", start, { once: true });
})();
