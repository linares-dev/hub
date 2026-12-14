"""Ops Hub · Snippets & Runbooks. El Markdown se guarda tal cual; el navegador lo dibuja construyendo nodos DOM
(nunca innerHTML), así que no existe un camino para inyectar HTML/JS."""
from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from ..db import get_db

router = APIRouter(prefix="/api/ops", tags=["ops"])

TAG_RE = re.compile(r"^[\w.\-]{1,30}$")
MAX_BODY = 50_000
KINDS = ("snippet", "runbook")


class SnippetIn(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    kind: str = "snippet"
    body: str = Field(max_length=MAX_BODY)
    tags: list[str] = Field(default_factory=list, max_length=10)


def _clean(s: SnippetIn) -> SnippetIn:
    s.title = s.title.strip()
    if not s.title:
        raise HTTPException(422, "el título no puede estar vacío")
    if s.kind not in KINDS:
        raise HTTPException(422, "kind debe ser snippet o runbook")
    if not s.body.strip():
        raise HTTPException(422, "el contenido no puede estar vacío")
    tags = []
    for t in s.tags:
        t = t.strip().lower().lstrip("#")
        if not TAG_RE.match(t):
            raise HTTPException(422, f"etiqueta no válida: {t!r} (letras, números, punto, guion; máx. 30)")
        if t not in tags:
            tags.append(t)
    s.tags = tags
    return s


def _tags(conn, ids: list[int]) -> dict[int, list[str]]:
    out: dict[int, list[str]] = {i: [] for i in ids}
    if ids:
        marks = ",".join("?" * len(ids))
        for r in conn.execute(f"SELECT snippet_id, tag FROM ops_snippet_tags WHERE snippet_id IN ({marks}) ORDER BY tag", ids):
            out[r["snippet_id"]].append(r["tag"])
    return out


def _full(conn, sid: int) -> dict:
    r = conn.execute("SELECT * FROM ops_snippets WHERE id=?", (sid,)).fetchone()
    if not r:
        raise HTTPException(404, "no encontrado")
    d = dict(r)
    d["tags"] = _tags(conn, [sid])[sid]
    return d


def _like(term: str) -> str:
    return "%" + term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


@router.get("/snippets")
def list_snippets(q: str | None = Query(default=None, max_length=100), tag: str | None = Query(default=None, max_length=300), kind: str | None = None,
                  limit: int = Query(100, ge=1, le=500), conn=Depends(get_db, scope="function")):
    sql, args = "SELECT id, title, kind, substr(body,1,200) AS preview, updated_at FROM ops_snippets s WHERE 1=1", []
    if kind:
        if kind not in KINDS:
            raise HTTPException(422, "kind no válido")
        sql += " AND kind=?"; args.append(kind)
    if q and q.strip():
        like = _like(q.strip())
        sql += " AND (title LIKE ? ESCAPE '\\' OR body LIKE ? ESCAPE '\\' OR EXISTS (SELECT 1 FROM ops_snippet_tags t WHERE t.snippet_id=s.id AND t.tag LIKE ? ESCAPE '\\'))"
        args += [like, like, like]
    for t in [x.strip().lower().lstrip("#") for x in (tag or "").split(",") if x.strip()][:5]:
        sql += " AND EXISTS (SELECT 1 FROM ops_snippet_tags t WHERE t.snippet_id=s.id AND t.tag=?)"; args.append(t)
    rows = conn.execute(sql + " ORDER BY updated_at DESC, id DESC LIMIT ?", (*args, limit)).fetchall()
    tags = _tags(conn, [r["id"] for r in rows])
    return {"snippets": [{**dict(r), "tags": tags[r["id"]]} for r in rows]}


@router.get("/tags")
def list_tags(conn=Depends(get_db, scope="function")):
    return {"tags": [dict(r) for r in conn.execute("SELECT tag, COUNT(*) AS count FROM ops_snippet_tags GROUP BY tag ORDER BY count DESC, tag")]}


@router.post("/snippets", status_code=201)
def create_snippet(s: SnippetIn, conn=Depends(get_db, scope="function")):
    s = _clean(s)
    cur = conn.execute("INSERT INTO ops_snippets(title, kind, body) VALUES (?,?,?)", (s.title, s.kind, s.body))
    conn.executemany("INSERT INTO ops_snippet_tags(snippet_id, tag) VALUES (?,?)", [(cur.lastrowid, t) for t in s.tags])
    return _full(conn, cur.lastrowid)


@router.get("/snippets/{sid}")
def get_snippet(sid: int, conn=Depends(get_db, scope="function")):
    return _full(conn, sid)


@router.put("/snippets/{sid}")
def update_snippet(sid: int, s: SnippetIn, conn=Depends(get_db, scope="function")):
    _full(conn, sid)
    s = _clean(s)
    conn.execute("UPDATE ops_snippets SET title=?, kind=?, body=?, updated_at=strftime('%Y-%m-%dT%H:%M:%SZ','now') WHERE id=?", (s.title, s.kind, s.body, sid))
    conn.execute("DELETE FROM ops_snippet_tags WHERE snippet_id=?", (sid,))
    conn.executemany("INSERT INTO ops_snippet_tags(snippet_id, tag) VALUES (?,?)", [(sid, t) for t in s.tags])
    return _full(conn, sid)


@router.delete("/snippets/{sid}", status_code=204)
def delete_snippet(sid: int, conn=Depends(get_db, scope="function")):
    _full(conn, sid)
    conn.execute("DELETE FROM ops_snippets WHERE id=?", (sid,))
