import { h, clear, api, guard, toast, pageHead, card, button, iconButton, field, seg, tabs, badge, led, emptyState, confirmDialog, modal, errorBox, skeleton, withLoading } from "../ui.js";
import { renderMarkdown, copyText } from "../md.js";
import { jobsPanel } from "../jobs_panel.js";

const KIND = { snippet: "Snippet", runbook: "Runbook" };
const fmtSize = (n) => (n > 1048576 ? `${(n / 1048576).toFixed(1)} MB` : n > 1024 ? `${Math.round(n / 1024)} KB` : `${n} B`);
const errMsg = (e) => e.message.replace(/^\d+:\s*/, "");

export default async function (root) {
  const state = { tab: "snippets", q: "", tag: new Set(), kind: "", selected: null };
  const tabBar = h("div"), body = h("div", { "aria-live": "polite" });
  const copied = (ok) => toast(ok ? "Copiado al portapapeles" : "No se pudo copiar: selecciona el texto a mano", ok ? "ok" : "err");

  // ------------------------------------------------------------ Snippets & Runbooks
  function openForm(s) {
    const title = h("input", { type: "text", maxlength: 120, value: s ? s.title : "", autocomplete: "off" });
    const kind = h("select", {}, Object.entries(KIND).map(([v, l]) => h("option", { value: v, selected: s ? s.kind === v : v === "snippet" }, l)));
    const tags = h("input", { type: "text", value: s ? s.tags.join(", ") : "", placeholder: "nginx, docker, backup", autocomplete: "off" });
    const text = h("textarea", { maxlength: 50000, rows: 12, class: "mono-area", spellcheck: "false" }, s ? s.body : "");
    const fT = field("Título", title), fK = field("Tipo", kind), fG = field("Etiquetas (separadas por comas)", tags), fB = field("Contenido (Markdown)", text, { hint: "Admite **negrita**, `código`, listas, enlaces y bloques ```." });
    const form = h("form", { onSubmit: async (e) => {
      e.preventDefault(); [fT, fG, fB].forEach((f) => f.setError(""));
      if (!title.value.trim()) return fT.setError("Escribe un título");
      if (!text.value.trim()) return fB.setError("El contenido no puede estar vacío");
      const tagList = tags.value.split(",").map((x) => x.trim()).filter(Boolean);
      try {
        const r = await api(s ? `/api/ops/snippets/${s.id}` : "/api/ops/snippets", { method: s ? "PUT" : "POST", json: { title: title.value.trim(), kind: kind.value, body: text.value, tags: tagList } });
        toast(s ? "Guardado" : "Creado", "ok"); state.selected = r.id; dlg.close(); go("snippets");
      } catch (err) { (/etiqueta/.test(err.message) ? fG : fB).setError(errMsg(err)); }
    } }, fT, fK, fG, fB);
    const dlg = modal({ title: s ? "Editar" : "Nuevo snippet o runbook", body: form, actions: [button("Cancelar", { variant: "secondary", onClick: () => dlg.close() }), button("Guardar", { icon: "check", onClick: () => form.requestSubmit() })] });
    title.focus();
  }

  async function viewSnippets() {
    const [{ snippets }, { tags }] = await Promise.all([
      api(`/api/ops/snippets?${new URLSearchParams({ ...(state.q ? { q: state.q } : {}), ...(state.tag.size ? { tag: [...state.tag].join(",") } : {}), ...(state.kind ? { kind: state.kind } : {}) })}`),
      api("/api/ops/tags")]);
    const detail = h("div"), list = h("div", { class: "stack" });
    const search = h("input", { type: "search", value: state.q, placeholder: "Buscar en título, contenido y etiquetas…", "aria-label": "Buscar snippets" });
    let timer; search.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(() => { state.q = search.value.trim(); go("snippets"); }, 250); });
    const chips = h("div", { class: "row" }, tags.map((t) => h("button", { type: "button", class: "chip", "aria-pressed": String(state.tag.has(t.tag)), onClick: () => { state.tag.has(t.tag) ? state.tag.delete(t.tag) : state.tag.add(t.tag); go("snippets"); } }, `#${t.tag} `, h("span", { class: "muted" }, String(t.count)))));
    const kinds = seg([["", "Todos"], ["snippet", "Snippets"], ["runbook", "Runbooks"]], state.kind, (v) => { state.kind = v; go("snippets"); });
    async function show(id) {
      state.selected = id; clear(detail).append(skeleton(4));
      list.querySelectorAll("[data-id]").forEach((b) => b.setAttribute("aria-current", String(b.dataset.id === String(id))));
      try {
        const s = await api(`/api/ops/snippets/${id}`);
        clear(detail).append(card(s.title, h("div", { class: "row" }, badge(KIND[s.kind], s.kind === "runbook" ? "warn" : ""), s.tags.map((t) => h("span", { class: "muted" }, `#${t}`)), h("span", { class: "muted small" }, `actualizado ${new Date(s.updated_at).toLocaleString("sv-SE")}`)),
          renderMarkdown(s.body, { onCopied: copied }),
          h("div", { class: "row" }, button("Copiar contenido", { icon: "copy", onClick: async () => copied(await copyText(s.body)) }), button("Editar", { variant: "secondary", icon: "edit", onClick: () => openForm(s) }),
            iconButton("trash", "Borrar", async () => { if (await confirmDialog({ title: "Borrar", text: `Se borrará «${s.title}». No se puede deshacer.`, confirmLabel: "Borrar" })) { await guard(() => api(`/api/ops/snippets/${s.id}`, { method: "DELETE" }), "Borrado"); state.selected = null; go("snippets"); } }, "secondary"))));
      } catch (e) { clear(detail).append(errorBox(errMsg(e), () => show(id))); }
    }
    if (!snippets.length) {
      list.append(state.q || state.tag.size || state.kind ? emptyState({ title: "Sin resultados", text: "Ningún snippet coincide con la búsqueda.", iconName: "search" }) : emptyState({ title: "Aún no hay snippets", text: "Guarda comandos y procedimientos que repites: se buscan por texto y etiquetas y se copian con un clic.", iconName: "terminal", action: button("Nuevo snippet", { icon: "plus", onClick: () => openForm() }) }));
      clear(detail);
    } else {
      snippets.forEach((s) => list.append(h("button", { type: "button", class: "list-item", "data-id": s.id, "aria-current": "false", onClick: () => show(s.id) },
        h("strong", {}, s.title), h("span", { class: "muted small" }, `${KIND[s.kind]}${s.tags.length ? " · " + s.tags.map((t) => "#" + t).join(" ") : ""}`), h("span", { class: "muted small clip" }, s.preview.replace(/^```\w*\s*/gm, "").replace(/^#+\s*/gm, "").replace(/\s+/g, " ").trim()))));
      const first = snippets.find((s) => s.id === state.selected) || snippets[0];
      show(first.id);
    }
    return h("div", { class: "stack" }, card(null, h("div", { class: "stack" }, h("div", { class: "row between" }, search, button("Nuevo", { icon: "plus", small: true, onClick: () => openForm() })), kinds, tags.length ? chips : null)),
      h("div", { class: "grid split" }, h("div", {}, list), detail));
  }

  // ------------------------------------------------------------ Log-Lens
  async function viewLogs() {
    const { sources } = await api("/api/ops/logs/sources");
    const src = h("select", {}, sources.map((s) => h("option", { value: s.name }, `${s.name}${s.kind === "api" ? ` (API · ${s.size})` : s.exists ? ` (${fmtSize(s.size)})` : " (no disponible)"}`)));
    const lv = { ERROR: true, WARN: true, INFO: true };
    const levelBox = h("div", { class: "row" }, Object.keys(lv).map((k) => h("button", { type: "button", class: "chip", "aria-pressed": "true", onClick: (e) => { lv[k] = !lv[k]; e.currentTarget.setAttribute("aria-pressed", String(lv[k])); } }, k)));
    const service = h("input", { type: "text", maxlength: 60, placeholder: "p. ej. caddy", autocomplete: "off" }), text = h("input", { type: "search", maxlength: 100, placeholder: "texto del mensaje" });
    const from = h("input", { type: "date" }), to = h("input", { type: "date" });
    const out = h("div"), more = h("div"), info = h("p", { class: "hint" });
    let cursor = null, rows = [];
    const params = () => {
      const p = new URLSearchParams({ source: src.value, limit: "100" });
      const act = Object.keys(lv).filter((k) => lv[k]); if (act.length && act.length < 3) p.set("level", act.join(","));
      if (service.value.trim()) p.set("service", service.value.trim()); if (text.value.trim()) p.set("q", text.value.trim());
      if (from.value) p.set("from", from.value); if (to.value) p.set("to", to.value);
      return p;
    };
    function draw() {
      clear(out);
      if (!rows.length) { out.append(emptyState({ title: "Sin entradas", text: "No hay líneas que cumplan los filtros. Si no aparece nada… it's always DNS.", iconName: "terminal" })); return; }
      const tbl = h("table", { class: "logs" }, h("thead", {}, h("tr", {}, ["Fecha", "Nivel", "Servicio", "Mensaje"].map((c) => h("th", { scope: "col" }, c)))),
        h("tbody", {}, rows.map((e) => h("tr", {}, h("td", { class: "mono-nums nowrap" }, e.ts ? e.ts.replace("T", " ") : "—"), h("td", {}, badge(e.level, e.level === "ERROR" ? "err" : e.level === "WARN" ? "warn" : "")), h("td", {}, e.service || "—"), h("td", { class: "msg" }, e.message)))));
      out.append(h("div", { class: "table-wrap" }, tbl));
    }
    async function run(append) {
      if (!append) { cursor = null; rows = []; }
      const p = params(); if (append && cursor !== null) p.set("cursor", String(cursor));
      try {
        const r = await api(`/api/ops/logs?${p}`);
        rows = rows.concat(r.entries); cursor = r.next_cursor; draw();
        info.textContent = `${rows.length} entradas${r.truncated ? " · se alcanzó el tope de lectura; pulsa «Seguir buscando» para continuar con lo más antiguo" : ""}${r.scanned_bytes ? ` · leídos ${fmtSize(r.scanned_bytes)}` : ""}`;
        clear(more); if (cursor !== null) more.append(button(r.truncated ? "Seguir buscando" : "Cargar más", { variant: "secondary", onClick: () => run(true) }));
      } catch (e) { clear(out).append(errorBox(errMsg(e), () => run(false))); }
    }
    const go1 = button("Buscar", { icon: "search", type: "submit" });
    const form = h("form", { onSubmit: async (e) => { e.preventDefault(); await withLoading(go1, () => run(false)); } },
      h("div", { class: "grid c2" }, field("Fuente", src), h("div", { class: "field" }, h("span", { class: "label" }, "Nivel"), levelBox), field("Servicio", service), field("Texto", text), field("Desde", from), field("Hasta", to)), h("div", { class: "row" }, go1));
    const hasFiles = sources.some((s) => s.kind === "file");
    const res = h("div", { class: "stack" }, card(null, form, !hasFiles ? h("p", { class: "hint" }, "No hay ficheros de log configurados: define LOG_SOURCES en el .env (rutas concretas montadas en solo lectura). La fuente «api» recibe entradas por POST con token.") : null), card("Resultados", info, out, more));
    await run(false);
    return res;
  }

  const views = { snippets: viewSnippets, logs: viewLogs, jobs: jobsPanel };
  async function go(tab) {
    state.tab = tab; clear(tabBar).append(tabs([["snippets", "Snippets y runbooks"], ["logs", "Log-Lens"], ["jobs", "Tareas"]], (t) => { go(t); }, tab));
    clear(body).append(skeleton(4));
    try { clear(body).append(await views[tab]()); } catch (e) { clear(body).append(errorBox(errMsg(e), () => go(tab))); }
  }
  root.append(pageHead({ prompt: "tail -f /logs", title: "Ops Hub", lead: "Snippets y runbooks con búsqueda; visor de logs de solo lectura." }), tabBar, body);
  await go("snippets");
}
