import { h } from "../ui.js";

const MODS = [
  ["/pdf", "PDFs", "Unir, dividir, reordenar y rotar; extraer texto; imágenes a PDF."],
  ["/ytmp3", "YouTube a MP3", "Cola de descargas con yt-dlp + ffmpeg."],
  ["/calendar", "Calendario", "Eventos, ventanas de mantenimiento y alertas de Grafana."],
  ["/calisthenics", "Calistenia Pro", "Evaluación, progresiones, rutinas y registro."],
  ["/expenses", "Gastos", "Ingresos, gastos, suscripciones y resumen mensual."],
  ["/ops", "Ops Hub", "Snippets y runbooks; Log-Lens."],
];
export default function (root) {
  root.append(h("div", { class: "grid c3" }, MODS.map(([href, name, desc]) =>
    h("a", { class: "card", href, "data-link": "", style: null }, h("h2", {}, name), h("p", { class: "muted" }, desc)))));
}
