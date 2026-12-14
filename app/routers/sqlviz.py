"""Esquema SQL: sube un script .sql, lo guarda y dibuja su esquema relacional.

El SQL NUNCA se ejecuta ni se envía a ninguna base de datos: solo se analiza como texto (app/services/sqlschema.py).
El script se guarda en la BD del Hub (hub.db, se copia con el backup) hasta que se borre desde la web."""
from __future__ import annotations

import hashlib
import json

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import Response

from ..config import get_settings
from ..db import get_db
from ..security import safe_filename
from ..services import sqlschema

router = APIRouter(prefix="/api/sqlviz", tags=["sqlviz"])
MAX_SCRIPTS = 50
_META = "id, name, size, dialect, tables_n, relations_n, created_at"


def decode_script(data: bytes) -> str:
    """Texto del script o 415 si parece binario. Acepta UTF-8 (con o sin BOM), UTF-16 con BOM y latin-1."""
    if data.startswith(b"\xff\xfe") or data.startswith(b"\xfe\xff"):
        try:
            return data.decode("utf-16")
        except UnicodeDecodeError:
            raise HTTPException(415, "el archivo no es texto SQL")
    if b"\x00" in data:
        raise HTTPException(415, "el archivo es binario, no un script SQL")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("latin-1")
    ctrl = sum(1 for ch in text[:200_000] if ch < " " and ch not in "\t\r\n\f")
    if ctrl > max(8, len(text[:200_000]) // 100):
        raise HTTPException(415, "el archivo no parece texto SQL")
    return text


def _row(r) -> dict:
    return {k: r[k] for k in r.keys() if k not in ("content", "schema_json")}


@router.get("/info")
def info():
    s = get_settings()
    return {"max_mb": min(s.sql_max_mb, s.max_upload_mb), "max_scripts": MAX_SCRIPTS, "executes": False}


@router.get("/scripts")
def list_scripts(conn=Depends(get_db, scope="function")):
    rows = conn.execute(f"SELECT {_META} FROM sql_scripts ORDER BY id DESC").fetchall()
    return {"scripts": [_row(r) for r in rows]}


@router.post("/scripts", status_code=201)
def upload(file: UploadFile = File(...), conn=Depends(get_db, scope="function")):
    """Función síncrona: FastAPI la ejecuta en un hilo, así el análisis (CPU) no bloquea al resto de peticiones."""
    limit = get_settings().sql_max_bytes
    data = file.file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, f"script demasiado grande (máx. {limit // (1024 * 1024)} MB)")
    if not data.strip():
        raise HTTPException(422, "el archivo está vacío")
    text = decode_script(data)
    digest = hashlib.sha256(data).hexdigest()
    dup = conn.execute(f"SELECT {_META} FROM sql_scripts WHERE sha256=?", (digest,)).fetchone()
    if dup:
        return {**_row(dup), "duplicate": True}
    if conn.execute("SELECT COUNT(*) FROM sql_scripts").fetchone()[0] >= MAX_SCRIPTS:
        raise HTTPException(409, f"ya hay {MAX_SCRIPTS} scripts guardados: borra alguno antes de subir otro")
    schema = sqlschema.build(text)
    if not schema["tables"]:
        raise HTTPException(422, "no se ha encontrado ninguna tabla (CREATE TABLE) en el script")
    name = safe_filename(file.filename or "esquema.sql")
    cur = conn.execute(
        "INSERT INTO sql_scripts(name, sha256, size, dialect, tables_n, relations_n, content, schema_json) VALUES (?,?,?,?,?,?,?,?)",
        (name, digest, len(data), schema["dialect"], schema["stats"]["tables"], schema["stats"]["relations"], text, json.dumps(schema, ensure_ascii=False)))
    row = conn.execute(f"SELECT {_META} FROM sql_scripts WHERE id=?", (cur.lastrowid,)).fetchone()
    return {**_row(row), "duplicate": False}


@router.get("/scripts/{script_id}")
def get_script(script_id: int, conn=Depends(get_db, scope="function")):
    r = conn.execute(f"SELECT {_META}, schema_json FROM sql_scripts WHERE id=?", (script_id,)).fetchone()
    if not r:
        raise HTTPException(404, "script no encontrado")
    return {"script": _row(r), "schema": json.loads(r["schema_json"])}


@router.get("/scripts/{script_id}/raw")
def raw_script(script_id: int, conn=Depends(get_db, scope="function")):
    r = conn.execute("SELECT name, content FROM sql_scripts WHERE id=?", (script_id,)).fetchone()
    if not r:
        raise HTTPException(404, "script no encontrado")
    name = safe_filename(r["name"])
    return Response(r["content"], media_type="text/plain; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.delete("/scripts/{script_id}", status_code=204)
def delete_script(script_id: int, conn=Depends(get_db, scope="function")):
    if conn.execute("DELETE FROM sql_scripts WHERE id=?", (script_id,)).rowcount == 0:
        raise HTTPException(404, "script no encontrado")
    return Response(status_code=204)
