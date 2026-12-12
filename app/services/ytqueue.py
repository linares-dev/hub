"""Cola de descargas YouTube → MP3 con yt-dlp + ffmpeg.

Seguridad: URL validada y canonizada (solo se pasa a yt-dlp `https://www.youtube.com/watch?v=ID`),
subprocess con lista de argumentos (sin shell) y `--` antes de la URL, sin listas de reproducción,
directorio de trabajo propio por job dentro de TMP_DIR/ytmp3 y limpieza por TTL."""
from __future__ import annotations

import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .. import db
from ..config import get_settings
from ..security import resolve_inside

ALLOWED_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be"}
BITRATES = (128, 192, 256, 320)
ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
JOB_ID_RE = re.compile(r"^[0-9a-f]{32}$")
PATH_KINDS = ("shorts", "live", "embed", "v")
MAX_ACTIVE = 20
_PROGRESS = re.compile(r"(\d{1,3}(?:\.\d+)?)%")


class UrlError(ValueError):
    pass


def validate_url(raw: str) -> tuple[str, str]:
    """Devuelve (video_id, url canónica). Lanza UrlError con un mensaje claro si no es admisible."""
    if not isinstance(raw, str):
        raise UrlError("URL no válida")
    raw = raw.strip()
    if not raw or len(raw) > 300:
        raise UrlError("URL vacía o demasiado larga")
    if any(c.isspace() or ord(c) < 32 or c in "\\<>\"'`" for c in raw):
        raise UrlError("la URL contiene caracteres no permitidos")
    try:
        parts = urlsplit(raw)
        host = (parts.hostname or "").lower()
        port = parts.port
    except ValueError:
        raise UrlError("URL no válida")
    if parts.scheme != "https":
        raise UrlError("solo se admiten URLs https://")
    if parts.username or parts.password or "@" in parts.netloc:
        raise UrlError("la URL no puede llevar credenciales")
    if port not in (None, 443):
        raise UrlError("puerto no permitido")
    if not host.isascii() or host not in ALLOWED_HOSTS:
        raise UrlError("dominio no permitido (solo YouTube)")
    segments = [s for s in parts.path.split("/") if s]
    vid = None
    if host == "youtu.be":
        if len(segments) == 1:
            vid = segments[0]
    else:
        if segments and segments[0] == "playlist":
            raise UrlError("las listas de reproducción no están permitidas")
        if segments == ["watch"]:
            vals = parse_qs(parts.query).get("v", [])
            vid = vals[0] if len(vals) == 1 else None
        elif len(segments) == 2 and segments[0] in PATH_KINDS:
            vid = segments[1]
    if not vid or not ID_RE.match(vid):
        raise UrlError("no se reconoce un vídeo en la URL")
    return vid, f"https://www.youtube.com/watch?v={vid}"


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def jobs_root() -> Path:
    p = get_settings().tmp_dir / "ytmp3"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _row(r) -> dict:
    d = dict(r)
    d["downloadable"] = d["status"] == "done" and bool(d.get("filename"))
    d.pop("url", None)
    return d


def submit(url: str, bitrate: int) -> dict:
    video_id, canon = validate_url(url)
    if bitrate not in BITRATES:
        raise UrlError(f"bitrate no válido (usa {', '.join(map(str, BITRATES))})")
    conn = db.connect()
    try:
        active = conn.execute("SELECT COUNT(*) c FROM ytmp3_jobs WHERE status IN ('queued','running')").fetchone()["c"]
        if active >= MAX_ACTIVE:
            raise UrlError("hay demasiadas descargas en cola; espera a que terminen")
        jid = uuid.uuid4().hex
        conn.execute("INSERT INTO ytmp3_jobs(id, video_id, url, bitrate, status, created_at) VALUES (?,?,?,?, 'queued', ?)",
                     (jid, video_id, canon, bitrate, _now()))
        row = conn.execute("SELECT * FROM ytmp3_jobs WHERE id=?", (jid,)).fetchone()
    finally:
        conn.close()
    _queue.put(jid)
    return _row(row)


def get_job(jid: str) -> dict | None:
    if not JOB_ID_RE.match(jid or ""):
        return None
    conn = db.connect()
    try:
        r = conn.execute("SELECT * FROM ytmp3_jobs WHERE id=?", (jid,)).fetchone()
        return _row(r) if r else None
    finally:
        conn.close()


def list_jobs(limit: int = 50) -> list[dict]:
    conn = db.connect()
    try:
        return [_row(r) for r in conn.execute("SELECT * FROM ytmp3_jobs ORDER BY created_at DESC, rowid DESC LIMIT ?", (limit,))]
    finally:
        conn.close()


def file_path(job: dict) -> Path:
    """Ruta del MP3 de un job terminado, resuelta y comprobada dentro del directorio de jobs."""
    return resolve_inside(jobs_root(), job["id"], job["filename"])


# ---------------------------------------------------------------- ejecución
def tool_env() -> dict[str, str]:
    env = dict(os.environ)
    tools = get_settings().yt_tools_dir
    if tools.is_dir():                         # yt-dlp actualizado sin reconstruir la imagen
        env["PYTHONPATH"] = f"{tools}{os.pathsep}{env['PYTHONPATH']}" if env.get("PYTHONPATH") else str(tools)
    env.setdefault("XDG_CACHE_HOME", str(get_settings().data_dir / "cache"))
    return env


def build_command(job: dict, workdir: Path) -> list[str]:
    """Lista de argumentos (nunca una cadena de shell). La URL va tras `--` y ya está canonizada."""
    cmd = [sys.executable, "-m", "yt_dlp", "--ignore-config", "--no-playlist", "--no-warnings", "--no-simulate",
           "--newline", "--progress", "--socket-timeout", "20", "--retries", "3", "--max-filesize", "300M",
           "--print", "title", "-x", "--audio-format", "mp3", "--audio-quality", f"{job['bitrate']}K",
           "-o", str(workdir / "%(id)s.%(ext)s")]
    if shutil.which("deno"):
        cmd += ["--js-runtimes", "deno"]
    return cmd + ["--", job["url"]]


def _set(jid: str, **fields) -> None:
    conn = db.connect()
    try:
        cols = ", ".join(f"{k}=?" for k in fields)
        conn.execute(f"UPDATE ytmp3_jobs SET {cols} WHERE id=?", (*fields.values(), jid))
    finally:
        conn.close()


_procs: dict[str, subprocess.Popen] = {}


def run_job(jid: str) -> None:
    conn = db.connect()
    try:
        r = conn.execute("SELECT * FROM ytmp3_jobs WHERE id=?", (jid,)).fetchone()
        if not r or r["status"] != "queued":
            return
        job = dict(r)
        conn.execute("UPDATE ytmp3_jobs SET status='running', started_at=? WHERE id=?", (_now(), jid))
    finally:
        conn.close()
    workdir = jobs_root() / jid
    workdir.mkdir(parents=True, exist_ok=True)
    title, lines, last_pct = None, [], -1
    timeout = get_settings().yt_timeout_minutes * 60
    timer = None
    try:
        proc = subprocess.Popen(build_command(job, workdir), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                text=True, errors="replace", env=tool_env(), cwd=str(workdir), shell=False)
        _procs[jid] = proc
        timer = threading.Timer(timeout, proc.kill)
        timer.start()
        for line in proc.stdout:
            line = line.rstrip()
            if not line:
                continue
            lines.append(line)
            lines[:] = lines[-12:]
            if line.startswith("[download]") and "%" in line:
                m = _PROGRESS.search(line)
                if m:
                    pct = min(95, int(float(m.group(1)) * 0.95))
                    if pct != last_pct:
                        last_pct = pct
                        _set(jid, progress=pct)
            elif line.startswith("[ExtractAudio]"):
                _set(jid, progress=97)
            elif not line.startswith("[") and title is None and not line.startswith(("WARNING", "ERROR", "Traceback")):
                title = line[:200]
                _set(jid, title=title)
        rc = proc.wait()
        current = get_job(jid)
        if current and current["status"] == "cancelled":
            return
        mp3 = sorted(workdir.glob("*.mp3"))
        if rc == 0 and mp3:
            _set(jid, status="done", progress=100, filename=mp3[0].name, finished_at=_now(), title=title or mp3[0].stem)
        else:
            err = next((l for l in reversed(lines) if l.startswith("ERROR")), lines[-1] if lines else f"salida {rc}")
            if rc < 0 and timer is not None and not timer.is_alive():
                err = "tiempo máximo excedido"
            _set(jid, status="error", error=err[:300], finished_at=_now())
    except Exception as exc:  # fallo al lanzar o leer el proceso
        _set(jid, status="error", error=f"{type(exc).__name__}: {exc}"[:300], finished_at=_now())
    finally:
        if timer:
            timer.cancel()
        _procs.pop(jid, None)


def delete_job(jid: str) -> bool:
    """Cancela (si está en cola o en marcha) y borra ficheros y registro. Devuelve False si no existe."""
    job = get_job(jid)
    if not job:
        return False
    if job["status"] in ("queued", "running"):
        _set(jid, status="cancelled", finished_at=_now())
        p = _procs.get(jid)
        if p and p.poll() is None:
            p.kill()
    shutil.rmtree(jobs_root() / jid, ignore_errors=True)
    if job["status"] not in ("queued", "running"):
        conn = db.connect()
        try:
            conn.execute("DELETE FROM ytmp3_jobs WHERE id=?", (jid,))
        finally:
            conn.close()
    return True


def cleanup_expired(now: datetime | None = None) -> int:
    """Borra ficheros de jobs terminados hace más de YT_TTL_MINUTES y directorios huérfanos. Devuelve cuántos."""
    s = get_settings()
    now = now or datetime.now(timezone.utc)
    limit = (now - timedelta(minutes=s.yt_ttl_minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")
    n = 0
    conn = db.connect()
    try:
        rows = conn.execute("SELECT id FROM ytmp3_jobs WHERE status IN ('done','error','cancelled') AND finished_at IS NOT NULL AND finished_at < ?", (limit,)).fetchall()
        for r in rows:
            shutil.rmtree(jobs_root() / r["id"], ignore_errors=True)
            conn.execute("UPDATE ytmp3_jobs SET status='expired', filename=NULL WHERE id=?", (r["id"],))
            n += 1
        known = {r["id"] for r in conn.execute("SELECT id FROM ytmp3_jobs")}
        cutoff = now.timestamp() - s.yt_ttl_minutes * 60
        for d in jobs_root().iterdir():
            if d.is_dir() and JOB_ID_RE.match(d.name) and d.name not in known and d.stat().st_mtime < cutoff:
                shutil.rmtree(d, ignore_errors=True)
                n += 1
    finally:
        conn.close()
    return n


# ---------------------------------------------------------------- workers
_queue: "queue.Queue[str | None]" = queue.Queue()
_threads: list[threading.Thread] = []


def worker_count() -> int:
    return get_settings().yt_concurrency


def _worker() -> None:
    while True:
        jid = _queue.get()
        if jid is None:
            return
        try:
            run_job(jid)
        except Exception:
            pass


def start() -> None:
    """Arranca los workers y reencola lo pendiente; lo que estaba en marcha al reiniciar se marca como error."""
    conn = db.connect()
    try:
        conn.execute("UPDATE ytmp3_jobs SET status='error', error='interrumpido por un reinicio', finished_at=? WHERE status='running'", (_now(),))
        pending = [r["id"] for r in conn.execute("SELECT id FROM ytmp3_jobs WHERE status='queued' ORDER BY created_at")]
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
    for i in range(worker_count()):
        t = threading.Thread(target=_worker, name=f"ytmp3-{i}", daemon=True)
        t.start()
        _threads.append(t)


def stop() -> None:
    for _ in _threads:
        _queue.put(None)
    for p in list(_procs.values()):
        if p.poll() is None:
            p.kill()
    _threads.clear()


def versions() -> dict:
    def run(cmd):
        try:
            return subprocess.run(cmd, capture_output=True, text=True, timeout=10, env=tool_env(), stdin=subprocess.DEVNULL).stdout.strip().splitlines()[0]
        except Exception:
            return "no disponible"
    return {
        "yt_dlp": run([sys.executable, "-m", "yt_dlp", "--version"]),
        "ffmpeg": run(["ffmpeg", "-version"]).replace("ffmpeg version ", "").split(" ")[0] if shutil.which("ffmpeg") else "no disponible",
        "deno": run(["deno", "--version"]).replace("deno ", "").split(" ")[0] if shutil.which("deno") else "no disponible",
    }
