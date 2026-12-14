"""Quitar fondo: sube una imagen, se procesa en local y se descarga como PNG/WebP transparente. Todo caduca solo (BG_TTL_MINUTES)."""
from __future__ import annotations

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel

from ..config import get_settings
from ..security import safe_filename
from ..services import bgengine as E
from ..services import bgremove as svc

router = APIRouter(prefix="/api/bgremove", tags=["bgremove"])

METHOD_INFO = [
    {"id": "auto", "label": "Automático", "desc": "Prueba varios métodos y se queda con el que mejor pasa la comprobación."},
    {"id": "silueta", "label": "Equilibrado", "desc": "IA (U²-Net recortado, 44 MB). Buen punto medio; ~3 s."},
    {"id": "isnet-general-use", "label": "Calidad", "desc": "IA (ISNet, 179 MB, entrada 1024 px). Mejores bordes; ~7 s y más memoria."},
    {"id": "u2netp", "label": "Rápido", "desc": "IA ligera (4,6 MB). ~1 s; falla más con sujetos complejos."},
    {"id": "color", "label": "Por color", "desc": "Solo para fondos lisos: borra el color del borde y lo conectado con él. Instantáneo."},
]


def _job_or_404(jid: str) -> dict:
    job = svc.get_job(jid)
    if not job:
        raise HTTPException(404, "imagen no encontrada (puede haber caducado)")
    return job


@router.get("/info")
def info():
    s = get_settings()
    return {"methods": METHOD_INFO, "models": svc.model_status(), "edges": list(E.EDGES), "ttl_minutes": s.bg_ttl_minutes,
            "max_mb": s.max_upload_mb, "max_mpixels": s.bg_max_mpixels, "formats": ["png", "webp"], "queue_max": svc.MAX_QUEUED, "stored_max": svc.MAX_STORED}


@router.post("/models/install", status_code=202)
def install_models():
    return {"started": svc.install_models()}


@router.get("/jobs")
def list_jobs():
    return {"jobs": svc.list_jobs()}


@router.post("/jobs", status_code=202)
def create_job(file: UploadFile = File(...), method: str = Form("auto"), tol: int = Form(32), edge: str = Form("natural")):
    """Función síncrona (hilo): la lectura y la validación de la imagen no bloquean al resto."""
    limit = get_settings().max_upload_bytes
    data = file.file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, f"archivo demasiado grande (máx. {get_settings().max_upload_mb} MB)")
    if not data:
        raise HTTPException(422, "el archivo está vacío")
    try:
        return svc.submit(data, file.filename or "imagen", method, tol, edge)
    except svc.JobError as exc:
        raise HTTPException(415 if "formato no admitido" in str(exc) else 422, str(exc))


@router.get("/jobs/{job_id}")
def get_job(job_id: str):
    return _job_or_404(job_id)


class Reprocess(BaseModel):
    method: str = "auto"
    tol: int = 32
    edge: str = "natural"


@router.post("/jobs/{job_id}/reprocess", status_code=202)
def reprocess(job_id: str, body: Reprocess):
    _job_or_404(job_id)
    try:
        return svc.reprocess(job_id, body.method, body.tol, body.edge)
    except LookupError as exc:
        raise HTTPException(404, str(exc))
    except svc.JobError as exc:
        raise HTTPException(409 if "procesando" in str(exc) or "original" in str(exc) else 422, str(exc))


@router.get("/jobs/{job_id}/original")
def original(job_id: str):
    job = _job_or_404(job_id)
    path = svc.original_path(job)
    if not path.is_file():
        raise HTTPException(410, "la imagen original ya no está en el servidor")
    return FileResponse(path, media_type=svc.MIME[job["in_kind"]])


@router.get("/jobs/{job_id}/result")
def result(job_id: str, format: str = "png", trim: bool = False, download: bool = False):
    job = _job_or_404(job_id)
    if job["status"] != "done":
        raise HTTPException(409, "el resultado aún no está listo" if job["status"] in ("queued", "running") else "este trabajo no tiene resultado")
    try:
        body, mime = svc.download_bytes(job, format, trim)
    except svc.JobError as exc:
        raise HTTPException(422, str(exc))
    except LookupError as exc:
        raise HTTPException(410, str(exc))
    headers = {"Cache-Control": "no-store"}
    if download:
        stem = safe_filename(job["name"].rsplit(".", 1)[0], "imagen")
        headers["Content-Disposition"] = f'attachment; filename="{stem}-sin-fondo.{format}"'
    return Response(body, media_type=mime, headers=headers)


@router.delete("/jobs/{job_id}", status_code=204)
def delete_job(job_id: str):
    if not svc.delete_job(job_id):
        raise HTTPException(404, "imagen no encontrada")
    return Response(status_code=204)
