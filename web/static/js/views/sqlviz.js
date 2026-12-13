import { h, svg, clear, api, guard, toast, pageHead, card, button, iconButton, field, toggle, seg, dropzone, emptyState, confirmDialog, badge, icon, withLoading, saveBlob, errorBox, skeleton } from "../ui.js";

// ---------- constantes de dibujo ----------
const NW = 260, HEAD = 34, ROW = 20, PAD = 8, MAXROWS = 18, GX = 120, GY = 36, PER_COL = 8;
const trunc = (s, n) => (s.length > n ? `${s.slice(0, n - 1)}…` : s);
const fmtDate = (iso) => new Date(iso).toLocaleString("sv-SE").slice(0, 16);
const fmtSize = (b) => (b < 1024 ? `${b} B` : b < 1048576 ? `${Math.round(b / 1024)} KB` : `${(b / 1048576).toFixed(1)} MB`);
const LEVELS = { error: ["Error", "err"], aviso: ["Aviso", "warn"], mejora: ["Mejora", ""] };
const lc = (s) => String(s).toLowerCase();

// ---------- colocación automática ----------
// Las tablas referenciadas quedan a la izquierda y las que las referencian a la derecha; las aisladas, en una cuadrícula debajo.
function layout(schema, withSuggested) {
  const nodes = new Map();
  for (const t of schema.tables) {
    const shown = Math.min(t.columns.length, MAXROWS) + (t.columns.length > MAXROWS ? 1 : 0);
    nodes.set(t.name, { t, x: 0, y: 0, w: NW, h: HEAD + Math.max(shown, 1) * ROW + PAD });
  }
  const edges = schema.relations.filter((r) => (withSuggested || !r.suggested) && nodes.has(r.from) && nodes.has(r.to));
  const links = edges.filter((e) => e.from !== e.to);
  // se ignoran las aristas que cierran un ciclo para poder ordenar por capas
  const out = new Map([...nodes.keys()].map((k) => [k, []]));
  links.forEach((e) => out.get(e.from).push(e));
  const state = new Map(), back = new Set();
  const dfs = (n) => {
    state.set(n, 1);
    for (const e of out.get(n)) {
      const s = state.get(e.to) || 0;
      if (s === 1) back.add(e); else if (s === 0) dfs(e.to);
    }
    state.set(n, 2);
  };
  for (const k of nodes.keys()) if (!state.get(k)) dfs(k);
  const dag = links.filter((e) => !back.has(e));
  const layer = new Map([...nodes.keys()].map((k) => [k, 0]));
  for (let it = 0; it <= nodes.size; it++) {
    let changed = false;
    for (const e of dag) { const want = layer.get(e.to) + 1; if (layer.get(e.from) < want) { layer.set(e.from, want); changed = true; } }
    if (!changed) break;
  }
  const connected = new Set(links.flatMap((e) => [e.from, e.to]));
  const byLayer = [];
  for (const k of nodes.keys()) if (connected.has(k)) (byLayer[layer.get(k)] ||= []).push(k);
  const neigh = new Map([...nodes.keys()].map((k) => [k, new Set()]));
  links.forEach((e) => { neigh.get(e.from).add(e.to); neigh.get(e.to).add(e.from); });
  const pos = new Map();
  const reindex = () => byLayer.forEach((col) => col && col.forEach((k, i) => pos.set(k, i)));
  reindex();
  for (let sweep = 0; sweep < 4; sweep++) {
    const seq = sweep % 2 ? [...byLayer.keys()].reverse() : [...byLayer.keys()];
    for (const li of seq) {
      const col = byLayer[li]; if (!col) continue;
      const bary = (k) => { const ns = [...neigh.get(k)].filter((n) => layer.get(n) !== li && pos.has(n)); return ns.length ? ns.reduce((a, n) => a + pos.get(n), 0) / ns.length : pos.get(k); };
      col.sort((a, b) => bary(a) - bary(b) || (a < b ? -1 : 1));
      reindex();
    }
  }
  let cx = 0, maxY = 0;
  for (const col of byLayer) {
    if (!col) continue;
    for (let i = 0; i < col.length; i += PER_COL) {
      let y = 0;
      for (const k of col.slice(i, i + PER_COL)) { const n = nodes.get(k); n.x = cx * (NW + GX); n.y = y; y += n.h + GY; }
      maxY = Math.max(maxY, y);
      cx++;
    }
  }
  const lone = [...nodes.keys()].filter((k) => !connected.has(k));
  const perRow = Math.max(3, Math.min(5, Math.ceil(Math.sqrt(lone.length))));
  let rowY = cx ? maxY + 30 : 0, col = 0, rowH = 0;
  for (const k of lone) {
    const n = nodes.get(k);
    if (col === perRow) { col = 0; rowY += rowH + GY; rowH = 0; }
    n.x = col * (NW + 60); n.y = rowY; rowH = Math.max(rowH, n.h); col++;
  }
  return { nodes, edges };
}

function rowY(node, colName) {
  const i = node.t.columns.findIndex((c) => lc(c.name) === lc(colName));
  return node.y + (i < 0 || i >= MAXROWS ? HEAD / 2 : HEAD + i * ROW + ROW / 2);
}
function geometry(e, A, B) {
  const ya = rowY(A, e.from_cols[0]), yb = rowY(B, e.to_cols[0]);
  if (A === B) {
    const x = A.x + A.w;
    return { d: `M${x},${ya} C${x + 70},${ya - 6} ${x + 70},${ya + 34} ${x},${ya + 26}`, xa: x, ya, xb: x, yb: ya + 26, da: 1, db: 1 };
  }
  let xa, xb, da, db;
  if (B.x + B.w <= A.x - 8) { xa = A.x; xb = B.x + B.w; da = -1; db = 1; }
  else if (B.x >= A.x + A.w + 8) { xa = A.x + A.w; xb = B.x; da = 1; db = -1; }
  else { xa = A.x + A.w; xb = B.x + B.w; da = 1; db = 1; }
  const k = Math.max(40, Math.abs(xb - xa) / 2);
  return { d: `M${xa},${ya} C${xa + da * k},${ya} ${xb + db * k},${yb} ${xb},${yb}`, xa, ya, xb, yb, da, db };
}

// ---------- diagrama ----------
function diagram(schema, { onSelect }) {
  let withSug = false, selected = null, view = { k: 1, x: 0, y: 0 };
  let L = layout(schema, withSug);
  const root = svg("svg", { class: "erd", role: "group", "aria-label": `Diagrama relacional: ${schema.stats.tables} tablas, ${schema.stats.relations} relaciones` });
  const vp = svg("g", { class: "erd-vp" }), gEdges = svg("g"), gNodes = svg("g");
  vp.append(gEdges, gNodes); root.append(vp);
  let edgeEls = [], nodeEls = new Map();

  const applyView = () => vp.setAttribute("transform", `translate(${view.x.toFixed(1)} ${view.y.toFixed(1)}) scale(${view.k.toFixed(4)})`);
  const size = () => { const r = root.getBoundingClientRect(); return { w: r.width || 800, hh: r.height || 500 }; };
  function fit() {
    const { w, hh } = size();
    const ns = [...L.nodes.values()];
    const x0 = Math.min(...ns.map((n) => n.x)), y0 = Math.min(...ns.map((n) => n.y));
    const x1 = Math.max(...ns.map((n) => n.x + n.w)), y1 = Math.max(...ns.map((n) => n.y + n.h));
    const k0 = Math.min(1, (w - 40) / (x1 - x0 + 80), (hh - 40) / (y1 - y0 + 60));
    const floor = w < 600 ? 0.5 : 0.12;           // en móvil, mejor legible y con desplazamiento que entero e ilegible
    const k = Math.max(floor, k0);
    view = k > k0 ? { k, x: 16 - x0 * k, y: 16 - y0 * k }
      : { k, x: (w - (x1 - x0) * k) / 2 - x0 * k, y: Math.max(16, (hh - (y1 - y0) * k) / 2) - y0 * k };
    applyView();
  }
  function zoomAt(cx, cy, f) {
    const k = Math.min(3, Math.max(0.12, view.k * f)), r = k / view.k;
    view = { k, x: cx - (cx - view.x) * r, y: cy - (cy - view.y) * r };
    applyView();
  }
  function centerOn(name) {
    const n = L.nodes.get(name); if (!n) return;
    const { w, hh } = size();
    view.x = w / 2 - (n.x + n.w / 2) * view.k; view.y = hh / 2 - (n.y + n.h / 2) * view.k; applyView();
  }

  function drawNode(n) {
    const t = n.t;
    const g = svg("g", { class: "erd-node", "data-t": t.name, transform: `translate(${n.x} ${n.y})`, tabindex: "0", role: "button", "aria-label": `Tabla ${t.name}, ${t.columns.length} columnas` });
    g.append(svg("title", {}, t.comment ? `${t.name} — ${t.comment}` : t.name),
      svg("rect", { class: "box", width: n.w, height: n.h, rx: 3 }), svg("rect", { class: "head", width: n.w, height: HEAD, rx: 3 }),
      svg("text", { class: "tname", x: 12, y: 22 }, trunc(t.schema && !["public", "dbo"].includes(t.schema) ? `${t.schema}.${t.name}` : t.name, 26)),
      svg("text", { class: "tcount", x: n.w - 10, y: 22, "text-anchor": "end" }, `${t.columns.length}`));
    t.columns.slice(0, MAXROWS).forEach((c, i) => {
      const y = HEAD + i * ROW + 14;
      const tag = c.pk ? "PK" : c.fk ? "FK" : c.unique ? "UQ" : "";
      g.append(svg("text", { class: `ctag ${c.pk ? "pk" : ""}`, x: 10, y }, tag),
        svg("text", { class: `cname ${c.pk ? "pk" : ""}`, x: 36, y }, trunc(c.name, 17), svg("title", {}, `${c.name} ${c.type}${c.nullable ? "" : " NOT NULL"}`)),
        svg("text", { class: "ctype", x: n.w - 10, y, "text-anchor": "end" }, trunc(c.type, 14)));
    });
    if (t.columns.length > MAXROWS) g.append(svg("text", { class: "ctype", x: 10, y: HEAD + MAXROWS * ROW + 14 }, `+ ${t.columns.length - MAXROWS} columnas más`));
    return g;
  }
  function drawAll() {
    clear(gEdges); clear(gNodes); edgeEls = []; nodeEls = new Map();
    for (const e of L.edges) {
      const A = L.nodes.get(e.from), B = L.nodes.get(e.to), geo = geometry(e, A, B);
      const g = svg("g", { class: `erd-edge ${e.suggested ? "sug" : ""}` });
      const p = svg("path", { d: geo.d }), a = svg("text", { class: "card-lbl" }, e.card === "1:1" ? "1" : "N"), b = svg("text", { class: "card-lbl" }, "1");
      g.append(svg("title", {}, `${e.from}(${e.from_cols.join(", ")}) → ${e.to}(${e.to_cols.join(", ")})${e.suggested ? " · sugerida, no existe como clave foránea" : ""}`), p, a, b);
      gEdges.append(g);
      edgeEls.push({ e, g, p, a, b });
      place(edgeEls[edgeEls.length - 1], geo);
    }
    for (const n of L.nodes.values()) { const g = drawNode(n); nodeEls.set(n.t.name, g); gNodes.append(g); }
    paint();
  }
  function place(el, geo) {
    el.p.setAttribute("d", geo.d);
    el.a.setAttribute("x", geo.xa + geo.da * 9 - (geo.da < 0 ? 4 : 0)); el.a.setAttribute("y", geo.ya - 5);
    el.b.setAttribute("x", geo.xb + geo.db * 9 - (geo.db < 0 ? 4 : 0)); el.b.setAttribute("y", geo.yb - 5);
  }
  function reroute(name) {
    for (const el of edgeEls) if (el.e.from === name || el.e.to === name) place(el, geometry(el.e, L.nodes.get(el.e.from), L.nodes.get(el.e.to)));
  }
  function paint() {
    const rel = new Set();
    if (selected) { rel.add(selected); for (const { e } of edgeEls) { if (e.from === selected) rel.add(e.to); if (e.to === selected) rel.add(e.from); } }
    for (const [name, g] of nodeEls) {
      g.classList.toggle("sel", name === selected);
      g.classList.toggle("dim", !!selected && !rel.has(name));
      g.setAttribute("aria-pressed", String(name === selected));
    }
    for (const { e, g } of edgeEls) {
      const hit = selected && (e.from === selected || e.to === selected);
      g.classList.toggle("hl", !!hit); g.classList.toggle("dim", !!selected && !hit);
    }
  }
  function select(name, { center = false } = {}) {
    selected = name && L.nodes.has(name) ? name : null;
    paint(); if (center && selected) centerOn(selected);
    onSelect(selected);
  }

  // ---- interacción: arrastrar tablas, desplazar, zoom con Ctrl+rueda y pellizco ----
  const pointers = new Map();
  let drag = null, pinch = null;
  const local = (ev) => { const r = root.getBoundingClientRect(); return { x: ev.clientX - r.left, y: ev.clientY - r.top }; };
  root.addEventListener("pointerdown", (ev) => {
    if (ev.button > 0) return;
    pointers.set(ev.pointerId, local(ev));
    try { root.setPointerCapture(ev.pointerId); } catch (_) { /* nada */ }
    if (pointers.size === 2) {
      const [a, b] = [...pointers.values()];
      pinch = { d: Math.hypot(a.x - b.x, a.y - b.y) || 1 }; drag = null; return;
    }
    const nodeEl = ev.target.closest(".erd-node"), n = nodeEl && L.nodes.get(nodeEl.dataset.t);
    drag = n ? { type: "node", name: n.t.name, sx: ev.clientX, sy: ev.clientY, ox: n.x, oy: n.y, moved: false }
      : { type: "pan", sx: ev.clientX, sy: ev.clientY, ox: view.x, oy: view.y, moved: false };
  });
  root.addEventListener("pointermove", (ev) => {
    if (!pointers.has(ev.pointerId)) return;
    pointers.set(ev.pointerId, local(ev));
    if (pinch && pointers.size === 2) {
      const [a, b] = [...pointers.values()], d = Math.hypot(a.x - b.x, a.y - b.y) || 1;
      zoomAt((a.x + b.x) / 2, (a.y + b.y) / 2, d / pinch.d); pinch.d = d; return;
    }
    if (!drag) return;
    const dx = ev.clientX - drag.sx, dy = ev.clientY - drag.sy;
    if (!drag.moved && Math.hypot(dx, dy) < 4) return;
    drag.moved = true;
    if (drag.type === "node") {
      const n = L.nodes.get(drag.name); n.x = drag.ox + dx / view.k; n.y = drag.oy + dy / view.k;
      nodeEls.get(drag.name).setAttribute("transform", `translate(${n.x.toFixed(1)} ${n.y.toFixed(1)})`); reroute(drag.name);
    } else { view.x = drag.ox + dx; view.y = drag.oy + dy; applyView(); }
  });
  const end = (ev) => {
    if (!pointers.has(ev.pointerId)) return;
    pointers.delete(ev.pointerId);
    if (pointers.size < 2) pinch = null;
    const d = drag; drag = null;
    if (d && !d.moved && ev.type === "pointerup") select(d.type === "node" ? d.name : null);
  };
  root.addEventListener("pointerup", end); root.addEventListener("pointercancel", end);
  root.addEventListener("wheel", (ev) => {
    if (!(ev.ctrlKey || ev.metaKey)) return;
    ev.preventDefault(); const p = local(ev); zoomAt(p.x, p.y, Math.exp(-ev.deltaY * 0.0015));
  }, { passive: false });
  root.addEventListener("keydown", (ev) => {
    const n = ev.target.closest && ev.target.closest(".erd-node");
    if (n && (ev.key === "Enter" || ev.key === " ")) { ev.preventDefault(); select(n.dataset.t, { center: true }); }
    if (ev.key === "Escape") select(null);
  });

  drawAll();
  return {
    el: root, select, fit,
    zoom: (f) => { const { w, hh } = size(); zoomAt(w / 2, hh / 2, f); },
    relayout: () => { L = layout(schema, withSug); drawAll(); select(selected); fit(); },
    setSuggested: (on) => { withSug = on; const keep = new Map([...L.nodes].map(([k, n]) => [k, [n.x, n.y]])); L = layout(schema, withSug); drawAll(); select(selected); if (!keep.size) fit(); },
    names: () => [...L.nodes.keys()],
  };
}

// ---------- panel de detalle de una tabla ----------
function detail(schema, name, selectTable) {
  const t = schema.tables.find((x) => x.name === name);
  if (!t) return emptyState({ title: "Ninguna tabla elegida", text: "Pulsa una tabla del diagrama (o elígela en la lista) para ver sus columnas, claves e índices.", iconName: "database" });
  const outgoing = schema.relations.filter((r) => r.from === name), incoming = schema.relations.filter((r) => r.to === name && r.from !== name);
  const link = (n) => h("button", { type: "button", class: "linkbtn", onClick: () => selectTable(n) }, n);
  const flags = (c) => [c.pk && "PK", c.fk && "FK", c.unique && !c.pk && "UQ", c.auto && "AUTO"].filter(Boolean).join(" · ");
  return h("div", { class: "erd-detail" },
    h("div", { class: "row between" }, h("h3", { class: "mod" }, t.schema ? `${t.schema}.${t.name}` : t.name), badge(`${t.columns.length} columnas`)),
    t.comment && h("p", { class: "muted" }, t.comment),
    h("div", { class: "table-wrap" }, h("table", {}, h("thead", {}, h("tr", {}, ["Columna", "Tipo", "Claves", "Nulo", "Defecto"].map((x) => h("th", { scope: "col" }, x)))),
      h("tbody", {}, t.columns.map((c) => h("tr", {}, h("td", { class: c.pk ? "red" : "" }, c.name), h("td", { class: "t2" }, c.type), h("td", {}, flags(c)), h("td", {}, c.nullable ? "sí" : "no"), h("td", { class: "muted" }, c.default || "")))))),
    h("div", { class: "grid c2" },
      h("div", {}, h("h4", { class: "label" }, "Referencia a"),
        outgoing.length ? h("ul", { class: "plain" }, outgoing.map((r) => h("li", {}, `${r.from_cols.join(", ")} → `, link(r.to), `(${r.to_cols.join(", ")}) `, r.suggested && badge("sugerida", "warn"), r.on_delete && h("span", { class: "muted" }, `ON DELETE ${r.on_delete}`)))) : h("p", { class: "muted" }, "Ninguna.")),
      h("div", {}, h("h4", { class: "label" }, "Referenciada por"),
        incoming.length ? h("ul", { class: "plain" }, incoming.map((r) => h("li", {}, link(r.from), `(${r.from_cols.join(", ")}) `, r.suggested && badge("sugerida", "warn")))) : h("p", { class: "muted" }, "Ninguna."))),
    t.indexes.length > 0 && h("div", {}, h("h4", { class: "label" }, "Índices"),
      h("ul", { class: "plain" }, t.indexes.map((i) => h("li", {}, `${i.unique ? "ÚNICO " : ""}${i.name || "(sin nombre)"}: ${i.cols.join(", ")}`)))));
}

// ---------- recomendaciones: desplegable cerrado; se construye al abrirlo por primera vez ----------
function recommendations(schema, selectTable) {
  const recs = schema.recommendations || [];
  const count = (lv) => recs.filter((r) => r.level === lv).length;
  const box = h("details", { class: "reco" });
  const sum = h("summary", {}, h("span", { class: "label" }, "Recomendaciones"), badge(String(recs.length), count("error") ? "err" : count("aviso") ? "warn" : ""),
    count("error") > 0 && h("span", { class: "muted" }, `${count("error")} errores`), count("aviso") > 0 && h("span", { class: "muted" }, `${count("aviso")} avisos`), count("mejora") > 0 && h("span", { class: "muted" }, `${count("mejora")} mejoras`));
  const body = h("div", { class: "reco-body" });
  let built = false, filter = "all";
  function draw() {
    clear(body);
    if (!recs.length) { body.append(emptyState({ title: "Sin recomendaciones", text: "No se han detectado problemas ni mejoras evidentes en este esquema.", iconName: "check" })); return; }
    body.append(seg([["all", "Todas"], ["error", "Errores"], ["aviso", "Avisos"], ["mejora", "Mejoras"]], filter, (v) => { filter = v; draw(); }));
    const list = h("ul", { class: "reco-list" });
    for (const r of recs.filter((x) => filter === "all" || x.level === filter)) {
      const [label, kind] = LEVELS[r.level] || ["", ""];
      list.append(h("li", { class: `reco-item ${r.level}` }, badge(label, kind), h("span", { class: "reco-text" }, r.text),
        r.table && h("button", { type: "button", class: "btn secondary sm", onClick: () => selectTable(r.table), "aria-label": `Ver la tabla ${r.table} en el diagrama` }, icon("search", 14), h("span", {}, r.table))));
    }
    if (!list.children.length) list.append(h("li", { class: "muted" }, "Nada en esta categoría."));
    body.append(list);
  }
  box.addEventListener("toggle", () => { if (box.open && !built) { built = true; draw(); } });
  box.append(sum, body);
  return box;
}

// ---------- vista ----------
export default async function (root) {
  const state = { scripts: [], openId: null };
  let cleanupDiagram = null;
  const listBox = h("div"), stage = h("div"), zone = dropzone({
    accept: ".sql,.txt,text/plain,application/sql", label: "Arrastra un script .sql o pulsa para elegir",
    hint: "Solo se lee como texto y se dibuja; nunca se ejecuta", onFiles: (fs) => upload(fs[0]),
  });

  async function upload(file) {
    try {
      const fd = new FormData(); fd.append("file", file);
      const r = await api("/api/sqlviz/scripts", { method: "POST", form: fd });
      toast(r.duplicate ? "Ese script ya estaba guardado; se abre el existente" : `Guardado: ${r.tables_n} tablas, ${r.relations_n} relaciones`, "ok");
      await refresh(); await open(r.id);
    } catch (e) { zone.setError(e.message); toast(e.message, "err"); }
  }
  async function refresh() { state.scripts = (await api("/api/sqlviz/scripts")).scripts; drawList(); }
  function drawList() {
    clear(listBox);
    if (!state.scripts.length) { listBox.append(emptyState({ title: "Aún no hay scripts", text: "Sube un .sql con CREATE TABLE (MySQL, PostgreSQL o SQLite) para ver sus tablas y relaciones.", iconName: "database" })); return; }
    listBox.append(h("ul", { class: "sql-list", "aria-label": "Scripts guardados" }, state.scripts.map((s) =>
      h("li", { class: s.id === state.openId ? "on" : "" },
        h("div", { class: "sql-name" }, icon("database", 16), h("span", { class: "nm" }, s.name), badge(s.dialect)),
        h("div", { class: "muted sql-meta" }, `${s.tables_n} tablas · ${s.relations_n} relaciones · ${fmtSize(s.size)} · ${fmtDate(s.created_at)}`),
        h("div", { class: "row" },
          button("Abrir", { variant: "secondary", small: true, onClick: () => open(s.id) }),
          iconButton("download", `Descargar ${s.name}`, async () => guard(async () => { const res = await api(`/api/sqlviz/scripts/${s.id}/raw`, { raw: true }); saveBlob(await res.blob(), s.name); })),
          iconButton("trash", `Borrar ${s.name}`, () => remove(s), "danger"))))));
  }
  async function remove(s) {
    const ok = await confirmDialog({ title: "Borrar script", text: `Se borrará «${s.name}» y su esquema guardado. Esta acción no se puede deshacer.`, confirmLabel: "Borrar" });
    if (!ok) return;
    await guard(async () => { await api(`/api/sqlviz/scripts/${s.id}`, { method: "DELETE" }); }, "Script borrado");
    if (state.openId === s.id) { state.openId = null; closeStage(); try { localStorage.removeItem("hub.sql.last"); } catch (_) { /* nada */ } }
    await refresh();
  }
  function closeStage() { if (cleanupDiagram) cleanupDiagram(); cleanupDiagram = null; clear(stage); }

  async function open(id) {
    state.openId = id; drawList(); closeStage(); stage.append(skeleton(5));
    let data;
    try { data = await api(`/api/sqlviz/scripts/${id}`); } catch (e) { clear(stage).append(errorBox(e.message, () => open(id))); return; }
    try { localStorage.setItem("hub.sql.last", String(id)); } catch (_) { /* nada */ }
    const { script, schema } = data;
    clear(stage);
    const dgHolder = h("div", { class: "erd-wrap" }), detailBox = h("div"), picker = h("select", { "aria-label": "Ir a una tabla" }, h("option", { value: "" }, "Ir a una tabla…"));
    const selectTable = (n) => dg.select(n, { center: true });
    const dg = diagram(schema, { onSelect: (n) => { clear(detailBox).append(detail(schema, n, selectTable)); picker.value = n || ""; } });
    dg.names().sort((a, b) => a.localeCompare(b)).forEach((n) => picker.append(h("option", { value: n }, n)));
    picker.addEventListener("change", () => selectTable(picker.value || null));
    const sugCount = schema.stats.suggested;
    const sug = toggle(`Relaciones sugeridas${sugCount ? ` (${sugCount})` : ""}`, false, (on) => dg.setSuggested(on));
    if (!sugCount) sug.input.disabled = true;
    dgHolder.append(dg.el);
    stage.append(
      card(`Diagrama · ${script.name}`,
        h("p", { class: "muted" }, `${schema.stats.tables} tablas · ${schema.stats.relations} relaciones · ${schema.stats.columns} columnas · dialecto ${schema.dialect}${schema.views.length ? ` · ${schema.views.length} vistas (no se dibujan)` : ""}`),
        h("div", { class: "row erd-tools" }, picker, sug,
          h("div", { class: "row" }, iconButton("minus", "Alejar", () => dg.zoom(1 / 1.25)), iconButton("plus", "Acercar", () => dg.zoom(1.25)), iconButton("fit", "Ajustar a la pantalla", () => dg.fit()), iconButton("refresh", "Recolocar las tablas", () => dg.relayout()))),
        dgHolder,
        h("p", { class: "hint" }, "Arrastra una tabla para moverla o el fondo para desplazar · Ctrl + rueda (o pellizco) para el zoom · Esc quita la selección. Línea roja: relación de la tabla elegida; discontinua: sugerida.")),
      card(null, detailBox),
      recommendations(schema, selectTable));
    clear(detailBox).append(detail(schema, null, selectTable));
    requestAnimationFrame(() => dg.fit());
    const onResize = () => dg.fit();
    window.addEventListener("orientationchange", onResize);
    cleanupDiagram = () => window.removeEventListener("orientationchange", onResize);
  }

  root.append(pageHead({ prompt: "sqlviz --er --no-exec", title: "Esquema SQL", lead: "Sube un script .sql y se dibuja como diagrama relacional. Solo se lee como texto: nunca se ejecuta." }),
    card("Scripts guardados", zone, listBox), stage);
  try { await refresh(); } catch (e) { clear(listBox).append(errorBox(e.message, () => refresh())); return null; }
  let last = null; try { last = Number(localStorage.getItem("hub.sql.last")); } catch (_) { /* nada */ }
  if (last && state.scripts.some((s) => s.id === last)) await open(last);
  return () => closeStage();
}
