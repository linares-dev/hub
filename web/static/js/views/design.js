import { h, pageHead, card, button, iconButton, field, toggle, seg, dropzone, badge, led, emptyState, skeleton, dataTable, confirmDialog, toast, lineChart, barChart, legend, tabs, icon, errorBox } from "../ui.js";

// Galería del sistema de diseño: sirve de referencia y de base de las capturas de verificación.
export default function (root) {
  const err = field("Campo con error", h("input", { type: "text", value: "valor" }));
  err.setError("Este valor no es válido");
  const rows = [{ n: "Alquiler", c: 65000, d: "2026-12-01" }, { n: "Internet", c: 3990, d: "2026-12-03" }, { n: "Gimnasio", c: 2900, d: "2026-12-05" }];
  root.append(pageHead({ prompt: "cat /design/system", title: "Sistema de diseño", lead: "Tokens, tipografía y componentes compartidos. Un único acento rojo." }),
    h("div", { class: "grid c2" },
      card("Botones", h("div", { class: "row" }, button("Primario"), button("Secundario", { variant: "secondary" }), button("Peligro", { variant: "danger", icon: "trash" }), button("Deshabilitado", { disabled: true }), (() => { const b = button("Cargando"); b.classList.add("loading"); return b; })(), iconButton("plus", "Añadir"))),
      card("Formularios", field("Texto", h("input", { type: "text", placeholder: "Escribe algo" }), { hint: "Texto de ayuda" }), field("Selector", h("select", {}, h("option", {}, "Opción A"), h("option", {}, "Opción B"))), err,
        h("div", { class: "row" }, toggle("Activado", true), seg([["a", "Mes"], ["b", "Semana"], ["c", "Agenda"]], "a", () => {}))),
      card("Zona de arrastre", dropzone({ accept: ".pdf", label: "Arrastra archivos o pulsa para elegir", hint: "PDF", onFiles: () => {} })),
      card("Estados", h("div", { class: "row" }, h("span", {}, led("on"), "OK"), h("span", {}, led("err"), "Error"), h("span", {}, led("warn"), "Aviso"), badge("info"), badge("error", "err"), badge("aviso", "warn"), h("span", { class: "tag" }, "etiqueta"), h("span", { class: "tag red" }, "activa")),
        h("div", { class: "row" }, button("Toast", { variant: "secondary", small: true, onClick: () => toast("Operación completada", "ok") }), button("Toast error", { variant: "secondary", small: true, onClick: () => toast("No se pudo completar", "err") }), button("Confirmar", { variant: "danger", small: true, onClick: () => confirmDialog({ title: "Borrar elemento", text: "Esta acción no se puede deshacer.", confirmLabel: "Borrar" }) })),
        tabs([["a", "Uno"], ["b", "Dos"]], () => {})),
      card("Tabla", dataTable({ columns: [{ key: "n", label: "Concepto" }, { key: "d", label: "Fecha" }, { key: "c", label: "Importe", num: true, render: (r) => (r.c / 100).toFixed(2) + " €" }], rows })),
      card("Gráficas", lineChart([{ name: "Principal", points: [{ x: "2026-12-01", y: 3 }, { x: "2026-12-05", y: 6 }, { x: "2026-12-09", y: 5 }] }, { name: "Referencia", points: [{ x: "2026-12-01", y: 2 }, { x: "2026-12-05", y: 3 }, { x: "2026-12-09", y: 4 }] }]), legend(["Principal", "Referencia"]), barChart([{ label: "Nov", values: [{ name: "Gastos", v: 80 }, { name: "Ingresos", v: 120 }] }, { label: "Dic", values: [{ name: "Gastos", v: 95 }, { name: "Ingresos", v: 120 }] }])),
      card("Estado vacío", emptyState({ title: "Nada por aquí", text: "Cuando haya datos aparecerán en esta lista.", iconName: "file", action: button("Crear el primero", { icon: "plus" }) })),
      card("Cargando y error", skeleton(4), errorBox("No se pudo cargar la lista.", () => {})))
  );
}
