import { h, clear, api, guard, toast, pageHead, card, button, toggle, field, badge, led, emptyState, errorBox, skeleton, tabs, seg } from "../ui.js";

const errMsg = (e) => e.message.replace(/^\d+:\s*/, "");
const TZ = "Europe/Madrid";
const short = (iso) => (iso ? new Date(iso).toLocaleString("sv-SE", { timeZone: TZ }).slice(5, 16) : "nunca");
const KIND = { plazas: "Plazas TIC", ayudas: "Ayudas y becas", formacion: "Formación" };
const SRC = { boe: "BOE", bdns: "BDNS", cido: "CIDO/BOPB", raisc: "RAISC", fpcat: "SOC", conforcat: "Conforcat" };
const LABEL = { age_band: "Edad (banda)", resident_cat: "Empadronado en Cataluña", renting: "Vive de alquiler", civil: "Estado civil", soc_registered: "Inscrito en el SOC", garantia_juvenil: "Garantía Juvenil", working: "Trabajando ahora", studying: "Estudios en curso", title: "Titulación" };
const OPT = { "gs_daw_presencial": "GS DAW presencial", "gs_daw_distancia": "GS DAW a distancia", "ts_asix": "TS ASIX", "ts_otro": "Otro técnico superior", "ninguno": "Ninguna", "universitario": "Universitaria", "si": "Sí", "no": "No", "desconocido": "Desconocido", "otro": "Otro", "soltero": "Soltero/a", "casado": "Casado/a", "pareja": "Pareja de hecho" };

export default async function (root) {
  root.append(pageHead({ prompt: "radar --scan --profile", title: "Radar", lead: "Plazas TIC de las administraciones, ayudas y becas, y cursos gratuitos. Solo avisa cuando algo encaja con tu perfil. Tú compruebas siempre los requisitos y el plazo en la convocatoria." }));
  const bar = h("div"), body = h("div", { class: "stack", "aria-live": "polite" });
  root.append(bar, body);
  let tab = "plazas", filter = "match", showDismissed = false;

  async function setState(it, st) { await guard(() => api(`/api/radar/items/${it.id}/state`, { method: "PUT", json: { state: st } })); go(tab); }

  function itemCard(it) {
    const head = h("div", { class: "row between" },
      h("span", { class: "muted small" }, `${SRC[it.source] || it.source}${it.org ? " · " + it.org : ""}`),
      h("span", { class: "row" }, it.state === "new" ? badge("Nuevo") : null, it.status === "discarded" ? badge("Descartado", "warn") : null, it.extra.group ? badge(it.extra.group) : null));
    const title = h("a", { href: it.url || "#", target: "_blank", rel: "noopener noreferrer", class: "link" }, h("strong", {}, it.title));
    const why = h("ul", { class: "reasons" }, ...it.reasons.map((r) => h("li", {}, r)));
    const flags = it.flags.length ? h("ul", { class: "flags" }, ...it.flags.map((f) => h("li", {}, h("span", { class: "flag" }, "Comprueba: "), f))) : null;
    const meta = [it.published ? `publicado ${it.published}` : null, it.deadline ? `plazo ${it.deadline.slice(0, 10)}` : null, it.extra.modality, it.extra.degree].filter(Boolean).join(" · ");
    const acts = h("div", { class: "row" },
      it.state === "new" ? button("Visto", { variant: "secondary", small: true, onClick: () => setState(it, "seen") }) : null,
      it.state === "dismissed" ? button("Recuperar", { variant: "secondary", small: true, onClick: () => setState(it, "seen") }) : button("Descartar", { variant: "secondary", small: true, onClick: () => setState(it, "dismissed") }));
    return h("div", { class: "rowitem" }, head, title, meta ? h("div", { class: "muted small" }, meta) : null, why, flags, acts);
  }

  async function viewList() {
    const qs = new URLSearchParams({ kind: tab, status: filter, limit: "150" });
    if (!showDismissed) qs.set("state", "active");
    const d = await api(`/api/radar/items?${qs}`);
    const top = h("div", { class: "row between wrap" },
      seg([["match", "Encajan"], ["discarded", "Descartados"]], filter, (v) => { filter = v; go(tab); }),
      h("span", { class: "row" }, toggle("Ver descartados por mí", showDismissed, (on) => { showDismissed = on; go(tab); }),
        d.new ? button(`Marcar ${d.new} como vistos`, { variant: "secondary", small: true, onClick: async () => { await guard(() => api("/api/radar/items/seen-all", { method: "POST" })); go(tab); } }) : null));
    if (!d.items.length) {
      return h("div", { class: "stack" }, top, emptyState({ title: filter === "match" ? "Nada que encaje ahora" : "Nada descartado", text: filter === "match" ? "Los agentes revisan las fuentes cada pocas horas y te avisan cuando algo encaja. Puedes lanzar una revisión desde «Fuentes»." : "Aquí aparece lo que cumple el tema pero tu perfil descarta, con el motivo.", iconName: "radar" }));
    }
    return h("div", { class: "stack" }, top, ...d.items.map(itemCard));
  }

  async function viewProfile() {
    const d = await api("/api/radar/profile");
    const p = d.profile;
    const controls = {};
    const mk = (k) => {
      if (typeof p[k] === "boolean") return (controls[k] = toggle(LABEL[k], p[k]));
      const sel = h("select", { class: "input" }, ...d.enums[k].map((o) => h("option", { value: o, selected: o === p[k] }, OPT[o] || o)));
      controls[k] = sel;
      return field(LABEL[k], sel);
    };
    const groups = d.groups.map((g) => toggle(`Grupo ${g}`, p.groups_ok.includes(g)));
    const save = button("Guardar y reevaluar", { onClick: () => guard(async () => {
      const patch = {};
      for (const k of Object.keys(controls)) patch[k] = typeof p[k] === "boolean" ? controls[k].input.checked : controls[k].value;
      patch.groups_ok = d.groups.filter((g, i) => groups[i].input.checked);
      const r = await api("/api/radar/profile", { method: "PUT", json: patch });
      toast(`Perfil guardado · ${r.reevaluated} elementos reevaluados`);
    }) });
    return card("Perfil por categorías", h("p", { class: "muted small" }, d.note),
      h("div", { class: "stack" }, ...Object.keys(LABEL).map(mk)),
      h("div", { class: "stack" }, h("span", { class: "label" }, "Grupos de plaza aceptados"), ...groups.map((t) => h("div", {}, t))), save);
  }

  async function viewSources() {
    const d = await api("/api/radar/sources");
    const rows = d.sources.map((s) => h("div", { class: "rowitem" },
      h("div", { class: "row between" }, h("strong", {}, s.name), s.error ? badge("Error", "warn") : h("span", { class: "row" }, led(s.last_ok ? "ok" : ""), h("span", { class: "muted small" }, s.last_ok ? "OK " + short(s.last_ok) : "sin ejecutar"))),
      h("div", { class: "muted small" }, s.covers),
      s.last && !s.error ? h("div", { class: "muted small num" }, `${s.last.fetched} leídos · ${s.last.topic} del tema · ${s.last.matches} encajan · ${s.last.discarded} descartados · ${s.last.new_matches} nuevos`) : null,
      s.error ? h("div", { class: "small" }, s.error) : null));
    const run = button("Revisar todas las fuentes ahora", { onClick: () => guard(async () => { await api("/api/radar/run/all", { method: "POST" }); toast("Revisión lanzada: tarda unos minutos"); }) });
    return h("div", { class: "stack" }, card("Fuentes activas", ...rows, run),
      card("Sin fuente abierta", ...d.not_available.map((n) => h("div", { class: "rowitem" }, h("strong", {}, n.name), h("div", { class: "muted small" }, n.why))),
        h("div", { class: "stack" }, h("span", { class: "label" }, "Vouchers: revisión manual"), ...d.manual.map((m) => h("a", { href: m.url, target: "_blank", rel: "noopener noreferrer", class: "link" }, m.name)))));
  }

  const views = { plazas: viewList, ayudas: viewList, formacion: viewList, profile: viewProfile, sources: viewSources };
  async function go(t) {
    tab = t; clear(bar).append(tabs([["plazas", KIND.plazas], ["ayudas", KIND.ayudas], ["formacion", KIND.formacion], ["profile", "Perfil"], ["sources", "Fuentes"]], (x) => go(x), t));
    clear(body).append(skeleton(4));
    try { clear(body).append(await views[t]()); } catch (e) { clear(body).append(errorBox(errMsg(e), () => go(t))); }
  }
  await go("plazas");
}
