from __future__ import annotations

import json
import re
from datetime import date, datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from ..db import get_db

router = APIRouter(prefix="/api/calendar", tags=["calendar"])

USER_KINDS = ("event", "maintenance")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
DT_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$")


def _valid(value: str, all_day: bool) -> str:
    ok = DATE_RE.match(value) if all_day else DT_RE.match(value)
    if not ok:
        raise HTTPException(422, "fecha no válida (usa AAAA-MM-DD, o AAAA-MM-DDTHH:MM si no es de día completo)")
    try:
        datetime.fromisoformat(value)
    except ValueError:
        raise HTTPException(422, "fecha inexistente")
    return value


class EventIn(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    kind: str = "event"
    start: str
    end: str | None = None
    all_day: bool = False
    notes: str | None = Field(default=None, max_length=2000)


def _check(ev: EventIn) -> EventIn:
    ev.title = ev.title.strip()
    if not ev.title:
        raise HTTPException(422, "el título no puede estar vacío")
    if ev.kind not in USER_KINDS:
        raise HTTPException(422, f"tipo no válido (usa {' o '.join(USER_KINDS)})")
    ev.start = _valid(ev.start, ev.all_day)
    if ev.end:
        ev.end = _valid(ev.end, ev.all_day)
        if ev.end < ev.start:
            raise HTTPException(422, "el fin no puede ser anterior al inicio")
    else:
        ev.end = None
    return ev


def _out(r) -> dict:
    d = dict(r)
    d["all_day"] = bool(d["all_day"])
    d["editable"] = d["kind"] in USER_KINDS
    d.pop("ext_key", None)
    return d


@router.get("/events")
def list_events(start: str = Query(alias="from"), end: str = Query(alias="to"), conn=Depends(get_db, scope="function")):
    """Eventos que se solapan con [from, to] (fechas AAAA-MM-DD)."""
    for v in (start, end):
        if not DATE_RE.match(v):
            raise HTTPException(422, "from/to deben ser AAAA-MM-DD")
    if end < start:
        raise HTTPException(422, "to no puede ser anterior a from")
    rows = conn.execute(
        """SELECT * FROM calendar_events WHERE substr(start,1,10) <= ? AND substr(COALESCE("end", start),1,10) >= ?
           ORDER BY start, id LIMIT 1000""", (end, start)).fetchall()
    return {"events": [_out(r) for r in rows]}


@router.post("/events", status_code=201)
def create_event(ev: EventIn, conn=Depends(get_db, scope="function")):
    ev = _check(ev)
    cur = conn.execute('INSERT INTO calendar_events(title, kind, start, "end", all_day, notes) VALUES (?,?,?,?,?,?)',
                       (ev.title, ev.kind, ev.start, ev.end, int(ev.all_day), ev.notes))
    return _out(conn.execute("SELECT * FROM calendar_events WHERE id=?", (cur.lastrowid,)).fetchone())


def _get(conn, event_id: int):
    r = conn.execute("SELECT * FROM calendar_events WHERE id=?", (event_id,)).fetchone()
    if not r:
        raise HTTPException(404, "evento no encontrado")
    return r


@router.get("/events/{event_id}")
def get_event(event_id: int, conn=Depends(get_db, scope="function")):
    return _out(_get(conn, event_id))


@router.put("/events/{event_id}")
def update_event(event_id: int, ev: EventIn, conn=Depends(get_db, scope="function")):
    row = _get(conn, event_id)
    if row["kind"] not in USER_KINDS:
        raise HTTPException(409, "los eventos generados por el sistema (alertas, suscripciones) no se editan aquí")
    ev = _check(ev)
    conn.execute("""UPDATE calendar_events SET title=?, kind=?, start=?, "end"=?, all_day=?, notes=?,
                    updated_at=strftime('%Y-%m-%dT%H:%M:%SZ','now') WHERE id=?""",
                 (ev.title, ev.kind, ev.start, ev.end, int(ev.all_day), ev.notes, event_id))
    return _out(_get(conn, event_id))


@router.delete("/events/{event_id}", status_code=204)
def delete_event(event_id: int, conn=Depends(get_db, scope="function")):
    _get(conn, event_id)
    conn.execute("DELETE FROM calendar_events WHERE id=?", (event_id,))


@router.get("/alerts")
def list_alerts(status: str | None = None, limit: int = Query(50, ge=1, le=200), conn=Depends(get_db, scope="function")):
    if status not in (None, "firing", "resolved"):
        raise HTTPException(422, "status debe ser firing o resolved")
    q, args = "SELECT * FROM alerts", []
    if status:
        q += " WHERE status=?"; args.append(status)
    rows = conn.execute(q + " ORDER BY last_seen DESC, id DESC LIMIT ?", (*args, limit)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["labels"] = json.loads(d["labels"]); d["annotations"] = json.loads(d["annotations"])
        out.append(d)
    return {"alerts": out}


@router.delete("/alerts/{alert_id}", status_code=204)
def delete_alert(alert_id: int, conn=Depends(get_db, scope="function")):
    """Descarta una alerta registrada (y sus entradas de calendario e historial)."""
    row = conn.execute("SELECT fingerprint FROM alerts WHERE id=?", (alert_id,)).fetchone()
    if not row:
        raise HTTPException(404, "alerta no encontrada")
    fp = row["fingerprint"]
    esc = fp.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    conn.execute("DELETE FROM calendar_events WHERE kind='alert' AND ext_key LIKE ? ESCAPE '\\'", ("alert:" + esc + ":%",))
    conn.execute("DELETE FROM alert_log WHERE fingerprint=?", (fp,))
    conn.execute("DELETE FROM alerts WHERE id=?", (alert_id,))


@router.get("/mail-log")
def mail_log(limit: int = Query(20, ge=1, le=100), conn=Depends(get_db, scope="function")):
    rows = conn.execute("SELECT id, created_at, recipients, subject, status, error FROM mail_log ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return {"mails": [dict(r) for r in rows]}
