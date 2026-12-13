// Markdown → DOM, seguro por construcción: todo el texto entra con createTextNode (nunca innerHTML), el HTML del
// documento se muestra como texto literal y los enlaces solo admiten http(s), mailto o rutas relativas.
import { h, icon } from "./ui.js";

const INLINE_SRC = /(`[^`\n]+`)|(\*\*[^*\n]+\*\*)|(__[^_\n]+__)|(\*[^*\n]+\*)|(\[[^\]\n]+\]\([^)\s]+\))/;

export function safeUrl(raw) {
  try {
    const u = new URL(raw, location.origin);
    if (u.protocol === "http:" || u.protocol === "https:" || u.protocol === "mailto:") return u.href;
  } catch (_) { /* URL inválida */ }
  return null;
}

export async function copyText(text) {
  try {
    if (navigator.clipboard && window.isSecureContext) { await navigator.clipboard.writeText(text); return true; }
  } catch (_) { /* se prueba el método alternativo */ }
  const ta = h("textarea", { "aria-hidden": "true", tabindex: "-1" }, text);
  ta.style.cssText = "position:fixed;top:0;left:0;opacity:0;pointer-events:none";
  document.body.append(ta); ta.focus(); ta.select();
  let ok = false;
  try { ok = document.execCommand("copy"); } catch (_) { ok = false; }
  ta.remove();
  return ok;
}

function inline(text, parent) {
  let last = 0, m;
  const re = new RegExp(INLINE_SRC.source, "g");               // una regex por llamada: las llamadas recursivas no deben compartir lastIndex
  while ((m = re.exec(text))) {
    if (m.index > last) parent.append(text.slice(last, m.index));
    const t = m[0];
    if (m[1]) parent.append(h("code", {}, t.slice(1, -1)));
    else if (m[2] || m[3]) { const b = h("strong", {}); inline(t.slice(2, -2), b); parent.append(b); }
    else if (m[4]) { const i = h("em", {}); inline(t.slice(1, -1), i); parent.append(i); }
    else {
      const close = t.indexOf("](");
      const label = t.slice(1, close), href = safeUrl(t.slice(close + 2, -1));
      if (href) { const a = h("a", { href, rel: "noopener noreferrer nofollow", target: "_blank" }); inline(label, a); parent.append(a); }
      else parent.append(t);                                              // enlace no permitido: se muestra como texto
    }
    last = m.index + t.length;
  }
  if (last < text.length) parent.append(text.slice(last));
  return parent;
}

function codeBlock(code, lang, onCopied) {
  const btn = h("button", { type: "button", class: "btn secondary small code-copy", "aria-label": "Copiar bloque de código", onClick: async () => { const ok = await copyText(code); onCopied && onCopied(ok); } }, icon("copy", 14), h("span", {}, "Copiar"));
  return h("div", { class: "codeblock" }, h("div", { class: "code-head" }, h("span", { class: "muted small" }, lang || "texto"), btn), h("pre", {}, h("code", {}, code)));
}

export function renderMarkdown(src, { onCopied } = {}) {
  const root = h("div", { class: "md" });
  const lines = String(src).replace(/\r\n?/g, "\n").split("\n");
  let i = 0;
  const para = [];
  const flush = () => { if (para.length) { root.append(inline(para.join(" "), h("p", {}))); para.length = 0; } };
  while (i < lines.length) {
    const line = lines[i];
    let m;
    if ((m = /^\s*```\s*([\w+#.-]*)\s*$/.exec(line))) {                    // bloque de código
      flush(); const buf = []; i++;
      while (i < lines.length && !/^\s*```\s*$/.test(lines[i])) buf.push(lines[i++]);
      i++; root.append(codeBlock(buf.join("\n"), m[1], onCopied)); continue;
    }
    if (!line.trim()) { flush(); i++; continue; }
    if ((m = /^(#{1,4})\s+(.*)$/.exec(line))) { flush(); root.append(inline(m[2], h(`h${m[1].length + 2}`, { class: "md-h" }))); i++; continue; }
    if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(line)) { flush(); root.append(h("hr")); i++; continue; }
    if (/^\s*>/.test(line)) {
      flush(); const buf = [];
      while (i < lines.length && /^\s*>/.test(lines[i])) buf.push(lines[i++].replace(/^\s*>\s?/, ""));
      root.append(inline(buf.join(" "), h("blockquote"))); continue;
    }
    if ((m = /^\s*([-*+]|\d+[.)])\s+(.*)$/.exec(line))) {
      flush(); const ordered = /\d/.test(m[1]), list = h(ordered ? "ol" : "ul");
      while (i < lines.length && (m = /^\s*([-*+]|\d+[.)])\s+(.*)$/.exec(lines[i]))) { list.append(inline(m[2], h("li"))); i++; }
      root.append(list); continue;
    }
    para.push(line.trim()); i++;
  }
  flush();
  return root;
}
