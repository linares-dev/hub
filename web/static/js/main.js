import { clear, h, icon, errorBox, skeleton } from "./ui.js";

const NAV = [
  ["/pdf", "PDFs", "pdf"], ["/ytmp3", "YouTube a MP3", "music"], ["/calendar", "Calendario", "calendar"],
  ["/calisthenics", "Calistenia", "pulse"], ["/expenses", "Gastos", "euro"], ["/ops", "Ops Hub", "terminal"], ["/sqlviz", "Esquema SQL", "database"], ["/bgremove", "Quitar fondo", "image"], ["/fcb", "FC Barcelona", "ball"], ["/meteo", "Meteo y nieve", "snow"], ["/radar", "Radar", "radar"], ["/eventos", "Eventos tech", "flag"], ["/inbox", "Bandeja", "inbox"], ["/settings", "Ajustes", "settings"],
];
const VIEWS = {
  "/": { title: "Inicio", load: () => import("./views/home.js") },
  "/pdf": { title: "PDFs", load: () => import("./views/pdf.js") },
  "/ytmp3": { title: "YouTube a MP3", load: () => import("./views/ytmp3.js") },
  "/calendar": { title: "Calendario", load: () => import("./views/calendar.js") },
  "/calisthenics": { title: "Calistenia Pro", load: () => import("./views/calisthenics.js") },
  "/expenses": { title: "Gastos", load: () => import("./views/expenses.js") },
  "/ops": { title: "Ops Hub", load: () => import("./views/ops.js") },
  "/sqlviz": { title: "Esquema SQL", load: () => import("./views/sqlviz.js") },
  "/bgremove": { title: "Quitar fondo", load: () => import("./views/bgremove.js") },
  "/meteo": { title: "Meteo y nieve", load: () => import("./views/meteo.js") },
  "/radar": { title: "Radar", load: () => import("./views/radar.js") },
  "/eventos": { title: "Eventos tech", load: () => import("./views/eventos.js") },
  "/fcb": { title: "FC Barcelona", load: () => import("./views/fcb.js") },
  "/inbox": { title: "Bandeja", load: () => import("./views/inbox.js") },
  "/settings": { title: "Ajustes", load: () => import("./views/settings.js") },
  "/design": { title: "Sistema de diseño", load: () => import("./views/design.js") },
};
const shell = document.getElementById("shell"), view = document.getElementById("view");
const side = document.getElementById("sidebar"), menuBtn = document.getElementById("menu-btn"), collapseBtn = document.getElementById("collapse-btn");
let cleanup = null, token = 0;

document.getElementById("logo-slot").append(icon("logo", 28));
const nav = document.getElementById("side-nav");
NAV.forEach(([href, label, ic]) => nav.append(h("a", { href, "data-link": "", "data-nav": href, title: label }, icon(ic, 20), h("span", { class: "txt" }, label))));
menuBtn.append(icon("menu", 16));

function setCollapsed(on) {
  shell.classList.toggle("collapsed", on);
  collapseBtn.setAttribute("aria-pressed", String(on));
  collapseBtn.setAttribute("aria-label", on ? "Expandir barra lateral" : "Contraer barra lateral");
  clear(collapseBtn).append(icon(on ? "right" : "left", 14), h("span", { class: "txt" }, "Contraer"));
  try { localStorage.setItem("hub.collapsed", on ? "1" : "0"); } catch (_) { /* modo privado */ }
}
let stored = null; try { stored = localStorage.getItem("hub.collapsed"); } catch (_) { /* nada */ }
setCollapsed(stored === "1");
collapseBtn.addEventListener("click", () => setCollapsed(!shell.classList.contains("collapsed")));

function closeMenu() { side.classList.remove("open"); menuBtn.setAttribute("aria-expanded", "false"); }
menuBtn.addEventListener("click", () => { const open = side.classList.toggle("open"); menuBtn.setAttribute("aria-expanded", String(open)); if (open) side.querySelector("a")?.focus(); });
document.addEventListener("keydown", (e) => { if (e.key === "Escape" && side.classList.contains("open")) { closeMenu(); menuBtn.focus(); } });
document.addEventListener("click", (e) => { if (side.classList.contains("open") && !side.contains(e.target) && e.target !== menuBtn && !menuBtn.contains(e.target)) closeMenu(); });

function crumbs(path, title) {
  const box = clear(document.getElementById("crumbs"));
  box.append(h("a", { href: "/", "data-link": "" }, "HUB"));
  if (path !== "/") box.append(h("span", { class: "sep" }, "/"), h("span", { class: "cur", "aria-current": "page" }, title.toUpperCase()));
}

async function render(path) {
  const route = VIEWS[path] || VIEWS["/"];
  const my = ++token;
  if (cleanup) { try { cleanup(); } catch (_) { /* nada */ } cleanup = null; }
  document.title = `${route.title} · Homelab Hub`;
  crumbs(VIEWS[path] ? path : "/", route.title);
  document.querySelectorAll("[data-nav]").forEach((a) => { const on = a.dataset.nav === path; a.classList.toggle("active", on); if (on) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current"); });
  clear(view).append(skeleton(4));
  try {
    const mod = await route.load();
    if (my !== token) return;
    clear(view);
    cleanup = (await mod.default(view)) || null;
  } catch (e) {
    if (my !== token) return;
    clear(view).append(errorBox(String(e.message || e), () => render(location.pathname)));
    console.error(e);
  }
  closeMenu();
  window.scrollTo(0, 0);
}
function navigate(path) { if (path !== location.pathname) history.pushState({}, "", path); render(location.pathname); }
document.addEventListener("click", (ev) => {
  const a = ev.target.closest("a[data-link]");
  if (!a || ev.metaKey || ev.ctrlKey || ev.shiftKey || ev.button !== 0) return;
  ev.preventDefault();
  navigate(new URL(a.href).pathname);
});
window.addEventListener("popstate", () => render(location.pathname));
render(location.pathname);
