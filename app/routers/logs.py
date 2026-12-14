"""Ops Hub · Log-Lens. Lee ficheros de log concretos (LOG_SOURCES, montados en solo lectura) y entradas recibidas por API con token.
Solo lectura: no ejecuta comandos ni acepta rutas del cliente (el cliente solo elige un nombre de fuente configurado)."""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from ..config import get_settings
from ..db import get_db
from ..security import require_token
from ..services import logparse

router = APIRouter(prefix="/api/ops/logs", tags=["logs"])
API_SOURCE = "api"
MAX_INGEST = 500
KEEP_ROWS = 100_000


def _sources() -> dict:
    return get_settings().log_sources


@router.get("/sources")
def sources(conn=Depends(get_db, scope="function")):
    out = []
    for name, path in _sources().items():
        try:
            st = path.stat()
            out.append({"name": name, "kind": "file", "exists": True, "size": st.st_size, "modified": datetime.fromtimestamp(st.st_mtime, ZoneInfo(get_settings().tz)).strftime("%Y-%m-%dT%H:%M:%S")})
        except OSError:
            out.append({"name": name, "kind": "file", "exists": False, "size": 0, "modified": None})
    n = conn.execute("SELECT COUNT(*) c FROM ops_logs").fetchone()["c"]
    out.append({"name": API_SOURCE, "kind": "api", "exists": True, "size": n, "modified": None})
    return {"sources": out}


def _levels(value: str | None) -> list[str] | None:
    if not value:
        return None
    lv = []
    for x in value.split(","):
        n = logparse.normalize_level(x)
        if x.strip() and n is None:
            raise HTTPException(422, f"nivel no válido: {x.strip()!r} (ERROR, WARN, INFO)")
        if n and n not in lv:
            lv.append(n)
    return lv or None


@router.get("")
def read_logs(source: str, level: str | None = Query(default=None, max_length=40), service: str | None = Query(default=None, max_length=60),
              q: str | None = Query(default=None, max_length=100), since: str | None = Query(default=None, alias="from", max_length=20), until: str | None = Query(default=None, alias="to", max_length=20),
              limit: int = Query(100, ge=1, le=500), cursor: int | None = Query(default=None, ge=0), conn=Depends(get_db, scope="function")):
    try:
        flt = logparse.Filter(_levels(level), service or None, q or None, logparse.norm_bound(since, False), logparse.norm_bound(until, True))
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    if source == API_SOURCE:
        return _read_api(conn, flt, limit, cursor)
    path = _sources().get(source)
    if path is None:
        raise HTTPException(404, "fuente de logs desconocida")
    try:
        res = logparse.scan_file(path, flt, limit, cursor)
    except OSError:
        raise HTTPException(404, "el fichero de log no está disponible")
    res["source"] = source
    return res


def _read_api(conn, flt, limit: int, cursor: int | None) -> dict:
    sql, args = "SELECT id, ts, level, service, message FROM ops_logs WHERE 1=1", []
    if cursor is not None:
        sql += " AND id < ?"; args.append(cursor)
    if flt.levels:
        sql += f" AND level IN ({','.join('?' * len(flt.levels))})"; args += sorted(flt.levels)
    if flt.service:
        sql += " AND lower(service)=?"; args.append(flt.service)
    if flt.q:
        like = "%" + flt.q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        sql += " AND (lower(message) LIKE ? ESCAPE '\\' OR lower(service) LIKE ? ESCAPE '\\')"; args += [like, like]
    if flt.since:
        sql += " AND ts >= ?"; args.append(flt.since)
    if flt.until:
        sql += " AND ts <= ?"; args.append(flt.until)
    rows = conn.execute(sql + " ORDER BY id DESC LIMIT ?", (*args, limit + 1)).fetchall()
    more = len(rows) > limit
    rows = rows[:limit]
    entries = [{"ts": r["ts"], "level": r["level"], "service": r["service"], "message": r["message"], "offset": r["id"]} for r in rows]
    return {"source": API_SOURCE, "entries": entries, "next_cursor": rows[-1]["id"] if more and rows else None, "scanned_bytes": 0, "truncated": False, "size": 0}


class IngestEntry(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    level: str = "INFO"
    service: str = Field(default="", max_length=60)
    ts: str | None = Field(default=None, max_length=40)


class IngestIn(BaseModel):
    entries: list[IngestEntry] = Field(min_length=1, max_length=MAX_INGEST)


@router.post("/ingest", status_code=201)
async def ingest(request: Request, body: IngestIn, conn=Depends(get_db, scope="function")):
    require_token(request, get_settings().log_token, header="x-log-token")
    now = datetime.now(ZoneInfo(get_settings().tz)).strftime("%Y-%m-%dT%H:%M:%S")
    rows = []
    for e in body.entries:
        level = logparse.normalize_level(e.level)
        if level is None:
            raise HTTPException(422, f"nivel no válido: {e.level!r} (ERROR, WARN, INFO)")
        ts = now
        if e.ts:
            m = logparse._ISO.match(e.ts)
            if not m:
                raise HTTPException(422, f"ts no válido: {e.ts!r} (ISO 8601)")
            ts = logparse._iso_local(m.group(1), m.group(2), m.group(3))
        rows.append((ts, level, e.service.strip(), e.message))
    conn.executemany("INSERT INTO ops_logs(ts, level, service, message) VALUES (?,?,?,?)", rows)
    conn.execute("DELETE FROM ops_logs WHERE id <= (SELECT MAX(id) FROM ops_logs) - ?", (KEEP_ROWS,))
    return {"accepted": len(rows)}
