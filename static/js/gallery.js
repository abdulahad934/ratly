/* Product photo manager: drag and drop (or arrow buttons) to order photos, main photo, preview size. */
(() => {
  const $ = (s, root = document) => root.querySelector(s);
  const $$ = (s, root = document) => [...root.querySelectorAll(s)];

  const list = $("[data-sortable]");
  if (list) {
    const items = () => $$("[data-item]", list);
    // The order inputs follow the list; the first photo is the main photo.
    const sync = () => items().forEach((item, i) => {
      $("[data-order]", item).value = i;
      $("[data-num]", item).textContent = i + 1;
      $("[data-primary]", item).checked = i === 0;
      item.classList.toggle("is-main", i === 0);
    });
    let dragged = null;
    list.addEventListener("dragstart", (e) => {
      dragged = e.target.closest("[data-item]");
      if (!dragged) return;
      dragged.classList.add("is-dragging");
      e.dataTransfer.effectAllowed = "move";
    });
    list.addEventListener("dragover", (e) => {
      if (!dragged) return;
      e.preventDefault();
      const over = e.target.closest("[data-item]");
      if (!over || over === dragged) return;
      const box = over.getBoundingClientRect();
      const after = (e.clientY - box.top) / box.height > 0.5 || (e.clientX - box.left) / box.width > 0.5;
      over[after ? "after" : "before"](dragged);
    });
    list.addEventListener("dragend", () => { if (dragged) dragged.classList.remove("is-dragging"); dragged = null; sync(); });
    list.addEventListener("click", (e) => {
      const button = e.target.closest("[data-move]");
      if (!button) return;
      const item = button.closest("[data-item]"), all = items(), i = all.indexOf(item);
      const j = i + Number(button.dataset.move);
      if (j < 0 || j >= all.length) return;
      if (j < i) all[j].before(item); else all[j].after(item);
      sync();
      button.focus();
    });
    list.addEventListener("change", (e) => {
      if (!e.target.matches("[data-primary]")) return;
      list.prepend(e.target.closest("[data-item]"));
      sync();
    });
    sync();
  }

  const frame = $("[data-preview-frame]");
  $$("[data-preview-size]").forEach((button) => button.addEventListener("click", () => {
    $$("[data-preview-size]").forEach((b) => { const on = b === button; b.classList.toggle("is-on", on); b.setAttribute("aria-pressed", on); });
    frame.classList.toggle("is-phone", button.dataset.previewSize === "mobile");
  }));
})();
