"""Allowlist por IP de origen, cabeceras de seguridad, saneado de nombres y rutas, comparación de tokens."""
from __future__ import annotations

import hmac
import re
import unicodedata
from pathlib import Path

from fastapi import HTTPException, Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

from .config import get_settings

WEBHOOK_PATH = "/api/webhooks/grafana"
HEALTH_PATH = "/health"

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'",
}


def normalize_ip(ip: str | None) -> str:
    ip = (ip or "").strip()
    if ip.startswith("::ffff:"):
        ip = ip[7:]
    return ip


def is_allowed(ip: str, method: str, path: str) -> bool:
    """/health para todos; IPs 'full' a todo; IPs de webhook solo POST /api/webhooks/grafana; el resto, no.

    Se usa la IP del socket: X-Forwarded-For no se tiene en cuenta (es falsificable)."""
    s = get_settings()
    if path == HEALTH_PATH and method in ("GET", "HEAD"):
        return True
    ip = normalize_ip(ip)
    if ip in s.full_ips:
        return True
    if ip in s.webhook_ips and method == "POST" and path == WEBHOOK_PATH:
        return True
    return False


def is_drop_path(path: str) -> bool:
    """Lo único que se atiende por el vhost público `drop.lab`: la página móvil de la bandeja y el calendario del Barça."""
    return path == "/inbox/m" or path.startswith("/inbox/m/") or path == "/fcb/calendar.ics"


def request_host(request: Request) -> str:
    return (request.headers.get("host") or "").split(":")[0].strip().lower()


def client_ip(request: Request) -> str:
    """IP del cliente real: la del socket; si el socket es un proxy de confianza (Caddy), la de X-Real-IP que él mismo fija.
    Solo sirve para límites de uso y registro, nunca para la allowlist."""
    s = get_settings()
    sock = normalize_ip(request.client.host if request.client else "")
    real = normalize_ip(request.headers.get("x-real-ip"))
    if sock in s.full_ips and real and len(real) <= 45 and re.fullmatch(r"[0-9a-fA-F:.]+", real):
        return real
    return sock


def upload_limit(path: str) -> int:
    s = get_settings()
    if path in ("/api/inbox/file", "/inbox/m/api/file"):
        return s.inbox_max_bytes + 1024 * 1024
    return s.max_upload_bytes + 1024 * 1024  # margen para multipart


class GuardMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        client = request.client.host if request.client else ""
        if not is_allowed(client, request.method, request.url.path):
            resp = JSONResponse({"detail": "forbidden"}, status_code=403)
        elif request_host(request) == get_settings().drop_host and not is_drop_path(request.url.path):
            resp = JSONResponse({"detail": "no encontrado"}, status_code=404)   # por drop.lab no se ve nada más
        else:
            cl = request.headers.get("content-length")
            limit = upload_limit(request.url.path)
            if cl and cl.isdigit() and int(cl) > limit and request.url.path != WEBHOOK_PATH:
                resp = JSONResponse({"detail": "archivo demasiado grande"}, status_code=413)
            else:
                resp = await call_next(request)
        for k, v in SECURITY_HEADERS.items():
            resp.headers[k] = v
        if request.url.path.startswith(("/api/", "/inbox/m/api/")) or request.url.path == HEALTH_PATH:
            resp.headers["Cache-Control"] = "no-store"
        elif "Cache-Control" not in resp.headers:
            resp.headers["Cache-Control"] = "no-cache"   # estáticos y SPA: se revalidan siempre (ETag); sin esto un módulo nuevo no sale hasta vaciar la caché
        return resp


def tokens_equal(given: str, expected: str) -> bool:
    """Comparación en tiempo constante; un token esperado vacío nunca coincide."""
    if not expected or not given:
        return False
    return hmac.compare_digest(given.encode(), expected.encode())


def token_from_request(request: Request) -> str:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return request.headers.get("x-webhook-token", "").strip()


def require_token(request: Request, expected: str, header: str = "x-webhook-token") -> None:
    given = token_from_request(request) or request.headers.get(header, "").strip()
    if not tokens_equal(given, expected):
        raise HTTPException(status_code=401, detail="token inválido o ausente", headers={"WWW-Authenticate": "Bearer"})


_SAFE = re.compile(r"[^A-Za-z0-9._-]+")


def safe_filename(name: str, default: str = "archivo", max_len: int = 80) -> str:
    """Solo el nombre base, ASCII y sin caracteres de ruta ni puntos iniciales."""
    name = (name or "").replace("\\", "/").split("/")[-1]
    name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    name = _SAFE.sub("_", name).strip("._-")
    return (name[:max_len] or default)


def resolve_inside(base: Path, *parts: str) -> Path:
    """Resuelve una ruta y exige que quede dentro de `base` (anti path traversal, también con symlinks)."""
    base_r = base.resolve()
    target = base_r.joinpath(*parts).resolve()
    if target != base_r and base_r not in target.parents:
        raise HTTPException(status_code=400, detail="ruta fuera del directorio permitido")
    return target
