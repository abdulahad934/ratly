/* Banners & Sliders hub (templates/dashboard/sliders.html): the homepage shown at its real width in a desktop and a
   phone frame, scaled down to fit. Both, Desktop or Phone; the offer popup on or off; Reload after a change. */
(() => {
  "use strict";
  const box = document.querySelector("[data-hub-preview]");
  if (!box) return;
  const frames = box.querySelector(".hub__frames");
  const popup = box.querySelector("[data-hub-popup]");
  const fit = () => box.querySelectorAll(".frame__box").forEach((f) => {
    const w = Number(f.dataset.frameW), h = Number(f.dataset.frameH), room = f.parentElement.clientWidth;
    if (!room) return;
    const scale = Math.min(1, room / w);
    f.style.setProperty("--scale", scale);
    f.style.width = `${w * scale}px`;
    f.style.height = `${h * scale}px`;
    const frame = f.querySelector("iframe");
    frame.style.width = `${w}px`;
    frame.style.height = `${h}px`;
  });
  const src = () => `/?preview=1${popup.checked ? "" : "&popup=0"}&t=${Date.now()}`;
  box.querySelectorAll("[data-hub-size]").forEach((b) => b.addEventListener("click", () => {
    box.querySelectorAll("[data-hub-size]").forEach((o) => o.setAttribute("aria-pressed", String(o === b)));
    frames.dataset.size = b.dataset.hubSize;
    fit();
  }));
  const reload = () => box.querySelectorAll("iframe").forEach((f) => { f.src = src(); });
  popup.addEventListener("change", reload);
  box.querySelector("[data-hub-reload]").addEventListener("click", reload);
  new ResizeObserver(fit).observe(frames);
  fit();
})();
