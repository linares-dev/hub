import { h, clear, api, guard, toast, pageHead, card, button, iconButton, field, seg, led, badge, emptyState, confirmDialog, withLoading, skeleton, errorBox, downloadResponse } from "../ui.js";

const STATUS = { queued: ["En cola", ""], running: ["Descargando", ""], done: ["Listo", ""], error: ["Error", "err"], cancelled: ["Cancelado", "warn"], expired: ["Caducado", "warn"] };

export default async function (root) {
  let bitrate = 192, timer = null, alive = true;
  const url = h("input", { type: "text", placeholder: "https://www.youtube.com/watch?v=…", autocomplete: "off", spellcheck: "false", inputmode: "url" });
  const urlField = field("URL del vídeo", url, { hint: "Solo YouTube. Las listas de reproducción se ignoran: se descarga el vídeo indicado." });
  const list = h("div", { "aria-live": "polite" });
  const meta = h("p", { class: "hint" });
  let info = null;

  const submit = button("Añadir a la cola", { icon: "download", type: "submit" });
  const form = h("form", { onSubmit: async (e) => {
    e.preventDefault();
    urlField.setError("");
    if (!url.value.trim()) { urlField.setError("Pega la URL de un vídeo de YouTube"); url.focus(); return; }
    await withLoading(submit, async () => {
      try {
        await api("/api/ytmp3/jobs", { method: "POST", json: { url: url.value.trim(), bitrate } });
        url.value = ""; toast("Añadido a la cola", "ok"); await refresh();
      } catch (err) { urlField.setError(err.message.replace(/^\d+:\s*/, "")); }
    });
  } }, urlField, h("div", { class: "field" }, h("span", { class: "label" }, "Calidad (kbps)"), seg([[128, "128"], [192, "192"], [256, "256"], [320, "320"]], 192, (v) => { bitrate = Number(v); })), h("div", { class: "row" }, submit));

  function jobRow(j) {
    const [label, kind] = STATUS[j.status] || [j.status, ""];
    const busy = j.status === "queued" || j.status === "running";
    return h("div", { class: "skill", role: "group", "aria-label": j.title || j.video_id },
      h("div", { class: "grow" },
        h("div", {}, led(j.status === "done" ? "on" : j.status === "error" ? "err" : j.status === "running" ? "on" : ""), h("strong", {}, j.title || j.video_id)),
        h("div", { class: "muted small" }, `${j.bitrate} kbps · `, badge(busy && j.status === "running" ? `${label} ${Math.round(j.progress)}%` : label, kind)),
        j.error && h("div", { class: "err-msg" }, j.error)),
      j.downloadable && button("MP3", { small: true, icon: "download", onClick: async () => guard(async () => downloadResponse(await api(`/api/ytmp3/jobs/${j.id}/file`, { raw: true }), "audio.mp3")) }),
      iconButton("trash", busy ? "Cancelar descarga" : "Quitar de la lista", async () => {
        if (busy && !(await confirmDialog({ title: "Cancelar descarga", text: "Se detendrá y se descartará lo descargado.", confirmLabel: "Cancelar descarga" }))) return;
        await guard(() => api(`/api/ytmp3/jobs/${j.id}`, { method: "DELETE" })); refresh();
      }, "secondary"));
  }

  async function refresh() {
    if (!alive) return;
    try {
      const { jobs } = await api("/api/ytmp3/jobs");
      if (!alive) return;
      clear(list);
      if (!jobs.length) list.append(emptyState({ title: "Sin descargas", text: "Pega una URL de YouTube arriba. Los MP3 se conservan " + (info ? info.ttl_minutes : "unos") + " minutos en el servidor y luego se borran.", iconName: "file" }));
      else jobs.forEach((j) => list.append(jobRow(j)));
      const active = jobs.some((j) => j.status === "queued" || j.status === "running");
      clearTimeout(timer);
      if (!document.hidden) timer = setTimeout(refresh, active ? 1500 : 6000);
    } catch (e) {
      clear(list).append(errorBox(e.message, refresh));
    }
  }
  const onVis = () => { if (!document.hidden) refresh(); };
  document.addEventListener("visibilitychange", onVis);

  root.append(pageHead({ prompt: "yt-dlp -x --audio-format mp3", title: "YouTube a MP3", lead: "Cola de descargas con yt-dlp y ffmpeg. Uso personal." }),
    h("div", { class: "grid c2" }, card("Nueva descarga", form, meta), card("Cola", list)));
  list.append(skeleton(3));
  try { info = await api("/api/ytmp3/info"); meta.textContent = `yt-dlp ${info.yt_dlp} · ffmpeg ${info.ffmpeg} · JS runtime: deno ${info.deno} · concurrencia ${info.concurrency}`; } catch (_) { /* no es crítico */ }
  await refresh();
  return () => { alive = false; clearTimeout(timer); document.removeEventListener("visibilitychange", onVis); };
}
