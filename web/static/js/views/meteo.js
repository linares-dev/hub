import { h, clear, api, guard, toast, pageHead, card, button, toggle, field, badge, emptyState, confirmDialog, errorBox, skeleton, tabs, barChart, downloadResponse, eur, parseEuros, today } from "../ui.js";

const errMsg = (e) => e.message.replace(/^\d+:\s*/, "");
const short = (iso) => (iso ? new Date(iso).toLocaleString("sv-SE", { timeZone: "Europe/Madrid" }).slice(5, 16) : "nunca");
const cm = (v) => (v == null ? "–" : `${Number(v).toLocaleString("es-ES", { maximumFractionDigits: 1 })} cm`);
const COND = { polvo: "Polvo", primavera: "Primavera", dura: "Dura", helada: "Helada", mojada: "Mojada", transformada: "Transformada", sin_dato: "Sin dato" };
const KIND = { corte: ["Corte", "err"], cadenas: ["Cadenas", "warn"], meteo: ["Meteo", "warn"], restriccion: ["Restricción", "warn"], retencion: ["Retención", ""], otra: ["Otra", ""] };
const DAYS = ["dom", "lun", "mar", "mié", "jue", "vie", "sáb"];
const dayLabel = (iso) => { const d = new Date(iso + "T12:00:00"); return window.innerWidth < 480 ? String(d.getDate()) : `${DAYS[d.getDay()]} ${d.getDate()}`; };
const mm1 = (v) => `${Number(v).toLocaleString("es-ES", { maximumFractionDigits: 1 })} mm`;
const stat = (label, value, hot) => h("div", { class: "stat" + (hot ? " hot" : "") }, h("div", { class: "stat-v num" }, value), h("div", { class: "stat-l" }, label));

export default async function (root) {
  root.append(pageHead({ prompt: "watch -n 3600 /meteo", title: "Meteo y nieve", lead: "Lluvia en Barcelona, nieve y powder por estación, peligro de aludes, carreteras al Pirineo y tu diario de esquí. Lo que una fuente no da se marca como «no disponible»." }));
  const bar = h("div"), body = h("div", { class: "stack", "aria-live": "polite" });
  root.append(bar, body);
  let tab = "overview";
  const refresh = () => go(tab);

  // ------------------------------------------------------------ Resumen
  async function viewOverview() {
    const o = await api("/api/meteo/overview");
    const r = o.rain, thr = o.settings.powder_cm;
    const rain = r.available
      ? card("Lluvia en Barcelona hoy", h("div", { class: "stat-grid" }, stat("Previsto", mm1(r.mm), r.rains), stat("Prob. máxima", `${r.prob} %`)),
        h("p", { class: r.rains ? "" : "hint" }, r.rains ? `Va a llover${r.hours ? ": " + r.hours : ""}. El aviso sale a las 07:30.` : "No se espera lluvia relevante: no hay aviso matinal."),
        h("div", { class: "rows" }, r.days.slice(1, 4).map((d) => h("div", { class: "row between small" }, h("span", {}, dayLabel(d.day)), h("span", { class: "muted num" }, `${mm1(d.mm)} · ${d.prob} %`)))))
      : card("Lluvia en Barcelona hoy", emptyState({ title: "No disponible", text: r.reason || "Open-Meteo no respondió.", iconName: "alert" }));
    const pw = o.powder.length
      ? card("Powder previsto", h("div", { class: "rows" }, o.powder.map((s) => h("div", { class: "rowitem" }, h("div", { class: "row between" }, h("strong", {}, s.name), badge(`${cm(s.snow.next24)} en 24 h`, "warn")), h("div", { class: "muted small" }, `48 h: ${cm(s.snow.next48)} · 72 h: ${cm(s.snow.next72)}`)))))
      : card("Powder previsto", h("p", { class: "hint" }, `Ninguna estación con alerta supera ${thr.toLocaleString("es-ES")} cm de nieve nueva en 24 h.`), h("div", { class: "rows" }, o.stations.filter((s) => s.powder_alert).map((s) => h("div", { class: "row between small" }, h("span", {}, s.name), h("span", { class: "muted num" }, s.snow ? `${cm(s.snow.next24)} (24 h) · ${cm(s.snow.next7d)} (7 d)` : "no disponible")))));
    const av = o.stations.filter((s) => s.avalanche.available).sort((a, b) => b.avalanche.level - a.avalanche.level).slice(0, 4);
    const aval = card("Aludes: las zonas con más peligro", av.length ? h("div", { class: "rows" }, av.map((s) => h("div", { class: "row between" }, h("span", {}, s.name), badge(s.avalanche.label, s.avalanche.level >= 4 ? "err" : s.avalanche.level >= 3 ? "warn" : "")))) : h("p", { class: "hint" }, "Boletines no disponibles todavía."));
    const roads = card("Carreteras", !o.roads_available ? h("p", { class: "hint" }, "Sin datos del SCT todavía.") : o.roads_cuts.length ? h("div", { class: "rows" }, o.roads_cuts.map((c) => h("div", { class: "row between" }, h("strong", {}, c.road), badge(`${c.n} corte${c.n > 1 ? "s" : ""} o cadenas`, "err")))) : h("p", { class: "hint" }, "Sin cortes ni cadenas en las carreteras vigiladas."));
    return h("div", { class: "stack" }, rain, pw, aval, roads);
  }

  // ------------------------------------------------------------ Nieve
  async function viewSnow() {
    const { stations, powder_cm } = await api("/api/meteo/stations");
    const open = new Set();
    const list = h("div", { class: "rows" });
    const draw = () => {
      clear(list);
      stations.filter((s) => s.enabled).forEach((s) => {
        const sn = s.snow;
        const head = h("div", { class: "row between" }, h("strong", {}, s.name), h("span", { class: "row" }, s.powder_alert ? badge("Alerta powder", sn && sn.powder ? "warn" : "") : null, badge(s.country)));
        const grid = sn ? h("div", { class: "stat-grid4" }, stat("Últ. 24 h", cm(sn.last24)), stat("Próx. 24 h", cm(sn.next24), sn.powder), stat("48 h", cm(sn.next48)), stat("72 h", cm(sn.next72))) : h("p", { class: "hint" }, "Previsión no disponible todavía.");
        const item = h("div", { class: "rowitem" }, head, grid);
        if (sn) {
          const more = button(open.has(s.id) ? "Ocultar 7 días" : "Ver 7 días", { variant: "secondary", small: true, onClick: () => { open.has(s.id) ? open.delete(s.id) : open.add(s.id); draw(); } });
          item.append(h("div", { class: "row between" }, h("span", { class: "muted small" }, `A ${s.elev} m · mín. 24 h: ${sn.tmin24 == null ? "–" : sn.tmin24 + " °C"}`), more));
          if (open.has(s.id)) item.append(barChart(sn.days.map((d) => ({ label: dayLabel(d.day), values: [{ name: "Nieve (cm)", v: d.snow || 0 }] })), { width: 360, height: 170, fmt: (v) => `${v} cm` }), h("div", { class: "muted small" }, "Nieve nueva por día según el modelo (cm; en el móvil, el eje es el día del mes). Es una previsión, no la nieve caída."));
        }
        list.append(item);
      });
    };
    draw();
    return card("Nieve nueva prevista", h("p", { class: "hint" }, `Open-Meteo, a la altitud de referencia de cada estación. Alerta de powder con ${powder_cm.toLocaleString("es-ES")} cm en 24 h (configurable en Ajustes); el resto de estaciones son solo de consulta.`), list,
      h("h3", { class: "sub" }, "Estado de pistas y remontes"), h("p", { class: "hint" }, "No disponible en ninguna de las 13 estaciones: ninguna ofrece un dato abierto que se pueda leer de forma lícita. Se enlaza a la web oficial."),
      h("div", { class: "rows" }, stations.map((s) => h("div", { class: "rowitem" }, h("div", { class: "row between" }, h("strong", {}, s.name), h("a", { href: s.pistes.link, target: "_blank", rel: "noopener noreferrer" }, "Web oficial")), h("div", { class: "muted small" }, `No disponible: ${s.pistes.reason}.`)))));
  }

  // ------------------------------------------------------------ Aludes
  async function viewAvalanche() {
    const d = await api("/api/meteo/avalanche");
    return h("div", { class: "stack" },
      card("Peligro de aludes por estación", h("p", { class: "hint" }, "Valoración máxima del día por microrregión, de los boletines oficiales publicados por EAWS (ICGC y Aran, Andorra, Météo-France, Tirol, Suiza y Valle de Aosta). Es un resumen: antes de salir lee el boletín completo."),
        h("div", { class: "rows" }, d.stations.map((s) => h("div", { class: "rowitem" },
          h("div", { class: "row between" }, h("strong", {}, s.name), s.available ? badge(s.label, s.level >= 4 ? "err" : s.level >= 3 ? "warn" : "") : badge("No disponible", "warn")),
          h("div", { class: "muted small" }, s.available ? `${s.zone || "Microrregión " + s.region} · boletín del ${s.bulletin_day}` : `${s.reason}`),
          s.link ? h("a", { href: s.link, target: "_blank", rel: "noopener noreferrer", class: "small" }, "Boletín oficial") : null)))),
      card("Escala", h("div", { class: "rows" }, Object.entries(d.scale).map(([k, v]) => h("div", { class: "row small" }, h("strong", { class: "num" }, k), h("span", {}, v))))));
  }

  // ------------------------------------------------------------ Carreteras
  async function viewRoads() {
    const d = await api("/api/meteo/roads");
    let onlyCuts = false;
    const list = h("div", { class: "rows" });
    const draw = () => {
      clear(list);
      d.roads.forEach((r) => {
        const inc = r.incidents.filter((i) => !onlyCuts || i.kind === "corte" || i.kind === "cadenas");
        list.append(h("div", { class: "rowitem" }, h("div", { class: "row between" }, h("strong", {}, r.road), r.worst ? badge(KIND[r.worst][0], KIND[r.worst][1]) : badge("Sin incidencias")), h("div", { class: "muted small" }, r.note),
          ...inc.map((i) => h("div", { class: "incident" }, h("div", { class: "row between" }, badge(KIND[i.kind][0], KIND[i.kind][1]), h("span", { class: "muted small num" }, `PK ${i.pk_from}–${i.pk_to}`)),
            h("div", { class: "small" }, `${i.description}${i.cause ? " · " + i.cause : ""}`), i.detail ? h("div", { class: "muted small" }, i.detail) : null))));
      });
    };
    draw();
    return h("div", { class: "stack" },
      card("Carreteras al Pirineo", !d.available ? emptyState({ title: "No disponible", text: "Todavía no hay datos del Servei Català de Trànsit.", iconName: "alert" }) : h("div", { class: "stack" },
        toggle("Solo cortes y cadenas", false, (on) => { onlyCuts = on; draw(); }),
        h("p", { class: "hint" }, `Fuente: Servei Català de Trànsit · actualizado ${short(d.updated_at)}. ${d.chains_note}`), list)),
      card("Andorra", h("p", { class: "hint" }, `No disponible: ${d.andorra.reason}.`)));
  }

  // ------------------------------------------------------------ Diario
  async function viewDiary() {
    const [{ days }, sum, { stations }] = await Promise.all([api("/api/meteo/diary"), api("/api/meteo/diary/summary"), api("/api/meteo/stations")]);
    let editing = null;
    const dayIn = h("input", { type: "date", value: today(), max: today() });
    const st = h("input", { type: "text", maxlength: 60, list: "est-list", placeholder: "Estación", autocomplete: "off" });
    const dl = h("datalist", { id: "est-list" }, stations.map((s) => h("option", { value: s.name })));
    const cond = h("select", {}, Object.entries(COND).map(([v, l]) => h("option", { value: v }, l)));
    const rat = h("select", {}, [["", "Sin valorar"], ...[1, 2, 3, 4, 5].map((n) => [String(n), `${n} / 5`])].map(([v, l]) => h("option", { value: v }, l)));
    const spend = h("input", { type: "text", inputmode: "decimal", placeholder: "0,00" });
    const notes = h("textarea", { maxlength: 500, rows: 2, placeholder: "Notas (opcional)" });
    const reset = () => { editing = null; dayIn.value = today(); st.value = ""; cond.value = "sin_dato"; rat.value = ""; spend.value = ""; notes.value = ""; save.textContent = "Añadir día"; };
    const save = button("Añadir día", { onClick: async () => {
      const cents = spend.value.trim() === "" ? 0 : parseEuros(spend.value);
      if (cents === null || Number.isNaN(cents)) return toast("Importe no válido", "err");
      const payload = { day: dayIn.value, station_name: st.value, conditions: cond.value, rating: rat.value ? Number(rat.value) : null, spend_cents: cents, notes: notes.value };
      try { await api(editing ? `/api/meteo/diary/${editing}` : "/api/meteo/diary", { method: editing ? "PUT" : "POST", json: payload }); toast(editing ? "Día actualizado" : "Día añadido", "ok"); go("diary"); } catch (e) { toast(errMsg(e), "err"); }
    } });
    const form = card(editing ? "Editar día" : "Añadir día de esquí", dl, field("Fecha", dayIn), field("Estación", st), field("Condiciones", cond), field("Valoración", rat), field("Gasto (€)", spend, { hint: "Forfait, comida, gasolina… lo que quieras sumar." }), field("Notas", notes), h("div", { class: "row" }, save));
    const s = sum;
    const resumen = card(`Temporada ${s.season}`, s.days ? h("div", { class: "stack" },
      h("div", { class: "stat-grid4" }, stat("Días", String(s.days)), stat("Estaciones", String(s.stations)), stat("Gasto", eur(s.spend_cents)), stat("Por día", eur(s.avg_spend_cents))),
      s.avg_rating ? h("p", { class: "hint" }, `Valoración media ${s.avg_rating} / 5 · primer día ${s.first} · último ${s.last}`) : null,
      h("div", { class: "rows" }, s.by_station.map((x) => h("div", { class: "row between small" }, h("span", {}, x.station), h("span", { class: "muted num" }, `${x.days} día${x.days > 1 ? "s" : ""} · ${eur(x.spend_cents)}`)))),
      h("div", { class: "row small muted" }, Object.entries(s.by_conditions).map(([k, v]) => badge(`${COND[k] || k}: ${v}`))))
      : emptyState({ title: "Aún no hay días en esta temporada", text: "Añade tu primer día de esquí con el formulario.", iconName: "calendar" }),
      s.seasons.length ? button("Descargar CSV", { variant: "secondary", small: true, onClick: async () => { try { await downloadResponse(await api("/api/meteo/diary.csv", { raw: true }), "diario-esqui.csv"); } catch (e) { toast(errMsg(e), "err"); } } }) : null);
    const lista = card("Días registrados", days.length ? h("div", { class: "rows" }, days.map((d) => h("div", { class: "rowitem" },
      h("div", { class: "row between" }, h("strong", {}, d.station_name), h("span", { class: "muted small num" }, d.day)),
      h("div", { class: "small" }, `${COND[d.conditions] || d.conditions}${d.rating ? " · " + d.rating + "/5" : ""} · ${eur(d.spend_cents)}`), d.notes ? h("div", { class: "muted small pre" }, d.notes) : null,
      h("div", { class: "row" }, button("Editar", { variant: "secondary", small: true, onClick: () => { editing = d.id; dayIn.value = d.day; st.value = d.station_name; cond.value = d.conditions; rat.value = d.rating ? String(d.rating) : ""; spend.value = (d.spend_cents / 100).toFixed(2).replace(".", ","); notes.value = d.notes; save.textContent = "Guardar cambios"; form.scrollIntoView({ behavior: "smooth" }); } }),
        button("Borrar", { variant: "danger", small: true, onClick: async () => { if (!(await confirmDialog({ title: "Borrar día", text: `${d.station_name} · ${d.day}`, confirmLabel: "Borrar" }))) return; await guard(() => api(`/api/meteo/diary/${d.id}`, { method: "DELETE" }), "Borrado"); go("diary"); } }))))) : emptyState({ title: "Sin días registrados", text: "Tu diario está vacío.", iconName: "file" }));
    return h("div", { class: "stack" }, resumen, form, lista);
  }

  // ------------------------------------------------------------ Ajustes
  async function viewSettings() {
    const o = await api("/api/meteo/overview");
    const S = o.settings;
    const num = (v, step) => h("input", { type: "number", value: v, step, inputmode: "decimal" });
    const powder = num(S.powder_cm, "0.5"), mm = num(S.rain_min_mm, "0.1"), prob = num(S.rain_min_prob, "5");
    const put = (patch) => guard(() => api("/api/settings", { method: "PUT", json: patch }), "Guardado");
    const save = button("Guardar umbrales", { onClick: async () => { try { await api("/api/settings", { method: "PUT", json: { powder_cm: Number(powder.value), rain_min_mm: Number(mm.value), rain_min_prob: Number(prob.value) } }); toast("Umbrales guardados", "ok"); go("settings"); } catch (e) { toast(errMsg(e), "err"); } } });
    const sts = card("Alerta de powder por estación", h("p", { class: "hint" }, "Solo las estaciones marcadas avisan. Por defecto: La Molina, Masella, Grandvalira y Pal Arinsal."),
      h("div", { class: "rows" }, o.stations.map((s) => toggle(s.name, !!s.powder_alert, (on) => guard(() => api(`/api/meteo/stations/${s.id}`, { method: "PUT", json: { powder_alert: on } }), "Guardado")))));
    const src = card("Fuentes", h("div", { class: "rows" }, o.sources.map((x) => h("div", { class: "rowitem" },
      h("div", { class: "row between" }, h("strong", {}, x.name), x.last_error ? badge("Con fallo", "err") : x.last_ok ? badge("OK") : badge("Sin datos aún", "warn")),
      h("div", { class: "small" }, `Cubre: ${x.covers}`), h("div", { class: "muted small" }, `No cubre: ${x.lacks}`), x.last_error ? h("div", { class: "small err-inline" }, x.last_error) : null,
      h("div", { class: "muted small" }, `Último OK: ${short(x.last_ok)}${x.detail ? " · " + x.detail : ""}`)))),
      button("Actualizar ahora", { small: true, icon: "refresh", onClick: async () => { await guard(() => api("/api/meteo/refresh", { method: "POST" }), "Actualizando…"); setTimeout(() => go("settings"), 5000); } }));
    return h("div", { class: "stack" },
      card("Avisos", toggle("Aviso matinal (07:30) solo si va a llover en Barcelona", S.rain_alert, (on) => put({ rain_alert: on })),
        field("Lluvia mínima del día (mm)", mm), field("Probabilidad máxima mínima (%)", prob), field("Powder: nieve nueva en 24 h (cm)", powder, { hint: "Para probar la alerta baja el umbral y pulsa «Actualizar ahora»." }), save),
      sts, src);
  }

  const views = { overview: viewOverview, snow: viewSnow, avalanche: viewAvalanche, roads: viewRoads, diary: viewDiary, settings: viewSettings };
  async function go(t) {
    tab = t; clear(bar).append(tabs([["overview", "Resumen"], ["snow", "Nieve"], ["avalanche", "Aludes"], ["roads", "Carreteras"], ["diary", "Diario"], ["settings", "Ajustes"]], (x) => go(x), t));
    clear(body).append(skeleton(4));
    try { clear(body).append(await views[t]()); } catch (e) { clear(body).append(errorBox(errMsg(e), refresh)); }
  }
  await go("overview");
}
