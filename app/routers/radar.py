"""Radar: plazas TIC públicas, ayudas y becas, y formación gratuita (solo accesible tras Authelia)."""
from __future__ import annotations

import json

from fastapi import APIRouter, Body, Depends, HTTPException, Query

from ..db import get_db
from ..services import netfetch, radar, scheduler

router = APIRouter(prefix="/api/radar", tags=["radar"])
KINDS = ("plazas", "ayudas", "formacion")


def _item(r) -> dict:
    d = dict(r)
    for k in ("reasons", "flags", "extra"):
        d[k] = json.loads(d[k])
    return d


@router.get("/items")
def items(kind: str | None = Query(None), status: str = Query("match"), state: str | None = Query(None), q: str | None = Query(None, max_length=80),
          limit: int = Query(100, ge=1, le=300), conn=Depends(get_db, scope="function")):
    if kind is not None and kind not in KINDS:
        raise HTTPException(422, "kind inválido")
    if status not in ("match", "discarded", "all"):
        raise HTTPException(422, "status inválido")
    if state is not None and state not in ("new", "seen", "dismissed", "active"):
        raise HTTPException(422, "state inválido")
    where, args = [], []
    if kind:
        where.append("kind=?"); args.append(kind)
    if status != "all":
        where.append("status=?"); args.append(status)
    if state == "active":
        where.append("state != 'dismissed'")
    elif state:
        where.append("state=?"); args.append(state)
    if q:
        where.append("(title LIKE ? OR org LIKE ?)"); args += [f"%{q}%", f"%{q}%"]
    sql = "SELECT * FROM radar_items" + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY (state='new') DESC, score DESC, first_seen DESC LIMIT ?"
    rows = [_item(r) for r in conn.execute(sql, args + [limit])]
    counts = {r["kind"]: r["n"] for r in conn.execute("SELECT kind, COUNT(*) n FROM radar_items WHERE status='match' AND state!='dismissed' GROUP BY kind")}
    new = conn.execute("SELECT COUNT(*) FROM radar_items WHERE status='match' AND state='new'").fetchone()[0]
    return {"items": rows, "counts": {k: counts.get(k, 0) for k in KINDS}, "new": new}


@router.put("/items/{item_id}/state")
def set_state(item_id: int, body: dict = Body(...), conn=Depends(get_db, scope="function")):
    st = body.get("state")
    if st not in ("new", "seen", "dismissed"):
        raise HTTPException(422, "state debe ser new, seen o dismissed")
    cur = conn.execute("UPDATE radar_items SET state=? WHERE id=?", (st, item_id))
    if not cur.rowcount:
        raise HTTPException(404, "elemento no encontrado")
    return {"ok": True}


@router.post("/items/seen-all")
def seen_all(conn=Depends(get_db, scope="function")):
    return {"updated": conn.execute("UPDATE radar_items SET state='seen' WHERE state='new' AND status='match'").rowcount}


@router.get("/profile")
def profile(conn=Depends(get_db, scope="function")):
    return {"profile": radar.get_profile(conn), "enums": radar.PROFILE_ENUMS, "groups": radar.GROUPS,
            "note": "Solo categorías. NIE, renta, importes, notas y discapacidad no se piden ni se guardan: los compruebas tú en cada convocatoria."}


@router.put("/profile")
def profile_put(body: dict = Body(...), conn=Depends(get_db, scope="function")):
    try:
        p = radar.put_profile(conn, body)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    return {"profile": p, "reevaluated": radar.reevaluate(conn)}


@router.get("/sources")
def sources(conn=Depends(get_db, scope="function")):
    out = []
    for key, (name, kinds, covers) in radar.SOURCES.items():
        last = conn.execute("SELECT * FROM radar_runs WHERE source=? ORDER BY id DESC LIMIT 1", (key,)).fetchone()
        ok = conn.execute("SELECT * FROM radar_runs WHERE source=? AND error IS NULL ORDER BY id DESC LIMIT 1", (key,)).fetchone()
        out.append({"id": key, "name": name, "kinds": kinds, "covers": covers, "last": dict(last) if last else None, "last_ok": ok["ran_at"] if ok else None,
                    "error": last["error"] if last and last["error"] else None})
    return {"sources": out, "not_available": [{"name": n, "why": w} for n, w in radar.NOT_AVAILABLE], "manual": [{"name": n, "url": u} for n, u in radar.MANUAL_LINKS]}


@router.post("/run/{source}")
def run(source: str):
    if source not in radar.SOURCES and source != "all":
        raise HTTPException(404, "fuente desconocida")
    names = [f"radar_{s}" for s in radar.SOURCES] if source == "all" else [f"radar_{source}"]
    for n in names:
        scheduler.run_async(n)
    return {"started": names}
