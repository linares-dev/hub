from __future__ import annotations

import re
import sqlite3
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, StrictBool, StrictInt

from ..db import get_db
from ..services import expenses_svc as svc

router = APIRouter(prefix="/api/expenses", tags=["expenses"])
MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
MAX_CENTS = 1_000_000_000          # 10 M€: tope para evitar basura y desbordes en el cliente
Cents = StrictInt


DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _date(value: str) -> str:
    if not DATE_RE.match(value):
        raise HTTPException(422, "fecha no válida (AAAA-MM-DD)")
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        raise HTTPException(422, "fecha inexistente")


def _month(value: str | None) -> str:
    if value is None:
        return svc.today().strftime("%Y-%m")
    if not MONTH_RE.match(value):
        raise HTTPException(422, "mes no válido (AAAA-MM)")
    return value


# ------------------------------------------------------------------ categorías
class CategoryIn(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    kind: str
    fixed: StrictBool = False


def _cat(conn, cid: int):
    r = conn.execute("SELECT * FROM exp_categories WHERE id=?", (cid,)).fetchone()
    if not r:
        raise HTTPException(404, "categoría no encontrada")
    return r


def _cat_out(r) -> dict:
    return {"id": r["id"], "name": r["name"], "kind": r["kind"], "fixed": bool(r["fixed"])}


@router.get("/categories")
def list_categories(conn=Depends(get_db, scope="function")):
    return {"categories": [_cat_out(r) for r in conn.execute("SELECT * FROM exp_categories ORDER BY kind DESC, fixed DESC, name COLLATE NOCASE")]}


def _check_cat(c: CategoryIn) -> CategoryIn:
    c.name = c.name.strip()
    if not c.name:
        raise HTTPException(422, "el nombre no puede estar vacío")
    if c.kind not in ("income", "expense"):
        raise HTTPException(422, "kind debe ser income o expense")
    if c.kind == "income" and c.fixed:
        raise HTTPException(422, "«fijo» solo aplica a gastos")
    return c


@router.post("/categories", status_code=201)
def create_category(c: CategoryIn, conn=Depends(get_db, scope="function")):
    c = _check_cat(c)
    try:
        cur = conn.execute("INSERT INTO exp_categories(name, kind, fixed) VALUES (?,?,?)", (c.name, c.kind, int(c.fixed)))
    except sqlite3.IntegrityError:
        raise HTTPException(409, "ya existe una categoría con ese nombre")
    return _cat_out(_cat(conn, cur.lastrowid))


@router.put("/categories/{cid}")
def update_category(cid: int, c: CategoryIn, conn=Depends(get_db, scope="function")):
    old = _cat(conn, cid)
    c = _check_cat(c)
    if c.kind != old["kind"] and conn.execute("SELECT 1 FROM exp_transactions WHERE category_id=? UNION SELECT 1 FROM exp_subscriptions WHERE category_id=?", (cid, cid)).fetchone():
        raise HTTPException(409, "no se puede cambiar el tipo de una categoría que ya tiene movimientos")
    try:
        conn.execute("UPDATE exp_categories SET name=?, kind=?, fixed=? WHERE id=?", (c.name, c.kind, int(c.fixed), cid))
    except sqlite3.IntegrityError:
        raise HTTPException(409, "ya existe una categoría con ese nombre")
    return _cat_out(_cat(conn, cid))


@router.delete("/categories/{cid}", status_code=204)
def delete_category(cid: int, conn=Depends(get_db, scope="function")):
    _cat(conn, cid)
    if conn.execute("SELECT 1 FROM exp_transactions WHERE category_id=? UNION SELECT 1 FROM exp_subscriptions WHERE category_id=?", (cid, cid)).fetchone():
        raise HTTPException(409, "la categoría tiene movimientos o suscripciones; muévelos antes de borrarla")
    conn.execute("DELETE FROM exp_categories WHERE id=?", (cid,))


# ------------------------------------------------------------------ movimientos
class TxIn(BaseModel):
    date: str
    amount_cents: Cents = Field(ge=1, le=MAX_CENTS)
    kind: str
    category_id: StrictInt
    description: str | None = Field(default=None, max_length=200)


def _check_tx(t: TxIn, conn) -> TxIn:
    t.date = _date(t.date)
    if t.kind not in ("income", "expense"):
        raise HTTPException(422, "kind debe ser income o expense")
    if _cat(conn, t.category_id)["kind"] != t.kind:
        raise HTTPException(422, "la categoría no corresponde al tipo de movimiento")
    t.description = (t.description or "").strip() or None
    return t


def _tx_out(r) -> dict:
    return {k: r[k] for k in ("id", "date", "amount_cents", "kind", "category_id", "category", "description", "subscription_id")}


TX_SQL = "SELECT t.*, c.name AS category FROM exp_transactions t JOIN exp_categories c ON c.id=t.category_id"


@router.get("/transactions")
def list_transactions(month: str | None = None, kind: str | None = None, category_id: int | None = None, limit: int = Query(300, ge=1, le=1000), conn=Depends(get_db, scope="function")):
    q, args = TX_SQL + " WHERE 1=1", []
    if month:
        a, b = svc.month_bounds(_month(month)); q += " AND t.date BETWEEN ? AND ?"; args += [a, b]
    if kind:
        if kind not in ("income", "expense"):
            raise HTTPException(422, "kind no válido")
        q += " AND t.kind=?"; args.append(kind)
    if category_id is not None:
        q += " AND t.category_id=?"; args.append(category_id)
    rows = conn.execute(q + " ORDER BY t.date DESC, t.id DESC LIMIT ?", (*args, limit)).fetchall()
    return {"transactions": [_tx_out(r) for r in rows]}


@router.post("/transactions", status_code=201)
def create_transaction(t: TxIn, conn=Depends(get_db, scope="function")):
    t = _check_tx(t, conn)
    cur = conn.execute("INSERT INTO exp_transactions(date, amount_cents, kind, category_id, description) VALUES (?,?,?,?,?)",
                       (t.date, t.amount_cents, t.kind, t.category_id, t.description))
    return _tx_out(conn.execute(TX_SQL + " WHERE t.id=?", (cur.lastrowid,)).fetchone())


def _tx(conn, tid: int):
    r = conn.execute(TX_SQL + " WHERE t.id=?", (tid,)).fetchone()
    if not r:
        raise HTTPException(404, "movimiento no encontrado")
    return r


@router.put("/transactions/{tid}")
def update_transaction(tid: int, t: TxIn, conn=Depends(get_db, scope="function")):
    _tx(conn, tid)
    t = _check_tx(t, conn)
    try:
        conn.execute("UPDATE exp_transactions SET date=?, amount_cents=?, kind=?, category_id=?, description=? WHERE id=?",
                     (t.date, t.amount_cents, t.kind, t.category_id, t.description, tid))
    except sqlite3.IntegrityError:
        raise HTTPException(409, "ya existe el cargo de esa suscripción en esa fecha")
    return _tx_out(_tx(conn, tid))


@router.delete("/transactions/{tid}", status_code=204)
def delete_transaction(tid: int, conn=Depends(get_db, scope="function")):
    _tx(conn, tid)
    conn.execute("DELETE FROM exp_transactions WHERE id=?", (tid,))


# ------------------------------------------------------------------ suscripciones
class SubIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    amount_cents: Cents = Field(ge=1, le=MAX_CENTS)
    category_id: StrictInt
    period: str
    next_due: str
    active: StrictBool = True
    auto_post: StrictBool = True
    in_calendar: StrictBool = False
    notes: str | None = Field(default=None, max_length=500)


def _check_sub(s: SubIn, conn) -> SubIn:
    s.name = s.name.strip()
    if not s.name:
        raise HTTPException(422, "el nombre no puede estar vacío")
    if s.period not in svc.PERIOD_LABEL:
        raise HTTPException(422, "periodo no válido (week, month, quarter, year)")
    s.next_due = _date(s.next_due)
    if _cat(conn, s.category_id)["kind"] != "expense":
        raise HTTPException(422, "las suscripciones van en una categoría de gasto")
    return s


def _sub_out(r) -> dict:
    return {"id": r["id"], "name": r["name"], "amount_cents": r["amount_cents"], "category_id": r["category_id"], "category": r["category"], "period": r["period"],
            "period_label": svc.PERIOD_LABEL[r["period"]], "next_due": r["next_due"], "active": bool(r["active"]), "auto_post": bool(r["auto_post"]),
            "in_calendar": bool(r["in_calendar"]), "notes": r["notes"], "monthly_cents": svc.monthly_cost(r["amount_cents"], r["period"])}


SUB_SQL = "SELECT s.*, c.name AS category FROM exp_subscriptions s JOIN exp_categories c ON c.id=s.category_id"


def _sub(conn, sid: int):
    r = conn.execute(SUB_SQL + " WHERE s.id=?", (sid,)).fetchone()
    if not r:
        raise HTTPException(404, "suscripción no encontrada")
    return r


@router.get("/subscriptions")
def list_subscriptions(conn=Depends(get_db, scope="function")):
    rows = conn.execute(SUB_SQL + " ORDER BY s.active DESC, s.next_due, s.name").fetchall()
    subs = [_sub_out(r) for r in rows]
    return {"subscriptions": subs, "monthly_total_cents": sum(s["monthly_cents"] for s in subs if s["active"])}


@router.post("/subscriptions", status_code=201)
def create_subscription(s: SubIn, conn=Depends(get_db, scope="function")):
    s = _check_sub(s, conn)
    cur = conn.execute("""INSERT INTO exp_subscriptions(name, amount_cents, category_id, period, next_due, anchor_day, active, auto_post, in_calendar, notes)
                          VALUES (?,?,?,?,?,?,?,?,?,?)""", (s.name, s.amount_cents, s.category_id, s.period, s.next_due, int(s.next_due[8:10]), int(s.active), int(s.auto_post), int(s.in_calendar), s.notes))
    svc.sync_calendar(conn, cur.lastrowid)
    return _sub_out(_sub(conn, cur.lastrowid))


@router.put("/subscriptions/{sid}")
def update_subscription(sid: int, s: SubIn, conn=Depends(get_db, scope="function")):
    _sub(conn, sid)
    s = _check_sub(s, conn)
    conn.execute("""UPDATE exp_subscriptions SET name=?, amount_cents=?, category_id=?, period=?, next_due=?, anchor_day=?, active=?, auto_post=?, in_calendar=?, notes=? WHERE id=?""",
                 (s.name, s.amount_cents, s.category_id, s.period, s.next_due, int(s.next_due[8:10]), int(s.active), int(s.auto_post), int(s.in_calendar), s.notes, sid))
    svc.sync_calendar(conn, sid)
    return _sub_out(_sub(conn, sid))


@router.delete("/subscriptions/{sid}", status_code=204)
def delete_subscription(sid: int, conn=Depends(get_db, scope="function")):
    _sub(conn, sid)
    conn.execute("DELETE FROM calendar_events WHERE kind='subscription' AND ext_key LIKE ?", (f"sub:{sid}:%",))
    conn.execute("DELETE FROM exp_subscriptions WHERE id=?", (sid,))


# ------------------------------------------------------------------ resumen y renovaciones
@router.get("/summary")
def summary(month: str | None = None, conn=Depends(get_db, scope="function")):
    return svc.summary(conn, _month(month))


@router.get("/renewals")
def renewals(days: int = Query(30, ge=1, le=365), conn=Depends(get_db, scope="function")):
    items = svc.renewals(conn, days)
    return {"days": days, "renewals": items, "total_cents": sum(i["amount_cents"] for i in items)}
