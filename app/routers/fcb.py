"""FC Barcelona: API del PC (hub.lab, Authelia) y calendario .ics suscribible (drop.lab, token de calendario revocable)."""
from __future__ import annotations

import json
from datetime import timedelta

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request
from fastapi.responses import Response

from .. import db
from ..config import get_settings
from ..db import get_db, get_db_ro
from ..security import client_ip
from ..services import appsettings, fcb, fcb_sources as src, inbox_svc as lim, netfetch, scheduler
from .inbox import _qr_svg

router = APIRouter(tags=["fcb"])


def _ctx(conn):
    """Estado de las fuentes con lo que cubre cada una (honesto sobre lo que falta)."""
    s = get_settings()
    st = {r["source"]: dict(r) for r in conn.execute("SELECT * FROM source_status")}
    def one(key, name, has_key, covers, lacks):
        d = st.get(key, {})
        err = d.get("last_error") if (d.get("last_error_at") or "") > (d.get("last_ok") or "") else None      # un fallo antiguo ya superado no se enseña
        return {"id": key, "name": name, "configured": has_key, "last_ok": d.get("last_ok"), "last_error": err, "detail": d.get("detail"), "covers": covers, "lacks": lacks,
                "usage_today": netfetch.usage_today(key) if key in ("af", "fd", "ts") else None}
    return [
        one("ts", "TheSportsDB (clave pública)", True, "calendario parcial, resultados, cronología de goles, alineaciones, plantilla y tabla parciales", "calendario completo, lesionados, estadísticas finas; datos de la comunidad"),
        one("fd", "football-data.org", bool(s.football_data_token), "calendario y clasificación completos de Liga y Champions, plantilla y goleadores", "Copa y Supercopa, alineaciones, directo"),
        one("af", "API-Football", bool(s.api_football_key), "alineaciones, goles en directo, lesionados y estadísticas (100 peticiones/día)", "la clave gratuita puede no ver la temporada actual (se comprueba al probarla)"),
        one("rss", "RSS de prensa", True, "titulares de fichajes (solo título y enlace)", "datos estructurados"),
    ]


@router.get("/api/fcb/overview")
def overview(conn=Depends(get_db, scope="function")):
    now = fcb.iso(fcb.utcnow())
    nxt = conn.execute("SELECT * FROM fcb_matches WHERE kickoff>=? AND status NOT IN ('finished','cancelled') ORDER BY kickoff LIMIT 1", (fcb.iso(fcb.utcnow() - timedelta(hours=3)),)).fetchone()
    last = conn.execute("SELECT * FROM fcb_matches WHERE kickoff<? AND status='finished' ORDER BY kickoff DESC LIMIT 1", (now,)).fetchone()
    return {"next": fcb.public_match(conn, nxt, True) if nxt else None, "last": fcb.public_match(conn, last, True) if last else None,
            "settings": {k: v for k, v in appsettings.all_settings(conn).items() if k in ("match_mode", "match_ignores_quiet", "spoiler_free")},
            "sources": _ctx(conn), "has_matches": conn.execute("SELECT COUNT(*) FROM fcb_matches WHERE source!='sim'").fetchone()[0]}


@router.get("/api/fcb/matches")
def matches(scope: str = Query("all", pattern="^(upcoming|results|all)$"), comp: str = Query("", max_length=8), conn=Depends(get_db, scope="function")):
    now = fcb.iso(fcb.utcnow())
    q, args = "SELECT * FROM fcb_matches WHERE 1=1", []
    if scope == "upcoming":
        q += " AND status NOT IN ('finished') AND kickoff>=?"; args.append(fcb.iso(fcb.utcnow() - timedelta(hours=4)))
    elif scope == "results":
        q += " AND status='finished'"
    if comp:
        q += " AND competition=?"; args.append(comp)
    q += " ORDER BY kickoff " + ("DESC" if scope == "results" else "ASC") + " LIMIT 200"
    return {"matches": [fcb.public_match(conn, m) for m in conn.execute(q, args)], "now": now}


@router.get("/api/fcb/matches/{match_id}")
def match_detail(match_id: int, conn=Depends(get_db, scope="function")):
    m = conn.execute("SELECT * FROM fcb_matches WHERE id=?", (match_id,)).fetchone()
    if not m:
        raise HTTPException(404, "partido no encontrado")
    return fcb.public_match(conn, m, True)


@router.put("/api/fcb/matches/{match_id}/spoiler")
def match_spoiler(match_id: int, body: dict = Body(...), conn=Depends(get_db, scope="function")):
    """reveal: true muestra este partido aunque el modo sin spoilers esté activo; false lo oculta; null vuelve al ajuste global."""
    v = body.get("hide")
    if v not in (True, False, None):
        raise HTTPException(422, "«hide» debe ser verdadero, falso o nulo")
    cur = conn.execute("UPDATE fcb_matches SET spoiler=? WHERE id=?", (None if v is None else int(v), match_id))
    if cur.rowcount != 1:
        raise HTTPException(404, "partido no encontrado")
    return fcb.public_match(conn, conn.execute("SELECT * FROM fcb_matches WHERE id=?", (match_id,)).fetchone(), True)


@router.get("/api/fcb/standings")
def standings(comp: str = Query("LL", pattern="^(LL|UCL)$"), conn=Depends(get_db, scope="function")):
    if appsettings.get_bool(conn, "spoiler_free"):
        return {"hidden": True, "rows": [], "note": "Oculta por el modo sin spoilers: la tabla revelaría resultados."}
    rows = conn.execute("SELECT * FROM fcb_standings WHERE competition=? ORDER BY rank", (comp,)).fetchall()
    return {"hidden": False, "rows": [dict(r) for r in rows], "partial": any(r["partial"] for r in rows), "source": rows[0]["source"] if rows else None,
            "updated_at": rows[0]["updated_at"] if rows else None}


@router.get("/api/fcb/squad")
def squad(conn=Depends(get_db, scope="function")):
    rows = [dict(r) for r in conn.execute("SELECT * FROM fcb_squad ORDER BY CASE position WHEN 'Goalkeeper' THEN 0 WHEN 'Defence' THEN 1 WHEN 'Midfield' THEN 2 WHEN 'Offence' THEN 3 ELSE 4 END, name")]
    for r in rows:
        r["stats"] = json.loads(r["stats"]) if r["stats"] else None
    af = bool(get_settings().api_football_key)
    hide_stats = appsettings.get_bool(conn, "spoiler_free")
    if hide_stats:
        for r in rows:
            r["stats"] = None
    return {"players": rows, "partial": bool(rows) and rows[0]["source"] == "ts", "injuries_available": af,
            "note": None if af else "Lesionados, sancionados y estadísticas por jugador: no disponible (necesita la clave de API-Football).", "stats_hidden": hide_stats}


@router.get("/api/fcb/news")
def news(transfers: bool = False, conn=Depends(get_db, scope="function")):
    rows = [dict(r) for r in conn.execute("SELECT url, title, published, source FROM fcb_news ORDER BY COALESCE(published, fetched_at) DESC LIMIT 300")]
    if transfers:
        rows = [r for r in rows if src.TRANSFER_WORDS.search(r["title"])]
    return {"news": rows[:60]}


@router.get("/api/fcb/coverage")
def coverage(conn=Depends(get_db, scope="function")):
    rows = [dict(r) for r in conn.execute("SELECT ts, match_uid, what, source, ok, note FROM fcb_coverage WHERE source != 'sim' ORDER BY id DESC LIMIT 100")]
    return {"log": rows}


@router.post("/api/fcb/sync", status_code=202)
def sync_now():
    if not scheduler.run_async("fcb_sync"):
        raise HTTPException(409, "ya se está sincronizando")
    return {"started": True}


@router.post("/api/fcb/probe-af")
def probe_af(conn=Depends(get_db_ro, scope="function")):
    """Prueba la clave de API-Football y deja constancia de qué ve (temporada actual, alineaciones) para decidir si merece la pena."""
    if not get_settings().api_football_key:
        return {"configured": False, "message": "pendiente de clave (API_FOOTBALL_KEY)"}
    out = {"configured": True}
    try:
        st = src.af_status()
        out["account"] = {"plan": (st.get("subscription") or {}).get("plan"), "requests_today": (st.get("requests") or {}).get("current"), "limit_day": (st.get("requests") or {}).get("limit_day")}
        ms = src.af_matches(fcb.season_year())
        out["fixtures_current_season"] = len(ms)
        out["sees_current_season"] = len(ms) > 0
        fcb.coverage(conn, None, "API-Football ve la temporada actual", "af", len(ms) > 0, f"{len(ms)} partidos en {fcb.season_year()}")
        netfetch.mark_source("af", True, f"{len(ms)} partidos")
    except Exception as exc:
        out["error"] = str(exc)[:200]
        fcb.coverage(conn, None, "API-Football ve la temporada actual", "af", False, str(exc))
        netfetch.mark_source("af", False, "sondeo", str(exc))
    return out


# ------------------------------------------------------------------ simulación (pruebas)
@router.post("/api/fcb/sim")
def sim(body: dict = Body(...), conn=Depends(get_db, scope="function")):
    try:
        res = fcb.sim_action(conn, str(body.get("action", "")))
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    sent = []
    m = conn.execute("SELECT id FROM fcb_matches WHERE source='sim'").fetchone()
    if m:
        sent = fcb.process_notifications(conn, m["id"])
    return {**res, "avisos": sent}


# ------------------------------------------------------------------ tokens del calendario
@router.get("/api/fcb/cal-tokens")
def cal_tokens(conn=Depends(get_db, scope="function")):
    rows = conn.execute("SELECT id, name, created_at, last_used_at, last_ip FROM fcb_cal_tokens WHERE revoked_at IS NULL ORDER BY id").fetchall()
    return {"tokens": [dict(r) for r in rows], "base": f"{get_settings().drop_url}/fcb/calendar.ics"}


@router.post("/api/fcb/cal-tokens", status_code=201)
def cal_token_new(body: dict = Body(...), conn=Depends(get_db, scope="function")):
    try:
        t = fcb.create_cal_token(conn, str(body.get("name", "")))
    except ValueError as exc:
        raise HTTPException(409, str(exc))
    url = f"{get_settings().drop_url}/fcb/calendar.ics?token={t['token']}"
    return {"id": t["id"], "name": t["name"], "url": url, "svg": _qr_svg(url)}


@router.delete("/api/fcb/cal-tokens/{tid}", status_code=204)
def cal_token_revoke(tid: int, conn=Depends(get_db, scope="function")):
    cur = conn.execute("UPDATE fcb_cal_tokens SET revoked_at=? WHERE id=? AND revoked_at IS NULL", (fcb.iso(fcb.utcnow()), tid))
    if cur.rowcount != 1:
        raise HTTPException(404, "suscripción no encontrada")
    return Response(status_code=204)


# ------------------------------------------------------------------ calendario .ics (público por drop.lab, con token)
@router.get("/fcb/calendar.ics", include_in_schema=False)
def calendar_ics(request: Request, token: str = Query("", max_length=120)):
    ip = client_ip(request)
    wait = lim.locked_seconds(ip)
    if wait:
        raise HTTPException(429, "demasiados intentos fallidos", headers={"Retry-After": str(wait)})
    if not lim.allow(f"ics:{ip}", 60):
        raise HTTPException(429, "demasiadas peticiones", headers={"Retry-After": "30"})
    conn = db.connect()
    try:
        if not fcb.auth_cal_token(conn, token, ip):
            lim.register_fail(ip)
            raise HTTPException(401, "token de calendario no válido o revocado")
        body = fcb.build_ics(conn)
    finally:
        conn.close()
    return Response(body, media_type="text/calendar; charset=utf-8", headers={"Cache-Control": "no-cache", "Content-Disposition": 'inline; filename="fcb.ics"'})
