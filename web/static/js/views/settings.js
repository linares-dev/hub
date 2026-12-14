import { h, clear, api, guard, toast, pageHead, card, button, toggle, field, badge, led, emptyState, dataTable, errorBox, skeleton, withLoading } from "../ui.js";

const fmt = (iso) => new Date(iso).toLocaleString("sv-SE", { timeZone: "Europe/Madrid" }).slice(5, 16);
const ST = { sent: ["Enviado", ""], "dry-run": ["Simulado", "warn"], held: ["Retenido", "warn"], digested: ["En resumen", ""], suppressed: ["Suprimido", "warn"], error: ["Error", "err"] };

export default async function (root) {
  root.append(pageHead({ prompt: "cat /etc/hub/avisos.conf", title: "Ajustes", lead: "Avisos al móvil (ntfy), horas de silencio y modo partido. Las tareas programadas están en Ops Hub → Tareas." }));
  const holder = h("div", { class: "stack" }); root.append(holder); holder.append(skeleton(4));
  let data;
  try { data = await api("/api/settings"); } catch (e) { clear(holder).append(errorBox(e.message)); return null; }
  const S = data.settings;
  const save = (patch) => guard(() => api("/api/settings", { method: "PUT", json: patch }), "Guardado");

  const status = card("Canal de avisos",
    h("div", { class: "row" }, led(data.ntfy.configured ? "on" : ""), h("strong", {}, data.ntfy.configured ? "ntfy conectado" : "ntfy sin configurar (modo simulado)"),
      h("span", { class: "muted" }, data.ntfy.url || "Define NTFY_URL y NTFY_TOKEN en el .env"), data.ntfy.quiet_now ? badge("Silencio ahora", "warn") : badge("Fuera del silencio")),
    h("p", { class: "hint" }, data.ntfy.last ? `Último envío real: ${fmt(data.ntfy.last.created_at)} (${data.ntfy.last.status}).` : "Todavía no se ha enviado ningún aviso real."));

  const qs = h("input", { type: "time", value: S.quiet_start, "aria-label": "Inicio del silencio", onChange: () => save({ quiet_start: qs.value }) });
  const qe = h("input", { type: "time", value: S.quiet_end, "aria-label": "Fin del silencio", onChange: () => save({ quiet_end: qe.value }) });
  const quiet = card("Silencio y modo partido",
    h("div", { class: "stack" },
      toggle("Horas de silencio (los avisos se retienen y llegan en un resumen al terminar)", S.quiet_enabled, (on) => save({ quiet_enabled: on })),
      h("div", { class: "row" }, field("Desde", qs), field("Hasta", qe)),
      toggle("Modo partido (avisos de alineación, goles y final del Barça)", S.match_mode, (on) => save({ match_mode: on })),
      toggle("Los avisos de partido suenan aunque sea hora de silencio (solo con modo partido)", S.match_ignores_quiet, (on) => save({ match_ignores_quiet: on })),
      h("p", { class: "hint" }, "Por defecto 23:00–07:30 (Europe/Madrid). Los avisos urgentes del propio Hub suenan siempre.")));

  const sel = h("select", { "aria-label": "Canal de prueba" }, Object.entries(data.topics).map(([t, d]) => h("option", { value: t }, `${t} · ${d}`)));
  const testBtn = button("Enviar aviso de prueba", { icon: "bell", onClick: () => withLoading(testBtn, async () => {
    try { const r = await api("/api/notify/test", { method: "POST", json: { topic: sel.value } }); toast(`Aviso: ${ST[r.status]?.[0] || r.status}${r.error ? " — " + r.error : ""}`, r.status === "error" ? "err" : "ok"); loadLog(); }
    catch (e) { toast(e.message, "err"); }
  }) });
  const matchBtn = button("Probar como aviso de partido", { variant: "secondary", onClick: async () => { const r = await api("/api/notify/test", { method: "POST", json: { topic: "hub-fcb", kind: "match" } }); toast(`Aviso de partido: ${ST[r.status]?.[0] || r.status}`); loadLog(); } });
  const test = card("Probar el canal", h("div", { class: "row" }, sel, testBtn, matchBtn), h("p", { class: "hint" }, "En el iPhone debe sonar al momento (Tailscale conectado). Si ntfy no está configurado, queda como «Simulado»."));

  const logBox = h("div");
  async function loadLog() {
    const { log } = await api("/api/notify/log?limit=60");
    clear(logBox).append(log.length ? h("div", { class: "rows" }, log.map((r) => h("div", { class: "rowitem" },
      h("div", { class: "row between" }, h("span", { class: "muted small" }, `${fmt(r.created_at)} · ${r.topic}`), badge(ST[r.status]?.[0] || r.status, ST[r.status]?.[1] || "")),
      h("strong", {}, r.title), h("div", { class: "muted small" }, r.error ? `${r.message} — ${r.error}` : r.message)))) : emptyState({ title: "Sin avisos todavía", text: "Aquí verás todo lo que el Hub envía, retiene o suprime.", iconName: "bell" }));
  }
  clear(holder).append(status, quiet, test, card("Historial de avisos", logBox));
  await loadLog();
  return null;
}
