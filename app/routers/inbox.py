"""Bandeja móvil <-> PC. Dos caras:
- PC (`/api/inbox/*`, por hub.lab con Authelia): ver, enviar, fijar, borrar, vincular móviles (QR) y revocar dispositivos.
- Móvil (`/inbox/m/*`, por drop.lab sin Authelia): página autocontenida + API con token de dispositivo (Bearer), con límites de uso.
Todo lo subido se guarda fuera de la carpeta servida, se sirve solo por id y siempre como descarga."""
from __future__ import annotations

import io
import secrets
import shutil
from pathlib import Path

import segno
from fastapi import APIRouter, Body, Depends, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, Response

from .. import db
from ..config import get_settings
from ..db import get_db
from ..security import client_ip, safe_filename
from ..services import inbox_svc as svc

router = APIRouter(tags=["inbox"])
MOBILE_DIR = Path(__file__).resolve().parent.parent.parent / "web" / "inbox_m"
ASSETS = {"app.js": "text/javascript", "app.css": "text/css", "manifest.webmanifest": "application/manifest+json",
          "fonts/anton-latin-400-normal.woff2": "font/woff2", "fonts/jetbrains-mono-latin-400-normal.woff2": "font/woff2",
          "fonts/jetbrains-mono-latin-700-normal.woff2": "font/woff2"}


# ------------------------------------------------------------------ utilidades
def _qr_svg(url: str) -> str:
    buf = io.BytesIO()
    segno.make(url, error="m").save(buf, kind="svg", scale=1, border=2, dark="#000000", light="#ffffff", xmldecl=False, svgns=True, nl=False, omitsize=True)
    return buf.getvalue().decode()


async def _store_upload(request: Request, direction: str, device_id: int | None) -> dict:
    """Lee el multipart DESPUÉS de autenticar, escribe a un temporal con tope de tamaño y solo entonces crea la fila (transacción corta)."""
    s = get_settings()
    form = await request.form(max_files=1, max_fields=4)
    upload = form.get("file")
    if upload is None or not hasattr(upload, "read"):
        raise HTTPException(422, "falta el archivo (campo «file»)")
    tmp_dir = s.tmp_dir / "inbox"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    tmp = tmp_dir / f"up-{secrets.token_hex(8)}"
    size = 0
    iid = None
    try:
        with open(tmp, "wb") as out:
            while chunk := await upload.read(1024 * 1024):
                size += len(chunk)
                if size > s.inbox_max_bytes:
                    raise HTTPException(413, f"archivo demasiado grande (máx. {s.inbox_max_mb} MB)")
                out.write(chunk)
        if size == 0:
            raise HTTPException(422, "el archivo está vacío")
        conn = db.connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            try:
                iid = svc.add_file_row(conn, direction, upload.filename or "archivo", size, device_id)
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK"); raise
            name = conn.execute("SELECT filename FROM inbox_items WHERE id=?", (iid,)).fetchone()["filename"]
        finally:
            conn.close()
        dest = svc.file_path(iid, name)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(tmp), dest)
        c2 = db.connect()
        try:
            return svc.item(c2, iid)
        finally:
            c2.close()
    except Exception:
        if iid is not None:                                   # la fila existe pero el fichero no llegó a su sitio
            c3 = db.connect()
            try:
                svc.delete_item(c3, iid)
            finally:
                c3.close()
        raise
    finally:
        tmp.unlink(missing_ok=True)


def _download(conn, item_id: int) -> FileResponse:
    r = conn.execute("SELECT kind, filename FROM inbox_items WHERE id=?", (item_id,)).fetchone()
    if not r or r["kind"] != "file":
        raise HTTPException(404, "no encontrado")
    path = svc.file_path(item_id, r["filename"])
    if not path.is_file():
        raise HTTPException(404, "el archivo ya no está")
    return FileResponse(path, media_type="application/octet-stream", filename=r["filename"], content_disposition_type="attachment")


def _push_new(conn, it: dict) -> None:
    """Aviso al móvil cuando el PC le deja algo (si ntfy no está configurado queda como simulado). Nunca rompe el envío."""
    try:
        from ..services import push
        what = {"file": f"archivo {it['title']}", "link": f"enlace {it['title']}", "text": "texto"}[it["kind"]]
        push.send(conn, "hub-bandeja", "Bandeja: nuevo desde el PC", what[:120], click=f"{get_settings().drop_url}/inbox/m/", key=f"inbox-{it['id']}")
    except Exception:
        pass


# ------------------------------------------------------------------ PC (hub.lab, Authelia)
@router.get("/api/inbox/items")
def pc_items(conn=Depends(get_db, scope="function")):
    return {"items": svc.list_items(conn), "rev": svc.revision(), "usage": svc.usage(conn), "devices": [dict(d) for d in svc.active_devices(conn)]}


@router.get("/api/inbox/rev")
def pc_rev():
    return {"rev": svc.revision()}


@router.post("/api/inbox/text", status_code=201)
def pc_text(body: dict = Body(...), conn=Depends(get_db, scope="function")):
    it = svc.add_text(conn, "pc2m", str(body.get("text", "")), None)
    _push_new(conn, it)
    return it


@router.post("/api/inbox/file", status_code=201)
async def pc_file(request: Request):
    it = await _store_upload(request, "pc2m", None)
    c = db.connect()
    try:
        _push_new(c, it)
    finally:
        c.close()
    return it


@router.get("/api/inbox/items/{item_id}/file")
def pc_download(item_id: int, conn=Depends(get_db, scope="function")):
    return _download(conn, item_id)


@router.patch("/api/inbox/items/{item_id}")
def pc_patch(item_id: int, body: dict = Body(...), conn=Depends(get_db, scope="function")):
    it = svc.update_item(conn, item_id, body.get("pinned") if isinstance(body.get("pinned"), bool) else None,
                         body.get("read") if isinstance(body.get("read"), bool) else None)
    if not it:
        raise HTTPException(404, "no encontrado")
    return it


@router.delete("/api/inbox/items/{item_id}", status_code=204)
def pc_delete(item_id: int, conn=Depends(get_db, scope="function")):
    if not svc.delete_item(conn, item_id):
        raise HTTPException(404, "no encontrado")
    return Response(status_code=204)


@router.post("/api/inbox/pair")
def pc_pair(conn=Depends(get_db, scope="function")):
    p = svc.create_pair_code(conn)
    url = f"{get_settings().drop_url}/inbox/m/#pair={p['code']}"
    return {"url": url, "svg": _qr_svg(url), "short_code": p["short_code"], "expires_in": p["expires_in"]}


@router.put("/api/inbox/devices/{device_id}")
def pc_rename(device_id: int, body: dict = Body(...), conn=Depends(get_db, scope="function")):
    name = " ".join(str(body.get("name", "")).split())[:40]
    if not name:
        raise HTTPException(422, "el nombre está vacío")
    cur = conn.execute("UPDATE inbox_devices SET name=? WHERE id=? AND revoked_at IS NULL", (name, device_id))
    if cur.rowcount != 1:
        raise HTTPException(404, "dispositivo no encontrado")
    return {"id": device_id, "name": name}


@router.delete("/api/inbox/devices/{device_id}", status_code=204)
def pc_revoke(device_id: int, conn=Depends(get_db, scope="function")):
    if not svc.revoke_device(conn, device_id):
        raise HTTPException(404, "dispositivo no encontrado")
    return Response(status_code=204)


# ------------------------------------------------------------------ Móvil (drop.lab, token de dispositivo)
def mobile_auth(request: Request):
    """Dependencia: bloqueo por IP, límite de uso, token válido y no revocado. Los fallos de token cuentan para el bloqueo temporal."""
    ip = client_ip(request)
    wait = svc.locked_seconds(ip)
    if wait:
        raise HTTPException(429, "demasiados intentos fallidos: espera unos minutos", headers={"Retry-After": str(wait)})
    if not svc.allow(f"ip:{ip}", svc.LIMIT_IP):
        raise HTTPException(429, "demasiadas peticiones", headers={"Retry-After": "30"})
    auth = request.headers.get("authorization", "")
    token = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
    conn = db.connect()
    try:
        dev = svc.authenticate(conn, token, ip)
    finally:
        conn.close()
    if not dev:
        svc.register_fail(ip)
        raise HTTPException(401, "dispositivo no vinculado o revocado", headers={"WWW-Authenticate": "Bearer"})
    if not svc.allow(f"tk:{dev['id']}", svc.LIMIT_TOKEN):
        raise HTTPException(429, "demasiadas peticiones", headers={"Retry-After": "30"})
    return dev


def _mobile_page() -> HTMLResponse:
    return HTMLResponse((MOBILE_DIR / "index.html").read_text(encoding="utf-8"))


@router.get("/inbox/m", include_in_schema=False)
def m_index_a():
    return _mobile_page()


@router.get("/inbox/m/", include_in_schema=False)
def m_index_b():
    return _mobile_page()


@router.get("/inbox/m/a/icon-180.png", include_in_schema=False)
def m_icon():
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (180, 180), (0, 0, 0))
    d = ImageDraw.Draw(im)
    red = (255, 42, 42)
    d.ellipse((38, 38, 142, 142), outline=red, width=6)
    for a, b in (((90, 12), (90, 50)), ((90, 130), (90, 168)), ((12, 90), (50, 90)), ((130, 90), (168, 90))):
        d.line((a, b), fill=red, width=6)
    d.rectangle((78, 78, 102, 102), fill=red)
    buf = io.BytesIO(); im.save(buf, "PNG")
    return Response(buf.getvalue(), media_type="image/png", headers={"Cache-Control": "public, max-age=86400"})


@router.get("/inbox/m/a/{name:path}", include_in_schema=False)
def m_asset(name: str):
    mt = ASSETS.get(name)
    if not mt:
        raise HTTPException(404, "no encontrado")
    return FileResponse(MOBILE_DIR / name, media_type=mt)


@router.post("/inbox/m/api/pair")
def m_pair(request: Request, body: dict = Body(...), conn=Depends(get_db, scope="function")):
    ip = client_ip(request)
    wait = svc.locked_seconds(ip)
    if wait:
        raise HTTPException(429, "demasiados intentos fallidos: espera unos minutos", headers={"Retry-After": str(wait)})
    if not svc.allow(f"pair:{ip}", 10):
        raise HTTPException(429, "demasiadas peticiones", headers={"Retry-After": "30"})
    return svc.redeem_pair_code(conn, str(body.get("code", "")), str(body.get("name", "")), ip)


@router.get("/inbox/m/api/rev")
def m_rev(dev=Depends(mobile_auth)):
    return {"rev": svc.revision()}


@router.get("/inbox/m/api/items")
def m_items(dev=Depends(mobile_auth), conn=Depends(get_db, scope="function")):
    return {"items": svc.list_items(conn), "rev": svc.revision(), "usage": svc.usage(conn), "device": dev["name"]}


@router.post("/inbox/m/api/text", status_code=201)
def m_text(body: dict = Body(...), dev=Depends(mobile_auth), conn=Depends(get_db, scope="function")):
    return svc.add_text(conn, "m2pc", str(body.get("text", "")), dev["id"])


@router.post("/inbox/m/api/file", status_code=201)
async def m_file(request: Request, dev=Depends(mobile_auth)):
    if not svc.allow(f"up:{dev['id']}", svc.LIMIT_UPLOAD):
        raise HTTPException(429, "demasiadas subidas seguidas", headers={"Retry-After": "30"})
    return await _store_upload(request, "m2pc", dev["id"])


@router.get("/inbox/m/api/items/{item_id}/file")
def m_download(item_id: int, dev=Depends(mobile_auth), conn=Depends(get_db, scope="function")):
    return _download(conn, item_id)


@router.patch("/inbox/m/api/items/{item_id}")
def m_patch(item_id: int, body: dict = Body(...), dev=Depends(mobile_auth), conn=Depends(get_db, scope="function")):
    it = svc.update_item(conn, item_id, body.get("pinned") if isinstance(body.get("pinned"), bool) else None,
                         body.get("read") if isinstance(body.get("read"), bool) else None)
    if not it:
        raise HTTPException(404, "no encontrado")
    return it


@router.delete("/inbox/m/api/items/{item_id}", status_code=204)
def m_delete(item_id: int, dev=Depends(mobile_auth), conn=Depends(get_db, scope="function")):
    if not svc.delete_item(conn, item_id):
        raise HTTPException(404, "no encontrado")
    return Response(status_code=204)


@router.post("/inbox/m/api/logout", status_code=204)
def m_logout(dev=Depends(mobile_auth), conn=Depends(get_db, scope="function")):
    svc.revoke_device(conn, dev["id"])
    return Response(status_code=204)
