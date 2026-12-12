import { h, clear, api, guard, toast, pageHead, card, button, iconButton, field, toggle, seg, badge, led, emptyState, confirmDialog, modal, dataTable, errorBox, skeleton, isoDate, pad } from "../ui.js";

const MONTHS = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"];
const DOW = ["lun", "mar", "mié", "jue", "vie", "sáb", "dom"];
const KINDS = { event: "Evento", maintenance: "Mantenimiento", subscription: "Suscripción", alert: "Alerta" };

const parse = (s) => new Date(+s.slice(0, 4), +s.slice(5, 7) - 1, +s.slice(8, 10));
const addDays = (d, n) => { const x = new Date(d); x.setDate(x.getDate() + n); return x; };
const mondayOf = (d) => addDays(d, -((d.getDay() + 6) % 7));
const hhmm = (e) => (e.all_day || e.start.length <= 10 ? "" : e.start.slice(11, 16) + " ");

export default async function (root) {
  const state = { mode: "month", cursor: new Date(), events: [] };
  const board = h("div", { "aria-live": "polite" });
  const title = h("h2", { class: "mod" });
  const alertsBox = h("div");

  function range() {
    if (state.mode === "month") { const first = new Date(state.cursor.getFullYear(), state.cursor.getMonth(), 1); const from = mondayOf(first); return [from, addDays(from, 41)]; }
    if (state.mode === "week") { const from = mondayOf(state.cursor); return [from, addDays(from, 6)]; }
    const from = new Date(state.cursor.getFullYear(), state.cursor.getMonth(), state.cursor.getDate()); return [from, addDays(from, 30)];
  }
  const eventsOn = (day) => { const k = isoDate(day); return state.events.filter((e) => e.start.slice(0, 10) <= k && (e.end || e.start).slice(0, 10) >= k); };

  function evButton(e) {
    return h("button", { type: "button", class: `ev ${e.kind}`, title: `${KINDS[e.kind]}: ${e.title}`, onClick: () => openEvent(e) }, hhmm(e) + e.title);
  }

  function draw() {
    const [from, to] = range();
    clear(board);
    if (state.mode === "month") {
      title.textContent = `${MONTHS[state.cursor.getMonth()]} ${state.cursor.getFullYear()}`;
      const grid = h("div", { class: "cal-grid", role: "grid", "aria-label": title.textContent }, DOW.map((d) => h("div", { class: "cal-head", role: "columnheader" }, d)));
      for (let i = 0; i < 42; i++) {
        const day = addDays(from, i), evs = eventsOn(day);
        grid.append(h("div", { class: `cal-cell ${day.getMonth() !== state.cursor.getMonth() ? "other" : ""} ${isoDate(day) === isoDate(new Date()) ? "today" : ""}`, role: "gridcell" },
          h("div", { class: "d" }, String(day.getDate())), evs.slice(0, 3).map(evButton),
          evs.length > 3 && h("button", { type: "button", class: "ev", onClick: () => { state.cursor = day; state.mode = "agenda"; load(); } }, `+${evs.length - 3} más`)));
      }
      board.append(grid);
    } else if (state.mode === "week") {
      title.textContent = `Semana del ${from.getDate()} de ${MONTHS[from.getMonth()]} de ${from.getFullYear()}`;
      board.append(h("div", { class: "week" }, Array.from({ length: 7 }, (_, i) => { const day = addDays(from, i); return h("div", { class: "day" }, h("h4", {}, `${DOW[i]} ${day.getDate()}`), eventsOn(day).map(evButton)); })));
    } else {
      title.textContent = `Agenda desde el ${from.getDate()} de ${MONTHS[from.getMonth()]}`;
      const days = Array.from({ length: 31 }, (_, i) => addDays(from, i)).filter((d) => eventsOn(d).length);
      if (!days.length) board.append(emptyState({ title: "Agenda vacía", text: "No hay eventos en los próximos 30 días.", iconName: "calendar", action: button("Nuevo evento", { icon: "plus", onClick: () => openForm() }) }));
      days.forEach((d) => board.append(h("div", { class: "agenda-day" }, h("h4", {}, `${DOW[(d.getDay() + 6) % 7]} ${d.getDate()} ${MONTHS[d.getMonth()]}`), eventsOn(d).map((e) => h("div", { class: "row" }, evButton(e), h("span", { class: "muted small" }, KINDS[e.kind]))))));
    }
  }

  async function load() {
    const [from, to] = range();
    try {
      const d = await api(`/api/calendar/events?from=${isoDate(from)}&to=${isoDate(to)}`);
      state.events = d.events; draw();
    } catch (e) { clear(board).append(errorBox(e.message, load)); }
  }

  function step(dir) {
    const c = state.cursor;
    if (state.mode === "month") state.cursor = new Date(c.getFullYear(), c.getMonth() + dir, 1);
    else if (state.mode === "week") state.cursor = addDays(c, 7 * dir);
    else state.cursor = addDays(c, 31 * dir);
    load();
  }

  function openForm(ev) {
    const t = h("input", { type: "text", value: ev ? ev.title : "", maxlength: 120, autocomplete: "off" });
    const kind = h("select", {}, ["event", "maintenance"].map((k) => h("option", { value: k, selected: ev ? ev.kind === k : k === "event" }, KINDS[k])));
    const notes = h("textarea", { maxlength: 2000 }, ev && ev.notes ? ev.notes : "");
    const start = h("input", { type: "date" }), end = h("input", { type: "date" });
    let allDay = ev ? ev.all_day : false;
    const sw = toggle("Todo el día", allDay, (v) => { allDay = v; retype(); });
    function retype() {
      const keep = [start.value.slice(0, 10), end.value.slice(0, 10)];
      start.type = end.type = allDay ? "date" : "datetime-local";
      start.value = keep[0] ? (allDay ? keep[0] : keep[0] + "T09:00") : ""; end.value = keep[1] ? (allDay ? keep[1] : keep[1] + "T10:00") : "";
    }
    const now = isoDate(state.cursor);
    start.type = end.type = allDay ? "date" : "datetime-local";
    start.value = ev ? ev.start : allDay ? now : now + "T09:00"; end.value = ev && ev.end ? ev.end : "";
    const fT = field("Título", t), fS = field("Inicio", start), fE = field("Fin (opcional)", end), fK = field("Tipo", kind), fN = field("Notas", notes);
    const save = button("Guardar", { type: "submit", icon: "check" });
    const form = h("form", { onSubmit: async (e) => {
      e.preventDefault(); [fT, fS, fE].forEach((f) => f.setError(""));
      if (!t.value.trim()) return fT.setError("Escribe un título");
      if (!start.value) return fS.setError("Indica el inicio");
      if (end.value && end.value < start.value) return fE.setError("El fin no puede ser anterior al inicio");
      const body = { title: t.value.trim(), kind: kind.value, start: start.value, end: end.value || null, all_day: allDay, notes: notes.value || null };
      const r = await guard(() => api(ev ? `/api/calendar/events/${ev.id}` : "/api/calendar/events", { method: ev ? "PUT" : "POST", json: body }), ev ? "Evento actualizado" : "Evento creado");
      if (r) { dlg.close(); load(); }
    } }, fT, fK, h("div", { class: "field" }, sw), fS, fE, fN);
    const dlg = modal({ title: ev ? "Editar evento" : "Nuevo evento", body: form, actions: [ev && button("Borrar", { variant: "danger", icon: "trash", onClick: async () => {
        if (await confirmDialog({ title: "Borrar evento", text: `Se borrará «${ev.title}». No se puede deshacer.`, confirmLabel: "Borrar" })) { await guard(() => api(`/api/calendar/events/${ev.id}`, { method: "DELETE" }), "Evento borrado"); dlg.close(); load(); }
      } }), button("Cancelar", { variant: "secondary", onClick: () => dlg.close() }), button("Guardar", { icon: "check", onClick: () => form.requestSubmit() })] });
    t.focus();
  }

  function openEvent(e) {
    if (e.editable) return openForm(e);
    const dlg = modal({ title: e.title, body: h("div", { class: "stack" }, h("div", {}, badge(KINDS[e.kind], e.kind === "alert" ? "err" : "")), h("p", { class: "muted" }, `${e.start.replace("T", " ")}${e.end ? " → " + e.end.replace("T", " ") : ""}`), e.notes && h("p", { class: "t2" }, e.notes), h("p", { class: "hint" }, "Evento generado por el sistema: no se edita aquí.")),
      actions: [button("Cerrar", { variant: "secondary", onClick: () => dlg.close() })] });
  }

  async function loadAlerts() {
    try {
      const [{ alerts }, { mails }] = await Promise.all([api("/api/calendar/alerts?limit=30"), api("/api/calendar/mail-log?limit=1")]);
      clear(alertsBox);
      const mode = mails.length ? mails[0].status : null;
      alertsBox.append(h("p", { class: "hint" }, "Correo de alertas: ", mode === "sent" ? "enviado por SMTP" : mode === "error" ? "último envío con error" : "modo simulación (SMTP sin configurar)", "."));
      if (!alerts.length) { alertsBox.append(emptyState({ title: "Sin alertas", text: "Cuando Grafana avise por el webhook, las alertas aparecerán aquí y en el calendario.", iconName: "alert" })); return; }
      alertsBox.append(dataTable({ filterPlaceholder: "Filtrar alertas…", rows: alerts,
        columns: [{ key: "name", label: "Alerta" }, { key: "status", label: "Estado", render: (a) => h("span", {}, led(a.status === "firing" ? "err" : "on"), a.status === "firing" ? "FIRING" : "Resuelta") },
          { key: "severity", label: "Severidad", render: (a) => a.severity || "-" }, { key: "count", label: "Avisos", num: true }, { key: "last_seen", label: "Último", render: (a) => a.last_seen.replace("T", " ").replace("Z", "") },
          { key: "x", label: "", noSort: true, render: (a) => iconButton("trash", `Descartar ${a.name}`, async () => { if (await confirmDialog({ title: "Descartar alerta", text: `Se quitará «${a.name}» del registro y del calendario.`, confirmLabel: "Descartar" })) { await guard(() => api(`/api/calendar/alerts/${a.id}`, { method: "DELETE" })); loadAlerts(); load(); } }) }] }));
    } catch (e) { clear(alertsBox).append(errorBox(e.message, loadAlerts)); }
  }

  const modeSeg = seg([["month", "Mes"], ["week", "Semana"], ["agenda", "Agenda"]], "month", (v) => { state.mode = v; load(); });
  root.append(pageHead({ prompt: "cal --view month", title: "Calendario", lead: "Eventos, ventanas de mantenimiento y alertas de Grafana (vía webhook)." }),
    card(null, h("div", { class: "row between" }, h("div", { class: "row" }, iconButton("left", "Anterior", () => step(-1)), iconButton("right", "Siguiente", () => step(1)), button("Hoy", { variant: "secondary", small: true, onClick: () => { state.cursor = new Date(); load(); } }), title),
      h("div", { class: "row" }, modeSeg, button("Nuevo evento", { icon: "plus", small: true, onClick: () => openForm() }))), h("div", { class: "field" }), board),
    card("Alertas recientes", alertsBox));
  board.append(skeleton(5));
  await Promise.all([load(), loadAlerts()]);
}
