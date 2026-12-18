/* Dashboard Messages: insert product details, links and quotations into the reply; show new messages
   while the conversation is open (polling every 8 seconds, only while the tab is visible). */
(() => {
  const $ = (s, el = document) => el.querySelector(s);
  const reply = $("[data-reply]");
  const insert = (text) => {
    if (!reply || !text) return;
    reply.value = (reply.value.trim() ? reply.value.trimEnd() + "\n\n" : "") + text;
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
  const file = $("[data-file]");
  if (file) file.addEventListener("change", () => { $("[data-file-label]").textContent = file.files[0] ? file.files[0].name : "Attach photo or PDF"; });

  const chat = $("[data-chat]");
  if (!chat) return;
  chat.scrollTop = chat.scrollHeight;
  setInterval(async () => {
    if (document.visibilityState !== "visible") return;
    try {
      const r = await fetch(`${chat.dataset.updates}?after=${chat.dataset.last}`, { headers: { "X-Requested-With": "fetch" } });
      if (!r.ok) return;
      const data = await r.json();
      if (data.html.trim()) { chat.insertAdjacentHTML("beforeend", data.html); chat.scrollTop = chat.scrollHeight; }
      chat.dataset.last = data.last;
      const upto = data.read_upto[0];
      if (upto) chat.querySelectorAll("li.is-mine [data-receipt]").forEach((el) => { if (Number(el.closest("li").dataset.message) <= upto) el.textContent = "Read"; });
    } catch { /* try again next time */ }
  }, 8000);
})();
