"""Avisos push por ntfy (iPhone) con horas de silencio, excepción de partido, deduplicación y resumen al acabar el silencio.

Reglas (SPEC §7.a):
- Silencio configurable (por defecto 23:00–07:30 Europe/Madrid): lo que llegue entonces se retiene y sale en UN resumen al acabar.
- Avisos de partido (kind="match": alineación, gol, final): solo existen con el «modo partido» activado; con él activado suenan
  también en silencio si «los avisos de partido ignoran el silencio» está activo (por defecto sí). Sin modo partido se suprimen.
- kind="urgent" (p. ej. fallo del propio canal) suena siempre.
- Sin NTFY_URL/NTFY_TOKEN: dry-run (se registra, no se envía). Nunca lanza: devuelve el estado."""
from __future__ import annotations

import json
import re
import urllib.request
from datetime import datetime, timedelta, timezone

from .. import db
from ..config import get_settings
from . import appsettings, scheduler

TOPIC_RE = re.compile(r"^hub-[a-z0-9-]{1,40}$")
TOPICS = {
    "hub-test": "Pruebas del canal de avisos",
    "hub-sistema": "Estado del Hub y resúmenes",
    "hub-meteo": "Lluvia, nieve, powder, aludes y carreteras",
    "hub-fcb": "FC Barcelona: partido, alineación y goles",
    "hub-radar": "Ayudas, oposiciones y formación",
    "hub-eventos": "Eventos tech en Barcelona",
    "hub-bandeja": "Bandeja móvil ↔ PC",
}
KINDS = ("normal", "match", "urgent")
DEDUPE_HOURS = 24


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _iso(d: datetime) -> str:
    return d.strftime("%Y-%m-%dT%H:%M:%SZ")


def configured() -> bool:
    s = get_settings()
    return bool(s.ntfy_url and s.ntfy_token)


def _minutes(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def in_quiet(conn, at: datetime | None = None) -> bool:
    if not appsettings.get_bool(conn, "quiet_enabled"):
        return False
    at = at or scheduler.now()
    cur = at.hour * 60 + at.minute
    a, b = _minutes(appsettings.get(conn, "quiet_start")), _minutes(appsettings.get(conn, "quiet_end"))
    if a == b:
        return False
    return (a <= cur < b) if a < b else (cur >= a or cur < b)


def _post(topic: str, title: str, message: str, priority: int, click: str | None, tags: list[str] | None) -> None:
    s = get_settings()
    body = {"topic": topic, "title": title[:120], "message": message[:3800], "priority": max(1, min(5, priority))}
    if click:
        body["click"] = click
    if tags:
        body["tags"] = tags
    req = urllib.request.Request(s.ntfy_url, data=json.dumps(body).encode("utf-8"), method="POST",
                                 headers={"Authorization": f"Bearer {s.ntfy_token}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=10) as r:
        if r.status >= 300:
            raise RuntimeError(f"ntfy respondió {r.status}")


def _log(conn, topic, kind, title, message, priority, click, key, status, error=None) -> int:
    return conn.execute("INSERT INTO notify_log(created_at, topic, kind, title, message, priority, click, dedupe_key, status, error) VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (_iso(_now_utc()), topic, kind, title, message, priority, click, key, status, error)).lastrowid


def _deliver(conn, topic, kind, title, message, priority, click, key, tags) -> dict:
    if not configured():
        _log(conn, topic, kind, title, message, priority, click, key, "dry-run")
        return {"status": "dry-run", "error": None}
    try:
        _post(topic, title, message, priority, click, tags)
    except Exception as exc:
        err = f"{type(exc).__name__}: {exc}"[:300]
        _log(conn, topic, kind, title, message, priority, click, key, "error", err)
        return {"status": "error", "error": err}
    _log(conn, topic, kind, title, message, priority, click, key, "sent")
    return {"status": "sent", "error": None}


def send(conn, topic: str, title: str, message: str, *, priority: int = 3, kind: str = "normal", click: str | None = None,
         tags: list[str] | None = None, key: str | None = None, at: datetime | None = None) -> dict:
    """Envía (o retiene/suprime/simula) un aviso. `key` evita repetirlo en 24 h. Devuelve {status, error}."""
    if not TOPIC_RE.match(topic):
        raise ValueError("topic no válido (hub-<nombre>)")
    if kind not in KINDS:
        raise ValueError("kind no válido")
    if key:
        since = _iso(_now_utc() - timedelta(hours=DEDUPE_HOURS))
        if conn.execute("SELECT 1 FROM notify_log WHERE dedupe_key=? AND created_at>=? AND status IN ('sent','dry-run','held','digested') LIMIT 1", (key, since)).fetchone():
            return {"status": "duplicate", "error": None}
    if kind == "match" and not appsettings.get_bool(conn, "match_mode"):
        _log(conn, topic, kind, title, message, priority, click, key, "suppressed", "modo partido desactivado")
        return {"status": "suppressed", "error": None}
    quiet = in_quiet(conn, at)
    bypass = kind == "urgent" or (kind == "match" and appsettings.get_bool(conn, "match_ignores_quiet"))
    if quiet and not bypass:
        _log(conn, topic, kind, title, message, priority, click, key, "held")
        return {"status": "held", "error": None}
    return _deliver(conn, topic, kind, title, message, priority, click, key, tags)


def flush_held(conn, at: datetime | None = None) -> dict:
    """Acabado el silencio, entrega los retenidos en un único resumen (y los marca como 'digested')."""
    if in_quiet(conn, at):
        return {"digested": 0}
    rows = conn.execute("SELECT id, topic, title, message FROM notify_log WHERE status='held' ORDER BY id").fetchall()
    if not rows:
        return {"digested": 0}
    lines = [f"• {r['title']}: {r['message']}"[:200] for r in rows[:12]]
    if len(rows) > 12:
        lines.append(f"… y {len(rows) - 12} más (historial en Ajustes)")
    res = _deliver(conn, "hub-sistema", "normal", f"Resumen del silencio ({len(rows)} avisos)", "\n".join(lines), 3, None, None, ["zzz"])
    if res["status"] in ("sent", "dry-run"):
        conn.execute(f"UPDATE notify_log SET status='digested' WHERE id IN ({','.join('?' * len(rows))})", [r["id"] for r in rows])
    return {"digested": len(rows), **res}


def _job_flush() -> str:
    conn = db.connect()
    try:
        r = flush_held(conn)
    finally:
        conn.close()
    return f"{r['digested']} avisos retenidos entregados" if r["digested"] else "nada que entregar"


def _job_prune() -> str:
    conn = db.connect()
    try:
        cur = conn.execute("DELETE FROM notify_log WHERE created_at < ?", (_iso(_now_utc() - timedelta(days=60)),))
        return f"{cur.rowcount} avisos antiguos borrados"
    finally:
        conn.close()


def register_jobs() -> None:
    scheduler.register("avisos_resumen", "Entrega del resumen tras el silencio", _job_flush, every=300, group="avisos")
    scheduler.register("avisos_limpieza", "Limpieza del historial de avisos (60 días)", _job_prune, at="04:10", grace=600, group="avisos")
