import { h, clear, api, downloadResponse, guard, toast, tabs } from "../ui.js";

function fileList(state, onChange, { reorderable = false } = {}) {
  const ul = h("ul", { class: "filelist" });
  const draw = () => {
    clear(ul);
    state.files.forEach((f, i) => ul.append(h("li", {},
      h("span", { class: "grow" }, f.name, " ", h("span", { class: "muted small" }, `${(f.size / 1024).toFixed(0)} KB`)),
      reorderable && h("button", { class: "ghost", "aria-label": "Subir", disabled: i === 0, onClick: () => { [state.files[i - 1], state.files[i]] = [state.files[i], state.files[i - 1]]; draw(); } }, "↑"),
      reorderable && h("button", { class: "ghost", "aria-label": "Bajar", disabled: i === state.files.length - 1, onClick: () => { [state.files[i + 1], state.files[i]] = [state.files[i], state.files[i + 1]]; draw(); } }, "↓"),
      h("button", { class: "ghost", "aria-label": "Quitar", onClick: () => { state.files.splice(i, 1); draw(); } }, "✕"))));
    onChange && onChange();
  };
  draw();
  return { ul, draw };
}

function picker({ accept, multiple, state, list }) {
  const input = h("input", { type: "file", accept, multiple, onChange: () => { add(input.files); input.value = ""; } });
  const add = (files) => { state.files.push(...files); if (!multiple && state.files.length > 1) state.files = [state.files.pop()]; list.draw(); };
  const drop = h("div", { class: "drop", onDragover: (e) => { e.preventDefault(); drop.classList.add("over"); }, onDragleave: () => drop.classList.remove("over"),
    onDrop: (e) => { e.preventDefault(); drop.classList.remove("over"); add(e.dataTransfer.files); } },
    "Arrastra aquí los archivos o ", h("label", { class: "btn" }, "elegir", input));
  input.style.display = "none";
  return drop;
}

async function post(path, fields, files, fname, name) {
  const fd = new FormData();
  for (const [k, v] of Object.entries(fields)) fd.append(k, v);
  for (const f of files) fd.append(fname, f);
  const res = await api(path, { method: "POST", form: fd, raw: true });
  return res;
}

function tool({ title, desc, accept, multiple, fields, run, reorderable }) {
  const state = { files: [] };
  const out = h("div", { class: "muted small" });
  const btn = h("button", { onClick: async () => {
    if (!state.files.length) return toast("Añade al menos un archivo", "err");
    btn.disabled = true; clear(out);
    await guard(() => run(state.files, out));
    btn.disabled = false;
  } }, "Procesar");
  const list = fileList(state, null, { reorderable });
  return h("section", { class: "card" }, h("h2", {}, title), h("p", { class: "muted" }, desc),
    picker({ accept, multiple, state, list }), list.ul, ...(fields || []), h("div", { class: "row" }, btn), out);
}

export default function (root) {
  const pages = {};
  const mkField = (label, ph, id) => { const i = h("input", { id, placeholder: ph, autocomplete: "off" }); return [h("label", { for: id }, label), i, i]; };

  const [l1, in1] = (() => { const a = mkField("Rango de páginas", "1-3,5,8-", "split-ranges"); return [[a[0], a[1]], a[2]]; })();
  const sep = h("input", { type: "checkbox", id: "split-sep" });
  const [l2, in2] = (() => { const a = mkField("Orden de páginas (N o N@giro, separadas por comas)", "3,1@90,2@-90", "reorder-order"); return [[a[0], a[1]], a[2]]; })();
  const textOut = h("pre", { class: "card md", hidden: true });

  const tools = {
    merge: tool({ title: "Unir PDFs", desc: "Combina varios PDFs en uno, en el orden de la lista.", accept: "application/pdf,.pdf", multiple: true, reorderable: true,
      run: async (files) => downloadResponse(await post("/api/pdf/merge", {}, files, "files"), "unido.pdf") }),
    split: tool({ title: "Dividir por rango", desc: "Extrae páginas sueltas o rangos. Con «separar», un PDF por rango dentro de un ZIP.", accept: "application/pdf,.pdf", multiple: false,
      fields: [...l1, h("label", {}, sep, " Separar cada rango en su propio archivo (ZIP)")],
      run: async (files) => downloadResponse(await post("/api/pdf/split", { ranges: in1.value, separate: sep.checked }, files, "file"), "dividido.pdf") }),
    reorder: tool({ title: "Reordenar y rotar", desc: "Indica el nuevo orden; añade @90, @180 o @-90 para girar una página.", accept: "application/pdf,.pdf", multiple: false,
      fields: l2, run: async (files) => downloadResponse(await post("/api/pdf/reorder", { order: in2.value }, files, "file"), "reordenado.pdf") }),
    text: tool({ title: "Extraer texto", desc: "Texto de todas las páginas (los PDFs escaneados no tienen capa de texto).", accept: "application/pdf,.pdf", multiple: false,
      run: async (files, out) => {
        const res = await post("/api/pdf/extract-text", {}, files, "file");
        const d = await res.json();
        textOut.hidden = false; textOut.textContent = d.pages.map((p) => `--- Página ${p.page} ---\n${p.text}`).join("\n\n");
        out.append(`${d.pages.length} páginas. `, h("button", { class: "ghost", onClick: () => { const blob = new Blob([textOut.textContent], { type: "text/plain" }); const a = h("a", { href: URL.createObjectURL(blob), download: "texto.txt" }); document.body.append(a); a.click(); a.remove(); } }, "Descargar .txt"));
      } }),
    images: tool({ title: "Imágenes a PDF", desc: "PNG/JPG en un solo PDF, una imagen por página y en el orden de la lista.", accept: "image/png,image/jpeg,.png,.jpg,.jpeg", multiple: true, reorderable: true,
      run: async (files) => downloadResponse(await post("/api/pdf/images-to-pdf", {}, files, "files"), "imagenes.pdf") }),
  };
  const labels = [["merge", "Unir"], ["split", "Dividir"], ["reorder", "Reordenar/rotar"], ["text", "Extraer texto"], ["images", "Imágenes → PDF"]];
  const body = h("div");
  const show = (id) => { clear(body); body.append(tools[id], id === "text" ? textOut : ""); };
  root.append(tabs(labels, show), body);
  show("merge");
}
