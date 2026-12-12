from __future__ import annotations

from fastapi import APIRouter, File, Form, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response

from ..services import pdfops
from ..uploads import read_many, read_upload

router = APIRouter(prefix="/api/pdf", tags=["pdf"])


def _download(data: bytes, mime: str, name: str) -> Response:
    return Response(data, media_type=mime, headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.post("/info")
async def info(file: UploadFile = File(...)):
    _, data, name = await read_upload(file, ("pdf",))
    reader = await run_in_threadpool(pdfops.open_pdf, data)
    return {"name": name, "pages": len(reader.pages)}


@router.post("/merge")
async def merge(files: list[UploadFile] = File(...)):
    items = await read_many(files, ("pdf",))
    if len(items) < 2:
        return JSONResponse({"detail": "se necesitan al menos 2 PDFs"}, status_code=422)
    data = await run_in_threadpool(pdfops.merge, [i[1] for i in items])
    return _download(data, "application/pdf", "unido.pdf")


@router.post("/split")
async def split(file: UploadFile = File(...), ranges: str = Form(...), separate: bool = Form(False)):
    _, data, _ = await read_upload(file, ("pdf",))
    out, mime, ext = await run_in_threadpool(pdfops.split, data, ranges, separate)
    return _download(out, mime, f"dividido.{ext}")


@router.post("/reorder")
async def reorder(file: UploadFile = File(...), order: str = Form(...)):
    _, data, _ = await read_upload(file, ("pdf",))
    out = await run_in_threadpool(pdfops.reorder, data, order)
    return _download(out, "application/pdf", "reordenado.pdf")


@router.post("/extract-text")
async def extract_text(file: UploadFile = File(...)):
    _, data, name = await read_upload(file, ("pdf",))
    pages = await run_in_threadpool(pdfops.extract_text, data)
    return {"name": name, "pages": pages}


@router.post("/images-to-pdf")
async def images_to_pdf(files: list[UploadFile] = File(...)):
    items = await read_many(files, ("png", "jpeg"))
    out = await run_in_threadpool(pdfops.images_to_pdf, [i[1] for i in items])
    return _download(out, "application/pdf", "imagenes.pdf")
