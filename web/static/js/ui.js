// Utilidades de interfaz sin dependencias. Todo el DOM se construye con nodos de texto (sin innerHTML con datos).
export function h(tag, props = {}, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "class") el.className = v;
    else if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2).toLowerCase(), v);
    else if (k === "value") el.value = v;
    else if (k === "checked" || k === "disabled" || k === "selected" || k === "multiple") el[k] = !!v;
    else if (k === "dataset") Object.assign(el.dataset, v);
    else el.setAttribute(k, v === true ? "" : v);
  }
  add(el, children);
  return el;
}
function add(el, children) {
  for (const c of children.flat(Infinity)) {
    if (c === null || c === undefined || c === false) continue;
    el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
}
export function clear(el) { while (el.firstChild) el.removeChild(el.firstChild); return el; }

export async function api(path, { method = "GET", json, form, raw = false } = {}) {
  const opts = { method, headers: {}, credentials: "same-origin" };
  if (json !== undefined) { opts.body = JSON.stringify(json); opts.headers["Content-Type"] = "application/json"; }
  if (form) opts.body = form;
  const res = await fetch(path, opts);
  if (!res.ok) {
    let msg = res.statusText;
    try { const d = await res.json(); msg = typeof d.detail === "string" ? d.detail : JSON.stringify(d.detail); } catch (_) { /* sin cuerpo */ }
    throw new Error(`${res.status}: ${msg}`);
  }
  if (raw) return res;
  if (res.status === 204) return null;
  return res.json();
}

export function saveBlob(blob, name) {
  const url = URL.createObjectURL(blob);
  const a = h("a", { href: url, download: name });
  document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
}
export async function downloadResponse(res, fallback) {
  const cd = res.headers.get("content-disposition") || "";
  const m = /filename="?([^";]+)"?/.exec(cd);
  saveBlob(await res.blob(), m ? m[1] : fallback);
}

export function toast(msg, kind = "info") {
  const box = document.getElementById("toasts");
  const t = h("div", { class: `toast ${kind === "err" ? "err" : kind === "warn" ? "warn" : ""}`, role: kind === "err" ? "alert" : "status" },
    kind === "err" || kind === "warn" ? icon("alert", 16) : h("span", { class: "led on" }), h("span", {}, msg));
  box.append(t);
  setTimeout(() => t.remove(), kind === "err" ? 8000 : 3500);
}
export async function guard(fn, okMsg) {
  try { const r = await fn(); if (okMsg) toast(okMsg, "ok"); return r; }
  catch (e) { toast(e.message || String(e), "err"); return undefined; }
}

export const eur = (cents) => new Intl.NumberFormat("es-ES", { style: "currency", currency: "EUR" }).format((cents || 0) / 100);
export function parseEuros(text) {   // "12,34" | "12.34" → 1234 (céntimos enteros, sin flotantes)
  const m = /^\s*(\d{1,9})(?:[.,](\d{1,2}))?\s*$/.exec(String(text));
  if (!m) return null;
  return parseInt(m[1], 10) * 100 + parseInt((m[2] || "0").padEnd(2, "0"), 10);
}
export const pad = (n) => String(n).padStart(2, "0");
export const isoDate = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
export const today = () => isoDate(new Date());

const NS = "http://www.w3.org/2000/svg";
export function svg(tag, attrs = {}, ...children) {
  const el = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
  for (const c of children.flat()) if (c !== null && c !== undefined) el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  return el;
}
// Gráficas propias en SVG. La serie 0 es roja; el resto, grises (clases .s0-.s3 del CSS compartido).
export function lineChart(series, { width = 480, height = 220, unit = "" } = {}) {
  const root = svg("svg", { class: "chart", viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": "gráfica de líneas" });
  const all = series.flatMap((s) => s.points);
  if (!all.length) { root.append(svg("text", { x: 10, y: 20 }, "Sin datos")); return root; }
  const labels = [...new Set(all.map((p) => p.x))].sort();
  const ys = all.map((p) => p.y), max = Math.max(...ys, 1), min = Math.min(0, ...ys);
  const L = 46, R = 10, T = 10, B = 26, w = width - L - R, hh = height - T - B;
  const X = (l) => L + (labels.length === 1 ? w / 2 : (labels.indexOf(l) / (labels.length - 1)) * w);
  const Y = (v) => T + hh - ((v - min) / (max - min || 1)) * hh;
  for (let i = 0; i <= 4; i++) {
    const v = min + ((max - min) * i) / 4, y = Y(v);
    root.append(svg("line", { class: "grid-line", x1: L, x2: width - R, y1: y, y2: y }), svg("text", { x: 4, y: y + 3 }, Math.round(v * 10) / 10 + unit));
  }
  const step = Math.ceil(labels.length / 6);
  labels.forEach((l, i) => { if (i % step === 0) root.append(svg("text", { x: X(l), y: height - 6, "text-anchor": i === labels.length - 1 && labels.length > 1 ? "end" : i === 0 ? "start" : "middle" }, l.slice(5))); });
  series.forEach((s, si) => {
    const cls = `s${Math.min(si, 3)}`;
    const pts = s.points.slice().sort((a, b) => (a.x < b.x ? -1 : 1));
    root.append(svg("polyline", { class: cls, points: pts.map((p) => `${X(p.x)},${Y(p.y)}`).join(" ") }));
    for (const p of pts) root.append(svg("circle", { class: cls, cx: X(p.x), cy: Y(p.y), r: 3 }, svg("title", {}, `${s.name}: ${p.y}${unit} (${p.x})`)));
  });
  return root;
}
export function legend(names) { return h("div", { class: "legend" }, names.map((n, i) => h("span", {}, h("i", { class: `s${Math.min(i, 3)}` }), n))); }
// Barras agrupadas. groups: [{label, values:[{name,v}]}]; el primer valor de cada grupo es rojo y los demás grises.
export function barChart(groups, { width = 480, height = 220, fmt = (v) => v } = {}) {
  const root = svg("svg", { class: "chart", viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": "gráfica de barras" });
  const max = Math.max(1, ...groups.flatMap((g) => g.values.map((v) => v.v)));
  const L = 8, B = 28, T = 14, w = width - L * 2, hh = height - B - T, gw = w / Math.max(groups.length, 1);
  groups.forEach((g, gi) => {
    const bw = Math.min(34, (gw - 10) / g.values.length);
    g.values.forEach((val, i) => {
      const bh = (val.v / max) * hh, x = L + gi * gw + (gw - bw * g.values.length) / 2 + i * bw;
      root.append(svg("rect", { class: `s${Math.min(i, 3)}`, x, y: T + hh - bh, width: bw - 2, height: bh, rx: 2 }, svg("title", {}, `${g.label} · ${val.name}: ${fmt(val.v)}`)));
    });
    root.append(svg("text", { x: L + gi * gw + gw / 2, y: height - 10, "text-anchor": "middle" }, g.label));
  });
  return root;
}
export function tabs(items, onSelect, active) {
  const bar = h("div", { class: "tabs", role: "tablist" });
  const draw = (cur) => {
    clear(bar);
    items.forEach(([id, label]) => bar.append(h("button", { role: "tab", "aria-selected": id === cur ? "true" : "false", onClick: () => { draw(id); onSelect(id); } }, label)));
  };
  draw(active || items[0][0]);
  return bar;
}

// ---------- Iconos propios (trazo, 24×24) ----------
const ICONS = {
  logo: '<circle cx="12" cy="12" r="8"/><path d="M12 1v5M12 18v5M1 12h5M18 12h5"/><rect x="10" y="10" width="4" height="4"/>',
  pdf: '<path d="M6 2h8l5 5v15H6z"/><path d="M14 2v5h5M9 13h7M9 17h7"/>',
  music: '<path d="M9 18V5l11-2v13"/><circle cx="6.5" cy="18" r="2.5"/><circle cx="17.5" cy="16" r="2.5"/>',
  calendar: '<rect x="3" y="5" width="18" height="16"/><path d="M3 10h18M8 2v5M16 2v5"/>',
  pulse: '<path d="M2 12h5l2.5-7 5 14 2.5-7H22"/>',
  euro: '<path d="M18 6a7 7 0 1 0 0 12M3 10h10M3 14h10"/>',
  terminal: '<rect x="2" y="4" width="20" height="16"/><path d="M6 9l3 3-3 3M12 15h5"/>',
  menu: '<path d="M3 6h18M3 12h18M3 18h18"/>',
  left: '<path d="M15 5l-7 7 7 7"/>', right: '<path d="M9 5l7 7-7 7"/>',
  x: '<path d="M5 5l14 14M19 5L5 19"/>',
  alert: '<path d="M12 3l10 18H2z"/><path d="M12 10v5M12 18v.5"/>',
  check: '<path d="M4 12l5 5L20 6"/>',
  upload: '<path d="M12 16V4M6 10l6-6 6 6M4 20h16"/>',
  download: '<path d="M12 4v12M6 10l6 6 6-6M4 20h16"/>',
  trash: '<path d="M4 7h16M9 7V4h6v3M6 7l1 14h10l1-14M10 11v6M14 11v6"/>',
  plus: '<path d="M12 4v16M4 12h16"/>',
  copy: '<rect x="8" y="8" width="13" height="13"/><path d="M16 8V3H3v13h5"/>',
  edit: '<path d="M4 20l1-5L16 4l4 4L9 19z"/>',
  search: '<circle cx="10" cy="10" r="6"/><path d="M15 15l6 6"/>',
  up: '<path d="M6 14l6-6 6 6"/>', down: '<path d="M6 10l6 6 6-6"/>', sort: '<path d="M8 9l4-4 4 4M8 15l4 4 4-4"/>',
  file: '<path d="M6 2h8l5 5v15H6z"/><path d="M14 2v5h5"/>',
  image: '<rect x="3" y="4" width="18" height="16"/><circle cx="9" cy="10" r="2"/><path d="M3 17l5-5 4 4 3-3 6 6"/>',
  database: '<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v14c0 1.7 3.6 3 8 3s8-1.3 8-3V5M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3"/>',
  minus: '<path d="M4 12h16"/>', fit: '<path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/>',
  refresh: '<path d="M20 12a8 8 0 1 1-3-6.2M20 4v5h-5"/>',
  settings: '<path d="M4 6h10M18 6h2M4 12h4M12 12h8M4 18h12M20 18h0"/><rect x="14" y="4" width="4" height="4"/><rect x="8" y="10" width="4" height="4"/><rect x="16" y="16" width="4" height="4"/>',
  inbox: '<path d="M3 13l3-8h12l3 8v6H3z"/><path d="M3 13h5l1 3h6l1-3h5"/>',
  snow: '<path d="M12 2v20M4.2 7l15.6 10M4.2 17L19.8 7"/><path d="M9.5 3.5L12 6l2.5-2.5M9.5 20.5L12 18l2.5 2.5M2.5 9.5L6.5 9l-.5-4M21.5 9.5L17.5 9l.5-4M2.5 14.5l4-.5-.5 4M21.5 14.5l-4-.5.5 4"/>',
  radar: '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="4.5"/><path d="M12 12l6-6M12 3v2M21 12h-2M12 21v-2M3 12h2"/>',
  flag: '<path d="M5 21V4M5 4h11l-2 4 2 4H5"/>',
  ball: '<circle cx="12" cy="12" r="9"/><path d="M12 7l4 3-1.5 5h-5L8 10z"/><path d="M12 7V3M16 10l4-1M14.5 15l2 4M9.5 15l-2 4M8 10L4 9"/>',
  bell: '<path d="M6 17V11a6 6 0 0 1 12 0v6l2 2H4z"/><path d="M10 21h4"/>',
};
export function icon(name, size = 20) {
  const el = svg("svg", { width: size, height: size, viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", "stroke-width": 1.6, "stroke-linecap": "square", "stroke-linejoin": "miter", "aria-hidden": "true", focusable: "false" });
  el.innerHTML = ICONS[name] || ICONS.file;   // contenido estático del propio código, nunca datos del usuario
  return el;
}

// ---------- Componentes ----------
export function pageHead({ prompt, title, lead }) {
  return h("div", { class: "page-head" }, h("div", { class: "prompt" }, prompt, h("span", { class: "caret", "aria-hidden": "true" })),
    h("h1", { class: "title" }, title), lead && h("p", { class: "lead" }, lead));
}
export function card(title, ...children) { return h("section", { class: "card" }, title && h("h2", { class: "mod" }, title), ...children); }
export function button(label, { variant = "primary", onClick, icon: ic, small, type = "button", disabled, ariaLabel } = {}) {
  const b = h("button", { type, class: `btn ${variant === "primary" ? "" : variant} ${small ? "sm" : ""}`.trim(), disabled, "aria-label": ariaLabel, onClick }, ic && icon(ic, small ? 14 : 16), label && h("span", {}, label));
  return b;
}
export function iconButton(name, label, onClick, variant = "secondary", disabled = false) {
  return h("button", { type: "button", class: `btn ${variant} sm icon`, "aria-label": label, title: label, disabled, onClick }, icon(name, 14));
}
export async function withLoading(btn, fn) {   // estado «cargando» del botón mientras dura la acción
  btn.classList.add("loading"); btn.disabled = true;
  try { return await fn(); } finally { btn.classList.remove("loading"); btn.disabled = false; }
}
let uid = 0;
export function field(label, control, { hint, error } = {}) {
  const id = control.id || `f${++uid}`; control.id = id;
  const wrap = h("div", { class: "field" }, h("label", { class: "label", for: id }, label), control, hint && h("div", { class: "hint", id: `${id}-h` }, hint));
  const e = h("div", { class: "err-msg", id: `${id}-e`, hidden: true, role: "alert" });
  wrap.append(e);
  wrap.setError = (msg) => { e.hidden = !msg; clear(e); if (msg) e.append(icon("alert", 14), h("span", {}, msg)); control.setAttribute("aria-invalid", msg ? "true" : "false"); if (msg) control.setAttribute("aria-describedby", `${id}-e`); };
  return wrap;
}
export function toggle(label, checked, onChange) {
  const input = h("input", { type: "checkbox", role: "switch", checked, onChange: () => onChange && onChange(input.checked) });
  return Object.assign(h("label", { class: "switch" }, input, h("span", { class: "track" }), h("span", {}, label)), { input });
}
export function seg(options, value, onChange) {
  const box = h("div", { class: "seg", role: "group" });
  const draw = (cur) => { clear(box); options.forEach(([v, l]) => box.append(h("button", { type: "button", "aria-pressed": String(v === cur), onClick: () => { draw(v); onChange(v); } }, l))); };
  draw(value);
  return box;
}
export function led(kind = "") { return h("span", { class: `led ${kind}`, "aria-hidden": "true" }); }
export function badge(text, kind = "") { return h("span", { class: `badge ${kind}` }, text); }
export function emptyState({ title, text, action, iconName = "file" }) {
  return h("div", { class: "empty" }, icon(iconName, 36), h("div", { class: "et" }, title), text && h("p", {}, text), action);
}
export function skeleton(lines = 3) {
  return h("div", { class: "skel-lines", "aria-busy": "true", "aria-label": "Cargando" }, Array.from({ length: lines }, (_, i) => h("div", { class: "skeleton", style: null, "data-w": i })));
}
export function errorBox(message, retry) {
  return h("div", { class: "empty", role: "alert" }, icon("alert", 32), h("div", { class: "et" }, "Algo ha fallado"), h("p", {}, message), retry && button("Reintentar", { variant: "secondary", onClick: retry }));
}

// Zona de arrastre accesible (teclado: Enter/Espacio abren el selector). onFiles(FileList|Array)
export function dropzone({ accept, multiple = false, label = "Arrastra archivos aquí o pulsa para elegir", hint, onFiles }) {
  const input = h("input", { type: "file", accept, multiple, tabindex: "-1", "aria-hidden": "true" });
  const zone = h("div", { class: "dropzone", role: "button", tabindex: "0", "aria-label": label }, icon("upload", 28), h("div", {}, label), hint && h("div", { class: "hint" }, hint), input);
  zone.setError = (msg) => { zone.classList.toggle("error", !!msg); zone.setAttribute("aria-invalid", msg ? "true" : "false"); let e = zone.querySelector(".err-msg"); if (e) e.remove(); if (msg) zone.append(h("div", { class: "err-msg" }, icon("alert", 14), msg)); };
  const take = (files) => { zone.setError(""); if (files && files.length) onFiles(Array.from(multiple ? files : [files[0]])); };
  zone.addEventListener("click", (e) => { if (e.target !== input) input.click(); });
  zone.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); input.click(); } });
  input.addEventListener("change", () => { take(input.files); input.value = ""; });
  zone.addEventListener("dragover", (e) => { e.preventDefault(); zone.classList.add("over"); });
  zone.addEventListener("dragleave", () => zone.classList.remove("over"));
  zone.addEventListener("drop", (e) => { e.preventDefault(); zone.classList.remove("over"); take(e.dataTransfer.files); });
  return zone;
}

// Modal y confirmación para acciones destructivas
export function modal({ title, body, actions = [], danger = false, onClose }) {
  const dlg = h("dialog", { class: `modal ${danger ? "danger" : ""}`, "aria-labelledby": "dlg-t" }, h("h2", { class: "mod", id: "dlg-t" }, title), body,
    h("div", { class: "modal-actions" }, actions));
  dlg.addEventListener("close", () => { dlg.remove(); onClose && onClose(); });
  document.body.append(dlg); dlg.showModal();
  return dlg;
}
export function confirmDialog({ title = "¿Seguro?", text, confirmLabel = "Confirmar", danger = true }) {
  return new Promise((resolve) => {
    let result = false;
    const dlg = modal({ title, danger, body: h("p", { class: "t2" }, text), onClose: () => resolve(result),
      actions: [button("Cancelar", { variant: "secondary", onClick: () => dlg.close() }), button(confirmLabel, { variant: danger ? "danger" : "primary", onClick: () => { result = true; dlg.close(); } })] });
    dlg.querySelector(".btn").focus();
  });
}

// Tabla con orden por columna y filtro de texto. columns: [{key,label,num,render(row),sort(row)}]
export function dataTable({ columns, rows, filterPlaceholder = "Filtrar…", empty, rowKey = (r, i) => i }) {
  let sortKey = null, dir = 1, q = "";
  const wrap = h("div"), tbody = h("tbody"), head = h("tr");
  const filter = h("input", { type: "search", placeholder: filterPlaceholder, "aria-label": filterPlaceholder, onInput: () => { q = filter.value.toLowerCase(); draw(); } });
  const text = (r) => columns.map((c) => String(c.sort ? c.sort(r) : r[c.key] ?? "")).join(" ").toLowerCase();
  function drawHead() {
    clear(head);
    columns.forEach((c) => {
      const th = h("th", { class: c.num ? "num" : "", scope: "col", "aria-sort": sortKey === c.key ? (dir === 1 ? "ascending" : "descending") : "none" },
        c.noSort ? c.label : h("button", { type: "button", onClick: () => { dir = sortKey === c.key ? -dir : 1; sortKey = c.key; drawHead(); draw(); } }, c.label, icon(sortKey === c.key ? (dir === 1 ? "up" : "down") : "sort", 12)));
      head.append(th);
    });
  }
  function draw() {
    let data = rows.filter((r) => !q || text(r).includes(q));
    const col = columns.find((c) => c.key === sortKey);
    if (col) data = data.slice().sort((a, b) => { const x = col.sort ? col.sort(a) : a[col.key], y = col.sort ? col.sort(b) : b[col.key]; return (x > y ? 1 : x < y ? -1 : 0) * dir; });
    clear(tbody);
    data.forEach((r, i) => tbody.append(h("tr", { key: rowKey(r, i) }, columns.map((c) => h("td", { class: c.num ? "num" : "" }, c.render ? c.render(r) : r[c.key] ?? "")))));
    emptyBox.hidden = data.length > 0; tableWrap.hidden = data.length === 0;
  }
  const emptyBox = h("div", {}, empty || emptyState({ title: "Sin resultados", text: "No hay filas que mostrar." }));
  const tableWrap = h("div", { class: "table-wrap" }, h("table", {}, h("thead", {}, head), tbody));
  wrap.append(h("div", { class: "table-tools" }, filter), tableWrap, emptyBox);
  drawHead(); draw();
  return wrap;
}
