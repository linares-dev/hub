import { h, clear, api, downloadResponse, guard, tabs, pageHead, card, button, iconButton, field, toggle, dropzone, withLoading, emptyState, icon, saveBlob } from "../ui.js";

// Lista de archivos con subir/bajar/quitar; `multiple` decide si se acumulan o se reemplazan.
function filePicker({ accept, multiple, hint, label }) {
  const state = { files: [] };
  const list = h("ul", { class: "filelist", "aria-label": "Archivos elegidos" });
  const zone = dropzone({ accept, multiple, label, hint, onFiles: (fs) => { state.files = multiple ? state.files.concat(fs) : fs; draw(); } });
  function draw() {
    clear(list);
    state.files.forEach((f, i) => list.append(h("li", {}, icon("file", 16), h("span", { class: "nm" }, f.name), h("span", { class: "muted" }, `${Math.max(1, Math.round(f.size / 1024))} KB`),
      multiple && state.files.length > 1 && iconButton("up", "Subir", () => { [state.files[i - 1], state.files[i]] = [state.files[i], state.files[i - 1]]; draw(); }, "secondary", i === 0),
      multiple && state.files.length > 1 && iconButton("down", "Bajar", () => { [state.files[i + 1], state.files[i]] = [state.files[i], state.files[i + 1]]; draw(); }, "secondary", i === state.files.length - 1),
      iconButton("x", `Quitar ${f.name}`, () => { state.files.splice(i, 1); draw(); }))));
  }
  const root = h("div", {}, zone, list);
  return { root, state, zone, draw };
}

async function post(path, fields, files, name) {
  const fd = new FormData();
  for (const [k, v] of Object.entries(fields)) fd.append(k, v);
  for (const f of files) fd.append(name, f);
  return api(path, { method: "POST", form: fd, raw: true });
}

function toolCard({ title, desc, picker, extra = [], run, minFiles = 1 }) {
  const out = h("div", { class: "muted", role: "status" });
  const btn = button("Procesar", { icon: "download", onClick: async () => {
    clear(out);
    if (picker.state.files.length < minFiles) { picker.zone.setError(minFiles > 1 ? `Añade al menos ${minFiles} archivos` : "Añade un archivo"); return; }
    await withLoading(btn, () => guard(() => run(picker.state.files, out)));
  } });
  return card(title, h("p", { class: "muted" }, desc), picker.root, ...extra, h("div", { class: "row" }, btn), out);
}

export default function (root) {
  const ranges = h("input", { type: "text", placeholder: "1-3,5,8-", autocomplete: "off", spellcheck: "false" });
  const order = h("input", { type: "text", placeholder: "3,1@90,2@-90", autocomplete: "off", spellcheck: "false" });
  const sep = toggle("Un archivo por rango (ZIP)", false);
  const textOut = h("pre", { class: "card md", hidden: true, "aria-label": "Texto extraído" });
  const PDF = "application/pdf,.pdf";

  const tools = {
    merge: () => toolCard({ title: "Unir PDFs", desc: "Combina varios PDFs en uno, en el orden de la lista.", minFiles: 2,
      picker: filePicker({ accept: PDF, multiple: true, label: "Arrastra los PDFs o pulsa para elegir", hint: "PDF · mínimo 2" }),
      run: async (files) => downloadResponse(await post("/api/pdf/merge", {}, files, "files"), "unido.pdf") }),
    split: () => toolCard({ title: "Dividir por rango", desc: "Extrae páginas sueltas o rangos. Un rango abierto («8-») llega hasta la última página.",
      picker: filePicker({ accept: PDF, multiple: false, label: "Arrastra un PDF o pulsa para elegir" }),
      extra: [field("Rango de páginas", ranges, { hint: "Ejemplo: 1-3,5,8-" }), h("div", { class: "field" }, sep)],
      run: async (files) => downloadResponse(await post("/api/pdf/split", { ranges: ranges.value, separate: sep.input.checked }, files, "file"), "dividido.pdf") }),
    reorder: () => toolCard({ title: "Reordenar y rotar", desc: "Indica el nuevo orden de páginas. Añade @90, @180 o @-90 para girar una.",
      picker: filePicker({ accept: PDF, multiple: false, label: "Arrastra un PDF o pulsa para elegir" }),
      extra: [field("Orden", order, { hint: "Ejemplo: 3,1@90,2@-90" })],
      run: async (files) => downloadResponse(await post("/api/pdf/reorder", { order: order.value }, files, "file"), "reordenado.pdf") }),
    text: () => toolCard({ title: "Extraer texto", desc: "Texto de todas las páginas. Los PDFs escaneados no tienen capa de texto.",
      picker: filePicker({ accept: PDF, multiple: false, label: "Arrastra un PDF o pulsa para elegir" }),
      extra: [textOut],
      run: async (files, out) => {
        const d = await (await post("/api/pdf/extract-text", {}, files, "file")).json();
        textOut.hidden = false; textOut.textContent = d.pages.map((p) => `--- Página ${p.page} ---\n${p.text}`).join("\n\n");
        out.append(`${d.pages.length} páginas. `, button("Descargar .txt", { variant: "secondary", small: true, icon: "download", onClick: () => saveBlob(new Blob([textOut.textContent], { type: "text/plain" }), "texto.txt") }));
      } }),
    images: () => toolCard({ title: "Imágenes a PDF", desc: "PNG o JPG en un solo PDF, una imagen por página y en el orden de la lista.",
      picker: filePicker({ accept: "image/png,image/jpeg,.png,.jpg,.jpeg", multiple: true, label: "Arrastra imágenes o pulsa para elegir", hint: "PNG · JPG" }),
      run: async (files) => downloadResponse(await post("/api/pdf/images-to-pdf", {}, files, "files"), "imagenes.pdf") }),
  };
  const labels = [["merge", "Unir"], ["split", "Dividir"], ["reorder", "Reordenar y rotar"], ["text", "Extraer texto"], ["images", "Imágenes a PDF"]];
  const body = h("div");
  const show = (id) => { textOut.hidden = true; clear(body).append(tools[id]()); };
  root.append(pageHead({ prompt: "ls /pdf", title: "PDFs", lead: "Todo se procesa en memoria: los archivos no se guardan en el servidor." }), tabs(labels, show), body);
  show("merge");
}
