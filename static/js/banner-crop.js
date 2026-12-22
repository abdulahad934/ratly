/* Crop preview on the banner editor (templates/dashboard/_banner_crop.html): shows the chosen pictures, headline and
   button as the homepage hero crops them on a desktop and on a phone. Files are read in the browser only. */
(() => {
  "use strict";
  const box = document.querySelector("[data-crop]");
  const form = box && box.closest("form");
  if (!box || !form) return;
  const field = (name) => form.querySelector(`[name="${name}"]`);
  const urls = { image: box.dataset.image, mobile: box.dataset.mobile, product: box.dataset.product };
  const placement = field("placement");
  function draw() {
    const hero = !placement || placement.value === "hero";
    box.hidden = !hero;
    const desktop = urls.image, phone = urls.mobile || urls.image;
    box.querySelectorAll("[data-crop-photo]").forEach((img) => {
      const src = img.dataset.cropPhoto === "desktop" ? desktop : phone;
      if (src) img.src = src; else img.removeAttribute("src");
      img.hidden = !src;
    });
    box.querySelector("[data-crop-which]").textContent = urls.mobile ? "phone picture" : "background picture";
    box.querySelectorAll("[data-crop-product]").forEach((img) => { if (urls.product) img.src = urls.product; img.hidden = !urls.product; });
    const tone = field("text_tone")?.value || "dark";
    box.querySelectorAll("[data-crop-copy]").forEach((c) => { c.hidden = tone === "none"; c.dataset.tone = tone; });
    box.querySelectorAll("[data-crop-title]").forEach((t) => { t.textContent = field("title")?.value || "Headline"; });
    box.querySelectorAll("[data-crop-button]").forEach((t) => { t.textContent = field("button_text")?.value || "Shop now"; });
    box.querySelector("[data-crop-empty]").hidden = Boolean(desktop);
  }
  const files = { image: "image", mobile_image: "mobile", product_image: "product" };
  Object.entries(files).forEach(([name, key]) => field(name)?.addEventListener("change", (e) => {
    const file = e.target.files && e.target.files[0];
    if (!file) return;
    if (urls[key] && urls[key].startsWith("blob:")) URL.revokeObjectURL(urls[key]);
    urls[key] = URL.createObjectURL(file);
    draw();
  }));
  ["title", "button_text", "text_tone", "placement"].forEach((n) => {
    field(n)?.addEventListener("input", draw);
    field(n)?.addEventListener("change", draw);
  });
  draw();
})();
