/* Facebook Pixel and Google Analytics. Loaded only when their IDs are set in Dashboard > Settings. */
(function () {
  "use strict";
  var body = document.body, pixel = body.dataset.pixel, ga = body.dataset.ga;
  function load(src) { var s = document.createElement("script"); s.async = true; s.src = src; document.head.appendChild(s); }
  if (pixel) {
    var fbq = window.fbq = function () { fbq.callMethod ? fbq.callMethod.apply(fbq, arguments) : fbq.queue.push(arguments); };
    if (!window._fbq) window._fbq = fbq;
    fbq.push = fbq; fbq.loaded = true; fbq.version = "2.0"; fbq.queue = [];
    load("https://connect.facebook.net/en_US/fbevents.js");
    fbq("init", pixel);
    fbq("track", "PageView");
  }
  if (ga) {
    window.dataLayer = window.dataLayer || [];
    window.gtag = function () { window.dataLayer.push(arguments); };
    window.gtag("js", new Date());
    window.gtag("config", ga);
    load("https://www.googletagmanager.com/gtag/js?id=" + encodeURIComponent(ga));
  }
  // A completed order: counted once per order, even if the page is opened again.
  var done = document.querySelector("[data-purchase]");
  if (done) {
    var key = "purchase:" + done.dataset.order, value = parseFloat(done.dataset.value);
    try { if (localStorage.getItem(key)) return; localStorage.setItem(key, "1"); } catch (e) { /* private mode */ }
    if (pixel) window.fbq("track", "Purchase", { value: value, currency: "BDT" });
    if (ga) window.gtag("event", "purchase", { transaction_id: done.dataset.order, value: value, currency: "BDT" });
  }
})();
