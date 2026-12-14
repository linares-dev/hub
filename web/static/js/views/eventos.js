import { h, clear, api, guard, toast, pageHead, card, button, toggle, badge, led, emptyState, errorBox, skeleton, tabs, seg } from "../ui.js";

const errMsg = (e) => e.message.replace(/^\d+:\s*/, "");
const TZ = "Europe/Madrid";
const short = (iso) => (iso ? new Date(iso).toLocaleString("sv-SE", { timeZone: TZ }).slice(5, 16) : "nunca");
const when = (iso) => (iso ? new Date(iso).toLocaleString("es-ES", { timeZone: TZ, weekday: "short", day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" }) : "fecha por confirmar");
const KIND = { ctf: "CTFs", hackathon: "Hackathons", actividad: "Actividades" };
const SRC = { ctftime: "CTFtime", devpost: "Devpost", agenda: "Agenda de Catalunya" };

export default async function (root) {
  root.append(pageHead({ prompt: "ls /eventos --upcoming", title: "Eventos tech", lead: "CTFs online y presenciales, hackathons y actividades tech en Barcelona. Te avisa cuando aparece uno nuevo con inscripción abierta y, si lo sigues, 24 h antes." }));
  const bar = h("div"), body = h("div", { class: "stack", "aria-live": "polite" });
  root.append(bar, body);
  let tab = "ctf", filter = "match", showDismissed = false;

  async function act(fn) { await guard(fn); go(tab); }

  function itemCard(it) {
    const place = it.online ? "Online" : it.location || "Lugar por confirmar";
    const head = h("div", { class: "row between" },
      h("span", { class: "muted small" }, `${SRC[it.source] || it.source} · ${place}`),
      h("span", { class: "row" }, it.state === "new" ? badge("Nuevo") : null, it.follow ? badge("Siguiendo") : null, it.status === "discarded" ? badge("Descartado", "warn") : null));
    const title = h("a", { href: it.url || "#", target: "_blank", rel: "noopener noreferrer", class: "link" }, h("strong", {}, it.title));
    const meta = [when(it.starts_at), it.extra.format, it.extra.weight ? `peso ${Math.round(it.extra.weight)}` : null, it.organizer].filter(Boolean).join(" · ");
    const why = h("ul", { class: "reasons" }, ...it.reasons.map((r) => h("li", {}, r)));
    const flags = it.flags.length ? h("ul", { class: "flags" }, ...it.flags.map((f) => h("li", {}, h("span", { class: "flag" }, "Comprueba: "), f))) : null;
    const acts = h("div", { class: "row" },
      it.status === "match" ? button(it.follow ? "Dejar de seguir" : "Seguir (aviso 24 h antes)", { variant: "secondary", small: true, onClick: () => act(() => api(`/api/eventos/items/${it.id}/follow`, { method: "PUT", json: { follow: !it.follow } })) }) : null,
      it.state === "new" ? button("Visto", { variant: "secondary", small: true, onClick: () => act(() => api(`/api/eventos/items/${it.id}/state`, { method: "PUT", json: { state: "seen" } })) }) : null,
      it.state === "dismissed" ? button("Recuperar", { variant: "secondary", small: true, onClick: () => act(() => api(`/api/eventos/items/${it.id}/state`, { method: "PUT", json: { state: "seen" } })) })
        : button("Descartar", { variant: "secondary", small: true, onClick: () => act(() => api(`/api/eventos/items/${it.id}/state`, { method: "PUT", json: { state: "dismissed" } })) }));
    return h("div", { class: "rowitem" }, head, title, h("div", { class: "muted small" }, meta), why, flags, acts);
  }

  async function viewList() {
    const qs = new URLSearchParams({ kind: tab, status: filter });
    if (!showDismissed) qs.set("state", "active");
    const d = await api(`/api/eventos/items?${qs}`);
    const top = h("div", { class: "row between wrap" },
      seg([["match", "Encajan"], ["discarded", "Descartados"]], filter, (v) => { filter = v; go(tab); }),
      h("span", { class: "row" }, toggle("Ver descartados por mí", showDismissed, (on) => { showDismissed = on; go(tab); }),
        d.new ? button(`Marcar ${d.new} como vistos`, { variant: "secondary", small: true, onClick: () => act(() => api("/api/eventos/items/seen-all", { method: "POST" })) }) : null));
    if (!d.items.length) {
      const txt = { ctf: "CTFtime se revisa cada 6 h. Los CTF online abiertos y los presenciales en Barcelona salen aquí.", hackathon: "Solo se guardan hackathons presenciales de España; los de Barcelona o Cataluña encajan. Ahora no hay ninguno anunciado.", actividad: "Actividades de la provincia de Barcelona con términos tech estrictos (hackathon, ciberseguridad, CTF, Linux…). Ahora no hay ninguna." }[tab];
      return h("div", { class: "stack" }, top, emptyState({ title: filter === "match" ? "Nada próximo que encaje" : "Nada descartado", text: filter === "match" ? txt : "Aquí aparece lo que cumple el tema pero no encaja, con el motivo.", iconName: "flag" }));
    }
    return h("div", { class: "stack" }, top, ...d.items.map(itemCard));
  }

  async function viewSources() {
    const d = await api("/api/eventos/sources");
    const rows = d.sources.map((s) => h("div", { class: "rowitem" },
      h("div", { class: "row between" }, h("strong", {}, s.name), s.error ? badge("Error", "warn") : h("span", { class: "row" }, led(s.last_ok ? "ok" : ""), h("span", { class: "muted small" }, s.last_ok ? "OK " + short(s.last_ok) : "sin ejecutar"))),
      h("div", { class: "muted small" }, s.covers),
      s.last && !s.error ? h("div", { class: "muted small num" }, `${s.last.fetched} leídos · ${s.last.matches} encajan · ${s.last.discarded} descartados · ${s.last.new_matches} nuevos`) : null,
      s.error ? h("div", { class: "small" }, s.error) : null));
    const run = button("Revisar todas las fuentes ahora", { onClick: () => guard(async () => { await api("/api/eventos/run/all", { method: "POST" }); toast("Revisión lanzada"); }) });
    return h("div", { class: "stack" }, card("Fuentes activas", ...rows, run),
      card("Sin fuente abierta", ...d.not_available.map((n) => h("div", { class: "rowitem" }, h("strong", {}, n.name), h("div", { class: "muted small" }, n.why))),
        h("div", { class: "stack" }, h("span", { class: "label" }, "Revisión manual"), ...d.manual.map((m) => h("a", { href: m.url, target: "_blank", rel: "noopener noreferrer", class: "link" }, m.name)))));
  }

  const views = { ctf: viewList, hackathon: viewList, actividad: viewList, sources: viewSources };
  async function go(t) {
    if (t !== tab) filter = "match";
    tab = t; clear(bar).append(tabs([["ctf", KIND.ctf], ["hackathon", KIND.hackathon], ["actividad", KIND.actividad], ["sources", "Fuentes"]], (x) => go(x), t));
    clear(body).append(skeleton(4));
    try { clear(body).append(await views[t]()); } catch (e) { clear(body).append(errorBox(errMsg(e), () => go(t))); }
  }
  await go("ctf");
}
