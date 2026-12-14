// Panel de tareas programadas (se usa en /ops → «Tareas»): última ejecución, estado y errores de cada una.
import { h, clear, api, guard, toast, card, button, badge, led, emptyState, modal, dataTable, icon } from "./ui.js";

const fmt = (iso) => (iso ? new Date(iso).toLocaleString("sv-SE", { timeZone: "Europe/Madrid" }).slice(5, 16) : "—");
const ST = { ok: ["OK", ""], error: ["Error", "err"], running: ["En curso", ""], skipped: ["Omitida", "warn"] };
const dur = (ms) => (ms == null ? "—" : ms >= 1000 ? `${(ms / 1000).toFixed(1)} s` : `${ms} ms`);

export async function jobsPanel() {
  const box = h("div", { class: "stack" });
  async function draw() {
    const { jobs } = await api("/api/jobs");
    clear(box);
    const bad = jobs.filter((j) => j.last_status === "error");
    box.append(card("Tareas programadas", h("p", { class: "hint" }, `${jobs.length} tareas · ${jobs.filter((j) => j.enabled).length} activas · ${bad.length ? `${bad.length} con error en su última ejecución` : "ninguna con error"}. Horas en Europe/Madrid.`),
      jobs.length ? h("div", { class: "rows" }, jobs.map((j) => h("div", { class: "rowitem" },
        h("div", { class: "row between" }, h("strong", {}, j.label),
          j.running ? badge("En curso") : j.last_status ? badge(ST[j.last_status]?.[0] || j.last_status, ST[j.last_status]?.[1] || "") : badge("Sin ejecutar", "warn")),
        h("div", { class: "muted small" }, `${j.name} · ${j.schedule}${j.enabled ? "" : " · pausada"}`),
        h("div", { class: "small" }, j.last_error ? h("span", { class: "err-inline" }, j.last_error) : (j.last_detail || "Sin resultado todavía")),
        h("div", { class: "muted small" }, `Última: ${fmt(j.last_start)} · ${dur(j.last_duration_ms)} · errores ${j.errors}/${j.runs}`),
        h("div", { class: "row" },
          button("Ejecutar", { variant: "secondary", small: true, icon: "refresh", onClick: async () => { await guard(() => api(`/api/jobs/${j.name}/run`, { method: "POST" }), "Lanzada"); setTimeout(draw, 1500); } }),
          button("Historial", { variant: "secondary", small: true, onClick: () => history(j) }),
          button(j.enabled ? "Pausar" : "Activar", { variant: "secondary", small: true, onClick: async () => { await guard(() => api(`/api/jobs/${j.name}`, { method: "PUT", json: { enabled: !j.enabled } })); draw(); } })))))
      : emptyState({ title: "Sin tareas", text: "Aún no hay tareas registradas." })));
  }
  async function history(j) {
    const { runs } = await api(`/api/jobs/${j.name}/runs`);
    modal({ title: `Historial · ${j.label}`, body: runs.length ? h("ul", { class: "chk" }, runs.map((r) => h("li", { class: r.status === "error" ? "fail" : "ok" },
      icon(r.status === "error" ? "x" : "check", 14), h("span", { class: "chk-name" }, fmt(r.started_at)), h("span", { class: "muted" }, `${r.trigger} · ${r.error || r.detail || r.status}`)))) : h("p", { class: "hint" }, "Sin ejecuciones todavía."),
      actions: [button("Cerrar", { variant: "secondary", onClick: (e) => e.target.closest("dialog").close() })] });
  }
  await draw();
  return box;
}
