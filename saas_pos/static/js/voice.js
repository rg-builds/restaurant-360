// Voice waiter: browser speech-to-text and text-to-speech around a server-side LLM agent.
(() => {
  const root = document.getElementById("voice");
  if (!root) return;
  const $ = (s) => document.querySelector(s);
  const TURN = root.dataset.turnUrl;
  const RESET = root.dataset.resetUrl;
  const mic = $("#mic"), statusEl = $("#status"), log = $("#log"), bars = $("#bars");
  const handsfree = $("#handsfree");
  const LANGS = { hinglish: { rec: "en-IN", tts: ["en-IN", "hi-IN"] }, en: { rec: "en-IN", tts: ["en-IN", "en-GB", "en-US"] }, hi: { rec: "hi-IN", tts: ["hi-IN", "en-IN"] } };
  let lang = localStorage.getItem("voiceLang") || "hinglish";
  let state = "idle";
  let busy = false;

  const csrf = () => (document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/) || [])[1] || "";
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  function setState(s, text) {
    state = s;
    mic.dataset.state = s;
    statusEl.textContent = text;
    bars.style.opacity = s === "listening" || s === "speaking" ? "1" : "0";
    mic.setAttribute("aria-label", s === "listening" ? "Stop listening" : s === "speaking" ? "Stop speaking" : "Tap to talk");
  }

  // Animated level bars (decorative; driven by a timer, not the real audio level).
  let barTimer = null;
  function animateBars(on) {
    clearInterval(barTimer);
    const spans = bars.querySelectorAll("span");
    if (!on) { spans.forEach((b) => (b.style.height = "4px")); return; }
    barTimer = setInterval(() => spans.forEach((b) => (b.style.height = 4 + Math.random() * 20 + "px")), 110);
  }

  // ---- conversation log ----
  function bubble(who, html, { interim = false } = {}) {
    const li = document.createElement("li");
    if (who === "me") {
      li.className = "flex justify-end";
      li.innerHTML = `<div class="max-w-[82%] rounded-2xl rounded-tr-sm bg-stone-900 px-3.5 py-2.5 text-[15px] text-white ${interim ? "opacity-60" : ""}">${html}</div>`;
    } else if (who === "event") {
      li.className = "flex justify-center";
      li.innerHTML = `<span class="rounded-full bg-emerald-50 px-3 py-1 text-xs font-medium text-emerald-800 ring-1 ring-emerald-200">${html}</span>`;
    } else {
      li.className = "flex gap-2";
      li.innerHTML = `<span class="grid size-8 shrink-0 place-items-center rounded-full bg-brand-600 text-sm font-bold text-white">M</span><div class="max-w-[82%] rounded-2xl rounded-tl-sm bg-white px-3.5 py-2.5 text-[15px] shadow-sm ring-1 ring-stone-200/70">${html}</div>`;
    }
    log.appendChild(li);
    li.scrollIntoView({ behavior: "smooth", block: "end" });
    return li;
  }
  function typing() {
    return bubble("bot", `<span class="inline-flex gap-1 py-1"><span class="size-1.5 animate-bounce rounded-full bg-stone-400"></span><span class="size-1.5 animate-bounce rounded-full bg-stone-400 [animation-delay:.15s]"></span><span class="size-1.5 animate-bounce rounded-full bg-stone-400 [animation-delay:.3s]"></span></span>`);
  }

  // ---- cart ----
  function renderCart(cart, lines) {
    const bar = $("#cartbar");
    if (!cart || !cart.count) { bar.classList.add("hidden"); return; }
    bar.classList.remove("hidden");
    $("#cart-count").textContent = cart.count;
    $("#cart-total").textContent = cart.total_display;
    $("#cart-lines").innerHTML = (lines || []).map((l) =>
      `<li class="flex justify-between gap-3"><span>${l.qty} × ${esc(l.name)}${l.addons && l.addons.length ? `<span class="block text-xs text-stone-500">${l.addons.map(esc).join(", ")}</span>` : ""}</span><span class="shrink-0 font-medium">₹${Math.round(l.price * l.qty)}</span></li>`
    ).join("");
    bar.classList.add("animate-pop");
    setTimeout(() => bar.classList.remove("animate-pop"), 400);
  }
  $("#cart-toggle").addEventListener("click", () => $("#cart-lines").classList.toggle("hidden"));

  // ---- text to speech ----
  let voices = [];
  const loadVoices = () => (voices = window.speechSynthesis ? speechSynthesis.getVoices() : []);
  if (window.speechSynthesis) { loadVoices(); speechSynthesis.onvoiceschanged = loadVoices; }
  function pickVoice() {
    for (const code of LANGS[lang].tts) {
      const v = voices.find((x) => x.lang === code && /female|google|neural|natural/i.test(x.name)) || voices.find((x) => x.lang === code);
      if (v) return v;
    }
    return null;
  }
  function speak(text) {
    return new Promise((resolve) => {
      if (!window.speechSynthesis || !text) return resolve();
      speechSynthesis.cancel();
      const u = new SpeechSynthesisUtterance(text.replace(/₹\s?(\d+)/g, "$1 rupees"));
      const v = pickVoice();
      if (v) { u.voice = v; u.lang = v.lang; } else { u.lang = LANGS[lang].tts[0]; }
      u.rate = 1.04;
      u.onend = u.onerror = () => { animateBars(false); resolve(); };
      setState("speaking", "Speaking… tap to interrupt");
      animateBars(true);
      speechSynthesis.speak(u);
    });
  }

  // ---- speech to text ----
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  let rec = null, interimLi = null, finalText = "";
  if (!SR) $("#unsupported").classList.remove("hidden");

  function listen() {
    if (!SR || busy) return;
    if (window.speechSynthesis) speechSynthesis.cancel();
    rec = new SR();
    rec.lang = LANGS[lang].rec;
    rec.interimResults = true;
    rec.continuous = false;
    rec.maxAlternatives = 1;
    finalText = "";
    interimLi = null;
    rec.onstart = () => { setState("listening", "Listening…"); animateBars(true); };
    rec.onresult = (e) => {
      let interim = "";
      for (let i = e.resultIndex; i < e.results.length; i++) {
        const r = e.results[i];
        if (r.isFinal) finalText += r[0].transcript; else interim += r[0].transcript;
      }
      const show = (finalText + " " + interim).trim();
      if (!show) return;
      if (!interimLi) interimLi = bubble("me", esc(show), { interim: true });
      else interimLi.querySelector("div").textContent = show;
    };
    rec.onerror = (e) => {
      animateBars(false);
      if (e.error === "not-allowed" || e.error === "service-not-allowed") {
        setState("idle", "Mic blocked. Allow microphone access, or type below.");
      } else if (e.error === "no-speech") {
        setState("idle", "Didn't catch that. Tap the mic to try again.");
      } else {
        setState("idle", "Mic error: " + e.error);
      }
    };
    rec.onend = () => {
      animateBars(false);
      const text = finalText.trim();
      if (interimLi) interimLi.remove();
      if (text) send(text);
      else if (state === "listening") setState("idle", "Tap the mic and start talking");
    };
    try { rec.start(); } catch (_) { /* already started */ }
  }

  // ---- talk to the server ----
  async function send(text) {
    if (busy || !text) return;
    busy = true;
    bubble("me", esc(text));
    setState("thinking", "Thinking…");
    const dots = typing();
    let data;
    try {
      const res = await fetch(TURN, {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRFToken": csrf() },
        body: JSON.stringify({ text, lang }),
      });
      data = await res.json().catch(() => ({ ok: false, error: "Something went wrong." }));
    } catch (_) {
      data = { ok: false, error: "No connection. Check your internet and try again." };
    }
    dots.remove();
    busy = false;
    if (!data.ok) {
      bubble("bot", `<span class="text-red-700">${esc(data.error || "Something went wrong.")}</span>`);
      setState("idle", "Tap the mic to try again");
      return;
    }
    const evText = (ev) => typeof ev === "string" ? ev
      : ev.type === "added" ? `Added ${ev.qty} × ${ev.name}`
      : ev.type === "qty" ? `${ev.name}: now ${ev.qty}`
      : ev.type === "removed" ? `Removed ${ev.name}`
      : ev.type === "placed" ? `Order #${ev.order_id} sent to the kitchen` : "";
    (data.events || []).map(evText).filter(Boolean).forEach((t) => bubble("event", esc(t)));
    bubble("bot", esc(data.reply));
    renderCart(data.cart, data.lines);
    if (data.timing) {
      const llm = (data.timing.llm_ms || []).reduce((a, b) => a + b, 0);
      $("#latency").textContent = `Reply in ${(data.timing.total_ms / 1000).toFixed(1)} s · ${data.timing.llm_ms.length} model call${data.timing.llm_ms.length === 1 ? "" : "s"} (${(llm / 1000).toFixed(1)} s)`;
    }
    if (data.order) {
      const card = bubble("bot", `<p class="font-semibold">Order #${esc(data.order.id)} is on its way to the kitchen.</p><a href="${esc(data.order.url)}" class="btn btn-primary mt-2 w-full justify-center">Track my order</a>`);
      card.querySelector("div").classList.add("ring-emerald-300");
    }
    await speak(data.reply);
    if (data.order) { setState("idle", "Order placed. Enjoy your meal!"); return; }
    if (handsfree.checked && SR) listen();
    else setState("idle", "Tap the mic to reply");
  }

  // ---- controls ----
  mic.addEventListener("click", () => {
    if (state === "listening" && rec) { rec.stop(); return; }
    if (state === "speaking") { speechSynthesis.cancel(); setState("idle", "Tap the mic to reply"); if (handsfree.checked) listen(); return; }
    if (state === "thinking") return;
    listen();
  });

  document.querySelectorAll("[data-lang]").forEach((b) => {
    b.setAttribute("aria-pressed", String(b.dataset.lang === lang));
    b.addEventListener("click", () => {
      lang = b.dataset.lang;
      localStorage.setItem("voiceLang", lang);
      document.querySelectorAll("[data-lang]").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
    });
  });

  log.addEventListener("click", (e) => {
    const ex = e.target.closest(".example");
    if (ex) send(ex.textContent.replace(/["“”]/g, "").trim());
  });

  $("#typed").addEventListener("submit", (e) => {
    e.preventDefault();
    const input = $("#typed-input");
    const t = input.value.trim();
    input.value = "";
    send(t);
  });

  $("#reset").addEventListener("click", async () => {
    if (window.speechSynthesis) speechSynthesis.cancel();
    await fetch(RESET, { method: "POST", headers: { "X-CSRFToken": csrf() } }).catch(() => {});
    [...log.children].slice(1).forEach((li) => li.remove());
    setState("idle", "New chat. Tap the mic and start talking");
  });

  setState("idle", SR ? "Tap the mic and start talking" : "Type your order below");
})();
