import { h, clear, api, guard, toast, pageHead, card, button, field, badge, led, emptyState, confirmDialog, modal, errorBox, skeleton, dropzone, saveBlob, downloadResponse, withLoading } from "../ui.js";
import { copyText } from "../md.js";

const fmtSize = (n) => (n > 1048576 ? `${(n / 1048576).toFixed(1)} MB` : n > 1024 ? `${Math.round(n / 1024)} KB` : `${n} B`);
const fmt = (iso) => (iso ? new Date(iso).toLocaleString("sv-SE", { timeZone: "Europe/Madrid" }).slice(5, 16) : "nunca");
const errMsg = (e) => e.message.replace(/^\d+:\s*/, "");
const safeUrl = (u) => { try { const x = new URL(u); return x.protocol === "http:" || x.protocol === "https:" ? x.href : null; } catch (_) { return null; } };

export default async function (root) {
  root.append(pageHead({ prompt: "ls /inbox", title: "Bandeja", lead: "Texto, enlaces y archivos entre el PC y el móvil. Vincula el móvil con un QR; lo que dejas aquí caduca solo." }));
  const holder = h("div", { class: "stack" }); root.append(holder); holder.append(skeleton(4));
  let rev = null, timer = null, state = null;

  // ------------------------------------------------------------ envío
  const ta = h("textarea", { rows: 3, placeholder: "Texto o enlace para el móvil…", "aria-label": "Texto o enlace", maxlength: 100000 });
  const sendBtn = button("Enviar al móvil", { icon: "upload", onClick: () => withLoading(sendBtn, async () => {
    const text = ta.value.trim(); if (!text) { ta.focus(); return; }
    try { await api("/api/inbox/text", { method: "POST", json: { text } }); ta.value = ""; toast("Enviado al móvil"); await load(); } catch (e) { toast(errMsg(e), "err"); }
  }) });
  const progress = h("div", { class: "hint", "aria-live": "polite" });
  const zone = dropzone({ multiple: true, label: "Arrastra archivos aquí o pulsa para elegir", hint: "Hasta 100 MB por archivo; el móvil los recibe al momento",
    onFiles: async (files) => {
      for (const f of files) {
        progress.textContent = `Subiendo ${f.name}…`;
        const fd = new FormData(); fd.append("file", f, f.name);
        try { await api("/api/inbox/file", { method: "POST", form: fd }); toast(`Enviado: ${f.name}`); } catch (e) { zone.setError(`${f.name}: ${errMsg(e)}`); }
      }
      progress.textContent = ""; await load();
    } });
  const sendCard = card("Enviar al móvil", h("div", { class: "stack" }, ta, h("div", { class: "row" }, sendBtn), zone, progress));

  // ------------------------------------------------------------ vincular
  async function pairModal() {
    let data;
    try { data = await api("/api/inbox/pair", { method: "POST" }); } catch (e) { toast(errMsg(e), "err"); return; }
    const qr = h("div", { class: "qr", role: "img", "aria-label": "Código QR para vincular el móvil" });
    const doc = new DOMParser().parseFromString(data.svg, "image/svg+xml").documentElement;
    doc.querySelectorAll("script,foreignObject").forEach((n) => n.remove());
    qr.append(document.importNode(doc, true));
    const left = h("strong", {}, "2:00");
    let secs = data.expires_in;
    const tick = setInterval(() => { secs -= 1; left.textContent = secs > 0 ? `${Math.floor(secs / 60)}:${String(secs % 60).padStart(2, "0")}` : "caducado"; if (secs <= 0) { clearInterval(tick); qr.classList.add("expired"); } }, 1000);
    const dlg = modal({ title: "Vincular móvil", onClose: () => { clearInterval(tick); load(); },
      body: h("div", { class: "stack" }, qr, h("p", { class: "hint" }, "Abre la cámara del iPhone, apunta al QR y pulsa el aviso. El móvil necesita la CA del lab instalada y Tailscale conectado."),
        h("p", { class: "hint small" }, "Para la app anclada a inicio (guarda su vinculación aparte de Safari), escribe este código en ella:"),
        h("p", { class: "paircode", "aria-label": "Código de vinculación" }, data.short_code),
        h("p", {}, "Caduca en ", left, " · un solo uso"), h("p", { class: "hint small" }, "También puedes copiar el enlace y abrirlo en el móvil:"),
        button("Copiar enlace", { variant: "secondary", small: true, icon: "copy", onClick: async () => toast((await copyText(data.url)) ? "Enlace copiado" : "No se pudo copiar", "ok") })),
      actions: [button("Cerrar", { variant: "secondary", onClick: () => dlg.close() })] });
  }

  // ------------------------------------------------------------ pintado
  const IDLE_H = 12;
  const idleHours = (d) => (Date.now() - new Date(d.last_used_at || d.created_at).getTime()) / 3600000;
  const fmtIdle = (hrs) => (hrs >= 48 ? `${Math.floor(hrs / 24)} d` : `${Math.floor(hrs)} h`);

  function devicesCard() {
    const rows = state.devices.length ? state.devices.map((d) => h("div", { class: "rowitem" },
      h("div", { class: "row between" }, h("strong", {}, d.name), button("Revocar", { variant: "danger", small: true, onClick: async () => {
        if (!(await confirmDialog({ title: "Revocar dispositivo", text: `«${d.name}» dejará de poder usar la bandeja. Tendrás que vincularlo de nuevo con un QR.`, confirmLabel: "Revocar" }))) return;
        await guard(() => api(`/api/inbox/devices/${d.id}`, { method: "DELETE" }), "Dispositivo revocado"); load();
      } })),
      h("div", { class: "muted small" }, `Vinculado ${fmt(d.created_at)} · último uso ${fmt(d.last_used_at)}${d.last_ip ? ` · ${d.last_ip}` : ""}`),
      idleHours(d) >= IDLE_H ? h("div", { class: "row" }, badge(`Sin uso desde hace ${fmtIdle(idleHours(d))}`, "warn"),
        h("span", { class: "muted small" }, "Puede que el móvil haya perdido su vinculación (la app anclada de iOS guarda la suya aparte de Safari). Si es así, revócalo y vincúlalo de nuevo.")) : null)) :
      [emptyState({ title: "Ningún móvil vinculado", text: "Pulsa «Vincular móvil» y escanea el QR con el iPhone.", iconName: "inbox" })];
    return card("Dispositivos", h("div", { class: "row between" }, h("span", { class: "hint" }, `${state.devices.length} ${state.devices.length === 1 ? "vinculado" : "vinculados"}`), button("Vincular móvil", { icon: "plus", small: true, onClick: pairModal })), h("div", { class: "rows" }, rows));
  }

  function itemRow(it) {
    const url = it.kind === "link" ? safeUrl(it.url) : null;
    const body = it.kind === "text" ? h("div", { class: "inbox-body" }, it.body)
      : it.kind === "link" ? h("div", { class: "inbox-body" }, url ? h("a", { href: url, target: "_blank", rel: "noopener noreferrer" }, it.url) : it.url)
      : h("div", {}, h("strong", {}, it.filename), h("span", { class: "muted small" }, `  ${fmtSize(it.size)}`));
    const acts = h("div", { class: "row" });
    if (it.kind !== "file") acts.append(button("Copiar", { variant: "secondary", small: true, icon: "copy", onClick: async () => toast((await copyText(it.kind === "link" ? it.url : it.body)) ? "Copiado" : "No se pudo copiar", "ok") }));
    if (it.kind === "file") acts.append(button("Descargar", { small: true, icon: "download", onClick: async () => { try { await downloadResponse(await api(`/api/inbox/items/${it.id}/file`, { raw: true }), it.filename); } catch (e) { toast(errMsg(e), "err"); } } }));
    acts.append(button(it.pinned ? "Desfijar" : "Fijar", { variant: "secondary", small: true, onClick: async () => { await guard(() => api(`/api/inbox/items/${it.id}`, { method: "PATCH", json: { pinned: !it.pinned } })); load(); } }));
    acts.append(button("Borrar", { variant: "danger", small: true, icon: "trash", onClick: async () => {
      if (!(await confirmDialog({ title: "Borrar elemento", text: "Se borra también del móvil y no se puede recuperar.", confirmLabel: "Borrar" }))) return;
      await guard(() => api(`/api/inbox/items/${it.id}`, { method: "DELETE" }), "Borrado"); load();
    } }));
    return h("div", { class: "rowitem" },
      h("div", { class: "row between" }, h("span", { class: "muted small" }, `${it.direction === "pc2m" ? "PC → móvil" : "móvil → PC"} · ${fmt(it.created_at)}${it.device ? " · " + it.device : ""}`), it.pinned ? badge("Fijado", "warn") : badge(`caduca ${fmt(it.expires_at)}`)),
      body, acts);
  }

  function itemsCard() {
    const u = state.usage;
    return card("Elementos", state.items.length ? h("div", { class: "rows" }, state.items.map(itemRow)) : emptyState({ title: "Bandeja vacía", text: "Lo que envíes o recibas aparecerá aquí y caduca solo.", iconName: "inbox" }),
      h("p", { class: "hint" }, `${u.count}/${u.max_items} elementos · ${fmtSize(u.bytes)} de ${fmtSize(u.quota_bytes)} · caducan a los ${u.ttl_days} días (lo fijado no) · no se incluye en el backup.`));
  }

  async function load() {
    try {
      state = await api("/api/inbox/items"); rev = state.rev;
      const keep = ta.value;
      clear(holder).append(sendCard, devicesCard(), itemsCard()); ta.value = keep;
    } catch (e) { clear(holder).append(errorBox(errMsg(e), load)); }
  }
  await load();
  timer = setInterval(async () => { if (document.hidden) return; try { const r = await api("/api/inbox/rev"); if (r.rev !== rev && !document.querySelector("dialog[open]")) await load(); } catch (_) { /* sin red */ } }, 5000);
  return () => clearInterval(timer);
}
