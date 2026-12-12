from __future__ import annotations

from fastapi import APIRouter, HTTPException
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from pydantic import BaseModel

from ..config import get_settings
from ..security import safe_filename
from ..services import ytqueue

router = APIRouter(prefix="/api/ytmp3", tags=["ytmp3"])


class JobIn(BaseModel):
    url: str
    bitrate: int = 192


def _job_or_404(jid: str) -> dict:
    job = ytqueue.get_job(jid)
    if not job:
        raise HTTPException(404, "descarga no encontrada")
    return job


@router.get("/info")
async def info():
    s = get_settings()
    v = await run_in_threadpool(ytqueue.versions)
    return {**v, "bitrates": list(ytqueue.BITRATES), "ttl_minutes": s.yt_ttl_minutes, "concurrency": s.yt_concurrency}


@router.post("/jobs", status_code=202)
def create_job(body: JobIn):
    try:
        return ytqueue.submit(body.url, body.bitrate)
    except ytqueue.UrlError as exc:
        raise HTTPException(422, str(exc))


@router.get("/jobs")
def list_jobs():
    return {"jobs": ytqueue.list_jobs()}


@router.get("/jobs/{job_id}")
def get_job(job_id: str):
    return _job_or_404(job_id)


@router.get("/jobs/{job_id}/file")
def download(job_id: str):
    job = _job_or_404(job_id)
    if not job["downloadable"]:
        raise HTTPException(409, "la descarga aún no está lista (o ha caducado)")
    path = ytqueue.file_path(job)
    if not path.is_file():
        raise HTTPException(410, "el archivo ya no existe")
    name = safe_filename(job.get("title") or "audio", "audio") + ".mp3"
    return FileResponse(path, media_type="audio/mpeg", filename=name)


@router.delete("/jobs/{job_id}", status_code=204)
def delete_job(job_id: str):
    if not ytqueue.delete_job(job_id):
        raise HTTPException(404, "descarga no encontrada")
