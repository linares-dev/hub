"""Eventos tech: CTFs, hackathons presenciales y actividades de Barcelona (solo accesible tras Authelia)."""
from __future__ import annotations

import json

from fastapi import APIRouter, Body, Depends, HTTPException, Query

from ..db import get_db
from ..services import eventos, scheduler

router = APIRouter(prefix="/api/eventos", tags=["eventos"])
KINDS = ("ctf", "hackathon", "actividad")


def _item(r) -> dict:
    d = dict(r)
    for k in ("reasons", "flags", "extra"):
        d[k] = json.loads(d[k])
    return d


@router.get("/items")
def items(kind: str | None = Query(None), status: str = Query("match"), state: str | None = Query(None), only_follow: bool = Query(False),
          limit: int = Query(150, ge=1, le=300), conn=Depends(get_db, scope="function")):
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
    if only_follow:
        where.append("follow=1")
    sql = "SELECT * FROM eventos_items" + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY (starts_at IS NULL), starts_at, score DESC LIMIT ?"
    rows = [_item(r) for r in conn.execute(sql, args + [limit])]
    counts = {r["kind"]: r["n"] for r in conn.execute("SELECT kind, COUNT(*) n FROM eventos_items WHERE status='match' AND state!='dismissed' GROUP BY kind")}
    new = conn.execute("SELECT COUNT(*) FROM eventos_items WHERE status='match' AND state='new'").fetchone()[0]
    return {"items": rows, "counts": {k: counts.get(k, 0) for k in KINDS}, "new": new}


@router.put("/items/{item_id}/state")
def set_state(item_id: int, body: dict = Body(...), conn=Depends(get_db, scope="function")):
    st = body.get("state")
    if st not in ("new", "seen", "dismissed"):
        raise HTTPException(422, "state debe ser new, seen o dismissed")
    if not conn.execute("UPDATE eventos_items SET state=? WHERE id=?", (st, item_id)).rowcount:
        raise HTTPException(404, "evento no encontrado")
    return {"ok": True}


@router.put("/items/{item_id}/follow")
def follow(item_id: int, body: dict = Body(...), conn=Depends(get_db, scope="function")):
    on = body.get("follow")
    if not isinstance(on, bool):
        raise HTTPException(422, "follow debe ser verdadero o falso")
    if not conn.execute("UPDATE eventos_items SET follow=?, reminded_at=NULL WHERE id=?", (1 if on else 0, item_id)).rowcount:
        raise HTTPException(404, "evento no encontrado")
    return {"ok": True}


@router.post("/items/seen-all")
def seen_all(conn=Depends(get_db, scope="function")):
    return {"updated": conn.execute("UPDATE eventos_items SET state='seen' WHERE state='new' AND status='match'").rowcount}


@router.get("/sources")
def sources(conn=Depends(get_db, scope="function")):
    out = []
    for key, (name, kinds, covers) in eventos.SOURCES.items():
        last = conn.execute("SELECT * FROM eventos_runs WHERE source=? ORDER BY id DESC LIMIT 1", (key,)).fetchone()
        ok = conn.execute("SELECT ran_at FROM eventos_runs WHERE source=? AND error IS NULL ORDER BY id DESC LIMIT 1", (key,)).fetchone()
        out.append({"id": key, "name": name, "kinds": kinds, "covers": covers, "last": dict(last) if last else None, "last_ok": ok["ran_at"] if ok else None,
                    "error": last["error"] if last and last["error"] else None})
    return {"sources": out, "not_available": [{"name": n, "why": w} for n, w in eventos.NOT_AVAILABLE], "manual": [{"name": n, "url": u} for n, u in eventos.MANUAL_LINKS]}


@router.post("/run/{source}")
def run(source: str):
    if source not in eventos.SOURCES and source != "all":
        raise HTTPException(404, "fuente desconocida")
    names = [f"eventos_{s}" for s in eventos.SOURCES] if source == "all" else [f"eventos_{source}"]
    for n in names:
        scheduler.run_async(n)
    return {"started": names}
