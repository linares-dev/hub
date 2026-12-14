"""Meteo: lluvia en Barcelona, nieve y powder, aludes, carreteras al Pirineo y diario de esquí (solo accesible tras Authelia)."""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from fastapi.responses import Response

from ..db import get_db, get_db_ro
from ..services import appsettings, meteo, netfetch, scheduler

router = APIRouter(prefix="/api/meteo", tags=["meteo"])


def _sources(conn):
    st = {r["source"]: dict(r) for r in conn.execute("SELECT * FROM source_status")}
    def one(key, name, covers, lacks):
        d = st.get(key, {})
        err = d.get("last_error") if (d.get("last_error_at") or "") > (d.get("last_ok") or "") else None
        return {"id": key, "name": name, "last_ok": d.get("last_ok"), "last_error": err, "detail": d.get("detail"), "covers": covers, "lacks": lacks}
    return [one("om", "Open-Meteo", "lluvia en Barcelona y nieve por estación (previsión horaria a 7 días)", "nieve realmente caída (solo modelo) y espesores"),
            one("eaws", "Boletines de aludes (EAWS: ICGC, Aran, Andorra, Météo-France, Tirol, Suiza, Aosta)", "peligro máximo 1-5 por microrregión de las 13 estaciones", "texto del boletín y problemas de aludes (se enlaza al oficial)"),
            one("sct", "Servei Català de Trànsit", "incidencias y cortes en las carreteras catalanas vigiladas", "cadenas como campo propio; carreteras de Andorra")]


@router.get("/overview")
def overview(conn=Depends(get_db_ro, scope="function")):
    now = meteo.local_naive()
    try:
        rain = meteo.rain_today(meteo.fetch_rain(), f"{now:%Y-%m-%d}", appsettings.get_float(conn, "rain_min_mm"), appsettings.get_float(conn, "rain_min_prob"))
    except netfetch.FetchError as exc:
        rain = {"available": False, "reason": str(exc)}
    sts = meteo.stations_view(conn)
    roads = meteo.roads_view(conn)
    cuts = [{"road": r["road"], "n": sum(1 for i in r["incidents"] if i["kind"] in ("corte", "cadenas"))} for r in roads["roads"]]
    return {"settings": appsettings.all_settings(conn), "rain": rain, "stations": sts, "powder": [s for s in sts if s["snow"] and s["snow"]["powder"] and s["powder_alert"]],
            "roads_cuts": [c for c in cuts if c["n"]], "roads_available": roads["available"], "sources": _sources(conn)}


@router.get("/stations")
def stations(conn=Depends(get_db, scope="function")):
    return {"stations": meteo.stations_view(conn), "powder_cm": appsettings.get_float(conn, "powder_cm")}


@router.put("/stations/{sid}")
def station_put(sid: str, body: dict = Body(...), conn=Depends(get_db, scope="function")):
    try:
        return meteo.update_station(conn, sid, body)
    except KeyError:
        raise HTTPException(404, "estación no encontrada")
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@router.get("/stations/{sid}")
def station_detail(sid: str, conn=Depends(get_db, scope="function")):
    meteo.ensure_stations(conn)
    st = next((s for s in meteo.stations_view(conn) if s["id"] == sid), None)
    if not st:
        raise HTTPException(404, "estación no encontrada")
    return st


@router.get("/avalanche")
def avalanche(conn=Depends(get_db, scope="function")):
    return {"stations": [{"id": s["id"], "name": s["name"], "country": s["country"], **meteo.avalanche_for(conn, s)} for s in meteo.stations(conn)],
            "scale": meteo.DANGER}


@router.get("/roads")
def roads(conn=Depends(get_db, scope="function")):
    return meteo.roads_view(conn)


@router.post("/refresh", status_code=202)
def refresh(conn=Depends(get_db, scope="function")):
    for j in ("meteo_nieve", "meteo_aludes", "meteo_carreteras"):
        scheduler.run_async(j)
    return {"started": True}


# ---------------------------------------------------------------- diario de esquí
@router.get("/diary")
def diary(season: str | None = Query(None, pattern=r"^\d{4}-\d{4}$"), conn=Depends(get_db, scope="function")):
    rows = [dict(r) for r in conn.execute("SELECT * FROM ski_days ORDER BY day DESC, id DESC")]
    if season:
        rows = [r for r in rows if meteo.season_of(r["day"]) == season]
    return {"days": rows, "conditions": list(meteo.CONDITIONS)}


@router.get("/diary/summary")
def diary_summary(season: str | None = Query(None, pattern=r"^\d{4}-\d{4}$"), conn=Depends(get_db, scope="function")):
    return meteo.diary_summary(conn, season)


@router.get("/diary.csv")
def diary_csv(season: str | None = Query(None, pattern=r"^\d{4}-\d{4}$"), conn=Depends(get_db, scope="function")):
    return Response(meteo.diary_csv(conn, season), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": 'attachment; filename="diario-esqui.csv"'})


@router.post("/diary", status_code=201)
def diary_new(body: dict = Body(...), conn=Depends(get_db, scope="function")):
    try:
        v = meteo.validate_diary(body)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    now = meteo.iso(datetime.now(timezone.utc))
    cur = conn.execute("INSERT INTO ski_days(day, station_name, conditions, rating, spend_cents, notes, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
                       (v["day"], v["station_name"], v.get("conditions", "sin_dato"), v.get("rating"), v.get("spend_cents", 0), v.get("notes", ""), now, now))
    return dict(conn.execute("SELECT * FROM ski_days WHERE id=?", (cur.lastrowid,)).fetchone())


@router.put("/diary/{did}")
def diary_edit(did: int, body: dict = Body(...), conn=Depends(get_db, scope="function")):
    if not conn.execute("SELECT 1 FROM ski_days WHERE id=?", (did,)).fetchone():
        raise HTTPException(404, "día no encontrado")
    try:
        v = meteo.validate_diary(body, partial=True)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    if not v:
        raise HTTPException(422, "nada que cambiar")
    v["updated_at"] = meteo.iso(datetime.now(timezone.utc))
    conn.execute(f"UPDATE ski_days SET {', '.join(k + '=?' for k in v)} WHERE id=?", (*v.values(), did))
    return dict(conn.execute("SELECT * FROM ski_days WHERE id=?", (did,)).fetchone())


@router.delete("/diary/{did}", status_code=204)
def diary_del(did: int, conn=Depends(get_db, scope="function")):
    if not conn.execute("DELETE FROM ski_days WHERE id=?", (did,)).rowcount:
        raise HTTPException(404, "día no encontrado")
    return Response(status_code=204)
