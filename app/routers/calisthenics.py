from __future__ import annotations

import re
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from ..db import get_db
from ..services import calisthenics as svc
from ..services.cali_data import MOVEMENTS, TRACKS, WEEK_PLAN, DAY_NAMES

router = APIRouter(prefix="/api/calisthenics", tags=["calisthenics"])
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class SetIn(BaseModel):
    movement: str
    reps: int | None = Field(default=None, ge=1, le=500)
    seconds: int | None = Field(default=None, ge=1, le=3600)
    weight_kg: float = Field(default=0, ge=0, le=300)


class SessionIn(BaseModel):
    date: str
    kind: str = "workout"
    focus: str | None = None
    bodyweight_kg: float | None = Field(default=None, ge=20, le=400)
    notes: str | None = Field(default=None, max_length=1000)
    sets: list[SetIn] = Field(min_length=1, max_length=200)


def _validate(s: SessionIn) -> SessionIn:
    if not DATE_RE.match(s.date):
        raise HTTPException(422, "fecha no válida (AAAA-MM-DD)")
    try:
        date.fromisoformat(s.date)
    except ValueError:
        raise HTTPException(422, "fecha inexistente")
    if s.kind not in ("assessment", "workout"):
        raise HTTPException(422, "kind debe ser assessment o workout")
    if s.focus is not None and s.focus not in (*svc.FOCI,):
        raise HTTPException(422, "foco no válido")
    for st in s.sets:
        m = MOVEMENTS.get(st.movement)
        if not m:
            raise HTTPException(422, f"movimiento desconocido: {st.movement}")
        field = "reps" if m["metric"] == "reps" else "seconds"
        other = "seconds" if field == "reps" else "reps"
        if getattr(st, field) is None or getattr(st, other) is not None:
            raise HTTPException(422, f"«{m['name']}» se registra en {'repeticiones' if field == 'reps' else 'segundos'} ({field})")
    return s


@router.get("/catalog")
def catalog():
    return {"tracks": [{"id": t["id"], "name": t["name"], "focus": t["focus"], "levels": t["levels"]} for t in TRACKS],
            "week": [{"day": d, "name": DAY_NAMES[d], "focus": f} for d, f in WEEK_PLAN.items()]}


@router.get("/map")
def progression(conn=Depends(get_db, scope="function")):
    return {"tracks": svc.progression_map(conn)}


@router.get("/routine")
def routine(focus: str | None = None, day: int | None = Query(default=None), minutes: int = 45, conn=Depends(get_db, scope="function")):
    try:
        return svc.make_routine(conn, focus=focus, day=day, minutes=minutes)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@router.post("/sessions", status_code=201)
def create_session(body: SessionIn, conn=Depends(get_db, scope="function")):
    s = _validate(body)
    cur = conn.execute("INSERT INTO cali_sessions(date, kind, focus, bodyweight_kg, notes) VALUES (?,?,?,?,?)",
                       (s.date, s.kind, s.focus, s.bodyweight_kg, (s.notes or None)))
    sid = cur.lastrowid
    counters: dict[str, int] = {}
    for st in s.sets:
        counters[st.movement] = counters.get(st.movement, 0) + 1
        conn.execute("INSERT INTO cali_sets(session_id, movement, set_no, reps, seconds, added_g) VALUES (?,?,?,?,?,?)",
                     (sid, st.movement, counters[st.movement], st.reps, st.seconds, round(st.weight_kg * 1000)))
    return _session(conn, sid)


def _session(conn, sid: int) -> dict:
    s = conn.execute("SELECT * FROM cali_sessions WHERE id=?", (sid,)).fetchone()
    if not s:
        raise HTTPException(404, "sesión no encontrada")
    sets = conn.execute("SELECT movement, set_no, reps, seconds, added_g FROM cali_sets WHERE session_id=? ORDER BY id", (sid,)).fetchall()
    d = dict(s)
    d["sets"] = [{"movement": r["movement"], "name": MOVEMENTS[r["movement"]]["name"] if r["movement"] in MOVEMENTS else r["movement"],
                  "set_no": r["set_no"], "reps": r["reps"], "seconds": r["seconds"], "weight_kg": r["added_g"] / 1000} for r in sets]
    return d


@router.get("/sessions")
def list_sessions(limit: int = Query(30, ge=1, le=200), kind: str | None = None, conn=Depends(get_db, scope="function")):
    if kind not in (None, "assessment", "workout"):
        raise HTTPException(422, "kind no válido")
    q, args = "SELECT id FROM cali_sessions", []
    if kind:
        q += " WHERE kind=?"; args.append(kind)
    ids = [r["id"] for r in conn.execute(q + " ORDER BY date DESC, id DESC LIMIT ?", (*args, limit))]
    return {"sessions": [_session(conn, i) for i in ids]}


@router.get("/sessions/{session_id}")
def get_session(session_id: int, conn=Depends(get_db, scope="function")):
    return _session(conn, session_id)


@router.delete("/sessions/{session_id}", status_code=204)
def delete_session(session_id: int, conn=Depends(get_db, scope="function")):
    _session(conn, session_id)
    conn.execute("DELETE FROM cali_sets WHERE session_id=?", (session_id,))
    conn.execute("DELETE FROM cali_sessions WHERE id=?", (session_id,))


@router.get("/progress/{movement}")
def progress(movement: str, conn=Depends(get_db, scope="function")):
    """Serie por fecha de un movimiento: mejor marca, volumen total y lastre máximo."""
    m = MOVEMENTS.get(movement)
    if not m:
        raise HTTPException(404, "movimiento desconocido")
    col = "reps" if m["metric"] == "reps" else "seconds"
    rows = conn.execute(f"""SELECT s.date, MAX(t.{col}) best, SUM(t.{col}) volume, MAX(t.added_g) max_g, COUNT(*) sets
                            FROM cali_sets t JOIN cali_sessions s ON s.id=t.session_id WHERE t.movement=? GROUP BY s.date ORDER BY s.date""", (movement,)).fetchall()
    pr = max((r["best"] for r in rows), default=None)
    return {"movement": movement, "name": m["name"], "metric": m["metric"], "target": m["target"], "personal_record": pr,
            "points": [{"date": r["date"], "best": r["best"], "volume": r["volume"], "max_weight_kg": r["max_g"] / 1000, "sets": r["sets"]} for r in rows]}


@router.get("/records")
def records(conn=Depends(get_db, scope="function")):
    rec = svc.best_records(conn)
    return {"records": [{"movement": k, "name": MOVEMENTS[k]["name"], "metric": MOVEMENTS[k]["metric"], "best": v["best"], "added_kg": v["added_kg"]} for k, v in rec.items()]}
