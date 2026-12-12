import { h, clear, api, guard, toast, pageHead, card, button, iconButton, field, toggle, seg, tabs, badge, led, emptyState, confirmDialog, modal, dataTable, errorBox, skeleton, lineChart, barChart, legend, eur, parseEuros, today, withLoading } from "../ui.js";

const MONTHS = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"];
const PERIODS = [["week", "Semanal"], ["month", "Mensual"], ["quarter", "Trimestral"], ["year", "Anual"]];
const monthLabel = (m) => `${MONTHS[+m.slice(5, 7) - 1]} ${m.slice(0, 4)}`;
const shift = (m, d) => { const i = +m.slice(0, 4) * 12 + +m.slice(5, 7) - 1 + d; return `${Math.floor(i / 12)}-${String((i % 12) + 1).padStart(2, "0")}`; };
const eurInput = (cents) => (cents == null ? "" : `${Math.floor(cents / 100)},${String(cents % 100).padStart(2, "0")}`);
const stat = (k, v, cls = "") => h("div", { class: "card stat" }, h("div", { class: "k" }, k), h("div", { class: `v ${cls}` }, v));
const short = (s, n = 13) => (s.length > n ? s.slice(0, n - 1) + "…" : s);

export default async function (root) {
  const state = { month: today().slice(0, 7), cats: [] };
  const tabBar = h("div"), body = h("div", { "aria-live": "polite" });

  const catOptions = (kind, selected) => state.cats.filter((c) => c.kind === kind).map((c) => h("option", { value: c.id, selected: c.id === selected }, c.name + (c.fixed ? " (fijo)" : "")));

  // ------------------------------------------------------------ Resumen
  async function viewSummary() {
    const [s, rn] = await Promise.all([api(`/api/expenses/summary?month=${state.month}`), api("/api/expenses/renewals?days=30")]);
    const nav = h("div", { class: "row between" }, h("div", { class: "row" }, iconButton("left", "Mes anterior", () => { state.month = shift(state.month, -1); go("summary"); }), h("h2", { class: "mod" }, monthLabel(state.month)), iconButton("right", "Mes siguiente", () => { state.month = shift(state.month, 1); go("summary"); }),
      button("Este mes", { variant: "secondary", small: true, onClick: () => { state.month = today().slice(0, 7); go("summary"); } })));
    const empty = s.transactions === 0;
    const kpis = h("div", { class: "grid kpis" }, stat("Ingresos", eur(s.income_cents)), stat("Gastos", eur(s.expense_cents), "red"), stat("Balance", eur(s.balance_cents)));
    const top = s.by_category.slice(0, 6);
    const cmp = top.length ? [barChart(top.map((c) => ({ label: short(c.category), values: [{ name: monthLabel(s.month), v: c.total_cents }, { name: monthLabel(s.previous.month), v: c.previous_cents }] })), { fmt: eur }), legend([monthLabel(s.month), monthLabel(s.previous.month)])] : [];
    const fv = h("div", { class: "stack" }, h("h3", { class: "mod" }, "Gasto fijo y variable"),
      barChart([{ label: "Fijo", values: [{ name: monthLabel(s.month), v: s.fixed_cents }, { name: monthLabel(s.previous.month), v: s.previous.fixed_cents }] }, { label: "Variable", values: [{ name: monthLabel(s.month), v: s.variable_cents }, { name: monthLabel(s.previous.month), v: s.previous.variable_cents }] }], { fmt: eur }),
      legend([monthLabel(s.month), monthLabel(s.previous.month)]), h("p", { class: "hint" }, `Fijo ${eur(s.fixed_cents)} · variable ${eur(s.variable_cents)}`));
    const hist = [h("h3", { class: "mod" }, "Últimos 6 meses"), lineChart([{ name: "Gastos", points: s.history.map((x) => ({ x: x.month, y: x.expense_cents / 100 })) }, { name: "Ingresos", points: s.history.map((x) => ({ x: x.month, y: x.income_cents / 100 })) }], { unit: " €" }), legend(["Gastos", "Ingresos"])];
    const ren = rn.renewals.length ? h("ul", { class: "plain" }, rn.renewals.map((r) => h("li", { class: "row between" }, h("span", {}, h("strong", {}, r.name), h("span", { class: "muted" }, ` · ${r.due}`)),
      h("span", {}, badge(r.overdue ? "Vencida" : r.days_left === 0 ? "Hoy" : `En ${r.days_left} d`, r.days_left <= 7 ? "warn" : ""), " ", eur(r.amount_cents))))) : emptyState({ title: "Sin renovaciones próximas", text: "Ninguna suscripción vence en los próximos 30 días.", iconName: "calendar" });
    return h("div", { class: "stack" }, card(null, nav), empty ? emptyState({ title: "Sin movimientos este mes", text: "Registra un ingreso o un gasto para ver el resumen.", iconName: "euro", action: button("Nuevo movimiento", { icon: "plus", onClick: () => openTx() }) }) : h("div", { class: "stack" }, kpis,
      h("div", { class: "grid c2" }, card("Por categoría · frente al mes anterior", cmp.length ? h("div", { class: "stack" }, cmp) : h("p", { class: "hint" }, "Sin gastos")), card(null, fv)), card(null, h("div", { class: "stack" }, hist))),
      card(`Renovaciones (30 días) · ${eur(rn.total_cents)}`, ren));
  }

  // ------------------------------------------------------------ Movimientos
  function openTx(t) {
    let kind = t ? t.kind : "expense";
    const date = h("input", { type: "date", value: t ? t.date : today() }), amount = h("input", { type: "text", inputmode: "decimal", value: t ? eurInput(t.amount_cents) : "", placeholder: "0,00", autocomplete: "off" });
    const cat = h("select", {}, catOptions(kind, t && t.category_id)), desc = h("input", { type: "text", maxlength: 200, value: t && t.description ? t.description : "" });
    const fD = field("Fecha", date), fA = field("Importe (EUR)", amount, { hint: "Usa coma o punto para los céntimos." }), fC = field("Categoría", cat), fX = field("Descripción", desc);
    const kindSeg = seg([["expense", "Gasto"], ["income", "Ingreso"]], kind, (v) => { kind = v; clear(cat).append(...catOptions(kind)); });
    const form = h("form", { onSubmit: async (e) => {
      e.preventDefault(); [fD, fA, fC].forEach((f) => f.setError(""));
      const cents = parseEuros(amount.value);
      if (cents === null || cents < 1) return fA.setError("Importe no válido (p. ej. 12,50)");
      if (!date.value) return fD.setError("Indica la fecha");
      if (!cat.value) return fC.setError("Elige una categoría");
      const r = await guard(() => api(t ? `/api/expenses/transactions/${t.id}` : "/api/expenses/transactions", { method: t ? "PUT" : "POST", json: { date: date.value, amount_cents: cents, kind, category_id: Number(cat.value), description: desc.value || null } }), t ? "Movimiento actualizado" : "Movimiento guardado");
      if (r) { dlg.close(); go(state.tab); }
    } }, h("div", { class: "field" }, kindSeg), fD, fA, fC, fX);
    const dlg = modal({ title: t ? "Editar movimiento" : "Nuevo movimiento", body: form, actions: [t && button("Borrar", { variant: "danger", icon: "trash", onClick: async () => {
      if (await confirmDialog({ title: "Borrar movimiento", text: `Se borrará «${t.description || t.category}» de ${eur(t.amount_cents)}.`, confirmLabel: "Borrar" })) { await guard(() => api(`/api/expenses/transactions/${t.id}`, { method: "DELETE" }), "Movimiento borrado"); dlg.close(); go(state.tab); } } }),
      button("Cancelar", { variant: "secondary", onClick: () => dlg.close() }), button("Guardar", { icon: "check", onClick: () => form.requestSubmit() })] });
    amount.focus();
  }

  async function viewTx() {
    const { transactions } = await api(`/api/expenses/transactions?month=${state.month}`);
    const nav = h("div", { class: "row between" }, h("div", { class: "row" }, iconButton("left", "Mes anterior", () => { state.month = shift(state.month, -1); go("tx"); }), h("h2", { class: "mod" }, monthLabel(state.month)), iconButton("right", "Mes siguiente", () => { state.month = shift(state.month, 1); go("tx"); })),
      button("Nuevo movimiento", { icon: "plus", small: true, onClick: () => openTx() }));
    const table = transactions.length ? dataTable({ filterPlaceholder: "Filtrar movimientos…", rows: transactions, columns: [{ key: "date", label: "Fecha" }, { key: "category", label: "Categoría" }, { key: "description", label: "Descripción", render: (t) => t.description || "—" },
      { key: "amount_cents", label: "Importe", num: true, render: (t) => (t.kind === "income" ? "+" : "−") + eur(t.amount_cents) },
      { key: "x", label: "", noSort: true, render: (t) => iconButton("edit", `Editar ${t.description || t.category}`, () => openTx(t)) }] })
      : emptyState({ title: "Sin movimientos", text: `No hay ingresos ni gastos en ${monthLabel(state.month)}.`, iconName: "euro", action: button("Nuevo movimiento", { icon: "plus", onClick: () => openTx() }) });
    return h("div", { class: "stack" }, card(null, nav), card(null, table));
  }

  // ------------------------------------------------------------ Suscripciones
  function openSub(s) {
    const name = h("input", { type: "text", maxlength: 80, value: s ? s.name : "" }), amount = h("input", { type: "text", inputmode: "decimal", value: s ? eurInput(s.amount_cents) : "", placeholder: "0,00" });
    const cat = h("select", {}, state.cats.filter((c) => c.kind === "expense").map((c) => h("option", { value: c.id, selected: s ? c.id === s.category_id : c.name === "Suscripciones" }, c.name)));
    const period = h("select", {}, PERIODS.map(([v, l]) => h("option", { value: v, selected: s ? s.period === v : v === "month" }, l)));
    const due = h("input", { type: "date", value: s ? s.next_due : today() }), notes = h("textarea", { maxlength: 500 }, s && s.notes ? s.notes : "");
    let active = s ? s.active : true, auto = s ? s.auto_post : true, inCal = s ? s.in_calendar : false;
    const fN = field("Nombre", name), fA = field("Importe (EUR)", amount), fD = field("Próximo cobro", due);
    const form = h("form", { onSubmit: async (e) => {
      e.preventDefault(); [fN, fA, fD].forEach((f) => f.setError(""));
      const cents = parseEuros(amount.value);
      if (!name.value.trim()) return fN.setError("Escribe un nombre");
      if (cents === null || cents < 1) return fA.setError("Importe no válido (p. ej. 12,99)");
      if (!due.value) return fD.setError("Indica la fecha del próximo cobro");
      const r = await guard(() => api(s ? `/api/expenses/subscriptions/${s.id}` : "/api/expenses/subscriptions", { method: s ? "PUT" : "POST", json: { name: name.value.trim(), amount_cents: cents, category_id: Number(cat.value), period: period.value, next_due: due.value, active, auto_post: auto, in_calendar: inCal, notes: notes.value || null } }), "Suscripción guardada");
      if (r) { dlg.close(); go("subs"); }
    } }, fN, fA, field("Categoría", cat), field("Periodicidad", period), fD, h("div", { class: "stack" }, toggle("Activa", active, (v) => { active = v; }), toggle("Registrar el cargo automáticamente al vencer", auto, (v) => { auto = v; }), toggle("Mostrar renovaciones en el calendario", inCal, (v) => { inCal = v; })), field("Notas", notes));
    const dlg = modal({ title: s ? "Editar suscripción" : "Nueva suscripción", body: form, actions: [s && button("Borrar", { variant: "danger", icon: "trash", onClick: async () => {
      if (await confirmDialog({ title: "Borrar suscripción", text: `Se borrará «${s.name}». Los cargos ya registrados se conservan.`, confirmLabel: "Borrar" })) { await guard(() => api(`/api/expenses/subscriptions/${s.id}`, { method: "DELETE" }), "Suscripción borrada"); dlg.close(); go("subs"); } } }),
      button("Cancelar", { variant: "secondary", onClick: () => dlg.close() }), button("Guardar", { icon: "check", onClick: () => form.requestSubmit() })] });
    name.focus();
  }

  async function viewSubs() {
    const d = await api("/api/expenses/subscriptions");
    const head = h("div", { class: "row between" }, h("p", { class: "t2" }, `Coste mensual equivalente: ${eur(d.monthly_total_cents)}`), button("Nueva suscripción", { icon: "plus", small: true, onClick: () => openSub() }));
    const list = d.subscriptions.length ? dataTable({ filterPlaceholder: "Filtrar suscripciones…", rows: d.subscriptions, columns: [
      { key: "name", label: "Nombre", render: (s) => h("span", {}, led(s.active ? "on" : ""), s.name) }, { key: "period_label", label: "Periodo" }, { key: "amount_cents", label: "Importe", num: true, render: (s) => eur(s.amount_cents) },
      { key: "monthly_cents", label: "Al mes", num: true, render: (s) => eur(s.monthly_cents) }, { key: "next_due", label: "Próximo cobro", render: (s) => (s.active ? s.next_due : "pausada") },
      { key: "x", label: "", noSort: true, render: (s) => iconButton("edit", `Editar ${s.name}`, () => openSub(s)) }] })
      : emptyState({ title: "Sin suscripciones", text: "Añade tus pagos recurrentes para ver su coste mensual y recibir avisos de renovación.", iconName: "calendar", action: button("Nueva suscripción", { icon: "plus", onClick: () => openSub() }) });
    return h("div", { class: "stack" }, card(null, head), card(null, list));
  }

  // ------------------------------------------------------------ Categorías
  async function viewCats() {
    const name = h("input", { type: "text", maxlength: 40, autocomplete: "off" }), kind = h("select", {}, h("option", { value: "expense" }, "Gasto"), h("option", { value: "income" }, "Ingreso"));
    let fixed = false; const fN = field("Nombre", name);
    const add = h("form", { onSubmit: async (e) => { e.preventDefault(); fN.setError(""); if (!name.value.trim()) return fN.setError("Escribe un nombre");
      try { await api("/api/expenses/categories", { method: "POST", json: { name: name.value.trim(), kind: kind.value, fixed: kind.value === "expense" && fixed } }); toast("Categoría creada", "ok"); await loadCats(); go("cats"); } catch (err) { fN.setError(err.message.replace(/^\d+:\s*/, "")); } } },
      h("div", { class: "row" }, fN, field("Tipo", kind), toggle("Gasto fijo", false, (v) => { fixed = v; }), button("Añadir", { icon: "plus", type: "submit" })));
    const table = dataTable({ filterPlaceholder: "Filtrar categorías…", rows: state.cats, columns: [{ key: "name", label: "Nombre" }, { key: "kind", label: "Tipo", render: (c) => (c.kind === "income" ? "Ingreso" : c.fixed ? "Gasto fijo" : "Gasto variable") },
      { key: "x", label: "", noSort: true, render: (c) => iconButton("trash", `Borrar ${c.name}`, async () => { if (await confirmDialog({ title: "Borrar categoría", text: `Se borrará «${c.name}» (solo si no tiene movimientos).`, confirmLabel: "Borrar" })) { try { await api(`/api/expenses/categories/${c.id}`, { method: "DELETE" }); toast("Categoría borrada", "ok"); await loadCats(); go("cats"); } catch (err) { toast(err.message.replace(/^\d+:\s*/, ""), "err"); } } }) }] });
    return h("div", { class: "grid c2" }, card("Nueva categoría", add), card("Categorías", table));
  }

  const views = { summary: viewSummary, tx: viewTx, subs: viewSubs, cats: viewCats };
  async function loadCats() { state.cats = (await api("/api/expenses/categories")).categories; }
  async function go(tab) {
    state.tab = tab; clear(tabBar).append(tabs([["summary", "Resumen"], ["tx", "Movimientos"], ["subs", "Suscripciones"], ["cats", "Categorías"]], go, tab));
    clear(body).append(skeleton(4));
    try { clear(body).append(await views[tab]()); } catch (e) { clear(body).append(errorBox(e.message, () => go(tab))); }
  }
  root.append(pageHead({ prompt: "ledger --month", title: "Gastos", lead: "Ingresos, gastos por categoría y suscripciones. Importes en euros, guardados en céntimos." }), tabBar, body);
  try { await loadCats(); } catch (e) { body.append(errorBox(e.message, () => location.reload())); return; }
  await go("summary");
}
