import { h, clear, api, guard, toast, pageHead, card, button, toggle, field, badge, led, emptyState, confirmDialog, modal, errorBox, skeleton, tabs, seg, withLoading } from "../ui.js";
import { copyText } from "../md.js";

const errMsg = (e) => e.message.replace(/^\d+:\s*/, "");
const TZ = "Europe/Madrid";
const when = (iso) => new Date(iso).toLocaleString("es-ES", { timeZone: TZ, weekday: "short", day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });
const short = (iso) => (iso ? new Date(iso).toLocaleString("sv-SE", { timeZone: TZ }).slice(5, 16) : "nunca");
const countdown = (iso) => { const m = Math.round((new Date(iso) - Date.now()) / 60000); if (m < -240) return ""; if (m <= 0) return "en curso o terminado"; const d = Math.floor(m / 1440), hh = Math.floor((m % 1440) / 60); return d ? `en ${d} d ${hh} h` : hh ? `en ${hh} h ${m % 60} min` : `en ${m} min`; };
const ST = { scheduled: "Programado", live: "En directo", finished: "Finalizado", postponed: "Aplazado", cancelled: "Cancelado" };

export default async function (root) {
  root.append(pageHead({ prompt: "tail -f /fcb/partido", title: "FC Barcelona", lead: "Primer equipo masculino: calendario de todas las competiciones, modo partido, clasificación y plantilla. Lo que una fuente no da se marca como «no disponible»." }));
  const bar = h("div"), body = h("div", { class: "stack", "aria-live": "polite" });
  root.append(bar, body);
  let tab = "matches", ov = null;

  async function loadOv() { ov = await api("/api/fcb/overview"); }
  const setSetting = (patch) => guard(() => api("/api/settings", { method: "PUT", json: patch }), "Guardado").then(() => go(tab));

  function scoreView(m) {
    if (m.status === "scheduled" || m.status === "postponed" || m.status === "cancelled") return h("span", { class: "muted" }, ST[m.status]);
    if (m.masked) return h("span", { class: "muted" }, "Resultado oculto");
    return h("strong", { class: "num" }, `${m.home_score ?? "–"} - ${m.away_score ?? "–"}`);
  }
  function matchRow(m) {
    const reveal = m.masked ? button("Mostrar", { variant: "secondary", small: true, onClick: async () => { await guard(() => api(`/api/fcb/matches/${m.id}/spoiler`, { method: "PUT", json: { hide: false } })); go(tab); } })
      : (m.spoiler_override === 0 ? button("Volver a ocultar", { variant: "secondary", small: true, onClick: async () => { await guard(() => api(`/api/fcb/matches/${m.id}/spoiler`, { method: "PUT", json: { hide: null } })); go(tab); } }) : null);
    return h("div", { class: "rowitem" },
      h("div", { class: "row between" }, h("span", { class: "muted small" }, `${m.competition_name}${m.round ? " · J" + m.round : ""}`), m.simulated ? badge("Simulado", "warn") : m.status === "live" ? badge("En directo") : null),
      h("div", { class: "row between" }, h("strong", {}, `${m.home} - ${m.away}`), scoreView(m)),
      h("div", { class: "row between" }, h("span", { class: "muted small" }, `${when(m.kickoff)}${m.venue ? " · " + m.venue : ""}`), reveal));
  }

  // ------------------------------------------------------------ Partidos
  async function viewMatches() {
    await loadOv();
    const S = ov.settings, n = ov.next;
    const modes = card("Modos", h("div", { class: "stack" },
      toggle("Modo partido: avisos de alineación (1 h antes), goles y final", S.match_mode, (on) => setSetting({ match_mode: on })),
      toggle("Modo sin spoilers: oculta resultados, goleadores y tabla, y no avisa de goles ni del final", S.spoiler_free, (on) => setSetting({ spoiler_free: on }))));
    let next;
    if (n) {
      const lu = n.lineup && n.lineup.start && n.lineup.start.length;
      next = h("section", { class: "card" }, h("h2", { class: "mod" }, "Siguiente partido"),
        h("div", { class: "muted small" }, `${n.competition_name}${n.round ? " · jornada " + n.round : ""}${n.simulated ? " · SIMULADO" : ""}`),
        h("div", { class: "fcb-vs" }, h("span", {}, n.home), h("span", { class: "muted" }, "vs"), h("span", {}, n.away)),
        h("div", { class: "row between" }, h("strong", {}, when(n.kickoff)), badge(countdown(n.kickoff) || ST[n.status], n.status === "live" ? "" : "")),
        n.venue ? h("div", { class: "muted small" }, n.venue) : null,
        n.status === "live" || n.status === "finished" ? h("div", {}, scoreView(n)) : null,
        h("div", { class: "hint" }, lu ? `Alineación: ${n.lineup.start.map((p) => p.name).join(", ")}` : "Alineación: no disponible todavía (se avisa 1 h antes si la fuente la publica)."));
    } else {
      next = card("Siguiente partido", emptyState({ title: "Sin partidos cargados", text: ov.has_matches ? "No hay ningún partido próximo en la fuente." : "Todavía no se ha sincronizado el calendario.", iconName: "calendar",
        action: button("Sincronizar ahora", { onClick: async () => { await guard(() => api("/api/fcb/sync", { method: "POST" }), "Sincronizando…"); setTimeout(() => go("matches"), 6000); } }) }));
    }
    const [up, res] = await Promise.all([api("/api/fcb/matches?scope=upcoming"), api("/api/fcb/matches?scope=results")]);
    const upc = card("Próximos", up.matches.length ? h("div", { class: "rows" }, up.matches.slice(0, 12).map(matchRow)) : h("p", { class: "hint" }, "Sin partidos próximos en las fuentes configuradas. football-data.org (pendiente de clave) trae el calendario completo."));
    const resu = card("Resultados", res.matches.length ? h("div", { class: "rows" }, res.matches.slice(0, 12).map(matchRow)) : h("p", { class: "hint" }, "Sin resultados todavía."));
    return h("div", { class: "stack" }, next, modes, upc, resu);
  }

  // ------------------------------------------------------------ Clasificación
  async function viewStandings() {
    const comp = h("select", { "aria-label": "Competición" }, [["LL", "La Liga"], ["UCL", "Champions League"]].map(([v, l]) => h("option", { value: v }, l)));
    const out = h("div");
    async function draw() {
      const d = await api(`/api/fcb/standings?comp=${comp.value}`);
      clear(out);
      if (d.hidden) return out.append(emptyState({ title: "Tabla oculta", text: d.note, iconName: "alert" }));
      if (!d.rows.length) return out.append(emptyState({ title: "No disponible", text: "La fuente no ha devuelto esta clasificación todavía.", iconName: "alert" }));
      out.append(h("div", { class: "table-wrap" }, h("table", { class: "fcb-table" }, h("thead", {}, h("tr", {}, ["#", "Equipo", "PJ", "G", "E", "P", "GF", "GC", "Pts"].map((c, i) => h("th", { class: i > 1 ? "num" + (i > 2 && i < 8 ? " hide-m" : "") : "" }, c)))),
        h("tbody", {}, d.rows.map((r) => h("tr", { class: r.team === "FC Barcelona" ? "me" : "" }, h("td", {}, r.rank), h("td", {}, r.team),
          ...[r.played, r.won, r.draw, r.lost, r.gf, r.ga, r.points].map((v, i) => h("td", { class: "num" + (i > 0 && i < 6 ? " hide-m" : "") }, v ?? "–")))))),
        d.partial ? h("p", { class: "hint" }, "Fuente gratuita: solo se ven las 5 primeras filas. Con la clave de football-data.org aparece la tabla completa.") : null,
        h("p", { class: "hint" }, `Fuente: ${d.source === "fd" ? "football-data.org" : "TheSportsDB"} · actualizado ${short(d.updated_at)}`)));
    }
    comp.addEventListener("change", draw); await draw();
    return card("Clasificación", field("Competición", comp), out);
  }

  // ------------------------------------------------------------ Plantilla
  async function viewSquad() {
    const d = await api("/api/fcb/squad");
    const groups = {};
    d.players.forEach((p) => (groups[p.position || "Sin posición"] ||= []).push(p));
    return h("div", { class: "stack" },
      d.note ? h("p", { class: "hint" }, d.note) : null,
      d.partial ? h("p", { class: "hint" }, "Plantilla parcial: la fuente gratuita devuelve solo 10 jugadores.") : null,
      d.stats_hidden ? h("p", { class: "hint" }, "Estadísticas ocultas por el modo sin spoilers.") : null,
      d.players.length ? Object.entries(groups).map(([pos, ps]) => card(pos, h("div", { class: "rows" }, ps.map((p) => h("div", { class: "rowitem" },
        h("div", { class: "row between" }, h("strong", {}, `${p.number ? "#" + p.number + " " : ""}${p.name}`), p.availability ? badge(p.availability === "injured" ? "Lesionado" : "Sancionado", "warn") : null),
        h("div", { class: "muted small" }, [p.nationality, p.birth && `nac. ${p.birth}`, p.availability_note].filter(Boolean).join(" · ") || "—"),
        p.stats ? h("div", { class: "small" }, `PJ ${p.stats.played ?? "–"} · ${p.stats.goals ?? 0} goles · ${p.stats.assists ?? 0} asist. · ${p.stats.yellow ?? 0} amarillas`) : null))))) : emptyState({ title: "No disponible", text: "Aún no hay plantilla sincronizada.", iconName: "alert" }));
  }

  // ------------------------------------------------------------ Fichajes
  async function viewNews() {
    let only = true;
    const list = h("div");
    async function draw() {
      const { news } = await api(`/api/fcb/news?transfers=${only}`);
      clear(list).append(news.length ? h("div", { class: "rows" }, news.map((n) => h("div", { class: "rowitem" }, h("a", { href: n.url, target: "_blank", rel: "noopener noreferrer" }, n.title),
        h("div", { class: "muted small" }, `${n.source} · ${short(n.published)}`)))) : emptyState({ title: "Sin titulares", text: only ? "Ningún titular reciente habla de fichajes." : "Aún no se han descargado titulares.", iconName: "file" }));
    }
    const t = toggle("Solo fichajes y mercado", true, (on) => { only = on; draw(); });
    await draw();
    return card("Titulares de prensa", h("p", { class: "hint" }, "Solo título y enlace (RSS de Mundo Deportivo y Marca); el artículo se lee en su web."), t, list);
  }

  // ------------------------------------------------------------ Calendario, fuentes y cobertura
  async function viewSystem() {
    const [tk, cov] = await Promise.all([api("/api/fcb/cal-tokens"), api("/api/fcb/coverage")]);
    const name = h("input", { type: "text", maxlength: 40, placeholder: "Nombre (p. ej. iPhone)", "aria-label": "Nombre de la suscripción" });
    async function create() {
      let r;
      try { r = await api("/api/fcb/cal-tokens", { method: "POST", json: { name: name.value || "iPhone" } }); } catch (e) { toast(errMsg(e), "err"); return; }
      const qr = h("div", { class: "qr", role: "img", "aria-label": "QR de la suscripción" });
      qr.append(document.importNode(new DOMParser().parseFromString(r.svg, "image/svg+xml").documentElement, true));
      const dlg = modal({ title: "Suscribir el calendario", onClose: () => go("system"), body: h("div", { class: "stack" }, qr,
        h("ol", { class: "steps" }, h("li", {}, "iPhone: Ajustes → Calendario → Cuentas → Añadir cuenta → Otra → Añadir calendario suscrito."), h("li", {}, "Pega la dirección (botón de abajo) y guarda."), h("li", {}, "Necesita Tailscale conectado y la CA del lab instalada.")),
        h("p", { class: "hint" }, "Esta dirección contiene el acceso y solo se muestra ahora. Si se pierde, revoca la suscripción y crea otra."),
        button("Copiar dirección", { icon: "copy", onClick: async () => toast((await copyText(r.url)) ? "Dirección copiada" : "No se pudo copiar", "ok") })),
        actions: [button("Cerrar", { variant: "secondary", onClick: () => dlg.close() })] });
    }
    const subs = card("Calendario suscribible (.ics)", h("p", { class: "hint" }, "Todas las competiciones; el horario se actualiza solo (sin resultados, por eso no hace falta ocultarlo). Una suscripción por dispositivo, revocable."),
      h("div", { class: "row" }, name, button("Crear suscripción", { icon: "plus", small: true, onClick: create })),
      h("div", { class: "rows" }, tk.tokens.length ? tk.tokens.map((t) => h("div", { class: "rowitem" }, h("div", { class: "row between" }, h("strong", {}, t.name),
        button("Revocar", { variant: "danger", small: true, onClick: async () => { if (!(await confirmDialog({ title: "Revocar suscripción", text: `«${t.name}» dejará de actualizarse.`, confirmLabel: "Revocar" }))) return; await guard(() => api(`/api/fcb/cal-tokens/${t.id}`, { method: "DELETE" }), "Revocada"); go("system"); } })),
        h("div", { class: "muted small" }, `Creada ${short(t.created_at)} · último uso ${short(t.last_used_at)}`))) : [h("p", { class: "hint" }, "Ninguna suscripción creada.")]));
    await loadOv();
    const srcs = card("Fuentes y qué cubre cada una", h("div", { class: "rows" }, ov.sources.map((s) => h("div", { class: "rowitem" },
      h("div", { class: "row between" }, h("strong", {}, s.name), s.configured ? (s.last_error ? badge("Con fallo", "err") : s.last_ok ? badge("OK") : badge("Sin datos aún", "warn")) : badge("Pendiente de clave", "warn")),
      h("div", { class: "small" }, `Cubre: ${s.covers}`), h("div", { class: "muted small" }, `No cubre: ${s.lacks}`),
      s.last_error ? h("div", { class: "small err-inline" }, s.last_error) : null,
      h("div", { class: "muted small" }, `Último OK: ${short(s.last_ok)}${s.usage_today != null ? ` · peticiones hoy: ${s.usage_today}` : ""}`)))),
      h("div", { class: "row" }, button("Sincronizar ahora", { small: true, icon: "refresh", onClick: async () => { await guard(() => api("/api/fcb/sync", { method: "POST" }), "Sincronizando…"); } }),
        button("Probar API-Football", { variant: "secondary", small: true, onClick: async () => { const r = await api("/api/fcb/probe-af", { method: "POST" }); toast(r.configured ? (r.error ? "API-Football: " + r.error : `API-Football ve ${r.fixtures_current_season} partidos de la temporada`) : "API-Football: pendiente de clave", r.error ? "err" : "ok"); go("system"); } })));
    const covC = card("Cobertura en partidos reales", h("p", { class: "hint" }, "Registro de lo que las fuentes dan (o no) en cada partido: sirve para decidir si compensa una fuente de pago."),
      cov.log.length ? h("div", { class: "rows" }, cov.log.slice(0, 30).map((c) => h("div", { class: "rowitem" }, h("div", { class: "row between" }, h("strong", {}, c.what), badge(c.ok ? "OK" : "Falta", c.ok ? "" : "warn")),
        h("div", { class: "muted small" }, `${short(c.ts)} · ${c.source}${c.note ? " · " + c.note : ""}`)))) : h("p", { class: "hint" }, "Todavía sin registros: se rellena con el primer partido."));
    const sim = card("Partido simulado (pruebas)", h("p", { class: "hint" }, "Crea un partido falso para comprobar los avisos de punta a punta. No sale en el calendario."),
      h("div", { class: "row" }, [["start", "Crear (empieza en 55 min)"], ["live", "Empezar"], ["goal_home", "Gol del Barça"], ["goal_away", "Gol del rival"], ["final", "Final"], ["clear", "Borrar"]].map(([a, l]) =>
        button(l, { variant: "secondary", small: true, onClick: async () => { try { const r = await api("/api/fcb/sim", { method: "POST", json: { action: a } }); toast(r.avisos?.length ? `Avisos: ${r.avisos.join(", ")}` : "Hecho", "ok"); } catch (e) { toast(errMsg(e), "err"); } } }))));
    return h("div", { class: "stack" }, subs, srcs, covC, sim);
  }

  const views = { matches: viewMatches, standings: viewStandings, squad: viewSquad, news: viewNews, system: viewSystem };
  async function go(t) {
    tab = t; clear(bar).append(tabs([["matches", "Partidos"], ["standings", "Clasificación"], ["squad", "Plantilla"], ["news", "Fichajes"], ["system", "Calendario y fuentes"]], (x) => go(x), t));
    clear(body).append(skeleton(4));
    try { clear(body).append(await views[t]()); } catch (e) { clear(body).append(errorBox(errMsg(e), () => go(t))); }
  }
  await go("matches");
  const timer = setInterval(() => { if (!document.hidden && tab === "matches" && !document.querySelector("dialog[open]")) go("matches"); }, 60000);
  return () => clearInterval(timer);
}
