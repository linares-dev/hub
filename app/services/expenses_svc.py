"""Lógica de gastos: importes en céntimos (enteros), periodicidad de suscripciones, resumen mensual y renovaciones."""
from __future__ import annotations

import calendar as _cal
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from .. import db
from ..config import get_settings

PERIOD_MONTHS = {"month": 1, "quarter": 3, "year": 12}
PERIOD_LABEL = {"week": "semanal", "month": "mensual", "quarter": "trimestral", "year": "anual"}
CATCHUP_LIMIT = 36


def today() -> date:
    return datetime.now(ZoneInfo(get_settings().tz)).date()


def add_period(d: date, period: str, anchor_day: int) -> date:
    """Siguiente vencimiento. Mensual/anual conservan el día ancla (31 → 28 en febrero → 31 en marzo)."""
    if period == "week":
        return d + timedelta(days=7)
    months = PERIOD_MONTHS[period]
    idx = d.year * 12 + (d.month - 1) + months
    y, m = divmod(idx, 12)
    m += 1
    return date(y, m, min(anchor_day, _cal.monthrange(y, m)[1]))


def occurrences(d: date, period: str, anchor_day: int, n: int) -> list[date]:
    out = [d]
    while len(out) < n:
        out.append(add_period(out[-1], period, anchor_day))
    return out


def month_bounds(month: str) -> tuple[str, str]:
    y, m = int(month[:4]), int(month[5:7])
    return f"{y:04d}-{m:02d}-01", f"{y:04d}-{m:02d}-{_cal.monthrange(y, m)[1]:02d}"


def shift_month(month: str, delta: int) -> str:
    idx = int(month[:4]) * 12 + int(month[5:7]) - 1 + delta
    return f"{idx // 12:04d}-{idx % 12 + 1:02d}"


def sync_calendar(conn, sub_id: int) -> None:
    """Mantiene en el calendario las próximas 3 renovaciones de una suscripción (si está activa y marcada)."""
    conn.execute("DELETE FROM calendar_events WHERE kind='subscription' AND ext_key LIKE ?", (f"sub:{sub_id}:%",))
    s = conn.execute("SELECT * FROM exp_subscriptions WHERE id=?", (sub_id,)).fetchone()
    if not s or not s["active"] or not s["in_calendar"]:
        return
    amount = f"{s['amount_cents'] // 100},{s['amount_cents'] % 100:02d} €"
    for d in occurrences(date.fromisoformat(s["next_due"]), s["period"], s["anchor_day"], 3):
        conn.execute("INSERT OR IGNORE INTO calendar_events(title, kind, start, all_day, notes, ext_key) VALUES (?, 'subscription', ?, 1, ?, ?)",
                     (f"Renovación: {s['name']}"[:120], d.isoformat(), f"{amount} · {PERIOD_LABEL[s['period']]}", f"sub:{sub_id}:{d.isoformat()}"))


def apply_due_subscriptions(now: date | None = None) -> int:
    """Registra como gasto los cargos de suscripciones vencidas (auto_post) y avanza su próximo vencimiento. Devuelve cuántos."""
    now = now or today()
    created = 0
    conn = db.connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        subs = conn.execute("SELECT * FROM exp_subscriptions WHERE active=1 AND auto_post=1 AND next_due<=?", (now.isoformat(),)).fetchall()
        for s in subs:
            due = date.fromisoformat(s["next_due"])
            steps = 0
            while due <= now and steps < CATCHUP_LIMIT:
                cur = conn.execute("INSERT OR IGNORE INTO exp_transactions(date, amount_cents, kind, category_id, description, subscription_id) VALUES (?,?,'expense',?,?,?)",
                                   (due.isoformat(), s["amount_cents"], s["category_id"], s["name"], s["id"]))
                created += cur.rowcount
                due = add_period(due, s["period"], s["anchor_day"]); steps += 1
            conn.execute("UPDATE exp_subscriptions SET next_due=? WHERE id=?", (due.isoformat(), s["id"]))
            sync_calendar(conn, s["id"])
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()
    return created


def monthly_cost(amount_cents: int, period: str) -> int:
    """Coste mensual equivalente (céntimos, redondeo al más cercano)."""
    if period == "week":
        return round(amount_cents * 52 / 12)
    return round(amount_cents / PERIOD_MONTHS[period])


def summary(conn, month: str) -> dict:
    start, end = month_bounds(month)
    prev = shift_month(month, -1)
    p_start, p_end = month_bounds(prev)

    def totals(a, b):
        rows = conn.execute("""SELECT t.kind, c.name, c.fixed, SUM(t.amount_cents) total, COUNT(*) n FROM exp_transactions t
                               JOIN exp_categories c ON c.id=t.category_id WHERE t.date BETWEEN ? AND ? GROUP BY t.kind, c.id""", (a, b)).fetchall()
        inc = sum(r["total"] for r in rows if r["kind"] == "income")
        exp = sum(r["total"] for r in rows if r["kind"] == "expense")
        fixed = sum(r["total"] for r in rows if r["kind"] == "expense" and r["fixed"])
        cats = {r["name"]: r["total"] for r in rows if r["kind"] == "expense"}
        return inc, exp, fixed, cats, sum(r["n"] for r in rows)

    inc, exp, fixed, cats, n = totals(start, end)
    p_inc, p_exp, p_fixed, p_cats, _ = totals(p_start, p_end)
    by_cat = sorted(({"category": k, "total_cents": v, "previous_cents": p_cats.get(k, 0), "share": round(v * 100 / exp, 1) if exp else 0} for k, v in cats.items()),
                    key=lambda x: -x["total_cents"])
    for k, v in p_cats.items():
        if k not in cats:
            by_cat.append({"category": k, "total_cents": 0, "previous_cents": v, "share": 0})
    history = []
    for i in range(5, -1, -1):
        m = shift_month(month, -i)
        a, b = month_bounds(m)
        hi, he, _, _, _ = totals(a, b)
        history.append({"month": m, "income_cents": hi, "expense_cents": he})
    return {"month": month, "income_cents": inc, "expense_cents": exp, "balance_cents": inc - exp, "transactions": n,
            "fixed_cents": fixed, "variable_cents": exp - fixed,
            "previous": {"month": prev, "income_cents": p_inc, "expense_cents": p_exp, "fixed_cents": p_fixed, "variable_cents": p_exp - p_fixed},
            "by_category": by_cat, "history": history}


def renewals(conn, days: int, now: date | None = None) -> list[dict]:
    now = now or today()
    limit = now + timedelta(days=days)
    out = []
    for s in conn.execute("SELECT s.*, c.name AS category FROM exp_subscriptions s JOIN exp_categories c ON c.id=s.category_id WHERE s.active=1"):
        d = date.fromisoformat(s["next_due"])
        if d <= limit:
            out.append({"id": s["id"], "name": s["name"], "amount_cents": s["amount_cents"], "period": s["period"], "category": s["category"],
                        "due": d.isoformat(), "days_left": (d - now).days, "overdue": d < now})
    return sorted(out, key=lambda x: (x["due"], x["name"]))
