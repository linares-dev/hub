import { clear, h } from "./ui.js";

const VIEWS = {
  "/": { title: "Homelab Hub", load: () => import("./views/home.js") },
  "/pdf": { title: "PDFs", load: () => import("./views/pdf.js") },
  "/ytmp3": { title: "YouTube a MP3", load: () => import("./views/ytmp3.js") },
  "/calendar": { title: "Calendario", load: () => import("./views/calendar.js") },
  "/calisthenics": { title: "Calistenia Pro", load: () => import("./views/calisthenics.js") },
  "/expenses": { title: "Gastos", load: () => import("./views/expenses.js") },
  "/ops": { title: "Ops Hub", load: () => import("./views/ops.js") },
};
const view = document.getElementById("view");
let cleanup = null;

async function render(path) {
  const route = VIEWS[path] || VIEWS["/"];
  if (cleanup) { try { cleanup(); } catch (_) { /* nada */ } cleanup = null; }
  document.title = `${route.title} · Homelab Hub`;
  document.getElementById("view-title").textContent = route.title;
  document.querySelectorAll("[data-nav]").forEach((a) => a.classList.toggle("active", a.dataset.nav === path));
  clear(view);
  try {
    const mod = await route.load();
    cleanup = (await mod.default(view)) || null;
  } catch (e) {
    view.append(h("div", { class: "card" }, h("h2", {}, "Error al cargar la vista"), h("p", { class: "muted" }, String(e.message || e))));
    console.error(e);
  }
  closeMenu();
  view.focus({ preventScroll: true });
}
function navigate(path) { if (path !== location.pathname) history.pushState({}, "", path); render(location.pathname); }

document.addEventListener("click", (ev) => {
  const a = ev.target.closest("a[data-link]");
  if (!a || ev.metaKey || ev.ctrlKey || ev.shiftKey || ev.button !== 0) return;
  ev.preventDefault();
  navigate(new URL(a.href).pathname);
});
window.addEventListener("popstate", () => render(location.pathname));

const side = document.getElementById("sidebar"), btn = document.getElementById("menu-btn");
function closeMenu() { side.classList.remove("open"); btn.setAttribute("aria-expanded", "false"); }
btn.addEventListener("click", () => { const open = side.classList.toggle("open"); btn.setAttribute("aria-expanded", String(open)); });

render(location.pathname);
