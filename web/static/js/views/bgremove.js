import { h, clear, api, guard, toast, pageHead, card, button, seg, toggle, dropzone, emptyState, confirmDialog, badge, icon, led, errorBox, skeleton, field } from "../ui.js";

const STATUS = { queued: ["En cola", ""], running: ["Procesando", ""], done: ["Listo", ""], failed: ["Fallo", "err"] };
const QUALITY = { ok: ["Comprobado", ""], revisar: ["Revisar", "warn"], fallo: ["No pasa la comprobación", "err"] };
const LEVEL_ICON = { ok: "check", warn: "alert", fail: "x" };
const fmtSize = (b) => (b < 1048576 ? `${Math.max(1, Math.round(b / 1024))} KB` : `${(b / 1048576).toFixed(1)} MB`);
const fmtLeft = (s) => (s >= 60 ? `${Math.floor(s / 60)} min ${String(s % 60).padStart(2, "0")} s` : `${s} s`);
const BACKS = [["checker", "Cuadros"], ["dark", "Negro"], ["light", "Gris claro"]];

export default async function (root) {
  const st = { info: null, jobs: [], method: "auto", edge: "natural", tol: 32, back: "checker", poll: null, tick: null, open: new Map() };

  // ---------- opciones ----------
  const methodHelp = h("p", { class: "hint" });
  const methodBox = h("div"), edgeBox = h("div"), tolWrap = h("div");
  const tolOut = h("span", { class: "muted" }, "32");
  const tol = h("input", { type: "range", min: 5, max: 120, value: 32, "aria-label": "Tolerancia del color", onInput: () => { st.tol = Number(tol.value); tolOut.textContent = tol.value; } });
  function drawOptions() {
    clear(methodBox).append(seg(st.info.methods.map((m) => [m.id, m.label]), st.method, (v) => { st.method = v; drawOptions(); }));
    const m = st.info.methods.find((x) => x.id === st.method);
    const mod = st.info.models.find((x) => x.name === st.method);
    methodHelp.textContent = m ? m.desc + (mod && mod.state !== "installed" ? " · Modelo aún no instalado." : "") : "";
    clear(edgeBox).append(seg([["natural", "Natural"], ["nitido", "Nítido"], ["duro", "Duro"]], st.edge, (v) => { st.edge = v; }));
    tolWrap.hidden = !(st.method === "color" || st.method === "auto");
  }
  const modelsLine = h("div", { class: "muted", role: "status" });
  function drawModels() {
    clear(modelsLine);
    const miss = st.info.models.filter((m) => m.state !== "installed");
    st.info.models.forEach((m) => modelsLine.append(h("span", { class: "model-pill" }, led(m.state === "installed" ? "on" : ""), `${m.name} · ${m.size_mb} MB · ${m.state === "installed" ? "instalado" : m.state === "downloading" ? "descargando…" : m.state === "error" ? "error" : "sin instalar"}`)));
    if (miss.length && !miss.some((m) => m.state === "downloading")) modelsLine.append(button("Instalar modelos", { variant: "secondary", small: true, icon: "download", onClick: async () => { await guard(() => api("/api/bgremove/models/install", { method: "POST" }), "Descarga iniciada"); await refreshInfo(); } }));
    const err = miss.find((m) => m.error);
    if (err) modelsLine.append(h("div", { class: "err-msg" }, icon("alert", 14), h("span", {}, `${err.name}: ${err.error}`)));
  }
  async function refreshInfo() { st.info = await api("/api/bgremove/info"); drawModels(); drawOptions(); if (st.info.models.some((m) => m.state === "downloading")) setTimeout(refreshInfo, 3000); }

  // ---------- subida ----------
  const zone = dropzone({ accept: "image/png,image/jpeg,image/webp", multiple: true, label: "Arrastra imágenes o pulsa para elegir", hint: "PNG, JPEG o WebP · se procesan en este servidor", onFiles: (fs) => fs.forEach(upload) });
  async function upload(file) {
    try {
      const fd = new FormData();
      fd.append("file", file); fd.append("method", st.method); fd.append("edge", st.edge); fd.append("tol", String(st.tol));
      await api("/api/bgremove/jobs", { method: "POST", form: fd });
      await refresh();
    } catch (e) { zone.setError(e.message); toast(`${file.name}: ${e.message}`, "err"); }
  }

  // ---------- tarjetas de trabajo ----------
  const list = h("div", { class: "bg-list" });
  const urlOf = (j, kind, extra = "") => `/api/bgremove/jobs/${j.id}/${kind}${extra}`;
  function preview(src, label, back) {
    return h("figure", { class: "bg-fig" }, h("div", { class: `bg-prev ${back}` }, h("img", { src, alt: label, loading: "lazy", decoding: "async" })), h("figcaption", { class: "label" }, label));
  }
  function jobCard(j) {
    const ui = st.open.get(j.id) || { trim: false, method: "auto" };
    st.open.set(j.id, ui);
    const [stLabel, stKind] = STATUS[j.status];
    const q = j.quality, [qLabel, qKind] = q ? QUALITY[q.status] : ["", ""];
    const left = h("span", { class: "muted bg-left", "data-left": String(j.seconds_left), "data-id": j.id }, `se borra en ${fmtLeft(j.seconds_left)}`);
    const head = h("div", { class: "row between" }, h("div", { class: "sql-name" }, icon("image", 18), h("span", { class: "nm" }, j.name), badge(`${j.width}×${j.height}`), badge(stLabel, stKind),
      q && badge(`${qLabel} · ${q.score}`, qKind), j.used_method && h("span", { class: "muted" }, `método: ${j.used_method}`)), left);
    const body = h("div");
    if (j.status === "queued" || j.status === "running") {
      body.append(h("div", { class: "row" }, h("span", { class: "spin", "aria-hidden": "true" }), h("span", { class: "muted" }, j.status === "queued" ? "Esperando turno…" : "Quitando el fondo…")), preview(urlOf(j, "original"), "Original", st.back));
    } else {
      const grid = h("div", { class: "bg-grid" }, preview(urlOf(j, "original"), "Original", st.back));
      if (j.status === "done") grid.append(preview(urlOf(j, "result", `?t=${j.finished_at}`), "Resultado", st.back));
      body.append(grid);
    }
    if (j.status === "failed") body.append(h("div", { class: "err-msg" }, icon("alert", 14), h("span", {}, `${j.error}. ${j.hint || ""}`)));
    if (q) {
      body.append(h("ul", { class: "chk", "aria-label": "Comprobación del resultado" }, q.checks.map((c) => h("li", { class: c.level }, icon(LEVEL_ICON[c.level], 14), h("span", { class: "chk-name" }, c.name), h("span", { class: "muted" }, c.detail)))));
      if (j.hint) body.append(h("p", { class: `hint ${j.quality.status === "fallo" ? "red" : ""}` }, j.hint));
    }
    if (j.attempts && j.attempts.length > 1) body.append(h("p", { class: "hint" }, "Métodos probados: " + j.attempts.map((a) => (a.error ? `${a.method} (error)` : `${a.method} ${a.score}`)).join(" → ")));
    // acciones
    const actions = h("div", { class: "row bg-actions" });
    if (j.downloadable) {
      const href = (fmt) => urlOf(j, "result", `?download=true&format=${fmt}${ui.trim ? "&trim=true" : ""}`);
      const png = h("a", { class: "btn sm", href: href("png"), download: "" }, icon("download", 14), h("span", {}, "PNG")), webp = h("a", { class: "btn secondary sm", href: href("webp"), download: "" }, icon("download", 14), h("span", {}, "WebP"));
      const trim = toggle("Recortar al sujeto", ui.trim, (on) => { ui.trim = on; png.href = href("png"); webp.href = href("webp"); });
      actions.append(png, webp, trim);
    }
    if (j.status === "done" || j.status === "failed") {
      const sel = h("select", { "aria-label": "Método para reintentar" }, st.info.methods.map((m) => h("option", { value: m.id, selected: m.id === (ui.method || "auto") }, m.label)));
      sel.addEventListener("change", () => { ui.method = sel.value; });
      actions.append(sel, button(j.status === "failed" ? "Reintentar" : "Probar con este método", { variant: "secondary", small: true, icon: "refresh", onClick: async () => {
        await guard(() => api(urlOf(j, "reprocess"), { method: "POST", json: { method: sel.value, tol: st.tol, edge: st.edge } })); await refresh();
      } }));
    }
    actions.append(button("Borrar ahora", { variant: "danger", small: true, icon: "trash", onClick: async () => {
      if (!(await confirmDialog({ title: "Borrar imagen", text: `Se borrarán «${j.name}» y su resultado del servidor.`, confirmLabel: "Borrar" }))) return;
      await guard(() => api(urlOf(j, ""), { method: "DELETE" }), "Imagen borrada"); st.open.delete(j.id); await refresh();
    } }));
    return h("section", { class: "card bg-job", "data-id": j.id }, head, body, actions);
  }
  function drawList() {
    clear(list);
    if (!st.jobs.length) { list.append(emptyState({ title: "Ninguna imagen en el servidor", text: `Sube una imagen: se procesa aquí y se borra sola a los ${st.info.ttl_minutes} minutos.`, iconName: "image" })); return; }
    st.jobs.forEach((j) => list.append(jobCard(j)));
  }
  async function refresh() {
    st.jobs = (await api("/api/bgremove/jobs")).jobs;
    const busy = st.jobs.some((j) => j.status === "queued" || j.status === "running");
    const sig = JSON.stringify(st.jobs.map((j) => [j.id, j.status, j.finished_at]));
    if (sig !== st.sig) { st.sig = sig; drawList(); }
    clearTimeout(st.poll); st.poll = setTimeout(() => refresh().catch(() => {}), busy ? 1200 : 15000);
  }
  // cuenta atrás local (sin pedir nada al servidor)
  st.tick = setInterval(() => {
    document.querySelectorAll(".bg-left").forEach((el) => {
      const left = Math.max(0, Number(el.dataset.left) - 1); el.dataset.left = String(left);
      el.textContent = left > 0 ? `se borra en ${fmtLeft(left)}` : "caducada: se está borrando…";
      if (left === 0) { clearTimeout(st.poll); st.poll = setTimeout(() => refresh().catch(() => {}), 1500); }
    });
  }, 1000);

  const backs = h("div", { class: "row" }, h("span", { class: "label" }, "Fondo de la vista previa"),
    seg(BACKS, st.back, (v) => { st.back = v; document.querySelectorAll(".bg-prev").forEach((el) => { el.className = `bg-prev ${v}`; }); }));

  root.append(pageHead({ prompt: "bgremove --local --ttl", title: "Quitar fondo", lead: "Sube una imagen y se borra el fondo en este servidor, sin enviarla a ningún servicio externo. El resultado se comprueba solo y todo se borra solo pasado un rato." }));
  const holder = h("div"); root.append(holder); holder.append(skeleton(4));
  try { st.info = await api("/api/bgremove/info"); } catch (e) { clear(holder).append(errorBox(e.message)); return null; }
  clear(holder).append(
    card("Imagen", zone,
      h("div", { class: "grid c2 bg-opts" },
        h("div", {}, h("div", { class: "label" }, "Método"), methodBox, methodHelp),
        h("div", {}, h("div", { class: "label" }, "Bordes"), edgeBox, tolWrap)),
      modelsLine,
      h("p", { class: "hint" }, `Se conservan ${st.info.ttl_minutes} min tras procesar y luego se borran del servidor. Máx. ${st.info.max_mb} MB y ${st.info.max_mpixels} megapíxeles por imagen.`)),
    backs, list);
  tolWrap.append(h("div", { class: "label" }, "Tolerancia del color (método por color)"), h("div", { class: "row" }, tol, tolOut));
  drawModels(); drawOptions();
  await refresh();
  return () => { clearTimeout(st.poll); clearInterval(st.tick); };
}
