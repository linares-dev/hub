"""Planificador de tareas del Hub: registro de tareas, ejecución en hilos y huella de cada ejecución en la BD (visible en /ops).

Cada tarea declara `every` (segundos) o `at` ("HH:MM" en la zona del Hub, una vez al día, con `grace` minutos de margen para
recuperar si el Hub estaba parado a esa hora). Una tarea que lanza una excepción queda en estado `error` con el mensaje y no
afecta a las demás. Nunca hay dos ejecuciones simultáneas de la misma tarea."""
from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable
from zoneinfo import ZoneInfo

from .. import db
from ..config import get_settings

log = logging.getLogger("hub.scheduler")
KEEP_RUNS = 30


@dataclass
class Job:
    name: str
    label: str
    func: Callable[[], "str | None"]
    every: int | None = None
    at: str | None = None
    grace: int = 120
    group: str = "sistema"

    @property
    def schedule(self) -> str:
        if self.every:
            e = self.every
            return f"cada {e // 3600} h" if e % 3600 == 0 else (f"cada {e // 60} min" if e % 60 == 0 else f"cada {e} s")
        return f"diaria a las {self.at}"


JOBS: dict[str, Job] = {}
_running: set[str] = set()
_lock = threading.Lock()
_pool: ThreadPoolExecutor | None = None
_thread: threading.Thread | None = None
_stop = threading.Event()


def tz() -> ZoneInfo:
    return ZoneInfo(get_settings().tz)


def now() -> datetime:
    """Hora local aware (sustituible en los tests)."""
    return datetime.now(tz())


def _iso(d: datetime) -> str:
    return d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse(s: str | None) -> datetime | None:
    if not s:
        return None
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).astimezone(tz())


def register(name: str, label: str, func, *, every: int | None = None, at: str | None = None, grace: int = 120, group: str = "sistema") -> Job:
    assert bool(every) != bool(at), "una tarea es periódica (every) o diaria (at)"
    job = Job(name, label, func, every, at, grace, group)
    JOBS[name] = job
    return job


def sync_registry(conn) -> None:
    """Refleja las tareas registradas en la tabla (conserva el estado y el interruptor de cada una)."""
    for j in JOBS.values():
        conn.execute("INSERT INTO sched_jobs(name, label, schedule) VALUES (?,?,?) "
                     "ON CONFLICT(name) DO UPDATE SET label=excluded.label, schedule=excluded.schedule", (j.name, j.label, j.schedule))


def is_due(job: Job, row, at_time: datetime) -> bool:
    if not row["enabled"] or job.name in _running:
        return False
    last = _parse(row["last_start"])
    if job.every:
        return last is None or (at_time - last).total_seconds() >= job.every
    hh, mm = (int(x) for x in job.at.split(":"))
    today = at_time.replace(hour=hh, minute=mm, second=0, microsecond=0)
    if at_time < today or at_time > today + timedelta(minutes=job.grace):
        return False
    return last is None or last < today


def run_job(name: str, trigger: str = "schedule") -> dict:
    """Ejecuta la tarea ahora (bloqueante) y registra el resultado. Devuelve {status, error, detail}."""
    job = JOBS[name]
    with _lock:
        if name in _running:
            return {"status": "skipped", "error": "ya se está ejecutando", "detail": None}
        _running.add(name)
    conn = db.connect()
    started = datetime.now(timezone.utc)
    t0 = time.monotonic()
    status, error, detail = "ok", None, None
    try:
        sync_registry(conn)
        conn.execute("UPDATE sched_jobs SET last_start=?, last_status='running' WHERE name=?", (_iso(started), name))
        run_id = conn.execute("INSERT INTO sched_runs(name, started_at, status, trigger) VALUES (?,?,?,?)", (name, _iso(started), "running", trigger)).lastrowid
        try:
            detail = job.func()
            detail = (str(detail)[:300] if detail else None)
        except Exception as exc:                       # una tarea que falla no tumba al planificador
            status, error = "error", f"{type(exc).__name__}: {exc}"[:400]
            log.warning("tarea %s fallida: %s", name, error)
        ended = datetime.now(timezone.utc)
        ms = int((time.monotonic() - t0) * 1000)
        conn.execute("UPDATE sched_runs SET ended_at=?, status=?, error=?, detail=? WHERE id=?", (_iso(ended), status, error, detail, run_id))
        conn.execute("UPDATE sched_jobs SET last_end=?, last_status=?, last_error=?, last_detail=?, last_duration_ms=?, runs=runs+1, errors=errors+?, "
                     "last_ok_at=CASE WHEN ?='ok' THEN ? ELSE last_ok_at END WHERE name=?",
                     (_iso(ended), status, error, detail, ms, 1 if status == "error" else 0, status, _iso(ended), name))
        conn.execute("DELETE FROM sched_runs WHERE name=? AND id NOT IN (SELECT id FROM sched_runs WHERE name=? ORDER BY id DESC LIMIT ?)", (name, name, KEEP_RUNS))
    finally:
        conn.close()
        with _lock:
            _running.discard(name)
    return {"status": status, "error": error, "detail": detail}


def tick(at_time: datetime | None = None) -> list[str]:
    """Lanza en el pool las tareas que toquen. Devuelve sus nombres."""
    at_time = at_time or now()
    conn = db.connect()
    try:
        sync_registry(conn)
        rows = {r["name"]: r for r in conn.execute("SELECT * FROM sched_jobs")}
    finally:
        conn.close()
    launched = []
    for name, job in JOBS.items():
        row = rows.get(name)
        if row and is_due(job, row, at_time):
            _submit(name, "schedule")
            launched.append(name)
    return launched


def _submit(name: str, trigger: str) -> None:
    global _pool
    if _pool is None:
        _pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="job")
    _pool.submit(run_job, name, trigger)


def run_async(name: str) -> bool:
    if name not in JOBS or name in _running:
        return False
    _submit(name, "manual")
    return True


def _loop() -> None:
    while not _stop.wait(20):
        try:
            tick()
        except Exception:                                 # pragma: no cover
            log.exception("tick del planificador")


def start() -> None:
    """Registra las tareas de los módulos, rescata las que se quedaron «running» por un reinicio y arranca el hilo."""
    global _thread
    from . import jobs_defs
    jobs_defs.register_all()
    conn = db.connect()
    try:
        sync_registry(conn)
        conn.execute("UPDATE sched_jobs SET last_status='error', last_error='interrumpida por un reinicio' WHERE last_status='running'")
        conn.execute("UPDATE sched_runs SET status='error', error='interrumpida por un reinicio', ended_at=? WHERE status='running'", (_iso(datetime.now(timezone.utc)),))
    finally:
        conn.close()
    _stop.clear()
    _running.clear()
    _thread = threading.Thread(target=_loop, name="scheduler", daemon=True)
    _thread.start()


def stop() -> None:
    global _pool
    _stop.set()
    if _pool is not None:
        _pool.shutdown(wait=False, cancel_futures=True)
        _pool = None
