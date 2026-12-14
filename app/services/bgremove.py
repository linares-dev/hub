"""Quitar fondo: trabajos (BD), almacenamiento temporal con caducidad, cola y descarga de modelos.

Privacidad: la imagen original y el resultado se borran solos a los BG_TTL_MINUTES de terminar el trabajo (o antes, a mano).
Nada de lo que se sube se ejecuta ni se envía fuera: el procesado es local (ONNX Runtime en CPU)."""
from __future__ import annotations

import io
import json
import logging
import queue
import re
import shutil
import threading
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

from .. import db
from ..config import get_settings
from ..security import resolve_inside, safe_filename
from . import bgengine as E

log = logging.getLogger("hub.bgremove")
JOB_ID_RE = re.compile(r"^[0-9a-f]{32}$")
MAX_QUEUED = 6
MAX_STORED = 20
STUCK_SECONDS = 15 * 60
DL_HOSTS = ("github.com", "objects.githubusercontent.com", "release-assets.githubusercontent.com")
EXT = {"png": "png", "jpeg": "jpg", "webp": "webp"}
MIME = E.FORMATS


class JobError(ValueError):
    """Error de petición (parámetros o estado del trabajo): se responde 4xx."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(d: datetime) -> str:
    return d.strftime("%Y-%m-%dT%H:%M:%SZ")


def root() -> Path:
    p = get_settings().tmp_dir / "bgremove"
    p.mkdir(parents=True, exist_ok=True)
    return p


def models_dir() -> Path:
    p = get_settings().bg_models_dir
    p.mkdir(parents=True, exist_ok=True)
    return p


# ---------------------------------------------------------------- modelos
_dl_state: dict[str, dict] = {}
_dl_lock = threading.Lock()
_verified: dict[str, tuple[int, float]] = {}      # nombre → (tamaño, mtime) ya verificado con sha256


def _model_ok(spec: E.ModelSpec) -> bool:
    path = models_dir() / f"{spec.name}.onnx"
    try:
        st = path.stat()
    except OSError:
        return False
    if st.st_size != spec.size:
        return False
    key = (st.st_size, st.st_mtime)
    if _verified.get(spec.name) != key:
        if E.sha256_file(path) != spec.sha256:
            return False
        _verified[spec.name] = key
    return True


def installed() -> set[str]:
    return {n for n, spec in E.MODELS.items() if _model_ok(spec)}


def model_status() -> list[dict]:
    inst = installed()
    out = []
    for n, spec in E.MODELS.items():
        st = _dl_state.get(n, {})
        state = "installed" if n in inst else st.get("state", "missing")
        out.append({"name": n, "label": spec.label, "size_mb": round(spec.size / 1e6, 1), "side": spec.side, "state": state, "error": st.get("error") if state != "installed" else None})
    return out


def _download(spec: E.ModelSpec) -> None:
    dest = models_dir() / f"{spec.name}.onnx"
    part = dest.with_suffix(".onnx.part")
    with _dl_lock:
        _dl_state[spec.name] = {"state": "downloading"}
    try:
        u = urlparse(spec.url)
        if u.scheme != "https" or u.hostname not in DL_HOSTS:
            raise RuntimeError("origen de descarga no permitido")

        class _Redirect(urllib.request.HTTPRedirectHandler):          # solo https y a dominios de GitHub
            def redirect_request(self, req, fp, code, msg, headers, newurl):
                nu = urlparse(newurl)
                if nu.scheme != "https" or not (nu.hostname or "").endswith(("github.com", "githubusercontent.com")):
                    raise RuntimeError("redirección no permitida")
                return super().redirect_request(req, fp, code, msg, headers, newurl)

        opener = urllib.request.build_opener(_Redirect)
        req = urllib.request.Request(spec.url, headers={"User-Agent": "homelab-hub/1.0"})
        got = 0
        with opener.open(req, timeout=60) as r, open(part, "wb") as f:
            while True:
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                got += len(chunk)
                if got > spec.size + (1 << 20):
                    raise RuntimeError("el fichero es más grande de lo esperado")
                f.write(chunk)
        if got != spec.size or E.sha256_file(part) != spec.sha256:
            raise RuntimeError("el fichero descargado no coincide con el hash esperado (sha256)")
        part.replace(dest)
        with _dl_lock:
            _dl_state.pop(spec.name, None)
        log.info("modelo %s instalado", spec.name)
    except Exception as exc:
        part.unlink(missing_ok=True)
        with _dl_lock:
            _dl_state[spec.name] = {"state": "error", "error": str(exc)[:200]}
        log.warning("descarga de %s fallida: %s", spec.name, exc)


def install_models(names: list[str] | None = None) -> bool:
    """Lanza la descarga en segundo plano de los modelos que falten. Devuelve False si no hay nada que hacer."""
    todo = [E.MODELS[n] for n in (names or list(E.MODELS)) if n in E.MODELS and not _model_ok(E.MODELS[n]) and _dl_state.get(n, {}).get("state") != "downloading"]
    if not todo:
        return False

    def run():
        for spec in todo:
            _download(spec)

    threading.Thread(target=run, name="bg-models", daemon=True).start()
    return True


# ---------------------------------------------------------------- trabajos
def _row(r) -> dict:
    d = dict(r)
    for k in ("params", "quality", "attempts"):
        d[k] = json.loads(d[k]) if d.get(k) else None
    try:
        left = int((datetime.strptime(d["expires_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc) - _now()).total_seconds())
    except (ValueError, TypeError):
        left = 0
    d["seconds_left"] = max(0, left)
    d["downloadable"] = d["status"] == "done" and (job_dir(d["id"]) / "result.png").is_file()
    return d


def job_dir(jid: str) -> Path:
    if not JOB_ID_RE.match(jid or ""):
        raise JobError("identificador no válido")
    return resolve_inside(root(), jid)


def get_job(jid: str) -> dict | None:
    if not JOB_ID_RE.match(jid or ""):
        return None
    conn = db.connect()
    try:
        r = conn.execute("SELECT * FROM bg_jobs WHERE id=?", (jid,)).fetchone()
        return _row(r) if r else None
    finally:
        conn.close()


def list_jobs(limit: int = 50) -> list[dict]:
    conn = db.connect()
    try:
        return [_row(r) for r in conn.execute("SELECT * FROM bg_jobs ORDER BY created_at DESC, rowid DESC LIMIT ?", (limit,))]
    finally:
        conn.close()


def _check_params(method: str, tol: int, edge: str) -> dict:
    if method not in E.METHODS:
        raise JobError(f"método no válido (usa {', '.join(E.METHODS)})")
    if edge not in E.EDGES:
        raise JobError(f"borde no válido (usa {', '.join(E.EDGES)})")
    if not 5 <= tol <= 120:
        raise JobError("la tolerancia debe estar entre 5 y 120")
    if method in E.MODELS and method not in installed():
        raise JobError(f"el modelo «{method}» no está instalado todavía; usa «auto» o espera a que termine su descarga")
    return {"tol": tol, "edge": edge}


def submit(data: bytes, filename: str, method: str = "auto", tol: int = 32, edge: str = "natural") -> dict:
    s = get_settings()
    params = _check_params(method, tol, edge)
    try:
        im, kind = E.open_image(data, s.bg_max_mpixels * 1_000_000)     # valida tipo real, tamaño y que se pueda decodificar
    except E.ImageRejected as exc:
        raise JobError(str(exc)) from None
    w, h = im.size
    im.close()
    conn = db.connect()
    try:
        if conn.execute("SELECT COUNT(*) c FROM bg_jobs WHERE status IN ('queued','running')").fetchone()["c"] >= MAX_QUEUED:
            raise JobError("hay demasiadas imágenes en cola; espera a que terminen")
        if conn.execute("SELECT COUNT(*) c FROM bg_jobs").fetchone()["c"] >= MAX_STORED:
            raise JobError(f"hay {MAX_STORED} imágenes guardadas: borra alguna antes de subir otra")
        jid = uuid.uuid4().hex
        d = job_dir(jid)
        d.mkdir(parents=True)
        (d / f"original.{EXT[kind]}").write_bytes(data)
        now = _now()
        conn.execute("INSERT INTO bg_jobs(id, name, status, method, params, width, height, in_kind, in_size, created_at, expires_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                     (jid, safe_filename(filename or "imagen", "imagen"), "queued", method, json.dumps(params), w, h, kind, len(data), _iso(now), _iso(now + timedelta(minutes=s.bg_ttl_minutes))))
    finally:
        conn.close()
    _queue.put(jid)
    return get_job(jid)


def reprocess(jid: str, method: str, tol: int, edge: str) -> dict:
    job = get_job(jid)
    if not job:
        raise LookupError("imagen no encontrada")
    if job["status"] in ("queued", "running"):
        raise JobError("la imagen se está procesando")
    if not original_path(job).is_file():
        raise JobError("la imagen original ya no está en el servidor")
    params = _check_params(method, tol, edge)
    conn = db.connect()
    try:
        conn.execute("UPDATE bg_jobs SET status='queued', method=?, params=?, used_method=NULL, error=NULL, hint=NULL, quality=NULL, attempts=NULL, out_size=NULL, started_at=NULL, finished_at=NULL, expires_at=? WHERE id=?",
                     (method, json.dumps(params), _iso(_now() + timedelta(minutes=get_settings().bg_ttl_minutes)), jid))
    finally:
        conn.close()
    (job_dir(jid) / "result.png").unlink(missing_ok=True)       # después de cambiar el estado: nadie ve «listo» sin fichero
    _queue.put(jid)
    return get_job(jid)


def original_path(job: dict) -> Path:
    return job_dir(job["id"]) / f"original.{EXT[job['in_kind']]}"


def _set(jid: str, **fields) -> None:
    cols = ", ".join(f"{k}=?" for k in fields)
    conn = db.connect()
    try:
        conn.execute(f"UPDATE bg_jobs SET {cols} WHERE id=?", (*fields.values(), jid))
    finally:
        conn.close()


def _failure(exc: Exception) -> tuple[str, str]:
    if isinstance(exc, E.MethodUnavailable):
        return str(exc), "Elige otro método (por color solo sirve con fondos lisos) o espera a que se instalen los modelos."
    if isinstance(exc, MemoryError):
        return "la imagen no cabe en la memoria disponible", "Reduce el tamaño de la imagen (por ejemplo a 2000 px de lado) y vuelve a subirla."
    if isinstance(exc, E.ImageRejected):
        return str(exc), "Prueba a guardar la imagen de nuevo como PNG o JPEG."
    return f"{type(exc).__name__}: {str(exc)[:160]}", "Reintenta con otro método; si sigue fallando, la imagen puede estar dañada."


def run_job(jid: str) -> None:
    job = get_job(jid)
    if not job or job["status"] != "queued":
        return
    s = get_settings()
    _set(jid, status="running", started_at=_iso(_now()))
    try:
        im, _ = E.open_image(original_path(job).read_bytes(), s.bg_max_mpixels * 1_000_000)
        rgb, orig_alpha = E.split_alpha(im)
        p = job["params"] or {}
        used, alpha, quality, attempts = E.process(rgb, job["method"], models_dir(), installed(), tol=float(p.get("tol", 32)), edge=p.get("edge", "natural"))
        out = E.compose(rgb, alpha, orig_alpha)
        if orig_alpha is not None:
            quality["checks"].insert(0, {"name": "Transparencia previa", "level": "ok", "detail": "la imagen ya tenía zonas transparentes y se han conservado"})
        buf = io.BytesIO()
        out.save(buf, "PNG", compress_level=6)
        (job_dir(jid) / "result.png").write_bytes(buf.getvalue())
        hint = None
        if quality["status"] == "fallo":
            hint = "El resultado no pasa la comprobación. Prueba otro método (el modo automático los prueba por ti) o descarta esta imagen."
        elif quality["status"] == "revisar":
            hint = "Revisa el resultado antes de usarlo: hay avisos en la comprobación."
        _set(jid, status="done", used_method=used, quality=json.dumps(quality, ensure_ascii=False), attempts=json.dumps(attempts, ensure_ascii=False),
             out_size=len(buf.getvalue()), hint=hint, error=None, finished_at=_iso(_now()), expires_at=_iso(_now() + timedelta(minutes=s.bg_ttl_minutes)))
    except Exception as exc:
        log.warning("trabajo %s fallido: %s", jid, exc)
        msg, hint = _failure(exc)
        (job_dir(jid) / "result.png").unlink(missing_ok=True)
        _set(jid, status="failed", error=msg, hint=hint, finished_at=_iso(_now()), expires_at=_iso(_now() + timedelta(minutes=s.bg_ttl_minutes)))


def download_bytes(job: dict, fmt: str = "png", trim: bool = False) -> tuple[bytes, str]:
    """Contenido y tipo MIME del resultado en el formato pedido (PNG/WebP sin pérdida), con o sin recorte al sujeto."""
    if fmt not in ("png", "webp"):
        raise JobError("formato no válido (png o webp)")
    path = job_dir(job["id"]) / "result.png"
    if not path.is_file():
        raise LookupError("el resultado ya no existe")
    if fmt == "png" and not trim:
        return path.read_bytes(), "image/png"
    from PIL import Image

    with Image.open(path) as im:
        im.load()
        img = E.trim(im.convert("RGBA")) if trim else im.convert("RGBA")
    buf = io.BytesIO()
    img.save(buf, "WEBP" if fmt == "webp" else "PNG", **({"lossless": True, "quality": 100, "method": 4} if fmt == "webp" else {"compress_level": 6}))
    return buf.getvalue(), MIME[fmt]


def delete_job(jid: str) -> bool:
    job = get_job(jid)
    if not job:
        return False
    shutil.rmtree(job_dir(jid), ignore_errors=True)
    conn = db.connect()
    try:
        conn.execute("DELETE FROM bg_jobs WHERE id=?", (jid,))
    finally:
        conn.close()
    return True


def cleanup_expired(now: datetime | None = None) -> int:
    """Borra ficheros y registros caducados, rescata trabajos atascados y quita directorios huérfanos. Devuelve cuántos."""
    now = now or _now()
    n = 0
    conn = db.connect()
    try:
        for r in conn.execute("SELECT id FROM bg_jobs WHERE status IN ('done','failed') AND expires_at < ?", (_iso(now),)).fetchall():
            shutil.rmtree(root() / r["id"], ignore_errors=True)
            conn.execute("DELETE FROM bg_jobs WHERE id=?", (r["id"],))
            n += 1
        stuck = _iso(now - timedelta(seconds=STUCK_SECONDS))
        conn.execute("UPDATE bg_jobs SET status='failed', error='el procesado ha tardado demasiado', hint='Reintenta con otro método o con una imagen más pequeña.', finished_at=? WHERE status='running' AND started_at < ?", (_iso(now), stuck))
        known = {r["id"] for r in conn.execute("SELECT id FROM bg_jobs")}
        cutoff = now.timestamp() - get_settings().bg_ttl_minutes * 60 - 60
        for d in root().iterdir():
            if d.is_dir() and JOB_ID_RE.match(d.name) and d.name not in known and d.stat().st_mtime < cutoff:
                shutil.rmtree(d, ignore_errors=True)
                n += 1
    finally:
        conn.close()
    E.SESSIONS.evict_idle()
    return n


# ---------------------------------------------------------------- workers
_queue: "queue.Queue[str | None]" = queue.Queue()
_threads: list[threading.Thread] = []


def _worker() -> None:
    while True:
        jid = _queue.get()
        if jid is None:
            return
        try:
            run_job(jid)
        except Exception:
            log.exception("worker bgremove")


def start() -> None:
    """Arranca los workers, reencola lo pendiente (lo que estaba en marcha al reiniciar se marca como fallido) y baja los modelos que falten."""
    conn = db.connect()
    try:
        conn.execute("UPDATE bg_jobs SET status='failed', error='interrumpido por un reinicio', hint='Pulsa «Reintentar».', finished_at=? WHERE status='running'", (_iso(_now()),))
        pending = [r["id"] for r in conn.execute("SELECT id FROM bg_jobs WHERE status='queued' ORDER BY created_at")]
    finally:
        conn.close()
    while not _queue.empty():
        try:
            _queue.get_nowait()
        except queue.Empty:
            break
    for jid in pending:
        _queue.put(jid)
    _threads.clear()
    for i in range(get_settings().bg_concurrency):
        t = threading.Thread(target=_worker, name=f"bgremove-{i}", daemon=True)
        t.start()
        _threads.append(t)
    if get_settings().bg_auto_download:
        install_models()


def stop() -> None:
    for _ in _threads:
        _queue.put(None)
    _threads.clear()
