/* Clothes rail: garments hang on a rail, turn and swing as it moves, open into a detail view and fly into the bag.
   No libraries. With reduced motion turned on, everything still works with simple fades. */
(() => {
  "use strict";
  const root = document.querySelector("[data-cr]");
  if (!root) return;
  const $ = (s, el = document) => el.querySelector(s);
  const $$ = (s, el = document) => [...el.querySelectorAll(s)];
  const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const phone = matchMedia("(max-width: 720px)");
  const sets = $$("[data-cr-set]", root), tabs = $$("[data-cr-tab]", root), meta = $(".cr__meta", root);
  const pieceUrl = (id) => root.dataset.pieceUrl.replace(/0\/$/, `${id}/`);
  const cache = new Map();
  let current = sets.find((s) => !s.hidden) || sets[0];
  let visible = false;

  /* ---------- Springs: every garment turns (rotateY) and swings (rotateZ) on its hook ---------- */
  const springs = new Map();
  function spring(piece) {
    if (!springs.has(piece)) {
      const i = Number(piece.style.getPropertyValue("--i")) || 0;
      springs.set(piece, { ry: 0, vy: 0, rz: 0, vz: 0, tilt: 0, k: 0.055 + (i % 4) * 0.008, phase: i * 1.7,
                           swing: $(".cr__swing", piece) });
    }
    return springs.get(piece);
  }
  const speed = new Map(); // track -> smoothed px per frame
  function kick(set, amount) { $$("[data-cr-piece]", set).forEach((p) => { spring(p).vy += amount; spring(p).vz -= amount / 6; }); }

  let raf = 0;
  function frame(t) {
    raf = 0;
    if (!visible || document.hidden) return;
    const track = $("[data-cr-track]", current);
    const v = speed.get(track) || 0;
    speed.set(track, v * 0.88);
    for (const piece of $$("[data-cr-piece]", current)) {
      const s = spring(piece);
      const targetY = Math.max(-38, Math.min(38, -v * 2.4)) + s.tilt;
      const targetZ = Math.max(-7, Math.min(7, v * 0.45)) + Math.sin(t * 0.0011 + s.phase) * 0.7;
      s.vy = (s.vy + (targetY - s.ry) * s.k) * 0.86;
      s.vz = (s.vz + (targetZ - s.rz) * s.k * 0.8) * 0.9;
      s.ry += s.vy;
      s.rz += s.vz;
      s.swing.style.setProperty("--ry", `${s.ry.toFixed(2)}deg`);
      s.swing.style.setProperty("--rz", `${s.rz.toFixed(2)}deg`);
    }
    raf = requestAnimationFrame(frame);
  }
  function run() { if (!calm && !raf && visible) raf = requestAnimationFrame(frame); }
  new IntersectionObserver((entries) => {
    visible = entries[0].isIntersecting;
    if (visible) { enter(current); run(); }
  }, { threshold: 0.15 }).observe(root);
  document.addEventListener("visibilitychange", run);

  /* ---------- Track: native scrolling (touch, trackpad, keyboard) plus mouse dragging with momentum ---------- */
  function setupTrack(set) {
    const track = $("[data-cr-track]", set);
    let last = track.scrollLeft, drag = null, glide = 0;
    track.addEventListener("scroll", () => {
      const d = track.scrollLeft - last;
      last = track.scrollLeft;
      speed.set(track, (speed.get(track) || 0) * 0.5 + d * 0.5);
      focusPieces(set);
      arrows(set);
      run();
    }, { passive: true });
    track.addEventListener("pointerdown", (e) => {
      if (e.pointerType !== "mouse" || e.button !== 0) return;
      cancelAnimationFrame(glide);
      drag = { x: e.clientX, left: track.scrollLeft, moved: false, v: 0, lastX: e.clientX, lastT: e.timeStamp };
    });
    window.addEventListener("pointermove", (e) => {
      if (!drag) return;
      const dx = e.clientX - drag.x;
      if (!drag.moved && Math.abs(dx) < 6) return;
      if (!drag.moved) { drag.moved = true; track.classList.add("is-dragging"); }
      track.scrollLeft = drag.left - dx;
      const dt = Math.max(1, e.timeStamp - drag.lastT);
      drag.v = (drag.lastX - e.clientX) / dt * 16;
      drag.lastX = e.clientX; drag.lastT = e.timeStamp;
    });
    window.addEventListener("pointerup", () => {
      if (!drag) return;
      const { moved, v } = drag;
      drag = null;
      if (!moved) return;
      track.addEventListener("click", (e) => { e.preventDefault(); e.stopPropagation(); }, { capture: true, once: true });
      setTimeout(() => track.classList.remove("is-dragging"), 0);
      let vel = calm ? 0 : v;
      const step = () => {
        if (Math.abs(vel) < 0.4) return;
        track.scrollLeft += vel;
        vel *= 0.94;
        glide = requestAnimationFrame(step);
      };
      glide = requestAnimationFrame(step);
    });
    $$(".cr__hang", set).forEach((hang) => {
      const s = spring(hang.closest("[data-cr-piece]"));
      hang.addEventListener("pointermove", (e) => {
        if (e.pointerType !== "mouse") return;
        const r = hang.getBoundingClientRect();
        s.tilt = ((e.clientX - r.left) / r.width - 0.5) * 34;
        run();
      });
      hang.addEventListener("pointerleave", () => { s.tilt = 0; });
    });
    $$("[data-cr-step]", set).forEach((b) => b.addEventListener("click", () => {
      const piece = $("[data-cr-piece]", set);
      const by = (piece.offsetWidth + 14) * (phone.matches ? 1 : 3) * Number(b.dataset.crStep);
      track.scrollBy({ left: by, behavior: calm ? "auto" : "smooth" });
    }));
    arrows(set);
  }
  function arrows(set) {
    const track = $("[data-cr-track]", set), [prev, next] = $$("[data-cr-step]", set);
    if (!prev) return;
    prev.disabled = track.scrollLeft < 4;
    next.disabled = track.scrollLeft + track.clientWidth > track.scrollWidth - 4;
  }
  // Phones: the garment in the middle is full size and shows its button; neighbours shrink a little.
  function focusPieces(set) {
    if (!phone.matches) return;
    const track = $("[data-cr-track]", set), mid = track.scrollLeft + track.clientWidth / 2;
    let best = null, bestD = Infinity;
    for (const p of $$("[data-cr-piece]", set)) {
      const d = Math.abs(p.offsetLeft + p.offsetWidth / 2 - mid);
      const f = Math.max(0, 1 - d / (p.offsetWidth * 1.1));
      $(".cr__swing", p).style.setProperty("--s", (0.84 + 0.16 * f).toFixed(3));
      p.classList.remove("is-center");
      if (d < bestD) { bestD = d; best = p; }
    }
    if (best) best.classList.add("is-center");
  }

  /* ---------- Campaign tabs: the rail empties to the left, the next campaign hangs in from the right ---------- */
  function enter(set) {
    if (set.classList.contains("is-in")) return;
    set.classList.add("is-in");
    if (!calm) kick(set, -9);
    focusPieces(set);
  }
  function show(index) {
    const next = sets[index];
    if (!next || next === current) return;
    close(true);
    const old = current;
    current = next;
    tabs.forEach((t, i) => { t.setAttribute("aria-selected", i === index); t.tabIndex = i === index ? 0 : -1; });
    meta.classList.add("is-swap");
    old.classList.add("is-out");
    setTimeout(() => {
      old.hidden = true;
      old.classList.remove("is-out", "is-in");
      root.className = root.className.replace(/cr--\w+/, `cr--${next.dataset.wall}`);
      $("span", meta).textContent = next.dataset.meta;
      meta.classList.remove("is-swap");
      next.hidden = false;
      void next.offsetWidth; // start the entrance from the hidden state
      enter(next);
      arrows(next);
      run();
    }, calm ? 0 : 480);
  }
  tabs.forEach((tab, i) => {
    tab.addEventListener("click", () => show(i));
    tab.addEventListener("keydown", (e) => {
      const step = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
      if (!step) return;
      e.preventDefault();
      const n = (i + step + tabs.length) % tabs.length;
      tabs[n].focus();
      show(n);
    });
  });

  /* ---------- Opening a piece ---------- */
  let open = null; // { set, piece, spot }
  async function openPiece(piece) {
    const set = piece.closest("[data-cr-set]");
    if (open) close(true);
    const stage = $(".cr__stage", set), detail = $("[data-cr-detail]", set), body = $("[data-cr-body]", set);
    const id = piece.dataset.id;
    let html = cache.get(id);
    if (!html) {
      try {
        const response = await fetch(pieceUrl(id), { headers: { "X-Requested-With": "fetch" } });
        if (!response.ok) throw new Error();
        html = await response.text();
        cache.set(id, html);
      } catch {
        location.href = $(".cr__more", body)?.href || "/";
        return;
      }
    }
    // A copy of the garment slides along the rail to the open position; the original waits, hidden, in the rail.
    const from = $(".cr__move", piece).getBoundingClientRect(), box = stage.getBoundingClientRect();
    const spot = document.createElement("div");
    spot.className = "cr__spot";
    spot.append($(".cr__move", piece).cloneNode(true));
    spot.style.cssText = `left:${from.left - box.left}px;top:${from.top - box.top}px;width:${from.width}px`;
    $$("button", spot).forEach((b) => { b.tabIndex = -1; b.removeAttribute("data-cr-open"); });
    set.style.setProperty("--cr-keep", `${$("[data-cr-track]", set).offsetHeight}px`);
    stage.append(spot);
    piece.classList.add("is-picked");
    set.classList.add("is-open");
    body.innerHTML = html;
    $$(".cr__line", body).forEach((el, n) => el.style.setProperty("--n", n));
    body.dispatchEvent(new CustomEvent("shop:setup", { bubbles: true }));
    detail.hidden = false;
    const scale = phone.matches ? 1.05 : Math.min(1.55, 430 / from.width);
    const targetX = phone.matches ? box.width / 2 : box.width * 0.27;
    const dx = targetX - (from.left - box.left + from.width / 2);
    if (!phone.matches) stage.style.minHeight = `${Math.max(from.height * scale + 70, detail.offsetHeight + 80)}px`;
    requestAnimationFrame(() => {
      spot.style.transform = `translateX(${dx}px) scale(${scale})`;
      detail.classList.add("is-shown");
    });
    open = { set, piece, spot, stage, detail };
    $("[data-cr-back]", set).focus({ preventScroll: true });
    if (phone.matches) detail.scrollIntoView({ behavior: calm ? "auto" : "smooth", block: "nearest" });
  }
  function close(now = false) {
    if (!open) return;
    const { set, piece, spot, stage, detail } = open;
    open = null;
    detail.classList.remove("is-shown");
    spot.style.transform = "";
    const finish = () => {
      spot.remove();
      piece.classList.remove("is-picked");
      set.classList.remove("is-open");
      stage.style.minHeight = "";
      detail.hidden = true;
      if (!now) $(".cr__hang", piece).focus({ preventScroll: true });
    };
    if (now || calm) finish(); else setTimeout(finish, 650);
  }
  root.addEventListener("click", (e) => {
    const opener = e.target.closest("[data-cr-open]");
    if (opener) openPiece(opener.closest("[data-cr-piece]"));
    else if (e.target.closest("[data-cr-back]")) close();
  });
  // Escape closes the piece, but not while the bag (a dialog) is open: there it only closes the bag.
  root.addEventListener("keydown", (e) => { if (e.key === "Escape" && open && !document.querySelector("dialog[open]")) close(); });

  /* ---------- Into the bag: the garment flies to the bag icon, then the bag opens ---------- */
  root.addEventListener("shop:added", (e) => {
    if (calm || !open) return;
    const img = $(".cr__img", open.spot), bagIcon = [...document.querySelectorAll("[data-open-bag]")].find((a) => a.offsetParent);
    if (!img || !bagIcon) return;
    const a = img.getBoundingClientRect(), b = bagIcon.getBoundingClientRect();
    const flyer = img.cloneNode();
    flyer.style.cssText = `position:fixed;z-index:9999;left:${a.left}px;top:${a.top}px;width:${a.width}px;height:${a.height}px;object-fit:${getComputedStyle(img).objectFit};pointer-events:none;border-radius:8px`;
    document.body.append(flyer);
    const dx = b.left + b.width / 2 - (a.left + a.width / 2), dy = b.top + b.height / 2 - (a.top + a.height / 2);
    const flight = flyer.animate([
      { transform: "translate(0,0) scale(1) rotate(0)", opacity: 1 },
      { transform: `translate(${dx * 0.45}px, ${dy * 0.45 - 140}px) scale(.5) rotate(-8deg)`, opacity: 1, offset: 0.5 },
      { transform: `translate(${dx}px, ${dy}px) scale(.06) rotate(-18deg)`, opacity: 0.3 },
    ], { duration: 760, easing: "cubic-bezier(.5,0,.25,1)" });
    e.detail.waits.push(flight.finished.then(() => {
      flyer.remove();
      bagIcon.classList.add("cr__bump");
      setTimeout(() => bagIcon.classList.remove("cr__bump"), 500);
    }));
  });

  sets.forEach(setupTrack);
  phone.addEventListener("change", () => focusPieces(current));
})();
