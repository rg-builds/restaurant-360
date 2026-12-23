/* App behaviour: no framework, progressive enhancement (every action also works as a plain link/form). */
(() => {
  "use strict";
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));

  const csrf = () => {
    const m = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
    return m ? decodeURIComponent(m[1]) : ($("[name=csrfmiddlewaretoken]") || {}).value || "";
  };
  const H = { "X-Requested-With": "fetch" };

  async function getJSON(url, opts = {}) {
    const res = await fetch(url, { credentials: "same-origin", ...opts, headers: { ...H, ...(opts.headers || {}) } });
    const type = res.headers.get("content-type") || "";
    if (!type.includes("application/json")) throw new Error("Unexpected response");
    const data = await res.json();
    if (!res.ok || data.ok === false) throw Object.assign(new Error(data.error || "Request failed"), { data });
    return data;
  }
  const post = (url, body) =>
    getJSON(url, { method: "POST", body: body || new FormData(), headers: { "X-CSRFToken": csrf() } });

  /* ---------------- Toasts ---------------- */
  function toast(message, { action, timeout = 3500, tone } = {}) {
    let host = $("#toasts");
    if (!host) {
      host = document.createElement("div");
      host.id = "toasts";
      document.body.appendChild(host);
    }
    const el = document.createElement("div");
    el.className = "toast" + (tone === "error" ? " !bg-red-600" : "");
    el.setAttribute("role", "status");
    const span = document.createElement("span");
    span.className = "flex-1";
    span.textContent = message;
    el.appendChild(span);
    if (action) {
      const b = document.createElement("button");
      b.className = "font-bold text-brand-300 hover:text-brand-200";
      b.textContent = action.label;
      b.onclick = () => { action.onClick(); el.remove(); };
      el.appendChild(b);
    }
    host.appendChild(el);
    setTimeout(() => el.remove(), timeout);
  }
  window.toast = toast;

  /* ---------------- Live regions (soft auto-refresh) ---------------- */
  let liveBusy = false;
  async function refreshLive() {
    const regions = $$("[data-live]");
    if (!regions.length || liveBusy || document.hidden || $("dialog[open]")) return;
    liveBusy = true;
    try {
      const res = await fetch(location.href, { credentials: "same-origin", headers: { "X-Live": "1" } });
      if (res.redirected || !res.ok) return;
      const doc = new DOMParser().parseFromString(await res.text(), "text/html");
      regions.forEach((r) => {
        const fresh = doc.getElementById(r.id);
        if (fresh && fresh.innerHTML !== r.innerHTML) r.innerHTML = fresh.innerHTML;
      });
      document.dispatchEvent(new CustomEvent("live:updated"));
    } catch (_) { /* offline: keep showing last state */ } finally {
      liveBusy = false;
    }
  }
  window.refreshLive = refreshLive;
  function startLive() {
    const r = $("[data-live]");
    if (!r) return;
    const every = Math.max(5, parseInt(r.dataset.live || "10", 10)) * 1000;
    setInterval(refreshLive, every);
    document.addEventListener("visibilitychange", () => !document.hidden && refreshLive());
  }

  /* ---------------- Ticket / order timers ---------------- */
  function fmtElapsed(mins) {
    if (mins < 1) return "now";
    if (mins < 60) return mins + "m";
    return Math.floor(mins / 60) + "h " + (mins % 60) + "m";
  }
  function tickTimers() {
    const now = Date.now();
    $$("[data-since]").forEach((el) => {
      const t = Date.parse(el.dataset.since);
      if (isNaN(t)) return;
      const mins = Math.max(0, Math.floor((now - t) / 60000));
      el.textContent = fmtElapsed(mins);
      const box = el.closest("[data-warn]");
      if (box) {
        const warn = +box.dataset.warn || 10, late = +box.dataset.late || 20;
        const age = mins >= late ? "late" : mins >= warn ? "warn" : "fresh";
        box.dataset.age = age;
        el.classList.remove("age-fresh", "age-warn", "age-late");
        el.classList.add("age-" + age);
        const lab = $("[data-age-label]", box);
        if (lab) lab.hidden = age !== "late";
      }
    });
  }

  /* ---------------- Kitchen sound ---------------- */
  let lastNew = null;
  function beep() {
    try {
      const ctx = new (window.AudioContext || window.webkitAudioContext)();
      [0, 0.18].forEach((d) => {
        const o = ctx.createOscillator(), g = ctx.createGain();
        o.type = "sine"; o.frequency.value = 880;
        g.gain.setValueAtTime(0.0001, ctx.currentTime + d);
        g.gain.exponentialRampToValueAtTime(0.3, ctx.currentTime + d + 0.02);
        g.gain.exponentialRampToValueAtTime(0.0001, ctx.currentTime + d + 0.16);
        o.connect(g).connect(ctx.destination);
        o.start(ctx.currentTime + d); o.stop(ctx.currentTime + d + 0.17);
      });
    } catch (_) {}
  }
  function soundOn() { return localStorage.getItem("kdsSound") === "1"; }
  function paintSound() {
    $$("[data-sound-toggle]").forEach((b) => {
      b.setAttribute("aria-pressed", soundOn() ? "true" : "false");
      $$("[data-sound-on]", b).forEach((x) => (x.hidden = !soundOn()));
      $$("[data-sound-off]", b).forEach((x) => (x.hidden = soundOn()));
    });
  }
  function checkNewTickets() {
    const n = $$("[data-ticket-new]").length;
    if (lastNew !== null && n > lastNew && soundOn()) {
      beep();
      toast("New order in the kitchen");
    }
    lastNew = n;
  }

  /* ---------------- Guest cart ---------------- */
  function updateCart(data) {
    if (!data || !data.cart) return;
    const c = data.cart;
    $$("[data-cart-count]").forEach((e) => (e.textContent = c.count));
    $$("[data-cart-total]").forEach((e) => (e.textContent = c.total_display));
    $$("[data-cart-bar]").forEach((bar) => {
      const show = c.count > 0;
      if (show && bar.hidden) { bar.hidden = false; bar.classList.add("animate-slide-up"); }
      if (!show) bar.hidden = true;
    });
    $$("[data-item]").forEach((card) => {
      const id = card.dataset.item;
      const q = (c.qty && c.qty[id]) || 0;
      card.dataset.inCart = q > 0 ? "1" : "0";
      $$("[data-qty]", card).forEach((e) => (e.textContent = q));
      $$("[data-when-empty]", card).forEach((e) => (e.hidden = q > 0));
      $$("[data-when-added]", card).forEach((e) => (e.hidden = q === 0));
    });
    const badge = $("[data-cart-count]");
    if (badge) { badge.classList.remove("animate-pop"); void badge.offsetWidth; badge.classList.add("animate-pop"); }
  }

  async function cartAction(url, msg) {
    try {
      const data = await getJSON(url);
      updateCart(data);
      if (msg) toast(msg, { timeout: 1600 });
    } catch (e) {
      toast(e.message === "Unexpected response" ? "Couldn't update the cart" : e.message, { tone: "error" });
    }
  }

  /* ---------------- Customize sheet ---------------- */
  function sheetPrice(form) {
    const base = parseFloat(form.dataset.base || "0");
    let extra = 0;
    $$("input:checked", form).forEach((i) => (extra += parseFloat(i.dataset.price || "0")));
    const qtyEl = $("[name=qty]", form);
    const qty = qtyEl ? Math.max(1, parseInt(qtyEl.value || "1", 10)) : 1;
    const total = (base + extra) * qty;
    $$("[data-sheet-total]", form).forEach((e) => (e.textContent = "₹" + total.toFixed(total % 1 ? 2 : 0)));
  }

  async function openSheet(url) {
    const dlg = $("#sheet");
    if (!dlg) return (location.href = url);
    const body = $("[data-sheet-body]", dlg);
    body.innerHTML = '<div class="p-6 space-y-3"><div class="skeleton h-44"></div><div class="skeleton h-6 w-2/3"></div><div class="skeleton h-4 w-1/2"></div></div>';
    dlg.showModal();
    try {
      const res = await fetch(url + (url.includes("?") ? "&" : "?") + "sheet=1", { credentials: "same-origin", headers: H });
      body.innerHTML = await res.text();
      const form = $("form", body);
      if (form) sheetPrice(form);
    } catch (_) {
      dlg.close();
      location.href = url;
    }
  }

  /* ---------------- Menu: search, veg filter, scroll spy ---------------- */
  function applyMenuFilter() {
    const q = ($("#menu-search") || {}).value?.trim().toLowerCase() || "";
    const vegOnly = ($("#veg-only") || {}).checked;
    let shown = 0;
    $$("[data-cat]").forEach((sec) => {
      let any = false;
      $$("[data-item]", sec).forEach((it) => {
        const ok = (!q || it.dataset.name.includes(q)) && (!vegOnly || it.dataset.veg === "1");
        it.hidden = !ok;
        if (ok) { any = true; shown++; }
      });
      sec.hidden = !any;
    });
    const none = $("#menu-empty");
    if (none) none.hidden = shown > 0;
  }
  function scrollSpy() {
    const links = $$("[data-cat-link]");
    if (!links.length) return;
    const obs = new IntersectionObserver(
      (entries) => {
        entries.forEach((en) => {
          if (!en.isIntersecting) return;
          const id = en.target.id;
          links.forEach((l) => {
            const on = l.getAttribute("href") === "#" + id;
            l.classList.toggle("active", on);
            if (on) l.scrollIntoView({ inline: "center", block: "nearest", behavior: "smooth" });
          });
        });
      },
      { rootMargin: "-120px 0px -65% 0px" }
    );
    $$("[data-cat]").forEach((s) => obs.observe(s));
  }

  /* ---------------- Event wiring ---------------- */
  document.addEventListener("click", async (ev) => {
    const t = ev.target;

    const conf = t.closest("[data-confirm]");
    if (conf && !confirm(conf.dataset.confirm)) { ev.preventDefault(); ev.stopImmediatePropagation(); return; }

    const add = t.closest("[data-cart-add]");
    if (add) { ev.preventDefault(); return cartAction(add.getAttribute("href") || add.dataset.cartAdd, add.dataset.msg); }

    const sheetBtn = t.closest("[data-sheet-url]");
    if (sheetBtn) { ev.preventDefault(); return openSheet(sheetBtn.dataset.sheetUrl); }

    const act = t.closest("a[data-action]");
    if (act) {
      ev.preventDefault();
      act.classList.add("opacity-60", "pointer-events-none");
      try {
        const data = await getJSON(act.href);
        await refreshLive();
        if (data.message) {
          toast(data.message, data.undo_url ? {
            timeout: 6000,
            action: { label: "Undo", onClick: async () => { await getJSON(data.undo_url); refreshLive(); } },
          } : {});
        }
      } catch (e) {
        location.href = act.href;
      } finally {
        act.classList.remove("opacity-60", "pointer-events-none");
      }
      return;
    }

    const opener = t.closest("[data-open]");
    if (opener) { ev.preventDefault(); const d = document.getElementById(opener.dataset.open); d && d.showModal(); return; }

    if (t.closest("[data-close]")) { const d = t.closest("dialog"); d ? d.close() : history.back(); return; }
    if (t.tagName === "DIALOG") t.close(); // click on backdrop

    const snd = t.closest("[data-sound-toggle]");
    if (snd) {
      localStorage.setItem("kdsSound", soundOn() ? "0" : "1");
      paintSound();
      if (soundOn()) { beep(); toast("Sound on: you'll hear new orders"); }
      return;
    }

    const qtyBtn = t.closest("[data-qty-step]");
    if (qtyBtn) {
      const form = qtyBtn.closest("form"), inp = $("[name=qty]", form);
      inp.value = Math.max(1, Math.min(20, (+inp.value || 1) + +qtyBtn.dataset.qtyStep));
      $$("[data-qty-display]", form).forEach((e) => (e.textContent = inp.value));
      sheetPrice(form);
    }
  });

  document.addEventListener("change", async (ev) => {
    const t = ev.target;
    const form = t.closest("form[data-base]");
    if (form) sheetPrice(form);

    if (t.matches("input[data-toggle-url]")) {
      const row = t.closest("[data-row]");
      try {
        const data = await post(t.dataset.toggleUrl);
        t.checked = data.is_available;
        if (row) row.classList.toggle("opacity-60", !data.is_available);
        toast(data.message);
      } catch (e) {
        t.checked = !t.checked;
        toast("Couldn't update. Check your connection.", { tone: "error" });
      }
    }
    if (t.id === "veg-only") applyMenuFilter();

    if (t.matches("input[type=file][data-preview]")) {
      const img = document.getElementById(t.dataset.preview);
      const f = t.files && t.files[0];
      if (img && f) { img.src = URL.createObjectURL(f); img.hidden = false; }
    }
  });

  document.addEventListener("input", (ev) => {
    if (ev.target.id === "menu-search") applyMenuFilter();
  });

  document.addEventListener("submit", async (ev) => {
    const form = ev.target;
    if (form.matches("[data-sheet-form]")) {
      ev.preventDefault();
      const btn = $("button[type=submit]", form);
      btn && (btn.disabled = true);
      try {
        const data = await post(form.action, new FormData(form));
        updateCart(data);
        const dlg = form.closest("dialog");
        if (dlg) {
          dlg.close();
          toast(data.message || "Added to your order", { timeout: 1800 });
        } else if (form.dataset.return) {
          location.href = form.dataset.return;
        }
      } catch (e) {
        toast((e.data && e.data.error) || "Couldn't add this item", { tone: "error" });
      } finally {
        btn && (btn.disabled = false);
      }
    }
    if (form.matches("[data-once]")) {
      const btn = $("button[type=submit]", form);
      if (btn) { btn.disabled = true; btn.classList.add("opacity-70"); }
    }
  });

  document.addEventListener("live:updated", () => { tickTimers(); checkNewTickets(); });

  document.addEventListener("DOMContentLoaded", () => {
    $$("[data-toast]").forEach((e) => toast(e.dataset.toast, { tone: e.dataset.tone }));
    tickTimers();
    setInterval(tickTimers, 30000);
    checkNewTickets();
    paintSound();
    startLive();
    scrollSpy();
    applyMenuFilter();
  });
})();
