/* Homepage campaign slider (templates/includes/hero_slider.html): tabs, arrows, swipe, arrow keys, and autoplay with
   a progress bar. Autoplay waits while the pointer, a finger or keyboard focus is on the
   slider, while the size picker is open (shop:pause) and while the tab is hidden. */
(() => {
  "use strict";
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  const canHover = matchMedia("(hover: hover)");

  document.querySelectorAll("[data-hero-slider]").forEach((root) => {
    const slides = [...root.querySelectorAll("[data-hs-slide]")];
    if (slides.length < 2) return;
    const viewport = root.querySelector("[data-hs-viewport]");
    const tabs = [...root.querySelectorAll("[data-hs-to]")];
    const bars = tabs.map((tab) => tab.querySelector(".hs-progress"));
    const status = root.querySelector("[data-hs-status]");
    const duration = Number(root.dataset.duration) || 5400;
    const autoplay = root.hasAttribute("data-autoplay");
    let index = 0, playing = autoplay && !reduced.matches, hovering = false, focused = false, held = false, picking = false;
    let elapsed = 0, startedAt = null, frame = 0, touch = null;

    const draw = (value) => { bars[index].style.transform = `scaleX(${Math.min(1, value / duration)})`; };
    const stopClock = () => {
      if (startedAt === null) return;
      elapsed = Math.min(duration, elapsed + performance.now() - startedAt);
      startedAt = null;
      cancelAnimationFrame(frame);
      draw(elapsed);
    };
    const tick = (now) => {
      if (startedAt === null) return;
      const total = elapsed + Math.max(0, now - startedAt);
      draw(total);
      if (total >= duration) show(index + 1, false);
      else frame = requestAnimationFrame(tick);
    };
    const sync = () => {
      root.classList.toggle("is-playing", playing);
      if (!playing || hovering || focused || held || picking || document.hidden) stopClock();
      else if (startedAt === null) {
        startedAt = performance.now();
        frame = requestAnimationFrame(tick);
      }
    };

    function show(wanted, announce = true) {
      const next = (wanted + slides.length) % slides.length;
      if (next === index) return;
      stopClock();
      elapsed = 0;
      draw(0);
      const before = slides[index], after = slides[next];
      if (before.contains(document.activeElement)) root.focus({ preventScroll: true });
      before.classList.remove("is-current");
      before.inert = true;
      before.setAttribute("aria-hidden", "true");
      tabs[index].removeAttribute("aria-current");
      index = next;
      after.classList.add("is-current");
      after.inert = false;
      after.removeAttribute("aria-hidden");
      tabs[index].setAttribute("aria-current", "true");
      draw(0);
      if (announce) status.textContent = after.getAttribute("aria-label");
      sync();
    }

    root.addEventListener("click", (e) => {
      const button = e.target.closest("[data-hs-to], [data-hs-go]");
      if (!button) return;
      if (button.dataset.hsTo !== undefined) show(Number(button.dataset.hsTo));
      else show(index + Number(button.dataset.hsGo));
    });
    root.addEventListener("keydown", (e) => {
      if (e.altKey || e.ctrlKey || e.metaKey) return;
      const to = { ArrowLeft: index - 1, ArrowRight: index + 1, Home: 0, End: slides.length - 1 };
      if (!Object.hasOwn(to, e.key)) return;
      e.preventDefault();
      show(to[e.key]);
    });
    root.addEventListener("pointerenter", () => { hovering = canHover.matches; sync(); });
    root.addEventListener("pointerleave", () => { hovering = false; sync(); });
    // Keyboard focus only: a mouse click on a tab must not stop autoplay for good
    root.addEventListener("focusin", (e) => { focused = e.target.matches(":focus-visible"); sync(); });
    root.addEventListener("focusout", (e) => { if (!root.contains(e.relatedTarget)) { focused = false; sync(); } });

    root.addEventListener("touchstart", () => { held = true; sync(); }, { passive: true });
    ["touchend", "touchcancel"].forEach((type) => root.addEventListener(type, (e) => { held = e.touches.length > 0; sync(); }, { passive: true }));
    document.addEventListener("shop:pause", (e) => { picking = e.detail; sync(); });
    viewport.addEventListener("touchstart", (e) => { touch = e.touches.length === 1 ? e.touches[0] : null; }, { passive: true });
    viewport.addEventListener("touchend", (e) => {
      if (!touch) return;
      const dx = e.changedTouches[0].clientX - touch.clientX, dy = e.changedTouches[0].clientY - touch.clientY;
      touch = null;
      if (Math.abs(dx) > 44 && Math.abs(dx) > Math.abs(dy) * 1.45) show(index + (dx < 0 ? 1 : -1));
    }, { passive: true });
    viewport.addEventListener("touchcancel", () => { touch = null; }, { passive: true });

    reduced.addEventListener("change", () => { playing = autoplay && !reduced.matches; sync(); });
    document.addEventListener("visibilitychange", sync);
    sync();
  });
})();
