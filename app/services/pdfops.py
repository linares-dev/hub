"""Operaciones sobre PDFs en memoria (nunca se escribe un nombre de usuario en el sistema de ficheros)."""
from __future__ import annotations

import io
import re
import zipfile

from fastapi import HTTPException
from pypdf import PdfReader, PdfWriter
from pypdf.errors import PdfReadError

MAX_PAGES = 2000


def open_pdf(data: bytes) -> PdfReader:
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise HTTPException(422, "el PDF está cifrado")
        n = len(reader.pages)
    except HTTPException:
        raise
    except (PdfReadError, Exception) as exc:  # pypdf lanza varios tipos según el daño
        raise HTTPException(422, "PDF no válido o dañado") from exc
    if n == 0 or n > MAX_PAGES:
        raise HTTPException(422, f"número de páginas no admitido (1-{MAX_PAGES})")
    return reader


def to_bytes(writer: PdfWriter) -> bytes:
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def merge(pdfs: list[bytes]) -> bytes:
    writer = PdfWriter()
    for data in pdfs:
        for page in open_pdf(data).pages:
            writer.add_page(page)
    return to_bytes(writer)


_RANGE = re.compile(r"^\s*(\d*)\s*(?:-\s*(\d*))?\s*$")


def parse_ranges(spec: str, total: int) -> list[list[int]]:
    """'1-3,5,8-' → [[1,2,3],[5],[8..total]] (páginas 1-based). Validación estricta."""
    if not spec or len(spec) > 200:
        raise HTTPException(422, "rango vacío o demasiado largo")
    out: list[list[int]] = []
    for part in spec.split(","):
        m = _RANGE.match(part)
        if not m or (m.group(1) == "" and (m.group(2) is None or m.group(2) == "")):
            raise HTTPException(422, f"rango no válido: '{part.strip()}'")
        if m.group(2) is None:                      # "5"
            a = b = int(m.group(1))
        else:
            a = int(m.group(1)) if m.group(1) else 1
            b = int(m.group(2)) if m.group(2) else total
        if a < 1 or b < 1 or a > total or b > total or a > b:
            raise HTTPException(422, f"rango fuera del documento (1-{total}): '{part.strip()}'")
        out.append(list(range(a, b + 1)))
    return out


def split(data: bytes, spec: str, separate: bool) -> tuple[bytes, str, str]:
    """Devuelve (contenido, tipo MIME, extensión). Con separate=True, un PDF por rango dentro de un ZIP."""
    reader = open_pdf(data)
    ranges = parse_ranges(spec, len(reader.pages))
    if not separate:
        writer = PdfWriter()
        for pages in ranges:
            for p in pages:
                writer.add_page(reader.pages[p - 1])
        return to_bytes(writer), "application/pdf", "pdf"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for i, pages in enumerate(ranges, 1):
            writer = PdfWriter()
            for p in pages:
                writer.add_page(reader.pages[p - 1])
            z.writestr(f"parte-{i:02d}_p{pages[0]}-{pages[-1]}.pdf", to_bytes(writer))
    return buf.getvalue(), "application/zip", "zip"


_ITEM = re.compile(r"^\s*(\d+)\s*(?:@\s*(-?\d+))?\s*$")


def parse_order(spec: str, total: int) -> list[tuple[int, int]]:
    """'3@90,1,2@-90' → [(3,90),(1,0),(2,270)]. Ángulos múltiplos de 90."""
    if not spec or len(spec) > 8000:
        raise HTTPException(422, "orden vacío o demasiado largo")
    items = []
    for part in spec.split(","):
        m = _ITEM.match(part)
        if not m:
            raise HTTPException(422, f"elemento no válido: '{part.strip()}'")
        page = int(m.group(1))
        angle = int(m.group(2)) if m.group(2) is not None else 0
        if page < 1 or page > total:
            raise HTTPException(422, f"página fuera del documento (1-{total}): {page}")
        if angle % 90 != 0:
            raise HTTPException(422, "el giro debe ser múltiplo de 90")
        items.append((page, angle % 360))
    if len(items) > MAX_PAGES:
        raise HTTPException(422, "demasiadas páginas")
    return items


def reorder(data: bytes, spec: str) -> bytes:
    reader = open_pdf(data)
    writer = PdfWriter()
    for page_no, angle in parse_order(spec, len(reader.pages)):
        page = writer.add_page(reader.pages[page_no - 1])
        if angle:
            page.rotate(angle)
    return to_bytes(writer)


def extract_text(data: bytes) -> list[dict]:
    reader = open_pdf(data)
    pages = []
    for i, page in enumerate(reader.pages, 1):
        try:
            text = page.extract_text() or ""
        except Exception:
            text = ""
        pages.append({"page": i, "text": text})
    return pages


def images_to_pdf(images: list[bytes]) -> bytes:
    from PIL import Image, ImageOps

    frames = []
    for raw in images:
        try:
            img = Image.open(io.BytesIO(raw))
            img = ImageOps.exif_transpose(img)
            if img.mode in ("RGBA", "LA", "P"):
                bg = Image.new("RGB", img.size, (255, 255, 255))
                rgba = img.convert("RGBA")
                bg.paste(rgba, mask=rgba.split()[-1])
                img = bg
            else:
                img = img.convert("RGB")
            if img.width * img.height > 60_000_000:
                raise HTTPException(422, "imagen demasiado grande")
            frames.append(img)
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(422, "imagen no válida o dañada") from exc
    buf = io.BytesIO()
    frames[0].save(buf, format="PDF", save_all=True, append_images=frames[1:], resolution=150.0)
    return buf.getvalue()
