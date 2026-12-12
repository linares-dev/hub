"""Lectura de subidas con límite de tamaño y validación del tipo real (magic bytes)."""
from __future__ import annotations

from fastapi import HTTPException, UploadFile

from .config import get_settings
from .security import safe_filename

PNG = b"\x89PNG\r\n\x1a\n"
JPEG = b"\xff\xd8\xff"


def sniff(data: bytes) -> str | None:
    """Tipo real según los primeros bytes: 'pdf', 'png', 'jpeg' o None. El nombre y el Content-Type no cuentan."""
    if data[:1024].lstrip(b"\x00\t\r\n ")[:5] == b"%PDF-":
        return "pdf"
    if data.startswith(PNG):
        return "png"
    if data.startswith(JPEG):
        return "jpeg"
    return None


async def read_upload(f: UploadFile, kinds: tuple[str, ...]) -> tuple[str, bytes, str]:
    """Devuelve (tipo, contenido, nombre saneado). Error 413 si excede el límite, 415 si el tipo no coincide."""
    limit = get_settings().max_upload_bytes
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await f.read(1024 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > limit:
            raise HTTPException(413, f"archivo demasiado grande (máx. {get_settings().max_upload_mb} MB)")
        chunks.append(chunk)
    data = b"".join(chunks)
    kind = sniff(data)
    if kind is None or kind not in kinds:
        raise HTTPException(415, "tipo de archivo no permitido (se espera " + "/".join(kinds) + ")")
    return kind, data, safe_filename(f.filename or "archivo")


async def read_many(files: list[UploadFile], kinds: tuple[str, ...], max_files: int = 50):
    if not files:
        raise HTTPException(422, "falta al menos un archivo")
    if len(files) > max_files:
        raise HTTPException(422, f"demasiados archivos (máx. {max_files})")
    total_limit = get_settings().max_upload_bytes
    out, used = [], 0
    for f in files:
        item = await read_upload(f, kinds)
        used += len(item[1])
        if used > total_limit:
            raise HTTPException(413, "el conjunto de archivos supera el límite de subida")
        out.append(item)
    return out
