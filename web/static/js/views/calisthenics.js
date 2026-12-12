import { h, clear, api, guard, toast, pageHead, card, button, iconButton, field, seg, tabs, badge, led, emptyState, confirmDialog, dataTable, errorBox, skeleton, lineChart, legend, today, withLoading } from "../ui.js";

const FOCUS = [["push", "Empuje"], ["pull", "Tracción"], ["legs", "Piernas"], ["core", "Core"], ["skills", "Skills"], ["full", "Cuerpo completo"]];
const DAYS = [[1, "L"], [2, "M"], [3, "X"], [4, "J"], [5, "V"], [6, "S"], [7, "D"]];
const unit = (lv) => (lv.metric === "hold" ? "s" : "reps");
const lastre = (lv) => (lv.min_kg ? ` con +${lv.min_kg} kg` : "");

export default async function (root) {
  const state = { tab: "map", catalog: null, prefill: [], routineMode: "day", day: ((new Date().getDay() + 6) % 7) + 1, focus: "push", minutes: 45, movement: null };
  const body = h("div", { "aria-live": "polite" });
  const byId = {};

  // ------------------------------------------------------------ Mapa
  async function viewMap() {
    const { tracks } = await api("/api/calisthenics/map");
    const grid = h("div", { class: "grid c2" });
    const none = tracks.every((t) => t.current === null);
    tracks.forEach((t) => {
      const cur = t.levels.find((l) => l.state === "current"), nxt = t.levels.find((l) => l.state === "next");
      grid.append(card(t.name,
        h("p", { class: "hint" }, cur ? `Nivel actual: ${cur.name}` : "Sin nivel todavía", nxt ? ` · Siguiente objetivo: ${nxt.name}` : " · Línea completada"),
        h("div", { class: "stack" }, t.levels.map((lv) => h("div", { class: `skill ${lv.state}` },
          h("div", { class: "grow" }, h("div", {}, led(lv.state === "current" ? "on" : ""), h("strong", {}, lv.name)),
            h("div", { class: "muted small" }, `objetivo ${lv.target} ${unit(lv)}${lastre(lv)}`, lv.best != null ? ` · mejor ${lv.best}` : "")),
          lv.state === "current" ? badge("Nivel actual") : lv.state === "next" ? badge("Siguiente objetivo", "warn") : lv.state === "done" ? badge("Superado") : null)))));
    });
    return h("div", { class: "stack" }, none && emptyState({ title: "Aún sin evaluación", text: "Haz la evaluación inicial para ver tu nivel en cada línea de progresión.", iconName: "pulse", action: button("Hacer la evaluación", { onClick: () => go("assess") }) }), grid);
  }

  // ------------------------------------------------------------ Evaluación
  async function viewAssess() {
    const inputs = [];
    const grid = h("div", { class: "grid c2" });
    state.catalog.tracks.forEach((t) => {
      grid.append(card(t.name, h("div", { class: "stack" }, t.levels.map((lv) => {
        const v = h("input", { type: "number", min: 0, max: lv.metric === "hold" ? 3600 : 500, step: 1, inputmode: "numeric", placeholder: "—" });
        const w = lv.min_kg ? h("input", { type: "number", min: 0, max: 300, step: 0.5, value: lv.min_kg, inputmode: "decimal" }) : null;
        inputs.push({ lv, v, w });
        return h("div", { class: "row between" }, h("div", { class: "grow" }, h("strong", {}, lv.name), h("div", { class: "muted small" }, `objetivo ${lv.target} ${unit(lv)}${lastre(lv)}`)),
          h("div", { class: "row" }, field(unit(lv) === "s" ? "Segundos" : "Reps", v), w && field("Lastre kg", w)));
      }))));
    });
    const bw = h("input", { type: "number", min: 20, max: 400, step: 0.1, inputmode: "decimal" });
    const save = button("Guardar evaluación", { icon: "check", type: "submit" });
    const err = h("div", { class: "err-msg", hidden: true, role: "alert" });
    const form = h("form", { onSubmit: async (e) => {
      e.preventDefault();
      const sets = inputs.filter((x) => x.v.value !== "" && Number(x.v.value) > 0).map(({ lv, v, w }) => ({ movement: lv.id, [lv.metric === "hold" ? "seconds" : "reps"]: Math.round(Number(v.value)), weight_kg: w ? Number(w.value || 0) : 0 }));
      err.hidden = !!sets.length; err.textContent = "Introduce al menos una marca (lo máximo que hagas limpio en cada movimiento).";
      if (!sets.length) return;
      await withLoading(save, async () => {
        const r = await guard(() => api("/api/calisthenics/sessions", { method: "POST", json: { date: today(), kind: "assessment", bodyweight_kg: bw.value ? Number(bw.value) : null, sets } }), "Evaluación guardada");
        if (r) go("map");
      });
    } }, h("p", { class: "t2" }, "Anota lo máximo que consigas hacer con buena técnica en cada movimiento. Deja en blanco los que no domines."), field("Peso corporal (kg, opcional)", bw), grid, err, h("div", { class: "row" }, save));
    return form;
  }

  // ------------------------------------------------------------ Rutina
  async function viewRoutine() {
    const out = h("div", { class: "stack" });
    async function draw() {
      const q = state.routineMode === "day" ? `day=${state.day}` : `focus=${state.focus}`;
      try {
        const r = await api(`/api/calisthenics/routine?${q}&minutes=${state.minutes}`);
        clear(out);
        if (r.rest_day) { out.append(card(`Descanso activo · ${r.day_name}`, h("p", { class: "t2" }, r.notes), list(r.cooldown))); return; }
        out.append(h("p", { class: "hint" }, `${r.day_name ? r.day_name + " · " : ""}${FOCUS.find((f) => f[0] === r.focus)[1]} · aprox. ${r.estimated_minutes} min. ${r.notes}`),
          card("Calentamiento", list(r.warmup)),
          card("Trabajo principal", h("div", { class: "stack" }, r.blocks.map((b, i) => h("div", { class: `skill ${b.role === "goal" ? "next" : "current"}` },
            h("div", { class: "grow" }, h("div", {}, h("strong", {}, `${i + 1}. ${b.name}`)), h("div", { class: "t2" }, b.prescription), h("div", { class: "muted small" }, `descanso ${b.rest_s} s`)),
            badge(b.role === "goal" ? "Objetivo" : "Trabajo", b.role === "goal" ? "warn" : ""))))),
          card("Vuelta a la calma", list(r.cooldown)),
          h("div", { class: "row" }, button("Usar en el registro", { icon: "edit", onClick: () => { state.prefill = r.blocks.flatMap((b) => Array.from({ length: b.sets }, () => ({ movement: b.movement, value: b.reps ?? b.seconds ?? "", kg: (byId[b.movement]?.min_kg) || 0 }))); state.logFocus = r.focus; go("log"); } })));
      } catch (e) { clear(out).append(errorBox(e.message, draw)); }
    }
    const list = (items) => h("ul", { class: "plain" }, items.map((i) => h("li", {}, h("strong", {}, i.name), h("span", { class: "muted" }, ` · ${i.detail}`))));
    const minutes = seg([[30, "30 min"], [45, "45 min"], [60, "60 min"], [90, "90 min"]], state.minutes, (v) => { state.minutes = v; draw(); });
    const dayBox = h("div"), focusBox = h("div");
    const mode = seg([["day", "Por día"], ["focus", "Por foco"]], state.routineMode, (v) => { state.routineMode = v; dayBox.hidden = v !== "day"; focusBox.hidden = v !== "focus"; draw(); });
    dayBox.append(seg(DAYS, state.day, (v) => { state.day = Number(v); draw(); })); focusBox.append(seg(FOCUS, state.focus, (v) => { state.focus = v; draw(); }));
    dayBox.hidden = state.routineMode !== "day"; focusBox.hidden = state.routineMode !== "focus";
    const top = card(null, h("div", { class: "row" }, mode, dayBox, focusBox, minutes));
    await draw();
    return h("div", { class: "stack" }, top, out);
  }

  // ------------------------------------------------------------ Registro
  async function viewLog() {
    const mv = h("select", {}, state.catalog.tracks.map((t) => h("optgroup", { label: t.name }, t.levels.map((l) => h("option", { value: l.id }, l.name)))));
    const val = h("input", { type: "number", min: 1, max: 3600, step: 1, inputmode: "numeric" }), kg = h("input", { type: "number", min: 0, max: 300, step: 0.5, value: 0, inputmode: "decimal" });
    const date = h("input", { type: "date", value: today() }), notes = h("textarea", { maxlength: 1000 });
    const pending = state.prefill.slice(); state.prefill = [];
    const pendBox = h("div", { class: "stack" });
    const vf = field("Reps / segundos", val), fMv = field("Movimiento", mv), fDate = field("Fecha", date);
    const drawPending = () => { clear(pendBox); if (!pending.length) { pendBox.append(h("p", { class: "hint" }, "Añade series una a una o genera una rutina y pulsa «Usar en el registro».")); return; }

      pending.forEach((s, i) => {
        const lv = byId[s.movement];
        const inp = h("input", { type: "number", min: 1, max: 3600, step: 1, inputmode: "numeric", value: s.value || "", placeholder: unit(lv), "aria-label": `${lv.name}, serie ${i + 1}: ${unit(lv)}`, onInput: () => { s.value = inp.value ? Math.round(Number(inp.value)) : ""; } });
        pendBox.append(h("div", { class: "row between" }, h("span", { class: "grow" }, `${i + 1}. ${lv.name}${s.kg ? ` +${s.kg} kg` : ""}`), h("div", { class: "row" }, inp, iconButton("trash", "Quitar serie", () => { pending.splice(i, 1); drawPending(); }))));
      });
    };
    drawPending();
    const add = button("Añadir serie", { icon: "plus", variant: "secondary", onClick: () => { vf.setError(""); if (!val.value || Number(val.value) < 1) return vf.setError("Indica repeticiones o segundos"); pending.push({ movement: mv.value, value: Math.round(Number(val.value)), kg: Number(kg.value || 0) }); val.value = ""; drawPending(); val.focus(); } });
    const save = button("Guardar sesión", { icon: "check", onClick: async () => {
      fDate.setError("");
      if (!pending.length) return toast("Añade al menos una serie", "err");
      if (pending.some((s) => !s.value)) return toast("Hay series sin repeticiones o segundos", "err");
      await withLoading(save, async () => {
        const r = await guard(() => api("/api/calisthenics/sessions", { method: "POST", json: { date: date.value, kind: "workout", focus: state.logFocus || null, notes: notes.value || null, sets: pending.map((s) => ({ movement: s.movement, [byId[s.movement].metric === "hold" ? "seconds" : "reps"]: s.value, weight_kg: s.kg })) } }), "Sesión guardada");
        if (r) { state.logFocus = null; go("log"); }
      });
    } });
    const hist = h("div");
    const { sessions } = await api("/api/calisthenics/sessions?limit=20");
    if (!sessions.length) hist.append(emptyState({ title: "Sin sesiones", text: "Registra tu primera sesión para ver tu historial y tus marcas.", iconName: "pulse" }));
    else hist.append(dataTable({ filterPlaceholder: "Filtrar sesiones…", rows: sessions, columns: [{ key: "date", label: "Fecha" }, { key: "kind", label: "Tipo", render: (s) => (s.kind === "assessment" ? "Evaluación" : "Sesión") },
      { key: "sets", label: "Series", num: true, sort: (s) => s.sets.length, render: (s) => String(s.sets.length) }, { key: "resumen", label: "Resumen", sort: (s) => s.sets[0]?.name || "", render: (s) => [...new Set(s.sets.map((x) => x.name))].slice(0, 3).join(", ") },
      { key: "x", label: "", noSort: true, render: (s) => iconButton("trash", "Borrar sesión", async () => { if (await confirmDialog({ title: "Borrar sesión", text: `Se borrará la sesión del ${s.date} con sus ${s.sets.length} series.`, confirmLabel: "Borrar" })) { await guard(() => api(`/api/calisthenics/sessions/${s.id}`, { method: "DELETE" }), "Sesión borrada"); go("log"); } }) }] }));
    return h("div", { class: "grid c2" }, card("Nueva sesión", h("div", { class: "stack" }, fDate, fMv, h("div", { class: "row" }, vf, field("Lastre (kg)", kg), add), pendBox, field("Notas", notes), h("div", { class: "row" }, save))), card("Historial", hist));
  }

  // ------------------------------------------------------------ Progreso
  async function viewProgress() {
    const sel = h("select", {}, state.catalog.tracks.map((t) => h("optgroup", { label: t.name }, t.levels.map((l) => h("option", { value: l.id, selected: l.id === state.movement }, l.name)))));
    const out = h("div", { class: "stack" });
    async function draw() {
      state.movement = sel.value;
      try {
        const p = await api(`/api/calisthenics/progress/${encodeURIComponent(sel.value)}`);
        clear(out);
        if (!p.points.length) { out.append(emptyState({ title: "Sin marcas", text: "Aún no hay series de este movimiento. Registra una sesión para ver la gráfica.", iconName: "pulse", action: button("Registrar sesión", { onClick: () => go("log") }) })); return; }
        const u = p.metric === "hold" ? " s" : "";
        out.append(h("p", { class: "hint" }, `Mejor marca: ${p.personal_record}${u || " reps"} · objetivo del nivel: ${p.target}${u || " reps"}`),
          lineChart([{ name: "Mejor serie", points: p.points.map((q) => ({ x: q.date, y: q.best })) }, { name: "Objetivo", points: p.points.map((q) => ({ x: q.date, y: p.target })) }], { unit: p.metric === "hold" ? "s" : "" }), legend(["Mejor serie", "Objetivo"]),
          h("h3", { class: "mod" }, "Volumen por sesión"), lineChart([{ name: "Volumen", points: p.points.map((q) => ({ x: q.date, y: q.volume })) }]));
        if (p.points.some((q) => q.max_weight_kg > 0)) out.append(h("h3", { class: "mod" }, "Lastre máximo (kg)"), lineChart([{ name: "Lastre", points: p.points.map((q) => ({ x: q.date, y: q.max_weight_kg })) }], { unit: " kg" }));
      } catch (e) { clear(out).append(errorBox(e.message, draw)); }
    }
    sel.addEventListener("change", draw);
    await draw();
    return h("div", { class: "stack" }, card(null, field("Movimiento", sel)), card("Evolución", out));
  }

  const views = { map: viewMap, assess: viewAssess, routine: viewRoutine, log: viewLog, progress: viewProgress };
  async function go(tab) {
    state.tab = tab; clear(tabBar).append(tabs([["map", "Mapa"], ["assess", "Evaluación"], ["routine", "Rutina"], ["log", "Registro"], ["progress", "Progreso"]], go, tab));
    clear(body).append(skeleton(4));
    try { const el = await views[tab](); clear(body).append(el); } catch (e) { clear(body).append(errorBox(e.message, () => go(tab))); }
  }
  const tabBar = h("div");
  root.append(pageHead({ prompt: "cali --map --routine", title: "Calistenia Pro", lead: "Evaluación, mapa de progresión, rutinas por día o foco y registro de marcas." }), tabBar, body);
  try {
    state.catalog = await api("/api/calisthenics/catalog");
    state.catalog.tracks.forEach((t) => t.levels.forEach((l) => { byId[l.id] = l; }));
  } catch (e) { body.append(errorBox(e.message, () => location.reload())); return; }
  await go("map");
}
