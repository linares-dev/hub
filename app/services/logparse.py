"""Parseo y lectura paginada de logs. Solo lee ficheros concretos configurados en LOG_SOURCES; nunca ejecuta nada.

La lectura va de atrás hacia delante por bloques (lo más reciente primero) y nunca carga el fichero entero:
la memoria queda acotada por el bloque + la línea más larga + el tope de escaneo por petición."""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from ..config import get_settings

CHUNK = 64 * 1024
MAX_LINE = 4000
LEVELS = ("ERROR", "WARN", "INFO")
_LEVEL_MAP = {"CRITICAL": "ERROR", "CRIT": "ERROR", "FATAL": "ERROR", "EMERG": "ERROR", "ALERT": "ERROR", "ERROR": "ERROR", "ERR": "ERROR",
              "WARNING": "WARN", "WARN": "WARN", "NOTICE": "INFO", "INFO": "INFO", "DEBUG": "INFO", "TRACE": "INFO"}
_LEVEL_RE = re.compile(r"(?<![\w])(CRITICAL|CRIT|FATAL|EMERG|ALERT|ERROR|ERR|WARNING|WARN|NOTICE|INFO|DEBUG|TRACE)(?![\w])", re.I)
_KV_LEVEL = re.compile(r"\blevel=\"?(\w+)", re.I)
_ISO = re.compile(r"^(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2}:\d{2})(?:[.,]\d+)?\s*(Z|[+-]\d{2}:?\d{2})?\s*(.*)$", re.S)
_SYSLOG = re.compile(r"^([A-Z][a-z]{2})\s+(\d{1,2})\s+(\d{2}:\d{2}:\d{2})\s+\S+\s+(.*)$", re.S)
_SERVICE = re.compile(r"^(?:\[?(?:CRITICAL|CRIT|FATAL|ERROR|ERR|WARNING|WARN|NOTICE|INFO|DEBUG|TRACE)\]?[\s:-]+)?(?:\[([A-Za-z_][\w.@/-]{0,60})\]|([A-Za-z_][\w.@/-]{0,60})(?:\[\d+\])?:)\s")
_MONTHS = {m: i + 1 for i, m in enumerate("Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split())}


def _tz() -> ZoneInfo:
    return ZoneInfo(get_settings().tz)


def normalize_level(value) -> str | None:
    if value is None:
        return None
    return _LEVEL_MAP.get(str(value).strip().upper())


def _detect_level(text: str) -> str:
    m = _KV_LEVEL.search(text[:200])
    if m and normalize_level(m.group(1)):
        return normalize_level(m.group(1))
    for m in _LEVEL_RE.finditer(text[:100]):
        return _LEVEL_MAP[m.group(1).upper()]
    return "INFO"


def _iso_local(date_s: str, time_s: str, tz_s: str | None) -> str:
    """Fecha ISO → hora local configurada (si trae zona horaria se convierte; si no, se deja tal cual)."""
    if tz_s:
        off = "+00:00" if tz_s == "Z" else (tz_s if ":" in tz_s else tz_s[:3] + ":" + tz_s[3:])
        try:
            return datetime.fromisoformat(f"{date_s}T{time_s}{off}").astimezone(_tz()).strftime("%Y-%m-%dT%H:%M:%S")
        except ValueError:
            pass
    return f"{date_s}T{time_s}"


def parse_line(line: str, now: datetime | None = None) -> dict:
    """→ {ts (AAAA-MM-DDTHH:MM:SS hora local o None), level, service, message}."""
    line = line.rstrip("\r\n")
    if len(line) > MAX_LINE:
        line = line[:MAX_LINE] + "…"
    ts = service = None
    msg = line
    if line.startswith("{"):
        try:
            d = json.loads(line)
            if isinstance(d, dict):
                raw_ts = next((d[k] for k in ("ts", "time", "timestamp", "@timestamp") if k in d), None)
                m = _ISO.match(str(raw_ts)) if raw_ts else None
                ts = _iso_local(m.group(1), m.group(2), m.group(3)) if m else None
                service = str(next((d[k] for k in ("service", "app", "logger", "unit", "name") if k in d), "") or "") or None
                msg = str(next((d[k] for k in ("msg", "message") if k in d), line))
                level = normalize_level(next((d[k] for k in ("level", "lvl", "severity") if k in d), None)) or _detect_level(msg)
                return {"ts": ts, "level": level, "service": (service or "")[:60], "message": msg[:MAX_LINE]}
        except ValueError:
            pass
    m = _ISO.match(line)
    if m:
        ts = _iso_local(m.group(1), m.group(2), m.group(3)); msg = m.group(4)
    else:
        m = _SYSLOG.match(line)
        if m and m.group(1) in _MONTHS:
            now = now or datetime.now(_tz())
            month = _MONTHS[m.group(1)]
            year = now.year - (1 if month > now.month + 1 else 0)
            try:
                ts = datetime(year, month, int(m.group(2)), *map(int, m.group(3).split(":"))).strftime("%Y-%m-%dT%H:%M:%S")
                msg = m.group(4)
            except ValueError:
                ts, msg = None, line
    sm = _SERVICE.match(msg)
    service = (sm.group(1) or sm.group(2)) if sm else None
    if service and normalize_level(service):          # «INFO: algo» no es un servicio
        service = None
    return {"ts": ts, "level": _detect_level(msg), "service": service or "", "message": msg}


def norm_bound(value: str | None, end: bool) -> str | None:
    """Cota de fecha: AAAA-MM-DD o AAAA-MM-DDTHH:MM[:SS] → cadena comparable con ts."""
    if not value:
        return None
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return value + ("T23:59:59" if end else "T00:00:00")
    m = re.fullmatch(r"(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2})(?::(\d{2}))?", value)
    if not m:
        raise ValueError("fecha no válida (AAAA-MM-DD o AAAA-MM-DDTHH:MM)")
    return f"{m.group(1)}T{m.group(2)}:{m.group(3) or ('59' if end else '00')}"


class Filter:
    def __init__(self, levels=None, service=None, q=None, since=None, until=None):
        self.levels = set(levels) if levels else None
        self.service = service.lower() if service else None
        self.q = q.lower() if q else None
        self.since, self.until = since, until

    def ok(self, e: dict) -> bool:
        if self.levels and e["level"] not in self.levels:
            return False
        if self.service and e["service"].lower() != self.service:
            return False
        if self.q and self.q not in e["message"].lower() and self.q not in e["service"].lower():
            return False
        if self.since or self.until:
            if not e["ts"]:
                return False
            if self.since and e["ts"] < self.since or self.until and e["ts"] > self.until:
                return False
        return True


def scan_file(path: Path, flt: Filter, limit: int, cursor: int | None) -> dict:
    """Entradas que cumplen el filtro, de más reciente a más antigua. `cursor` = posición en bytes donde acaba la página anterior."""
    max_scan = get_settings().log_max_scan_mb * 1024 * 1024
    size = path.stat().st_size
    end = size if cursor is None else max(0, min(cursor, size))
    pos, buf, scanned = end, b"", 0
    out: list[dict] = []
    next_cursor, truncated = None, False
    now = datetime.now(_tz())
    with path.open("rb") as f:
        while pos > 0 and len(out) < limit:
            if scanned >= max_scan:
                truncated, next_cursor = True, pos + len(buf)
                break
            n = min(CHUNK, pos)
            pos -= n
            f.seek(pos)
            buf = f.read(n) + buf
            scanned += n
            parts = buf.split(b"\n")
            if pos > 0:
                complete, buf = parts[1:], parts[0]                    # parts[0] puede estar cortada: se completa en el siguiente bloque
                base = pos + len(parts[0]) + 1
            else:
                complete, buf, base = parts, b"", 0
            offsets, acc = [], base
            for p in complete:
                offsets.append(acc); acc += len(p) + 1
            for p, off in zip(reversed(complete), reversed(offsets)):
                if not p.strip():
                    continue
                e = parse_line(p.decode("utf-8", "replace"), now)
                if flt.ok(e):
                    e["offset"] = off
                    out.append(e)
                    if len(out) >= limit:
                        next_cursor = off if off > 0 else None
                        return {"entries": out, "next_cursor": next_cursor, "scanned_bytes": scanned, "truncated": False, "size": size}
            if pos == 0:
                break
    if not truncated:
        next_cursor = None
    return {"entries": out, "next_cursor": next_cursor, "scanned_bytes": scanned, "truncated": truncated, "size": size}
