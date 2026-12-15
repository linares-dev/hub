"use strict";
// Página móvil de la bandeja: autocontenida (sin /static), token de dispositivo en localStorage, sondeo ligero de la revisión.
(() => {
  const KEY = "hub.inbox.token";
  const app = document.getElementById("app"), statusEl = document.getElementById("status"), toasts = document.getElementById("toasts");
  let token = null, rev = null, busy = false;
  // iOS: la web anclada a inicio tiene su propio almacenamiento, separado de Safari (hay que vincularla desde dentro)
  const standalone = navigator.standalone === true || (window.matchMedia && matchMedia("(display-mode: standalone)").matches);
  const isIOS = /iPhone|iPad|iPod/.test(navigator.userAgent);
  try { token = localStorage.getItem(KEY); } catch (_) { /* modo privado */ }

  const h = (tag, props = {}, ...kids) => {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(props)) {
      if (v == null || v === false) continue;
      if (k === "class") el.className = v; else if (k.startsWith("on")) el.addEventListener(k.slice(2).toLowerCase(), v);
      else if (v === true) el.setAttribute(k, ""); else el.setAttribute(k, v);
    }
    kids.flat().forEach((c) => { if (c != null && c !== false) el.append(c.nodeType ? c : document.createTextNode(String(c))); });
    return el;
  };
  const toast = (msg) => { const t = h("div", { class: "toast" }, msg); toasts.append(t); setTimeout(() => t.remove(), 3500); };
  const setStatus = (txt, err) => { statusEl.textContent = txt; statusEl.className = "status" + (err ? " err" : ""); };
  const fmtSize = (n) => (n > 1048576 ? `${(n / 1048576).toFixed(1)} MB` : n > 1024 ? `${Math.round(n / 1024)} KB` : `${n} B`);
  const fmtDate = (iso) => new Date(iso).toLocaleString("es-ES", { timeZone: "Europe/Madrid", day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
  const safeUrl = (u) => { try { const x = new URL(u); return x.protocol === "http:" || x.protocol === "https:" ? x.href : null; } catch (_) { return null; } };

  function unpair(msg) {
    try { localStorage.removeItem(KEY); } catch (_) { /* nada */ }
    token = null; rev = null; setStatus("Sin vincular", true);
    const input = h("input", { id: "pairCode", type: "text", inputmode: "text", autocapitalize: "characters", autocomplete: "off", autocorrect: "off", spellcheck: "false",
      maxlength: "200", placeholder: "ABCD-EFGH", "aria-label": "Código de vinculación de 8 caracteres" });
    const go = h("button", { class: "btn", type: "button", onClick: async () => {
      const v = input.value.trim(); if (!v) { input.focus(); return; }
      go.disabled = true; await pairWith(v); go.disabled = false;
      if (token) { await render(); startPolling(); }
    } }, "Vincular");
    input.addEventListener("keydown", (e) => { if (e.key === "Enter") go.click(); });
    app.replaceChildren(h("section", { class: "card" }, h("h2", {}, "Sin vincular"),
      h("p", {}, msg || "Este móvil no está vinculado a la bandeja."),
      standalone ? h("p", { class: "muted small" }, "Esta app anclada guarda su propia vinculación, separada de Safari: hay que vincularla desde aquí.") : null,
      h("p", { class: "muted small" }, "En el PC abre Hub → Bandeja → «Vincular móvil» y escribe aquí el código de 8 caracteres (caduca a los 2 minutos)."
        + (standalone ? "" : " También puedes escanear el QR con la cámara del iPhone.")),
      h("label", { class: "muted small", for: "pairCode" }, "Código"), input, h("div", { class: "row" }, go)));
  }

  async function api(path, opts = {}) {
    const headers = Object.assign({}, opts.headers || {}, token ? { Authorization: `Bearer ${token}` } : {});
    if (opts.json !== undefined) { headers["Content-Type"] = "application/json"; opts.body = JSON.stringify(opts.json); }
    const res = await fetch(`/inbox/m/api${path}`, { method: opts.method || "GET", headers, body: opts.body });
    if (res.status === 401) { unpair("Este dispositivo ya no está vinculado (revocado o caducado)."); throw new Error("401"); }
    if (!res.ok) { let m = res.statusText; try { m = (await res.json()).detail || m; } catch (_) { /* sin cuerpo */ } throw new Error(m); }
    return opts.raw ? res : res.status === 204 ? null : res.json();
  }

  async function pairWith(raw) {
    const ua = navigator.userAgent;
    const name = (/iPhone/.test(ua) ? "iPhone" : /iPad/.test(ua) ? "iPad" : /Android/.test(ua) ? "Android" : "Móvil") + (standalone ? " (app anclada)" : "");
    try {
      const res = await fetch("/inbox/m/api/pair", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ code: raw, name }) });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || res.statusText);
      token = data.token; try { localStorage.setItem(KEY, token); } catch (_) { /* nada */ }
      toast("Móvil vinculado");
    } catch (e) { unpair(`No se pudo vincular: ${e.message}`); }
  }

  async function pairFromHash() {
    const m = /^#pair=([A-Za-z0-9_-]+)$/.exec(location.hash);
    if (!m) return;
    history.replaceState(null, "", location.pathname);       // el código no se queda en la barra ni en el historial
    await pairWith(m[1]);
  }

  function composer(onSent) {
    const ta = h("textarea", { id: "txt", placeholder: "Texto o enlace para el PC…", "aria-label": "Texto o enlace", maxlength: "100000" });
    const file = h("input", { type: "file", multiple: true, hidden: true, onChange: () => { upload([...file.files]); file.value = ""; } });
    const bar = h("div", { class: "progress" }, h("i"));
    const send = h("button", { class: "btn", type: "button", onClick: async () => {
      const text = ta.value.trim(); if (!text) { ta.focus(); return; }
      send.disabled = true;
      try { await api("/text", { method: "POST", json: { text } }); ta.value = ""; toast("Enviado al PC"); await onSent(); } catch (e) { if (e.message !== "401") toast(e.message); }
      send.disabled = false;
    } }, "Enviar al PC");
    function upload(files) {
      files.reduce((p, f) => p.then(() => new Promise((resolve) => {
        const fd = new FormData(); fd.append("file", f, f.name);
        const x = new XMLHttpRequest(); x.open("POST", "/inbox/m/api/file"); x.setRequestHeader("Authorization", `Bearer ${token}`);
        bar.style.display = "block";
        x.upload.onprogress = (ev) => { if (ev.lengthComputable) bar.firstChild.style.width = `${Math.round((ev.loaded / ev.total) * 100)}%`; };
        x.onload = async () => {
          bar.style.display = "none"; bar.firstChild.style.width = "0";
          if (x.status === 201) { toast(`Enviado: ${f.name}`); await onSent(); }
          else if (x.status === 401) unpair("Este dispositivo ya no está vinculado.");
          else { let m = x.statusText; try { m = JSON.parse(x.responseText).detail || m; } catch (_) { /* nada */ } toast(`${f.name}: ${m}`); }
          resolve();
        };
        x.onerror = () => { bar.style.display = "none"; toast(`${f.name}: sin conexión`); resolve(); };
        x.send(fd);
      })), Promise.resolve());
    }
    return h("section", { class: "card" }, h("label", { class: "lbl", for: "txt" }, "Enviar al PC"), ta,
      h("div", { class: "row" }, send, h("button", { class: "btn sec", type: "button", onClick: () => file.click() }, "Archivo"), file), bar);
  }

  async function copy(text) {
    try { await navigator.clipboard.writeText(text); toast("Copiado"); } catch (_) {
      const t = h("textarea", { style: "position:fixed;opacity:0" }); t.value = text; document.body.append(t); t.select();
      try { document.execCommand("copy"); toast("Copiado"); } catch (__) { toast("No se pudo copiar"); } t.remove();
    }
  }
  async function download(it) {
    try {
      const res = await api(`/items/${it.id}/file`, { raw: true }); const blob = await res.blob();
      const a = h("a", { href: URL.createObjectURL(blob), download: it.filename || "archivo" }); document.body.append(a); a.click();
      setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 4000);
    } catch (e) { if (e.message !== "401") toast(e.message); }
  }

  function itemView(it, reload) {
    const url = it.kind === "link" ? safeUrl(it.url) : null;
    const body = it.kind === "text" ? h("div", { class: "body" }, it.body)
      : it.kind === "link" ? h("div", { class: "body" }, url ? h("a", { href: url, target: "_blank", rel: "noopener noreferrer" }, it.url) : it.url)
      : h("div", {}, h("strong", {}, it.filename), h("span", { class: "muted small" }, `  ${fmtSize(it.size)}`));
    const acts = h("div", { class: "row" });
    if (it.kind !== "file") acts.append(h("button", { class: "btn sec sm", type: "button", onClick: () => copy(it.kind === "link" ? it.url : it.body) }, "Copiar"));
    if (it.kind === "file") acts.append(h("button", { class: "btn sm", type: "button", onClick: () => download(it) }, "Descargar"));
    acts.append(h("button", { class: "btn sec sm", type: "button", onClick: async () => { try { await api(`/items/${it.id}`, { method: "PATCH", json: { pinned: !it.pinned } }); reload(); } catch (_) { /* 401 ya gestionado */ } } }, it.pinned ? "Desfijar" : "Fijar"));
    acts.append(h("button", { class: "btn danger sm", type: "button", onClick: async () => { if (!confirm("¿Borrar este elemento?")) return; try { await api(`/items/${it.id}`, { method: "DELETE" }); reload(); } catch (_) { /* nada */ } } }, "Borrar"));
    return h("div", { class: "item" },
      h("div", { class: "meta" }, h("span", { class: "dir" }, it.direction === "pc2m" ? "PC → móvil" : "móvil → PC"), h("span", {}, fmtDate(it.created_at)), it.pinned ? h("span", { class: "pin" }, "fijado") : null,
        it.direction === "m2pc" && it.device ? h("span", {}, it.device) : null),
      body, acts);
  }

  async function render() {
    if (!token || busy) return; busy = true;
    try {
      const d = await api("/items"); rev = d.rev;
      const list = h("section", { class: "card" }, h("h2", {}, "Elementos"),
        d.items.length ? d.items.map((it) => itemView(it, render)) : h("div", { class: "empty" }, "Bandeja vacía. Envía algo desde aquí o desde el PC."),
        h("p", { class: "muted small" }, `${d.usage.count}/${d.usage.max_items} elementos · ${fmtSize(d.usage.bytes)} de ${fmtSize(d.usage.quota_bytes)} · caducan a los ${d.usage.ttl_days} días (lo fijado no).`));
      if (isIOS && !standalone) list.append(h("p", { class: "muted small" }, "Si anclas esta página a la pantalla de inicio, esa app se vincula aparte: en el PC pulsa «Vincular móvil» y escribe el código en la app anclada."));
      const keep = document.getElementById("txt")?.value;
      app.replaceChildren(composer(render), list);
      if (keep) document.getElementById("txt").value = keep;
      setStatus(d.device || "Vinculado", false);
    } catch (e) { if (e.message !== "401") setStatus("Sin conexión", true); }
    busy = false;
  }

  async function poll() {
    if (!token || document.hidden || busy) return;
    try { const r = await api("/rev"); if (r.rev !== rev) await render(); setStatus(statusEl.textContent === "Sin conexión" ? "Vinculado" : statusEl.textContent, false); } catch (e) { if (e.message !== "401") setStatus("Sin conexión", true); }
  }

  let pollTimer = null;
  function startPolling() { if (!pollTimer) pollTimer = setInterval(poll, 5000); }

  (async () => {
    await pairFromHash();
    if (!token) {
      if (!app.firstChild) unpair();
      window.addEventListener("hashchange", async () => { await pairFromHash(); if (token) { await render(); startPolling(); } });
      return;
    }
    await render();
    // si la página ya estaba abierta y se escanea otro QR, el cambio de #pair= no recarga: se vincula igual
    window.addEventListener("hashchange", async () => { await pairFromHash(); if (token) { rev = null; await render(); } });
    startPolling();
    document.addEventListener("visibilitychange", () => { if (!document.hidden) poll(); });
  })();
})();
