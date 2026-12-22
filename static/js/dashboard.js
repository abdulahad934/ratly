// Dashboard behaviour. No inline scripts (the Content Security Policy forbids them), no frameworks.
(function () {
  "use strict";
  var root = document.documentElement;
  var $ = function (sel, el) { return (el || document).querySelector(sel); };
  var $$ = function (sel, el) { return Array.prototype.slice.call((el || document).querySelectorAll(sel)); };
  var store = {
    get: function (k) { try { return localStorage.getItem(k); } catch (e) { return null; } },
    set: function (k, v) { try { localStorage.setItem(k, v); } catch (e) {} }
  };
  var typing = function (el) {
    return el && (el.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName));
  };

  // ---- Sidebar: collapse on desktop (remembered), slide-in on phones ----
  function toggleSide() {
    if (window.matchMedia("(max-width: 960px)").matches) {
      root.classList.toggle("side-open");
      return;
    }
    var collapsed = root.classList.toggle("side-collapsed");
    store.set("dash-side", collapsed ? "collapsed" : "open");
  }
  document.addEventListener("click", function (e) {
    if (e.target.closest("[data-collapse]")) toggleSide();
    else if (e.target.closest("[data-open-side]")) root.classList.add("side-open");
    else if (root.classList.contains("side-open") && !e.target.closest(".side")) root.classList.remove("side-open");
    var toggle = e.target.closest("[data-side-toggle]");
    if (toggle) toggle.setAttribute("aria-expanded", toggle.closest(".side__item").classList.toggle("is-open") ? "true" : "false");
  });
  $$(".side__nav [aria-current=page]").slice(0, 1).forEach(function (a) { a.scrollIntoView({ block: "nearest" }); });

  // ---- Theme ----
  function setThemeIcon() {
    var dark = root.getAttribute("data-theme") === "dark";
    $$("[data-theme-toggle]").forEach(function (b) { b.setAttribute("aria-pressed", dark ? "true" : "false"); });
  }
  document.addEventListener("click", function (e) {
    if (!e.target.closest("[data-theme-toggle]")) return;
    var next = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
    root.setAttribute("data-theme", next);
    store.set("admin-theme", next);
    setThemeIcon();
  });
  setThemeIcon();

  // ---- Menus (<details data-menu>): one open at a time, close on outside click or Escape ----
  document.addEventListener("click", function (e) {
    $$("details[data-menu][open]").forEach(function (d) { if (!d.contains(e.target)) d.removeAttribute("open"); });
  });
  document.addEventListener("toggle", function (e) {
    var d = e.target;
    if (!(d.matches && d.matches("details[data-menu]")) || !d.open) return;
    $$("details[data-menu][open]").forEach(function (o) { if (o !== d) o.removeAttribute("open"); });
  }, true);

  // ---- Toasts ----
  function dismiss(t) {
    t.classList.add("is-leaving");
    setTimeout(function () { t.remove(); }, 260);
  }
  function timed(t) {
    if (!t.classList.contains("toast--error") && !t.classList.contains("toast--warning")) setTimeout(function () { dismiss(t); }, 6000);
  }
  $$(".toast").forEach(timed);
  function say(text, kind) {
    var box = $(".toasts"), t = document.createElement("div"), span = document.createElement("span");
    if (!box) return;
    t.className = "toast toast--" + (kind || "info");
    span.textContent = text;
    t.appendChild(span);
    box.appendChild(t);
    setTimeout(function () { dismiss(t); }, 6000);
  }
  document.addEventListener("click", function (e) {
    var b = e.target.closest("[data-dismiss]");
    if (b) dismiss(b.closest(".toast"));
  });

  // ---- Confirm dialog for forms or buttons with data-confirm ----
  var confirmBox = $("#confirm");
  function ask(text, done) {
    if (!confirmBox || typeof confirmBox.showModal !== "function") { if (window.confirm(text)) done(); return; }
    $("[data-confirm-text]", confirmBox).textContent = text;
    $("[data-confirm-title]", confirmBox).textContent = "Please confirm";
    confirmBox.returnValue = "";
    confirmBox.showModal();
    confirmBox.addEventListener("close", function handler() {
      confirmBox.removeEventListener("close", handler);
      if (confirmBox.returnValue === "ok") done();
    });
  }
  document.addEventListener("submit", function (e) {
    var form = e.target, submitter = e.submitter;
    var text = (submitter && submitter.getAttribute("data-confirm")) || form.getAttribute("data-confirm");
    if (!text || form.dataset.confirmed) { delete form.dataset.confirmed; return; }
    e.preventDefault();
    e.stopPropagation();  // nothing else may send the form before the answer
    ask(text, function () {
      form.dataset.confirmed = "1";
      form.requestSubmit(submitter || undefined);  // the same button, so its name and value go along
      delete form.dataset.confirmed;
    });
  }, true);

  // ---- Side panel: a record opens beside its list ([data-panel] links). Without JavaScript, with Ctrl+click and from
  // "Open full page" the same link is the normal page, so every record keeps its own address. ----
  var panel = $("#panel");
  var parse = function (html) { return new DOMParser().parseFromString(html, "text/html"); };
  var pathOf = function (url) { return new URL(url, window.location.href).pathname; };

  function docked() { var d = $("#dock"); return d && d.offsetParent !== null ? d : null; }
  function bodyOf(box) { return $("[data-panel-body]", box); }
  function stateOf(box, html) { bodyOf(box).innerHTML = '<div class="panel-state">' + html + "</div>"; }

  function getPage(url, options) {
    return fetch(url, Object.assign({ credentials: "same-origin", headers: { "X-Requested-With": "fetch" } }, options || {}));
  }
  // Put a page's own content into the panel: its title, its buttons and everything below them.
  function fill(box, doc, url) {
    var content = $("#content", doc), body = bodyOf(box), old = $(".head", content), title = $("h1", content);
    $("[data-panel-title]", box).textContent = title ? title.textContent.trim() : "Details";
    var full = $("[data-panel-full]", box);
    full.href = url; full.hidden = false;
    var top = document.createElement("div"), sub = $(".head .sub", content), tools = $(".head__actions", content);
    top.className = "panel__sub";
    if (sub) top.appendChild(sub);
    if (tools && tools.children.length) top.appendChild(tools);
    $$(".crumbs", content).forEach(function (x) { x.remove(); });
    if (old) old.remove();
    body.innerHTML = "";
    if (top.children.length) body.appendChild(document.importNode(top, true));
    Array.prototype.slice.call(content.childNodes).forEach(function (n) { body.appendChild(document.importNode(n, true)); });
    $$('a.btn--outline', body).forEach(function (a) {  // "Cancel" leads back to the list, which is already here
      if (a.textContent.trim() === "Cancel") a.setAttribute("data-panel-close", "");
    });
    box.dataset.url = url;
    delete box.dataset.dirty;
    body.scrollTop = 0;
    if (window.htmx) window.htmx.process(body);
    init(body);
  }
  function mark(url) {
    $$("#results tr.is-open").forEach(function (r) { r.classList.remove("is-open"); });
    var a = url && $$("#results a[data-panel]").filter(function (x) { return pathOf(x.href) === pathOf(url); })[0];
    if (a) a.closest("tr").classList.add("is-open");
  }
  function closePanel(force) {
    var box = docked() || panel;
    if (box.dataset.dirty && !force) {
      ask("Leave without saving your changes?", function () { closePanel(true); });
      return;
    }
    delete box.dataset.dirty;
    mark(null);
    if (box === panel) { if (panel.open) panel.close(); return; }
    $("[data-panel-title]", box).textContent = "Details";
    $("[data-panel-full]", box).hidden = true;
    stateOf(box, "<p>Choose a row to see its details here.</p>");
  }
  var ticket = 0;
  function openRecord(url, quiet) {
    var box = docked() || panel;
    if (!box || !window.fetch) { window.location = url; return; }
    if (box.dataset.dirty) {
      ask("Leave without saving your changes?", function () { delete box.dataset.dirty; openRecord(url, quiet); });
      return;
    }
    var mine = ++ticket;
    if (box === panel && !panel.open) {
      panel.showModal();
      panel.appendChild($(".toasts"));  // messages must show above the open panel
    }
    $("[data-panel-title]", box).textContent = "Loading…";
    bodyOf(box).innerHTML = '<div class="skeleton skeleton--lines"></div>';
    bodyOf(box).setAttribute("aria-busy", "true");
    mark(url);
    getPage(url).then(function (r) {
      return r.text().then(function (html) { return { doc: parse(html), status: r.status, url: r.url }; });
    }).then(function (page) {
      if (mine !== ticket) return;
      if (page.status === 200 && !$("#content", page.doc)) { window.location = url; return; }  // signed out
      if (page.status !== 200) {
        $("[data-panel-title]", box).textContent = page.status === 403 ? "No access" : "Not available";
        stateOf(box, page.status === 403 ? "<p>Your role does not allow opening this record.</p>"
          : page.status === 404 ? "<p>This record no longer exists.</p>" : "<p>The record could not be loaded.</p>");
        return;
      }
      fill(box, page.doc, url);
      if (!quiet) $("[data-panel-title]", box).focus({ preventScroll: true });
    }).catch(function () {
      if (mine !== ticket) return;
      $("[data-panel-title]", box).textContent = "Not available";
      stateOf(box, '<p>The connection was lost.</p><button class="btn btn--small" type="button" data-panel-retry>Try again</button>');
      $("[data-panel-retry]", box).addEventListener("click", function () { openRecord(url); });
    }).finally(function () { if (mine === ticket) bodyOf(box).removeAttribute("aria-busy"); });
  }
  // The list behind the panel, redrawn in place: same filters, same page.
  function refreshList() {
    var results = $("#results");
    if (!results) return Promise.resolve();
    var opened = $$("[data-tree][aria-expanded=true]", results).map(function (b) { return b.dataset.tree; });
    return getPage(window.location.href).then(function (r) { return r.text(); }).then(function (html) {
      var doc = parse(html);
      ["#results", ".tabs", ".side__nav"].forEach(function (sel) {
        var now = $(".main " + sel) || $(sel), next = $(".main " + sel, doc) || $(sel, doc);
        if (!now || !next || now.closest("[data-panel-body]")) return;
        if (sel === ".side__nav") {  // only the counters change there
          $$(".side__row", now).forEach(function (row, i) {
            var from = $$(".side__row", next)[i], a = $(".side__badge", row), b = from && $(".side__badge", from);
            if (a && b) a.replaceWith(document.importNode(b, true)); else if (a) a.remove();
          });
          return;
        }
        var fresh = document.importNode(next, true);
        now.replaceWith(fresh);
        if (window.htmx) window.htmx.process(fresh);
        init(fresh);
      });
      opened.forEach(function (id) { var b = $('[data-tree="' + id + '"]'); if (b) b.click(); });
      var box = docked() || (panel && panel.open ? panel : null);
      if (box && box.dataset.url) mark(box.dataset.url);
    }).catch(function () {});
  }
  function tell(doc) {
    $$(".toasts .toast", doc).forEach(function (t) {
      var fresh = document.importNode(t, true);
      $(".toasts").appendChild(fresh);
      timed(fresh);
    });
  }
  function send(form, submitter) {
    var data = new FormData(form);
    if (submitter && submitter.name) data.append(submitter.name, submitter.value);
    var url = submitter && submitter.hasAttribute("formaction") ? submitter.formAction : form.getAttribute("action");
    var buttons = $$("button", form).filter(function (b) { return !b.disabled; });
    buttons.forEach(function (b) { b.disabled = true; });
    return getPage(url || form.dataset.page || window.location.href, { method: "POST", body: data }).then(function (r) {
      return r.text().then(function (html) { return { doc: parse(html), status: r.status, url: r.url }; });
    }).finally(function () { buttons.forEach(function (b) { b.disabled = false; }); });
  }
  function problem(status) {
    say(status === 403 ? "Your role does not allow this, or the page is out of date. Refresh and try again."
      : status === 429 ? "Too many changes in a short time. Please wait a minute."
      : "That could not be saved. Please check your connection and try again.", "error");
  }
  if (panel) {
    document.addEventListener("click", function (e) {
      var a = e.target.closest("a[data-panel]");
      if (e.defaultPrevented) return;
      if (e.target.closest("[data-panel-close]")) { e.preventDefault(); closePanel(); return; }
      if (!a) {  // anywhere on the row opens its record
        var row = e.target.closest("#results tbody tr");
        if (!row || e.target.closest("a, button, input, select, label, summary, form.cell-form") || String(window.getSelection())) return;
        a = $("a[data-panel]", row);
        if (!a) return;
      }
      if (e.ctrlKey || e.metaKey || e.shiftKey || e.altKey || e.button) return;
      e.preventDefault();
      openRecord(a.href);
    });
    panel.addEventListener("cancel", function (e) { if (panel.dataset.dirty) { e.preventDefault(); closePanel(); } });
    panel.addEventListener("click", function (e) { if (e.target === panel) closePanel(); });
    panel.addEventListener("close", function () {
      ticket++;
      document.body.appendChild($(".toasts"));
      bodyOf(panel).innerHTML = "";
      mark(null);
    });
    document.addEventListener("input", function (e) {
      var box = e.target.closest(".panel, .dock");
      if (box && e.target.form && e.target.form.method === "post") box.dataset.dirty = "1";
    });
    document.addEventListener("submit", function (e) {
      var form = e.target, box = form.closest(".panel, .dock");
      if (e.defaultPrevented || form.method !== "post") return;
      if (form.hasAttribute("data-inline")) {  // a switch or an order button inside the list
        e.preventDefault();
        var label = e.submitter && e.submitter.getAttribute("aria-label");
        send(form, e.submitter).then(function (page) {
          if (page.status !== 200) { problem(page.status); return; }
          tell(page.doc);
          return refreshList().then(function () {
            var same = label && $$("#results button").filter(function (b) { return b.getAttribute("aria-label") === label; })[0];
            if (same && !same.disabled) same.focus();
          });
        }).catch(function () { problem(0); });
        return;
      }
      if (!box || !$("[data-panel-body]", box).contains(form)) return;
      e.preventDefault();
      form.dataset.page = box.dataset.url;
      send(form, e.submitter).then(function (page) {
        var content = $("#content", page.doc);
        if (page.status !== 200 || !content) { problem(page.status); return; }
        tell(page.doc);
        delete box.dataset.dirty;
        if (pathOf(page.url) === window.location.pathname) closePanel(true);  // saved, and back to the list
        else if ($("#results", content) && !$("#results", bodyOf(box))) { window.location = page.url; return; }
        else fill(box, page.doc, page.url);
        var wrong = $(".has-error, .alert--error", box);
        if (wrong) wrong.scrollIntoView({ block: "center" });
        else refreshList();
      }).catch(function () { problem(0); });
    });
  }
  // On a wide screen the first record of a queue is open from the start.
  function openFirst() {
    var dock = docked(), first = $("#results a[data-panel]");
    if (dock && first && !dock.dataset.url) openRecord(first.href, true);
  }

  // ---- Sales chart: Revenue or Orders ----
  document.addEventListener("click", function (e) {
    var b = e.target.closest("[data-view]");
    if (!b) return;
    var card = b.closest("[data-views]");
    $$("[data-view]", card).forEach(function (x) { x.setAttribute("aria-pressed", x === b ? "true" : "false"); });
    $$("[data-view-panel]", card).forEach(function (p) { p.hidden = p.dataset.viewPanel !== b.dataset.view; });
  });

  // ---- Category tree: show or hide the subcategories of one row ----
  document.addEventListener("click", function (e) {
    var b = e.target.closest("[data-tree]");
    if (!b) return;
    var open = b.getAttribute("aria-expanded") !== "true";
    b.setAttribute("aria-expanded", open ? "true" : "false");
    $$('tr[data-parent="' + b.dataset.tree + '"]').forEach(function (r) { r.hidden = !open; });
  });

  // ---- Full screen ----
  document.addEventListener("click", function (e) {
    if (!e.target.closest("[data-fullscreen]")) return;
    if (document.fullscreenElement) { if (document.exitFullscreen) document.exitFullscreen(); }
    else if (document.documentElement.requestFullscreen) document.documentElement.requestFullscreen().catch(function () {});
  });

  // ---- Search palette (Ctrl+K or /) ----
  var palette = $("#search");
  function openSearch() {
    if (!palette || palette.open) return;
    palette.showModal();
    var input = $("input", palette);
    input.select();
  }
  document.addEventListener("click", function (e) {
    if (e.target.closest("[data-open-search]")) openSearch();
    if (palette && e.target === palette) palette.close(); // click on the backdrop
  });
  if (palette) {
    palette.addEventListener("keydown", function (e) {
      if (e.key === "Escape") { e.preventDefault(); palette.close(); return; } // one press, even with text typed
      var links = $$(".palette__results a", palette);
      if (!links.length || (e.key !== "ArrowDown" && e.key !== "ArrowUp" && e.key !== "Enter")) return;
      var current = links.indexOf($(".palette__results a.is-active", palette));
      if (e.key === "Enter") {
        if (current >= 0) { e.preventDefault(); window.location = links[current].href; }
        else if (links.length) { e.preventDefault(); window.location = links[0].href; }
        return;
      }
      e.preventDefault();
      var next = e.key === "ArrowDown" ? Math.min(links.length - 1, current + 1) : Math.max(0, current - 1);
      links.forEach(function (a) { a.classList.remove("is-active"); });
      links[next].classList.add("is-active");
      links[next].scrollIntoView({ block: "nearest" });
    });
  }

  // ---- Keyboard shortcuts ----
  var GO = { d: "/dashboard/", o: "/dashboard/orders/", p: "/dashboard/products/", s: "/dashboard/inventory/",
             c: "/dashboard/customers/", r: "/dashboard/reports/" };
  var pending = "", pendingTimer = null;
  function allowed(url) { return !!$('.side__nav a[href="' + url + '"]'); }
  document.addEventListener("keydown", function (e) {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); openSearch(); return; }
    if (e.ctrlKey || e.metaKey || e.altKey || typing(document.activeElement) || $("dialog[open]")) return;
    if (e.key === "/") { e.preventDefault(); openSearch(); return; }
    if (e.key === "?") { var keys = $("#keys"); if (keys) keys.showModal(); return; }
    if (e.key === "[") { toggleSide(); return; }
    if (e.key === "Escape") { root.classList.remove("side-open"); return; }
    var k = e.key.toLowerCase();
    if (pending === "g" && GO[k]) {
      pending = "";
      if (allowed(GO[k])) window.location = GO[k];
      return;
    }
    if (pending === "n") {
      pending = "";
      var quick = $('.menu__panel a[data-key="n ' + k + '"]');
      if (quick) window.location = quick.href;
      return;
    }
    if (k === "g" || k === "n") {
      pending = k;
      clearTimeout(pendingTimer);
      pendingTimer = setTimeout(function () { pending = ""; }, 1200);
    }
  });
  document.addEventListener("click", function (e) {
    if (!e.target.closest("[data-show-keys]")) return;
    var keys = $("#keys");
    if (keys) keys.showModal();
  });

  // ---- Bulk selection (tables inside form[data-bulk]) ----
  function updateBulk(form) {
    var boxes = $$('tbody input[type=checkbox]', form);
    var picked = boxes.filter(function (b) { return b.checked; });
    var bar = $("[data-bulkbar]", form);
    if (bar) {
      bar.hidden = picked.length === 0;
      var count = $("[data-bulk-count]", bar);
      if (count) count.textContent = picked.length;
    }
    var all = $("[data-check-all]", form);
    if (all) {
      all.checked = boxes.length > 0 && picked.length === boxes.length;
      all.indeterminate = picked.length > 0 && picked.length < boxes.length;
    }
    var total = $("[data-sum-total]", form);
    if (total) {
      var sum = picked.reduce(function (s, b) { return s + parseFloat(b.dataset.sum || 0) - parseFloat(b.dataset.minus || 0); }, 0);
      total.textContent = "৳" + sum.toLocaleString("en-IN", { maximumFractionDigits: 2 });
    }
  }
  document.addEventListener("change", function (e) {
    var form = e.target.closest("form[data-bulk]");
    if (!form) return;
    if (e.target.matches("[data-check-all]")) {
      $$('tbody input[type=checkbox]', form).forEach(function (b) { b.checked = e.target.checked; });
    }
    if (e.target.matches("[data-bulk-action]")) {
      $$("[data-bulk-extra]", form).forEach(function (el) { el.hidden = el.dataset.bulkExtra !== e.target.value; });
    }
    updateBulk(form);
  });
  function initBulk() { $$("form[data-bulk]").forEach(updateBulk); }
  document.addEventListener("click", function (e) {
    var b = e.target.closest("[data-print-selected]");
    if (!b) return;
    var form = b.closest("form");
    var ids = $$('tbody input[name=ids]:checked', form).map(function (i) { return i.value; });
    if (ids.length) window.open("/dashboard/orders/print/?kind=" + b.dataset.printSelected + "&ids=" + ids.join(","), "_blank", "noopener");
  });

  // ---- Auto-submit (e.g. rows per page) and printing ----
  document.addEventListener("change", function (e) {
    if (e.target.matches("[data-autosubmit]")) e.target.form.submit();
  });
  document.addEventListener("click", function (e) {
    if (e.target.closest("[data-print]")) window.print();
  });

  // ---- Courier booking: show only the fields of the chosen courier ----
  function courierFields(form) {
    var chosen = $("input[name=courier]:checked", form);
    var code = chosen ? chosen.value : "";
    $$("[data-for]", form).forEach(function (el) {
      var show = el.dataset.for === code;
      el.hidden = !show;
      $$("input", el).forEach(function (i) { i.disabled = !show; });
    });
  }
  document.addEventListener("change", function (e) {
    var form = e.target.closest("[data-courier-form]");
    if (form && e.target.name === "courier") courierFields(form);
  });

  // ---- Charts: tooltip from data-points, pointer and arrow keys ----
  function initChart(viz) {
    if (viz.dataset.ready) return;
    viz.dataset.ready = "1";
    var points;
    try { points = JSON.parse(viz.dataset.points || "[]"); } catch (e) { return; }
    if (!points.length) return;
    var svg = $("svg", viz), tip = $(".viz__tip", viz), cross = $(".cross", viz), dot = $(".dot", viz);
    var bars = $$(".bar", viz), index = -1;
    var vb = svg.viewBox.baseVal;
    function show(i) {
      index = Math.max(0, Math.min(points.length - 1, i));
      var p = points[index], box = svg.getBoundingClientRect(), scale = box.width / vb.width;
      var frame = viz.getBoundingClientRect();  // the chart may sit under a legend, or scroll sideways on phones
      var offsetX = box.left - frame.left + viz.scrollLeft, offsetY = box.top - frame.top + viz.scrollTop;
      var left = offsetX + p.x * scale, top = offsetY + p.y * scale;
      tip.hidden = false;
      tip.innerHTML = "";
      var label = document.createElement("span"); label.textContent = p.label;
      tip.appendChild(label);
      if (p.lines) {
        p.lines.forEach(function (pair) {
          var row = document.createElement("span"); row.className = "viz__row";
          var b = document.createElement("b"); b.textContent = pair[1];
          row.textContent = pair[0] + ": "; row.appendChild(b); tip.appendChild(row);
        });
      } else {
        var value = document.createElement("b"); value.textContent = p.value; tip.appendChild(value);
      }
      if (p.previous != null) {
        var prev = document.createElement("span"); prev.textContent = "Before: " + p.previous;
        tip.appendChild(prev);
      }
      var half = tip.offsetWidth / 2;
      tip.style.left = Math.max(offsetX + half, Math.min(offsetX + box.width - half, left)) + "px";
      tip.style.top = Math.max(tip.offsetHeight + 12, top) + "px";
      if (cross) { cross.setAttribute("x1", p.x); cross.setAttribute("x2", p.x); cross.removeAttribute("hidden"); }
      if (dot) { dot.setAttribute("cx", p.x); dot.setAttribute("cy", p.y); dot.removeAttribute("hidden"); }
      bars.forEach(function (b, n) { b.classList.toggle("is-hot", n === index); });
    }
    function hide() {
      tip.hidden = true;
      if (cross) cross.setAttribute("hidden", "");
      if (dot) dot.setAttribute("hidden", "");
      bars.forEach(function (b) { b.classList.remove("is-hot"); });
    }
    viz.addEventListener("pointermove", function (e) {
      var box = svg.getBoundingClientRect(), x = (e.clientX - box.left) * vb.width / box.width;
      var best = 0;
      points.forEach(function (p, n) { if (Math.abs(p.x - x) < Math.abs(points[best].x - x)) best = n; });
      show(best);
    });
    viz.addEventListener("pointerleave", hide);
    viz.addEventListener("blur", hide);
    viz.addEventListener("focus", function () { show(index < 0 ? points.length - 1 : index); });
    viz.addEventListener("keydown", function (e) {
      var step = { ArrowRight: 1, ArrowLeft: -1, Home: -points.length, End: points.length }[e.key];
      if (step === undefined) return;
      e.preventDefault();
      show((index < 0 ? points.length - 1 : index) + step);
    });
  }

  // ---- Product option suggestions for SKU boxes (debounced) ----
  var suggestTimer = null;
  document.addEventListener("input", function (e) {
    var input = e.target;
    if (!input.matches || !input.matches("[data-variant-search]")) return;
    clearTimeout(suggestTimer);
    var term = input.value.trim();
    if (term.length < 2 || term.indexOf(" · ") > 0) return;
    suggestTimer = setTimeout(function () {
      fetch(input.dataset.variantSearch + "?q=" + encodeURIComponent(term), { credentials: "same-origin" })
        .then(function (r) { return r.ok ? r.json() : { options: [] }; })
        .then(function (data) {
          var list = document.getElementById(input.getAttribute("list"));
          if (!list) return;
          list.innerHTML = "";
          data.options.forEach(function (text) {
            var o = document.createElement("option"); o.value = text; list.appendChild(o);
          });
        })
        .catch(function () {});
    }, 250);
  });

  // ---- Drag-and-drop file zones with previews ----
  function preview(zone, files) {
    var list = $("[data-preview]", zone);
    if (!list) return;
    list.innerHTML = "";
    Array.prototype.slice.call(files, 0, 24).forEach(function (f) {
      var li = document.createElement("li");
      if (/^image\//.test(f.type)) {
        var img = document.createElement("img");
        img.alt = "";
        img.src = URL.createObjectURL(f);
        img.onload = function () { URL.revokeObjectURL(img.src); };
        li.appendChild(img);
      }
      var name = document.createElement("span");
      name.textContent = f.name + (f.size > 8 * 1024 * 1024 ? " (too large)" : "");
      li.appendChild(name);
      list.appendChild(li);
    });
  }
  function initDrop(zone) {
    if (zone.dataset.ready) return;
    zone.dataset.ready = "1";
    var input = $("input[type=file]", zone);
    if (!input) return;
    ["dragenter", "dragover"].forEach(function (t) {
      zone.addEventListener(t, function (e) { e.preventDefault(); zone.classList.add("is-over"); });
    });
    ["dragleave", "drop"].forEach(function (t) {
      zone.addEventListener(t, function () { zone.classList.remove("is-over"); });
    });
    zone.addEventListener("drop", function (e) {
      e.preventDefault();
      if (!e.dataTransfer || !e.dataTransfer.files.length) return;
      input.files = input.multiple ? e.dataTransfer.files : (function () {
        var dt = new DataTransfer(); dt.items.add(e.dataTransfer.files[0]); return dt.files;
      })();
      preview(zone, input.files);
    });
    input.addEventListener("change", function () { preview(zone, input.files); });
  }

  // ---- Settings page: highlight the section in view ----
  function initSettingsNav() {
    var nav = $(".settings__nav");
    if (!nav || !("IntersectionObserver" in window) || !$('.settings__nav a[href^="#"]')) return;
    var links = $$('a[href^="#"]', nav);
    var seen = new IntersectionObserver(function (entries) {
      entries.forEach(function (en) {
        if (!en.isIntersecting) return;
        links.forEach(function (a) {
          if (a.getAttribute("href") === "#" + en.target.id) a.setAttribute("aria-current", "page");
          else a.removeAttribute("aria-current");
        });
      });
    }, { rootMargin: "-90px 0px -65% 0px" });
    links.forEach(function (a) { var t = document.querySelector(a.getAttribute("href")); if (t) seen.observe(t); });
  }

  // ---- Everything that must also run after htmx swaps in new content ----

  // Count-up for KPI figures. The server-rendered text is the truth: the last frame restores it exactly.
  var calm = window.matchMedia("(prefers-reduced-motion: reduce)");
  function countUp(el) {
    var text = el.textContent, m = text.match(/-?[\d,]+(\.\d+)?/);
    if (!m || calm.matches || el.dataset.counted) return;
    el.dataset.counted = "1";
    var target = parseFloat(m[0].replace(/,/g, "")), places = m[1] ? m[1].length - 1 : 0;
    if (!isFinite(target) || target === 0) return;
    var fmt = new Intl.NumberFormat("en-IN", { minimumFractionDigits: places, maximumFractionDigits: places, useGrouping: m[0].indexOf(",") > -1 || Math.abs(target) < 1000 });
    var before = text.slice(0, m.index), after = text.slice(m.index + m[0].length), start = null, span = 700;
    el.style.fontVariantNumeric = "tabular-nums";
    function frame(t) {
      if (start === null) start = t;
      var p = Math.min((t - start) / span, 1), eased = 1 - Math.pow(1 - p, 3);
      el.textContent = p < 1 ? before + fmt.format(target * eased) + after : text;
      if (p < 1) requestAnimationFrame(frame);
    }
    requestAnimationFrame(frame);
  }

  // Reorder lists ([data-layout]) with the up/down buttons; the hidden "order" inputs move with each row.
  function layoutButtons(list) {
    var rows = $$(":scope > li", list);
    rows.forEach(function (li, i) {
      var b = $$("[data-move]", li);
      if (b[0]) b[0].disabled = i === 0;
      if (b[1]) b[1].disabled = i === rows.length - 1;
    });
  }
  document.addEventListener("click", function (e) {
    var btn = e.target.closest("[data-move]");
    if (!btn) return;
    var li = btn.closest("li"), list = li && li.parentElement;
    if (!list || !list.hasAttribute("data-layout")) return;
    var up = btn.getAttribute("data-move") === "-1", other = up ? li.previousElementSibling : li.nextElementSibling;
    if (!other) return;
    list.insertBefore(li, up ? other : other.nextElementSibling);
    $$(".is-moved", list).forEach(function (x) { x.classList.remove("is-moved"); });
    li.classList.add("is-moved");
    layoutButtons(list);
    var same = $("[data-move=\"" + (up ? "-1" : "1") + "\"]", li);
    (same && !same.disabled ? same : btn.parentElement.querySelector("button:not(:disabled)") || btn).focus();
  });

  function init(scope) {
    $$("[data-count]", scope).forEach(countUp);
    $$("[data-layout]", scope).forEach(layoutButtons);
    $$(".viz", scope).forEach(initChart);
    $$("[data-dropzone]", scope).forEach(initDrop);
    $$("[data-courier-form]", scope).forEach(courierFields);
    initBulk();
  }
  document.addEventListener("htmx:afterSettle", function (e) { init(e.target); });
  document.addEventListener("htmx:beforeRequest", function (e) {
    var t = e.detail && e.detail.target;
    if (t && t.id === "results") t.setAttribute("aria-busy", "true");
  });
  document.addEventListener("htmx:responseError", function () {
    say("Something went wrong. Please refresh the page.", "error");
  });
  init(document);
  openFirst();
  initSettingsNav();
})();
