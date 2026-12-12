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
  const t = h("div", { class: `toast ${kind}` }, msg);
  box.append(t);
  setTimeout(() => t.remove(), kind === "err" ? 7000 : 3500);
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
// Gráfica de líneas propia en SVG. series: [{name, color, points:[{x:label, y:number}]}]
export function lineChart(series, { width = 560, height = 220, unit = "" } = {}) {
  const root = svg("svg", { class: "chart", viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": "gráfica" });
  const all = series.flatMap((s) => s.points);
  if (!all.length) { root.append(svg("text", { x: 10, y: 20 }, "Sin datos")); return root; }
  const labels = [...new Set(all.map((p) => p.x))].sort();
  const ys = all.map((p) => p.y), max = Math.max(...ys, 1), min = Math.min(0, ...ys);
  const L = 42, R = 10, T = 10, B = 24, w = width - L - R, hh = height - T - B;
  const X = (l) => L + (labels.length === 1 ? w / 2 : (labels.indexOf(l) / (labels.length - 1)) * w);
  const Y = (v) => T + hh - ((v - min) / (max - min || 1)) * hh;
  for (let i = 0; i <= 4; i++) {
    const v = min + ((max - min) * i) / 4, y = Y(v);
    root.append(svg("line", { class: "grid-line", x1: L, x2: width - R, y1: y, y2: y }), svg("text", { x: 4, y: y + 3 }, Math.round(v * 10) / 10 + unit));
  }
  const step = Math.ceil(labels.length / 6);
  labels.forEach((l, i) => { if (i % step === 0) root.append(svg("text", { x: X(l), y: height - 6, "text-anchor": "middle" }, l.slice(5))); });
  for (const s of series) {
    const pts = s.points.slice().sort((a, b) => (a.x < b.x ? -1 : 1));
    root.append(svg("polyline", { fill: "none", stroke: s.color, "stroke-width": 2, points: pts.map((p) => `${X(p.x)},${Y(p.y)}`).join(" ") }));
    for (const p of pts) root.append(svg("circle", { cx: X(p.x), cy: Y(p.y), r: 3, fill: s.color }, svg("title", {}, `${s.name}: ${p.y}${unit} (${p.x})`)));
  }
  return root;
}
// Barras agrupadas. groups: [{label, values:[{name,color,v}]}] (v en las mismas unidades que fmt)
export function barChart(groups, { width = 560, height = 220, fmt = (v) => v } = {}) {
  const root = svg("svg", { class: "chart", viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": "gráfica de barras" });
  const max = Math.max(1, ...groups.flatMap((g) => g.values.map((v) => v.v)));
  const L = 8, B = 28, T = 14, w = width - L * 2, hh = height - B - T, gw = w / Math.max(groups.length, 1);
  groups.forEach((g, gi) => {
    const bw = Math.min(34, (gw - 10) / g.values.length);
    g.values.forEach((val, i) => {
      const bh = (val.v / max) * hh, x = L + gi * gw + (gw - bw * g.values.length) / 2 + i * bw;
      root.append(svg("rect", { x, y: T + hh - bh, width: bw - 2, height: bh, fill: val.color, rx: 3 }, svg("title", {}, `${g.label} · ${val.name}: ${fmt(val.v)}`)));
    });
    root.append(svg("text", { x: L + gi * gw + gw / 2, y: height - 10, "text-anchor": "middle" }, g.label));
  });
  return root;
}
export function tabs(items, onSelect, active) {
  const bar = h("div", { class: "tabs", role: "tablist" });
  const draw = (cur) => { clear(bar); items.forEach(([id, label]) => bar.append(h("button", { role: "tab", class: id === cur ? "active" : "", "aria-selected": id === cur, onClick: () => { draw(id); onSelect(id); } }, label))); };
  draw(active || items[0][0]);
  return bar;
}
