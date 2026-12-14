"""Cliente HTTP compartido por los módulos con fuentes externas (Barça, meteo, radar, eventos).

- Caché persistente en SQLite con TTL (y respuesta «caducada» si la fuente falla).
- Límite de ritmo por servidor (intervalo mínimo entre peticiones) y contador diario por fuente.
- robots.txt respetado cuando se pide (RSS y páginas; las APIs documentadas se usan con sus propios límites).
- User-Agent propio y sin secretos en la caché (las cabeceras de autenticación nunca se guardan).
Nunca se sortean captchas, logins ni bloqueos: ante 403/429 se registra el fallo y se espera al siguiente ciclo."""
from __future__ import annotations

import hashlib
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from .. import db

UA = "HomelabHub/1.0 (uso personal; homelab privado)"
MAX_BYTES = 5 * 1024 * 1024
DEFAULT_INTERVAL = 1.0
MIN_INTERVAL = {                       # segundos entre peticiones al mismo servidor
    "www.thesportsdb.com": 2.2,        # ~30/min
    "api.football-data.org": 6.5,      # 10/min
    "v3.football.api-sports.io": 1.3,
    "api.open-meteo.com": 0.6,
    "www.boe.es": 1.5,
    "www.ctftime.org": 10.0, "ctftime.org": 10.0,
}
_last: dict[str, float] = {}
_host_lock: dict[str, threading.Lock] = defaultdict(threading.Lock)
transport = None                        # pruebas: callable(url, headers, timeout) -> (status, bytes)


class FetchError(Exception):
    pass


@dataclass
class Result:
    status: int
    body: bytes
    cached: bool = False
    stale: bool = False
    fetched_at: str = ""

    def text(self) -> str:
        return self.body.decode("utf-8", "replace")

    def json(self):
        return json.loads(self.body)


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse(s: str) -> datetime:
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def full_url(url: str, params: dict | None) -> str:
    if not params:
        return url
    return url + ("&" if "?" in url else "?") + urllib.parse.urlencode(sorted((k, str(v)) for k, v in params.items()))


def _check_url(url: str) -> urllib.parse.ParseResult:
    p = urllib.parse.urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise FetchError("URL no permitida")
    return p


def _raw_get(url: str, headers: dict, timeout: int) -> tuple[int, bytes]:
    if transport is not None:
        return transport(url, headers, timeout)
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            status, body = r.status, r.read(MAX_BYTES + 1)
    except urllib.error.HTTPError as e:
        status, body = e.code, (e.read(MAX_BYTES + 1) if e.fp else b"")
    if len(body) > MAX_BYTES:
        raise FetchError("respuesta demasiado grande")
    return status, body


def _wait_turn(host: str) -> None:
    gap = MIN_INTERVAL.get(host, DEFAULT_INTERVAL)
    with _host_lock[host]:
        wait = _last.get(host, 0) + gap - time.monotonic()
        if wait > 0:
            time.sleep(min(wait, 15))
        _last[host] = time.monotonic()


def _cache_get(key: str):
    conn = db.connect()
    try:
        return conn.execute("SELECT fetched_at, status, body FROM http_cache WHERE key=?", (key,)).fetchone()
    finally:
        conn.close()


def _cache_put(key: str, url: str, status: int, body: bytes) -> None:
    conn = db.connect()
    try:
        conn.execute("INSERT INTO http_cache(key, url, fetched_at, status, body) VALUES (?,?,?,?,?) ON CONFLICT(key) DO UPDATE SET "
                     "fetched_at=excluded.fetched_at, status=excluded.status, body=excluded.body", (key, url[:500], now_iso(), status, body))
    finally:
        conn.close()


def count_usage(source: str) -> None:
    conn = db.connect()
    try:
        day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        conn.execute("INSERT INTO api_usage(day, source, n) VALUES (?,?,1) ON CONFLICT(day, source) DO UPDATE SET n=n+1", (day, source))
    finally:
        conn.close()


def usage_today(source: str) -> int:
    conn = db.connect()
    try:
        day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        r = conn.execute("SELECT n FROM api_usage WHERE day=? AND source=?", (day, source)).fetchone()
        return r["n"] if r else 0
    finally:
        conn.close()


def robots_allows(url: str) -> bool:
    p = _check_url(url)
    origin = f"{p.scheme}://{p.netloc}"
    key = "robots:" + origin
    row = _cache_get(hashlib.sha256(key.encode()).hexdigest())
    if row and _parse(row["fetched_at"]) > datetime.now(timezone.utc) - timedelta(hours=24):
        body, status = bytes(row["body"]), row["status"]
    else:
        _wait_turn(p.hostname)
        try:
            status, body = _raw_get(origin + "/robots.txt", {"User-Agent": UA}, 15)
        except Exception:
            return False                                   # si no se puede comprobar, no se entra
        _cache_put(hashlib.sha256(key.encode()).hexdigest(), origin + "/robots.txt", status, body)
    if status in (404, 410):
        return True                                        # sin robots.txt: sin restricciones declaradas
    if status >= 400:
        return False
    rp = urllib.robotparser.RobotFileParser()
    rp.parse(body.decode("utf-8", "replace").splitlines())
    return rp.can_fetch(UA, url)


def fetch(url: str, *, params: dict | None = None, headers: dict | None = None, ttl: int = 0, source: str = "",
          respect_robots: bool = False, timeout: int = 15, allow_stale: bool = True) -> Result:
    """GET con caché. Lanza FetchError si no hay respuesta útil (ni caducada). Códigos 4xx/5xx se devuelven en Result.status."""
    target = full_url(url, params)
    p = _check_url(target)
    key = hashlib.sha256(target.encode()).hexdigest()
    row = _cache_get(key)
    if row and ttl and _parse(row["fetched_at"]) > datetime.now(timezone.utc) - timedelta(seconds=ttl):
        return Result(row["status"], bytes(row["body"]), cached=True, fetched_at=row["fetched_at"])
    try:
        if respect_robots and not robots_allows(target):
            raise FetchError("robots.txt no permite acceder a esta dirección")
        _wait_turn(p.hostname)
        status, body = _raw_get(target, {"User-Agent": UA, "Accept": "application/json, text/xml, */*;q=0.5", **(headers or {})}, timeout)
        if source:
            count_usage(source)
        if status >= 500 or status in (401, 403, 429):
            raise FetchError(f"{p.hostname} respondió {status}")
    except FetchError:
        if allow_stale and row and row["status"] < 400:
            return Result(row["status"], bytes(row["body"]), cached=True, stale=True, fetched_at=row["fetched_at"])
        raise
    except Exception as exc:
        if allow_stale and row and row["status"] < 400:
            return Result(row["status"], bytes(row["body"]), cached=True, stale=True, fetched_at=row["fetched_at"])
        raise FetchError(f"{type(exc).__name__}: {exc}"[:200])
    if status < 400:
        _cache_put(key, target, status, body)
    return Result(status, body, fetched_at=now_iso())


def mark_source(source: str, ok: bool, detail: str = "", error: str = "") -> None:
    conn = db.connect()
    try:
        now = now_iso()
        conn.execute("INSERT INTO source_status(source, last_ok, last_error, last_error_at, detail) VALUES (?,?,?,?,?) ON CONFLICT(source) DO UPDATE SET "
                     "last_ok=CASE WHEN ?=1 THEN excluded.last_ok ELSE last_ok END, last_error=CASE WHEN ?=1 THEN NULL ELSE excluded.last_error END, "
                     "last_error_at=CASE WHEN ?=1 THEN last_error_at ELSE excluded.last_error_at END, detail=excluded.detail",
                     (source, now if ok else None, None if ok else error[:300], None if ok else now, detail[:300], int(ok), int(ok), int(ok)))
    finally:
        conn.close()


def prune_cache(days: int = 14) -> int:
    conn = db.connect()
    try:
        cur = conn.execute("DELETE FROM http_cache WHERE fetched_at < ?", ((datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ"),))
        conn.execute("DELETE FROM api_usage WHERE day < ?", ((datetime.now(timezone.utc) - timedelta(days=60)).strftime("%Y-%m-%d"),))
        return cur.rowcount
    finally:
        conn.close()
