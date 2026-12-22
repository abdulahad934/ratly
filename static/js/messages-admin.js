/* Dashboard Messages: insert product details, links and quotations into the reply.
   The chat itself is chat.js. */
(() => {
  const $ = (s, el = document) => el.querySelector(s);
  const reply = $("[data-reply]");
  const insert = (text) => {
    if (!reply || !text) return;
    reply.value = (reply.value.trim() ? reply.value.trimEnd() + "\n\n" : "") + text;
    reply.dispatchEvent(new Event("input", { bubbles: true }));
    reply.focus();
  };
  document.addEventListener("click", (e) => {
    const button = e.target.closest("[data-insert]");
    if (button) insert(button.dataset.insert);
    if (e.target.closest("[data-quote]")) {
      const v = (k) => ($(`[data-q="${k}"]`)?.value || "").trim();
      const qty = Number(v("qty")) || 0, price = Number(v("price")) || 0;
      const lines = ["Quotation:", `Quantity: ${qty.toLocaleString("en")}`, `Unit price: BDT ${price.toLocaleString("en", { minimumFractionDigits: 2 })}`,
        `Total: BDT ${(qty * price).toLocaleString("en", { minimumFractionDigits: 2 })}`, `Ready in: ${v("days") || "?"} days`];
      if (v("ship")) lines.push(`Shipping: ${v("ship")}`);
      insert(lines.join("\n"));
      e.target.closest("details").open = false;
    }
  });
})();
