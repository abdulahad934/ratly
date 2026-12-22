/* Special Offer popup on the homepage (templates/core/home/offer_popup.html).
   Opens once on every page load, a reload included; X, Escape or a click on the dim backdrop closes it until the next
   load. Nothing is remembered between loads. With two or more offers the slides move every 5 seconds and loop back to
   the first; they wait while the shopper points at, touches or uses the popup, while the tab is hidden, and when the
   Pause button is pressed. With reduced motion the slides only move when asked (arrows, dots, swipe, arrow keys). */
(() => {
  "use strict";
  const pop = document.getElementById("offer-popup");
  if (!pop || !pop.showModal) return;
  const $ = (s) => pop.querySelector(s), $$ = (s) => [...pop.querySelectorAll(s)];
  const track = $("[data-offer-track]"), slides = $$("[data-offer-slide]"), dots = $$("[data-offer-go]");
  const play = $("[data-offer-play]"), status = $("[data-offer-status]"), viewport = $("[data-offer-viewport]");
  const many = slides.length > 1, DELAY = 5000;
  const still = matchMedia("(prefers-reduced-motion: reduce)");
  let at = 0, timer = 0, stopped = still.matches;  // stopped: the Pause button, or reduced motion
  const holds = new Set();  // why the slides wait right now: "hover", "touch", "focus", "drag"
  const pausePhotos = (on) => document.dispatchEvent(new CustomEvent("shop:pause", { detail: on }));

  function show(i, said = false) {
    at = (i + slides.length) % slides.length;
    track.style.transform = `translateX(${-100 * at}%)`;
    slides.forEach((s, n) => {
      const here = n === at;
      s.toggleAttribute("inert", !here);
      if (here) s.removeAttribute("aria-hidden"); else s.setAttribute("aria-hidden", "true");
    });
    dots.forEach((d, n) => { if (n === at) d.setAttribute("aria-current", "true"); else d.removeAttribute("aria-current"); });
    if (said && status) status.textContent = `Offer ${at + 1} of ${slides.length}: ${slides[at].querySelector("h3").textContent}`;
    schedule();
  }
  function schedule() {
    clearTimeout(timer);
    pop.classList.toggle("is-paused", stopped);
    if (!many || !pop.open || stopped || holds.size || document.hidden) return;
    timer = setTimeout(() => show(at + 1), DELAY);
  }
  const over = (e) => { const r = pop.getBoundingClientRect(); return e.clientX >= r.left && e.clientX <= r.right && e.clientY >= r.top && e.clientY <= r.bottom; };
  const hold = (why, on) => { if (on) holds.add(why); else holds.delete(why); schedule(); };

  function close() { if (pop.open) pop.close(); }
  pop.addEventListener("close", () => { clearTimeout(timer); holds.clear(); pausePhotos(false); });
  pop.addEventListener("click", (e) => {
    if (e.target === pop && !over(e)) return close();  // the dim backdrop (not the window's own padding)
    const t = e.target.closest("[data-offer-close],[data-offer-move],[data-offer-go],[data-offer-play]");
    if (!t) return;
    if (t.matches("[data-offer-close]")) close();
    else if (t.matches("[data-offer-move]")) show(at + Number(t.dataset.offerMove), true);
    else if (t.matches("[data-offer-go]")) show(Number(t.dataset.offerGo), true);
    else {
      stopped = !stopped;
      play.setAttribute("aria-pressed", String(stopped));
      play.setAttribute("aria-label", stopped ? "Play the offers" : "Pause the offers");
      schedule();
    }
  });

  if (many) {
    pop.addEventListener("keydown", (e) => {
      if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
      e.preventDefault();
      show(at + (e.key === "ArrowRight" ? 1 : -1), true);
    });
    // Interaction holds the slides: a mouse over the popup, a finger on it, or keyboard focus inside it.
    // The dim backdrop belongs to the dialog element too, so "over the popup" means inside the window's own box.
    pop.addEventListener("pointermove", (e) => { if (e.pointerType === "mouse" && over(e) !== holds.has("hover")) hold("hover", over(e)); });
    pop.addEventListener("pointerleave", (e) => { if (e.pointerType === "mouse") hold("hover", false); });
    pop.addEventListener("focusin", (e) => { if (e.target !== pop && e.target.matches(":focus-visible")) hold("focus", true); });
    pop.addEventListener("focusout", (e) => { if (!pop.contains(e.relatedTarget) || e.relatedTarget === pop) hold("focus", false); });
    pop.addEventListener("touchstart", () => { clearTimeout(pop.touchTimer); hold("touch", true); }, { passive: true });
    pop.addEventListener("touchend", () => { pop.touchTimer = setTimeout(() => hold("touch", false), DELAY); }, { passive: true });

    // Swipe (touch, pen or a mouse drag): the track follows the finger, then settles on the next or previous offer.
    let start = null, moved = 0;
    viewport.addEventListener("pointerdown", (e) => {
      if (e.button) return;
      start = { x: e.clientX, y: e.clientY, w: viewport.clientWidth }; moved = 0;
      hold("drag", true);
    });
    viewport.addEventListener("pointermove", (e) => {
      if (!start) return;
      const dx = e.clientX - start.x;
      if (!moved && Math.abs(e.clientY - start.y) > Math.abs(dx)) { start = null; hold("drag", false); return; }  // scrolling
      if (Math.abs(dx) > 6) {
        moved = dx;
        if (!viewport.hasPointerCapture(e.pointerId)) viewport.setPointerCapture(e.pointerId);
        track.classList.add("is-dragging");
        track.style.transform = `translateX(calc(${-100 * at}% + ${dx}px))`;
      }
    });
    const release = () => {
      if (!start) return;
      const width = start.w; start = null;
      track.classList.remove("is-dragging");
      hold("drag", false);
      if (Math.abs(moved) > Math.min(60, width * 0.18)) show(at + (moved < 0 ? 1 : -1), true); else show(at);
    };
    viewport.addEventListener("pointerup", release);
    viewport.addEventListener("pointercancel", release);
    viewport.addEventListener("click", (e) => { if (Math.abs(moved) > 6) { e.preventDefault(); moved = 0; } }, true);  // a swipe is not a tap on the link
    document.addEventListener("visibilitychange", schedule);
    still.addEventListener?.("change", () => { stopped = still.matches || play.getAttribute("aria-pressed") === "true"; schedule(); });
  }

  function open() {
    if (document.querySelector("dialog[open]")) return;  // never on top of another window (sign-in, bag)
    pop.showModal();
    pop.focus({ preventScroll: true });  // the popup itself, so the slides keep moving until the shopper acts
    pausePhotos(true);
    holds.clear();  // the browser's own first focus inside the popup is not the shopper's doing
    show(0);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", open, { once: true }); else open();
})();
