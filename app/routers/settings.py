"""Ajustes del Hub: avisos (silencio, modo partido), prueba del canal, historial de avisos y estado de las tareas programadas."""
from __future__ import annotations

from fastapi import APIRouter, Body, Depends, HTTPException, Query

from ..config import get_settings
from ..db import get_db
from ..services import appsettings, push, scheduler

router = APIRouter(prefix="/api", tags=["settings"])


@router.get("/settings")
def get_all(conn=Depends(get_db, scope="function")):
    s = get_settings()
    last = conn.execute("SELECT created_at, status FROM notify_log WHERE status IN ('sent','error') ORDER BY id DESC LIMIT 1").fetchone()
    return {"settings": appsettings.all_settings(conn),
            "ntfy": {"configured": push.configured(), "url": s.ntfy_url or None, "last": dict(last) if last else None, "quiet_now": push.in_quiet(conn)},
            "topics": push.TOPICS}


@router.put("/settings")
def put_settings(body: dict = Body(...), conn=Depends(get_db, scope="function")):
    if not body:
        raise HTTPException(422, "nada que guardar")
    try:
        for k, v in body.items():
            appsettings.put(conn, k, v)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    return {"settings": appsettings.all_settings(conn)}


@router.post("/notify/test")
def notify_test(body: dict = Body(...), conn=Depends(get_db, scope="function")):
    topic = str(body.get("topic", "hub-test"))
    if topic not in push.TOPICS:
        raise HTTPException(422, "topic desconocido")
    kind = "match" if body.get("kind") == "match" else "normal"
    res = push.send(conn, topic, "Hub: aviso de prueba", f"Prueba del canal {topic} ({scheduler.now().strftime('%H:%M:%S')}).", priority=3, kind=kind, tags=["bell"])
    return res


@router.get("/notify/log")
def notify_log(limit: int = Query(60, ge=1, le=300), conn=Depends(get_db, scope="function")):
    rows = conn.execute("SELECT id, created_at, topic, kind, title, message, priority, status, error FROM notify_log ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return {"log": [dict(r) for r in rows]}


@router.get("/jobs")
def jobs(conn=Depends(get_db, scope="function")):
    scheduler.sync_registry(conn)
    rows = [dict(r) for r in conn.execute("SELECT * FROM sched_jobs ORDER BY name")]
    for r in rows:
        j = scheduler.JOBS.get(r["name"])
        r["group"] = j.group if j else "sistema"
        r["registered"] = j is not None
        r["running"] = r["name"] in scheduler._running
    return {"jobs": rows}


@router.get("/jobs/{name}/runs")
def job_runs(name: str, conn=Depends(get_db, scope="function")):
    rows = conn.execute("SELECT started_at, ended_at, status, error, detail, trigger FROM sched_runs WHERE name=? ORDER BY id DESC LIMIT 30", (name,)).fetchall()
    return {"runs": [dict(r) for r in rows]}


@router.post("/jobs/{name}/run", status_code=202)
def job_run(name: str):
    if name not in scheduler.JOBS:
        raise HTTPException(404, "tarea desconocida")
    if not scheduler.run_async(name):
        raise HTTPException(409, "la tarea ya se está ejecutando")
    return {"started": name}


@router.put("/jobs/{name}")
def job_toggle(name: str, body: dict = Body(...), conn=Depends(get_db, scope="function")):
    if name not in scheduler.JOBS:
        raise HTTPException(404, "tarea desconocida")
    scheduler.sync_registry(conn)
    conn.execute("UPDATE sched_jobs SET enabled=? WHERE name=?", (1 if body.get("enabled") else 0, name))
    return {"name": name, "enabled": bool(body.get("enabled"))}
