from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from .. import db

router = APIRouter()


@router.get("/health")
def health():
    """200 solo si la BD responde y el esquema está migrado."""
    try:
        conn = db.connect()
        try:
            conn.execute("SELECT 1").fetchone()
            version = db.schema_version(conn)
        finally:
            conn.close()
    except Exception as exc:
        return JSONResponse({"status": "error", "db": "error", "detail": type(exc).__name__}, status_code=503)
    return {"status": "ok", "db": "ok", "schema": version}
