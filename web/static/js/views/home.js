import { h, icon, pageHead } from "../ui.js";

const MODS = [
  ["/pdf", "PDFs", "pdf", "Unir, dividir, reordenar y rotar; extraer texto; imágenes a PDF."],
  ["/ytmp3", "YouTube a MP3", "music", "Cola de descargas con yt-dlp y ffmpeg."],
  ["/calendar", "Calendario", "calendar", "Eventos, ventanas de mantenimiento y alertas de Grafana."],
  ["/calisthenics", "Calistenia Pro", "pulse", "Evaluación, progresiones, rutinas y registro."],
  ["/expenses", "Gastos", "euro", "Ingresos, gastos, suscripciones y resumen mensual."],
  ["/ops", "Ops Hub", "terminal", "Snippets y runbooks; Log-Lens."],
  ["/sqlviz", "Esquema SQL", "database", "Sube un script .sql y míralo como diagrama relacional."],
  ["/bgremove", "Quitar fondo", "image", "Borra el fondo de una imagen en el servidor, con comprobación y descarga."],
];
export default function (root) {
  root.append(pageHead({ prompt: "ls /hub", title: "Homelab Hub", lead: "Utilidades del homelab en un solo sitio. Sin cuentas propias: el acceso lo controla Authelia." }),
    h("div", { class: "grid c3" }, MODS.map(([href, name, ic, desc]) =>
      h("a", { class: "card", href, "data-link": "" }, h("div", { class: "row" }, icon(ic, 22), h("h2", { class: "mod" }, name)), h("p", { class: "muted", }, desc)))));
}
