"""Bandeja móvil <-> PC: dispositivos (token solo como hash), códigos de emparejamiento de un solo uso, elementos,
cupos, caducidad y límites de uso en memoria (por IP y por token; bloqueo temporal tras fallos de token)."""
from __future__ import annotations

import hashlib
import re
import secrets
import shutil
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

from fastapi import HTTPException

from .. import db
from ..config import get_settings
from ..security import resolve_inside, safe_filename
from . import scheduler

TEXT_MAX = 100 * 1024
PAIR_TTL_S = 120
SHORT_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"     # sin 0/O/1/I/L: se escribe a mano en el móvil
SHORT_LEN = 8
TOKEN_PREFIX = "hbx_"
# Límites de uso (peticiones por minuto) y bloqueo por fallos; módulo-nivel para poder ajustarlos en las pruebas.
LIMIT_IP, LIMIT_TOKEN, LIMIT_UPLOAD = 120, 120, 20
FAIL_MAX, FAIL_WINDOW_S, LOCK_S = 10, 600, 900
PAIR_FAIL_MAX = 5

_hits: dict[str, deque] = defaultdict(deque)
_fails: dict[str, deque] = defaultdict(deque)
_locked_until: dict[str, float] = {}
_rev = {"n": 0, "boot": secrets.token_hex(3)}
_URL = re.compile(r"^https?://[^\s<>\"']+$", re.I)


def now_iso(dt: datetime | None = None) -> str:
    return (dt or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")


def hash_secret(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def bump() -> None:
    _rev["n"] += 1


def revision() -> str:
    return f"{_rev['boot']}-{_rev['n']}"


# ------------------------------------------------------------------ límites de uso
def allow(key: str, limit: int, per: int = 60) -> bool:
    t = time.monotonic()
    q = _hits[key]
    while q and q[0] <= t - per:
        q.popleft()
    if len(q) >= limit:
        return False
    q.append(t)
    return True


def locked_seconds(ip: str) -> int:
    until = _locked_until.get(ip, 0)
    left = int(until - time.monotonic())
    if left <= 0:
        _locked_until.pop(ip, None)
        return 0
    return left


def register_fail(ip: str, kind: str = "token") -> None:
    t = time.monotonic()
    q = _fails[f"{kind}:{ip}"]
    while q and q[0] <= t - FAIL_WINDOW_S:
        q.popleft()
    q.append(t)
    if len(q) >= (PAIR_FAIL_MAX if kind == "pair" else FAIL_MAX):
        _locked_until[ip] = t + LOCK_S
        q.clear()


def reset_limits() -> None:
    _hits.clear(); _fails.clear(); _locked_until.clear()


# ------------------------------------------------------------------ dispositivos y emparejamiento
def active_devices(conn) -> list:
    return conn.execute("SELECT id, name, created_at, last_used_at, last_ip FROM inbox_devices WHERE revoked_at IS NULL ORDER BY id").fetchall()


def _norm_short(raw: str) -> str | None:
    """«abcd-efgh» → «ABCDEFGH» si tiene forma de código corto; None si no."""
    c = re.sub(r"[\s-]", "", raw or "").upper()
    return c if len(c) == SHORT_LEN and all(ch in SHORT_ALPHABET for ch in c) else None


def _short_hash(short: str) -> str:
    return hash_secret("s:" + short)


def create_pair_code(conn) -> dict:
    s = get_settings()
    if len(active_devices(conn)) >= s.inbox_max_devices:
        raise HTTPException(409, f"ya hay {s.inbox_max_devices} dispositivos vinculados: revoca alguno antes de añadir otro")
    conn.execute("DELETE FROM inbox_pairings WHERE expires_at < ? OR used_at IS NOT NULL", (now_iso(datetime.now(timezone.utc) - timedelta(hours=1)),))
    code = secrets.token_urlsafe(24)
    short = "".join(secrets.choice(SHORT_ALPHABET) for _ in range(SHORT_LEN))
    grp = secrets.token_hex(8)
    now = datetime.now(timezone.utc)
    created, expires = now_iso(now), now_iso(now + timedelta(seconds=PAIR_TTL_S))
    for h in (hash_secret(code), _short_hash(short)):
        conn.execute("INSERT INTO inbox_pairings(code_hash, created_at, expires_at, grp) VALUES (?,?,?,?)", (h, created, expires, grp))
    return {"code": code, "short_code": f"{short[:4]}-{short[4:]}", "expires_in": PAIR_TTL_S}


def redeem_pair_code(conn, code: str, name: str, ip: str) -> dict:
    """Canjea un código de un solo uso (el largo del QR o el corto de 8 caracteres) por un token de dispositivo
    (se devuelve una única vez; en BD solo queda su hash)."""
    raw = (code or "").strip()
    if not raw or len(raw) > 200:
        raise HTTPException(400, "código no válido")
    m = re.search(r"pair=([A-Za-z0-9_-]+)", raw)                  # también vale pegar el enlace entero
    if m:
        raw = m.group(1)
    short = _norm_short(raw)
    key = _short_hash(short) if short else hash_secret(raw)
    cur = conn.execute("UPDATE inbox_pairings SET used_at=? WHERE code_hash=? AND used_at IS NULL AND expires_at>?",
                       (now_iso(), key, now_iso()))
    if cur.rowcount != 1:
        register_fail(ip, "pair")
        raise HTTPException(400, "código caducado o ya usado: genera otro en el PC")
    conn.execute("UPDATE inbox_pairings SET used_at=? WHERE used_at IS NULL AND grp IS NOT NULL "
                 "AND grp=(SELECT grp FROM inbox_pairings WHERE code_hash=?)", (now_iso(), key))
    s = get_settings()
    if len(active_devices(conn)) >= s.inbox_max_devices:
        raise HTTPException(409, "se alcanzó el máximo de dispositivos vinculados")
    token = TOKEN_PREFIX + secrets.token_urlsafe(32)         # 256 bits de entropía
    name = " ".join((name or "Móvil").split())[:40] or "Móvil"
    did = conn.execute("INSERT INTO inbox_devices(name, token_hash, created_at, last_used_at, last_ip) VALUES (?,?,?,?,?)",
                       (name, hash_secret(token), now_iso(), now_iso(), ip)).lastrowid
    return {"token": token, "device_id": did, "name": name}


def authenticate(conn, token: str, ip: str = ""):
    if not token or not token.startswith(TOKEN_PREFIX) or len(token) > 100:
        return None
    row = conn.execute("SELECT * FROM inbox_devices WHERE token_hash=? AND revoked_at IS NULL", (hash_secret(token),)).fetchone()
    if row:
        conn.execute("UPDATE inbox_devices SET last_used_at=?, last_ip=? WHERE id=?", (now_iso(), ip[:45], row["id"]))
    return row


def revoke_device(conn, device_id: int) -> bool:
    cur = conn.execute("UPDATE inbox_devices SET revoked_at=? WHERE id=? AND revoked_at IS NULL", (now_iso(), device_id))
    return cur.rowcount == 1


# ------------------------------------------------------------------ elementos
def _item_dir(item_id: int) -> Path:
    return resolve_inside(get_settings().inbox_dir, str(int(item_id)))


def usage(conn) -> dict:
    r = conn.execute("SELECT COUNT(*) AS n, COALESCE(SUM(size),0) AS b FROM inbox_items").fetchone()
    s = get_settings()
    return {"count": r["n"], "bytes": r["b"], "quota_bytes": s.inbox_quota_mb * 1024 * 1024, "max_items": s.inbox_max_items,
            "max_file_mb": s.inbox_max_mb, "ttl_days": s.inbox_ttl_days}


def check_room(conn, extra_bytes: int = 0) -> None:
    u = usage(conn)
    if u["count"] >= u["max_items"]:
        raise HTTPException(409, f"la bandeja está llena ({u['max_items']} elementos): borra alguno")
    if u["bytes"] + extra_bytes > u["quota_bytes"]:
        raise HTTPException(413, f"no cabe: el cupo de la bandeja es {get_settings().inbox_quota_mb} MB y está casi lleno; borra archivos")


def _expiry(days: int | None = None) -> str:
    return now_iso(datetime.now(timezone.utc) + timedelta(days=days or get_settings().inbox_ttl_days))


def classify(text: str) -> tuple[str, str | None, str]:
    """('link', url, título) si el texto es una única URL http(s); si no ('text', None, primera línea)."""
    t = text.strip()
    if _URL.match(t) and len(t) <= 2048:
        host = urlparse(t).hostname or t
        return "link", t, host
    first = next((ln.strip() for ln in t.splitlines() if ln.strip()), "")
    return "text", None, first[:80]


def add_text(conn, direction: str, text: str, device_id: int | None) -> dict:
    text = (text or "").strip()
    if not text:
        raise HTTPException(422, "el texto está vacío")
    if len(text.encode("utf-8")) > TEXT_MAX:
        raise HTTPException(413, "texto demasiado largo (máx. 100 KB)")
    check_room(conn)
    kind, url, title = classify(text)
    iid = conn.execute("INSERT INTO inbox_items(direction, kind, title, body, url, size, created_at, expires_at, device_id) VALUES (?,?,?,?,?,?,?,?,?)",
                       (direction, kind, title, text if kind == "text" else "", url, len(text.encode()), now_iso(), _expiry(), device_id)).lastrowid
    bump()
    return item(conn, iid)


def add_file_row(conn, direction: str, filename: str, size: int, device_id: int | None) -> int:
    check_room(conn, size)
    name = safe_filename(filename, "archivo")
    iid = conn.execute("INSERT INTO inbox_items(direction, kind, title, filename, size, created_at, expires_at, device_id) VALUES (?,?,?,?,?,?,?,?)",
                       (direction, "file", name, name, size, now_iso(), _expiry(), device_id)).lastrowid
    bump()
    return iid


def file_path(item_id: int, filename: str) -> Path:
    return resolve_inside(get_settings().inbox_dir, str(int(item_id)), safe_filename(filename, "archivo"))


def item(conn, item_id: int):
    r = conn.execute("SELECT i.*, d.name AS device_name FROM inbox_items i LEFT JOIN inbox_devices d ON d.id=i.device_id WHERE i.id=?", (item_id,)).fetchone()
    return public(r) if r else None


def public(r) -> dict:
    d = {k: r[k] for k in ("id", "direction", "kind", "title", "body", "url", "filename", "size", "created_at", "expires_at", "pinned", "read_at")}
    d["pinned"] = bool(d["pinned"]); d["device"] = r["device_name"] if "device_name" in r.keys() else None
    return d


def list_items(conn) -> list[dict]:
    rows = conn.execute("SELECT i.*, d.name AS device_name FROM inbox_items i LEFT JOIN inbox_devices d ON d.id=i.device_id "
                        "ORDER BY i.pinned DESC, i.id DESC").fetchall()
    return [public(r) for r in rows]


def update_item(conn, item_id: int, pinned: bool | None, read: bool | None) -> dict | None:
    r = conn.execute("SELECT * FROM inbox_items WHERE id=?", (item_id,)).fetchone()
    if not r:
        return None
    if pinned is not None:
        conn.execute("UPDATE inbox_items SET pinned=?, expires_at=? WHERE id=?", (1 if pinned else 0, _expiry() if not pinned else r["expires_at"], item_id))
    if read is not None:
        conn.execute("UPDATE inbox_items SET read_at=? WHERE id=?", (now_iso() if read else None, item_id))
    bump()
    return item(conn, item_id)


def delete_item(conn, item_id: int) -> bool:
    r = conn.execute("SELECT kind FROM inbox_items WHERE id=?", (item_id,)).fetchone()
    if not r:
        return False
    conn.execute("DELETE FROM inbox_items WHERE id=?", (item_id,))
    shutil.rmtree(_item_dir(item_id), ignore_errors=True)
    bump()
    return True


def cleanup_expired() -> dict:
    """Borra lo caducado (fichero y fila; lo fijado no caduca), carpetas huérfanas y códigos de emparejamiento viejos."""
    conn = db.connect()
    removed = orphans = 0
    try:
        ids = [r["id"] for r in conn.execute("SELECT id FROM inbox_items WHERE pinned=0 AND expires_at < ?", (now_iso(),))]
        for i in ids:
            delete_item(conn, i); removed += 1
        base = get_settings().inbox_dir
        if base.is_dir():
            known = {str(r["id"]) for r in conn.execute("SELECT id FROM inbox_items")}
            for d in base.iterdir():
                if d.is_dir() and d.name not in known:
                    age = time.time() - d.stat().st_mtime
                    if age > 3600:                      # margen: no tocar una subida en curso
                        shutil.rmtree(d, ignore_errors=True); orphans += 1
        conn.execute("DELETE FROM inbox_pairings WHERE expires_at < ?", (now_iso(datetime.now(timezone.utc) - timedelta(hours=1)),))
    finally:
        conn.close()
    return {"removed": removed, "orphans": orphans}


def _job_cleanup() -> str:
    r = cleanup_expired()
    return f"{r['removed']} caducados, {r['orphans']} carpetas huérfanas"


def register_jobs() -> None:
    scheduler.register("bandeja_limpieza", "Bandeja: borrar elementos caducados", _job_cleanup, every=600, group="bandeja")
