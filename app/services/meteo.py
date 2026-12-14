"""Meteo: lluvia en Barcelona, nieve y powder por estación, peligro de aludes, carreteras al Pirineo y diario de esquí.

Fuentes (todas abiertas, con caché y límite de ritmo; lo que falta se dice «no disponible», nunca se inventa):
- Open-Meteo (previsión; sin clave, uso no comercial).
- Boletines de aludes oficiales publicados por EAWS (static.avalanche.report): ICGC (Pirineo catalán), Aran, Andorra, Météo-France, Tirol, Suiza y Valle de Aosta.
- Servei Català de Trànsit (incidencias abiertas en GML).
"""
from __future__ import annotations

import csv
import io
import json
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

from . import appsettings, netfetch, push, scheduler

OM_URL = "https://api.open-meteo.com/v1/forecast"
EAWS_URL = "https://static.avalanche.report/eaws_bulletins/{day}/{day}-{cc}.ratings.json"
SCT_URL = "https://www.gencat.cat/transit/opendata/incidenciesGML.xml"
BCN = (41.3874, 2.1686)

# id, nombre, país, lat, lon, altitud de referencia (m), fichero EAWS, microrregión, web, alerta de powder
# Las microrregiones se calcularon el 2026-12-14 con la geometría oficial de EAWS (punto dentro de polígono). Altitudes y coordenadas
# son aproximadas y editables (la altitud solo sirve para elegir a qué cota se pide la previsión).
STATIONS = [
    ("baqueira", "Baqueira Beret", "ES", 42.705, 0.955, 2000, "ES-CT-L", "ES-CT-L-01", "https://www.baqueira.es/", 0),
    ("lamolina", "La Molina", "ES", 42.337, 1.947, 2100, "ES-CT", "ES-CT-VN", "https://www.lamolina.com/", 1),
    ("masella", "Masella", "ES", 42.351, 1.903, 2100, "ES-CT", "ES-CT-VN", "https://www.masella.com/", 1),
    ("boitaull", "Boí Taüll", "ES", 42.50, 0.87, 2400, "ES-CT", "ES-CT-RF", "https://www.boitaullresort.com/", 0),
    ("portaine", "Port Ainé", "ES", 42.43, 1.13, 2000, "ES-CT", "ES-CT-PA", "https://www.skipallars.com/", 0),
    ("espot", "Espot", "ES", 42.575, 1.07, 1900, "ES-CT", "ES-CT-PA", "https://www.espotesqui.com/", 0),
    ("grandvalira", "Grandvalira", "AD", 42.577, 1.667, 2100, "AD", "AD-01", "https://www.grandvalira.com/", 1),
    ("palarinsal", "Pal Arinsal", "AD", 42.555, 1.485, 2100, "AD", "AD-02", "https://www.vallnord.com/", 1),
    ("chamonix", "Chamonix", "FR", 45.92, 6.87, 2000, "FR", "FR-03", "https://www.chamonix.com/", 0),
    ("valthorens", "Val Thorens", "FR", 45.298, 6.58, 2800, "FR", "FR-10", "https://www.valthorens.com/", 0),
    ("stanton", "St. Anton", "AT", 47.13, 10.27, 2200, "AT-07", "AT-07-07", "https://www.stantonamarlberg.com/", 0),
    ("zermatt", "Zermatt", "CH", 46.02, 7.75, 3000, "CH", "CH-4222", "https://www.zermatt.ch/", 0),
    ("cervinia", "Cervinia", "IT", 45.93, 7.63, 2800, "IT-23", "IT-23-AO-20", "https://www.cervinia.it/", 0),
]
ZONES = {   # nombres de las zonas del boletín del ICGC (el código EAWS equivale al orden 1..7 de su boletín; cuadra con la geografía de cada estación)
    "ES-CT-L-04": "Aran - Franja Nord Pallaresa", "ES-CT-RF": "Ribagorçana - Vall Fosca", "ES-CT-PA": "Pallaresa", "ES-CT-PP": "Perafita-Puigpedrós",
    "ES-CT-VN": "Vessant Nord Cadí-Moixeró", "ES-CT-PR": "Prepirineu", "ES-CT-TF": "Ter-Freser", "ES-CT-L-01": "Nord i centre de l'Aran",
    "ES-CT-L-02": "Límit sud de l'Aran", "ES-CT-L-03": "Vessant sud de l'Aran",
}
DANGER = {0: "Sin valoración (sin nieve o fuera de temporada)", 1: "1 · Débil", 2: "2 · Limitado", 3: "3 · Notable", 4: "4 · Fuerte", 5: "5 · Muy fuerte"}
AVAL_LINK = {"ES-CT": "https://bpa.icgc.cat/", "ES-CT-L": "https://bpa.icgc.cat/", "AD": "https://www.avalanches.org/", "FR": "https://meteofrance.com/meteo-montagne",
             "AT-07": "https://www.avalanches.org/", "CH": "https://www.avalanches.org/", "IT-23": "https://www.avalanches.org/"}
# Auditoría del estado de pistas y remontes (2026-12-14): ninguna estación ofrece un dato abierto y automatizable de forma lícita.
PISTES = {
    "lamolina": "la web protege el acceso con el captcha de Cloudflare Turnstile y no se salta",
    "baqueira": "la web responde 403 a los clientes automáticos",
    "masella": "sin API ni datos abiertos; la web solo enseña estaciones meteorológicas incrustadas",
    "grandvalira": "no se encontró una API pública; la página de estado probada devolvió 404",
    "palarinsal": "web dinámica sin API pública localizada",
}
PISTES_DEFAULT = "sin API pública ni datos abiertos conocidos (no auditada a fondo)"
WATCH_ROADS = ("C-16", "C-17", "N-260", "N-145", "C-14", "N-152", "N-230", "C-28", "C-13", "L-500")
ROAD_NOTES = {"C-16": "Barcelona – Berga – Túnel del Cadí – Puigcerdà", "C-17": "Barcelona – Vic – Ripoll – Ribes de Freser", "N-260": "Eix Pirinenc: Collada de Toses y Puigcerdà – La Seu d'Urgell",
              "N-145": "La Seu d'Urgell – Andorra", "C-14": "La Seu d'Urgell – Tremp – Lleida", "N-152": "Ribes de Freser – Collada de Toses – Puigcerdà", "N-230": "Vielha – Vall d'Aran",
              "C-28": "Port de la Bonaigua – Val d'Aran", "C-13": "Pallars (Sort – Esterri – Llavorsí)", "L-500": "Accés a Boí Taüll (Vall de Boí)"}
CONDITIONS = ("polvo", "primavera", "dura", "helada", "mojada", "transformada", "sin_dato")
SEVERITY = {"corte": 0, "cadenas": 1, "meteo": 2, "restriccion": 3, "retencion": 4, "otra": 5}


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def iso(d: datetime) -> str:
    return d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def local_naive() -> datetime:
    return scheduler.now().replace(tzinfo=None)


# ------------------------------------------------------------------ estaciones
def ensure_stations(conn) -> None:
    for i, (sid, name, cc, lat, lon, elev, rcc, rid, link, powder) in enumerate(STATIONS):
        conn.execute("INSERT OR IGNORE INTO meteo_stations(id, name, country, lat, lon, elev, region_cc, region_id, link, powder_alert, sort) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                     (sid, name, cc, lat, lon, elev, rcc, rid, link, powder, i))


def stations(conn, only_enabled: bool = False) -> list[dict]:
    ensure_stations(conn)
    q = "SELECT * FROM meteo_stations" + (" WHERE enabled=1" if only_enabled else "") + " ORDER BY sort, name"
    return [dict(r) for r in conn.execute(q)]


def update_station(conn, sid: str, patch: dict) -> dict:
    ensure_stations(conn)
    row = conn.execute("SELECT * FROM meteo_stations WHERE id=?", (sid,)).fetchone()
    if not row:
        raise KeyError(sid)
    sets, args = [], []
    for k, v in patch.items():
        if k in ("powder_alert", "enabled"):
            if not isinstance(v, bool):
                raise ValueError(f"{k} debe ser verdadero o falso")
            sets.append(f"{k}=?"); args.append(int(v))
        elif k == "elev":
            if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= 4800:
                raise ValueError("elev debe ser una altitud entera entre 0 y 4800 m")
            sets.append("elev=?"); args.append(v)
        else:
            raise ValueError(f"campo no editable: {k}")
    if not sets:
        raise ValueError("nada que cambiar")
    conn.execute(f"UPDATE meteo_stations SET {', '.join(sets)} WHERE id=?", (*args, sid))
    return dict(conn.execute("SELECT * FROM meteo_stations WHERE id=?", (sid,)).fetchone())


# ------------------------------------------------------------------ estado guardado
def state_get(conn, key: str):
    r = conn.execute("SELECT value, updated_at FROM meteo_state WHERE key=?", (key,)).fetchone()
    return (json.loads(r["value"]), r["updated_at"]) if r else (None, None)


def state_put(conn, key: str, value) -> None:
    conn.execute("INSERT INTO meteo_state(key, value, updated_at) VALUES (?,?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
                 (key, json.dumps(value, separators=(",", ":")), iso(utcnow())))


# ------------------------------------------------------------------ previsión de nieve (Open-Meteo)
def refresh_forecasts(conn) -> str:
    sts = stations(conn, only_enabled=True)
    if not sts:
        return "sin estaciones activas"
    params = {"latitude": ",".join(str(s["lat"]) for s in sts), "longitude": ",".join(str(s["lon"]) for s in sts), "elevation": ",".join(str(s["elev"]) for s in sts),
              "hourly": "snowfall,temperature_2m,precipitation", "daily": "snowfall_sum,temperature_2m_max,temperature_2m_min,precipitation_sum",
              "timezone": "Europe/Madrid", "past_days": 1, "forecast_days": 7}
    try:
        r = netfetch.fetch(OM_URL, params=params, ttl=50 * 60, source="om", timeout=25)
        data = r.json()
        if isinstance(data, dict):
            if data.get("error"):
                raise netfetch.FetchError(f"Open-Meteo: {data.get('reason', 'error')}"[:200])
            data = [data]
        if not isinstance(data, list) or len(data) != len(sts):
            raise netfetch.FetchError("Open-Meteo devolvió un número de estaciones distinto del pedido")
        for s, d in zip(sts, data):
            if "hourly" not in d or "daily" not in d:
                raise netfetch.FetchError("respuesta de Open-Meteo sin datos horarios")
            keep = {"fetched": r.fetched_at, "elevation": d.get("elevation"), "hourly": {k: d["hourly"][k] for k in ("time", "snowfall", "temperature_2m", "precipitation")},
                    "daily": {k: d["daily"][k] for k in ("time", "snowfall_sum", "temperature_2m_max", "temperature_2m_min", "precipitation_sum")}}
            conn.execute("INSERT INTO meteo_forecast(station_id, fetched_at, data) VALUES (?,?,?) ON CONFLICT(station_id) DO UPDATE SET fetched_at=excluded.fetched_at, data=excluded.data",
                         (s["id"], r.fetched_at or iso(utcnow()), json.dumps(keep, separators=(",", ":"))))
        netfetch.mark_source("om", True, f"{len(sts)} estaciones")
        return f"{len(sts)} estaciones" + (" (caché caducada)" if r.stale else "")
    except netfetch.FetchError as exc:
        netfetch.mark_source("om", False, error=str(exc))
        raise


def _sum_window(times, values, start: datetime, end: datetime) -> float:
    """Suma los valores horarios cuya hora (fin del intervalo, hora de Madrid) cae en (start, end]."""
    tot = 0.0
    for t, v in zip(times, values):
        if v is None:
            continue
        d = datetime.fromisoformat(t)
        if start < d <= end:
            tot += v
    return round(tot, 1)


def snow_summary(data: dict, now: datetime, powder_cm: float) -> dict:
    h, d = data["hourly"], data["daily"]
    sn = h["snowfall"]
    out = {"last24": _sum_window(h["time"], sn, now - timedelta(hours=24), now),
           "next24": _sum_window(h["time"], sn, now, now + timedelta(hours=24)),
           "next48": _sum_window(h["time"], sn, now, now + timedelta(hours=48)),
           "next72": _sum_window(h["time"], sn, now, now + timedelta(hours=72)),
           "next7d": _sum_window(h["time"], sn, now, now + timedelta(days=7))}
    out["powder"] = out["next24"] >= powder_cm
    nxt = [(t, v or 0) for t, v in zip(h["time"], h["temperature_2m"]) if now < datetime.fromisoformat(t) <= now + timedelta(hours=24)]
    out["tmin24"] = min((v for _, v in nxt), default=None)
    out["days"] = [{"day": day, "snow": s, "tmax": mx, "tmin": mn, "precip": p} for day, s, mx, mn, p in
                   zip(d["time"], d["snowfall_sum"], d["temperature_2m_max"], d["temperature_2m_min"], d["precipitation_sum"])]
    out["fetched"] = data.get("fetched")
    out["elevation"] = data.get("elevation")
    return out


def station_snow(conn, st: dict, now: datetime | None = None) -> dict | None:
    r = conn.execute("SELECT data FROM meteo_forecast WHERE station_id=?", (st["id"],)).fetchone()
    if not r:
        return None
    return snow_summary(json.loads(r["data"]), now or local_naive(), appsettings.get_float(conn, "powder_cm"))


def powder_check(conn, now: datetime | None = None) -> str:
    """Aviso de powder solo para las estaciones marcadas y con el umbral configurado (por defecto 20 cm en 24 h)."""
    now = now or local_naive()
    thr = appsettings.get_float(conn, "powder_cm")
    sent, hits = 0, []
    for st in stations(conn, only_enabled=True):
        if not st["powder_alert"]:
            continue
        s = station_snow(conn, st, now)
        if not s or s["next24"] < thr:
            continue
        hits.append(f"{st['name']} {s['next24']:g} cm")
        msg = (f"{s['next24']:g} cm de nieve nueva previstos en 24 h (a {st['elev']} m; {s['next48']:g} cm en 48 h, {s['next72']:g} cm en 72 h). "
               f"Temperatura mínima prevista {s['tmin24']:g} °C." if s["tmin24"] is not None else f"{s['next24']:g} cm de nieve nueva previstos en 24 h.")
        res = push.send(conn, "hub-meteo", f"Powder en {st['name']}: {s['next24']:g} cm en 24 h", msg, priority=4, click="/meteo", tags=["snowflake"], key=f"powder:{st['id']}:{now:%Y-%m-%d}")
        sent += res["status"] in ("sent", "dry-run", "held")
    return f"umbral {thr:g} cm/24 h: " + (", ".join(hits) if hits else "ninguna estación lo supera") + f" · avisos nuevos: {sent}"


# ------------------------------------------------------------------ lluvia en Barcelona
def fetch_rain() -> dict:
    params = {"latitude": BCN[0], "longitude": BCN[1], "hourly": "precipitation,precipitation_probability", "daily": "precipitation_sum,precipitation_probability_max",
              "timezone": "Europe/Madrid", "forecast_days": 4}
    r = netfetch.fetch(OM_URL, params=params, ttl=30 * 60, source="om", timeout=20)
    d = r.json()
    if d.get("error") or "daily" not in d:
        raise netfetch.FetchError(f"Open-Meteo: {d.get('reason', 'sin datos diarios')}"[:200])
    netfetch.mark_source("om", True, "Barcelona")
    return {"daily": d["daily"], "hourly": d["hourly"], "fetched": r.fetched_at, "stale": r.stale}


def _ranges(hours: list[int]) -> str:
    if not hours:
        return ""
    out, start, prev = [], hours[0], hours[0]
    for h in hours[1:] + [None]:
        if h is not None and h == prev + 1:
            prev = h
            continue
        out.append(f"{start:02d}:00" if start == prev else f"de {start:02d}:00 a {prev + 1:02d}:00")
        if h is not None:
            start = prev = h
    return ", ".join(out)


def rain_today(data: dict, day: str, min_mm: float, min_prob: float) -> dict:
    d = data["daily"]
    if day not in d["time"]:
        return {"day": day, "available": False}
    i = d["time"].index(day)
    mm, prob = d["precipitation_sum"][i] or 0.0, d["precipitation_probability_max"][i] or 0
    h = data["hourly"]
    wet = [datetime.fromisoformat(t).hour for t, p in zip(h["time"], h["precipitation"]) if t.startswith(day) and (p or 0) >= 0.2]
    return {"day": day, "available": True, "mm": round(mm, 1), "prob": prob, "rains": mm >= min_mm and prob >= min_prob, "hours": _ranges(wet),
            "days": [{"day": t, "mm": a, "prob": b} for t, a, b in zip(d["time"], d["precipitation_sum"], d["precipitation_probability_max"])]}


def rain_check(conn, now: datetime | None = None) -> str:
    """Aviso matinal: solo si va a llover. Si no, no se manda nada (y se deja constancia en el detalle de la tarea)."""
    now = now or local_naive()
    if not appsettings.get_bool(conn, "rain_alert"):
        return "aviso de lluvia desactivado"
    r = rain_today(fetch_rain(), f"{now:%Y-%m-%d}", appsettings.get_float(conn, "rain_min_mm"), appsettings.get_float(conn, "rain_min_prob"))
    if not r["available"]:
        return "sin previsión para hoy"
    if not r["rains"]:
        return f"no llueve hoy en Barcelona ({r['mm']:g} mm, prob. {r['prob']:g} %): sin aviso"
    when = f" Sobre todo {r['hours']}." if r["hours"] else ""
    res = push.send(conn, "hub-meteo", "Hoy llueve en Barcelona", f"{r['mm']:g} mm previstos, probabilidad máxima {r['prob']:g} %.{when} Coge paraguas.", priority=3,
                    click="/meteo", tags=["umbrella"], key=f"rain:{now:%Y-%m-%d}")
    return f"llueve hoy ({r['mm']:g} mm, {r['prob']:g} %): aviso {res['status']}"


# ------------------------------------------------------------------ aludes (EAWS / ICGC)
def refresh_avalanche(conn, now: datetime | None = None) -> str:
    """Valoración máxima de peligro por microrregión. El boletín que rige hoy está en la carpeta del día siguiente a su publicación (16:00 UTC)."""
    now = now or utcnow()
    folder = (now + timedelta(hours=8)).date()
    ccs = sorted({s["region_cc"] for s in stations(conn, only_enabled=True)})
    got, errs = {}, []
    for cc in ccs:
        for back in (0, 1):                                     # si la carpeta de hoy aún no existe, la del día anterior
            day = (folder - timedelta(days=back)).isoformat()
            try:
                r = netfetch.fetch(EAWS_URL.format(day=day, cc=cc), ttl=2 * 3600, source="eaws", timeout=20)
            except netfetch.FetchError as exc:
                errs.append(f"{cc}: {exc}"); break
            if r.status == 404:
                continue
            try:
                ratings = r.json()["maxDangerRatings"]
            except (ValueError, KeyError, TypeError):
                errs.append(f"{cc}: boletín con formato inesperado"); break
            got[cc] = {"day": day, "ratings": {k: v for k, v in ratings.items() if ":" not in k}}
            break
        else:
            errs.append(f"{cc}: sin boletín publicado")
    if got:
        state_put(conn, "avalanche", {"cc": got, "errors": errs})
        netfetch.mark_source("eaws", not errs, f"{len(got)}/{len(ccs)} boletines", "; ".join(errs))
    elif errs:
        netfetch.mark_source("eaws", False, error="; ".join(errs))
        raise netfetch.FetchError("; ".join(errs)[:300])
    return f"{len(got)}/{len(ccs)} boletines" + (f" · fallos: {'; '.join(errs)}" if errs else "")


def avalanche_for(conn, st: dict) -> dict:
    data, updated = state_get(conn, "avalanche")
    base = {"station": st["id"], "region": st["region_id"], "zone": ZONES.get(st["region_id"]), "link": AVAL_LINK.get(st["region_cc"])}
    if not data or st["region_cc"] not in data["cc"]:
        return {**base, "available": False, "reason": "boletín no disponible todavía"}
    b = data["cc"][st["region_cc"]]
    if st["region_id"] not in b["ratings"]:
        return {**base, "available": False, "reason": "la microrregión no aparece en el boletín de hoy"}
    lvl = b["ratings"][st["region_id"]]
    return {**base, "available": True, "level": lvl, "label": DANGER.get(lvl, str(lvl)), "bulletin_day": b["day"], "updated_at": updated}


# ------------------------------------------------------------------ carreteras (Servei Català de Trànsit)
def parse_sct(xml_bytes: bytes) -> list[dict]:
    head = xml_bytes[:4096].decode("utf-8", "replace").upper()
    if "<!DOCTYPE" in head or "<!ENTITY" in head:
        raise netfetch.FetchError("XML con DTD rechazado")
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError as exc:
        raise netfetch.FetchError(f"XML de trànsit no válido: {exc}")
    out = []
    for el in root.iter():
        if not el.tag.endswith("mct2_v_afectacions_data"):
            continue
        f = {c.tag.split("}")[-1]: (c.text or "").strip() for c in el}
        out.append({"road": f.get("carretera", "").upper().replace(" ", ""), "pk_from": f.get("pk_inici", ""), "pk_to": f.get("pk_fi", ""), "cause": f.get("causa", ""),
                    "description": f.get("descripcio", ""), "detail": f.get("cap_a", ""), "direction": f.get("sentit", ""), "level": f.get("nivell", ""),
                    "type": f.get("descripcio_tipus", ""), "tipus": f.get("tipus", ""), "since": f.get("data", "")})
    return out


def classify_road(r: dict) -> str:
    d = f"{r['description']} {r['cause']} {r['detail']} {r['type']}".lower()
    desc = r["description"].lower()
    if "caden" in d:
        return "cadenas"
    if "tallada" in desc:
        return "corte"
    if r["tipus"] == "5" or r["type"].lower().startswith("meter") or "boira" in d or "neu" in desc or "gel" in desc:
        return "meteo"
    if "restringida" in desc:
        return "restriccion"
    if "retenci" in d or "intensa" in desc:
        return "retencion"
    return "otra"


def refresh_roads(conn) -> str:
    try:
        r = netfetch.fetch(SCT_URL, ttl=270, source="sct", respect_robots=True, timeout=25)
        rows = parse_sct(r.body)
    except netfetch.FetchError as exc:
        netfetch.mark_source("sct", False, error=str(exc))
        raise
    watched = []
    for x in rows:
        if x["road"] in WATCH_ROADS:
            x["kind"] = classify_road(x)
            watched.append(x)
    watched.sort(key=lambda x: (SEVERITY[x["kind"]], x["road"]))
    state_put(conn, "roads", {"incidents": watched, "total_feed": len(rows)})
    netfetch.mark_source("sct", True, f"{len(watched)} incidencias en las carreteras vigiladas de {len(rows)}")
    return f"{len(watched)} incidencias en las carreteras vigiladas ({len(rows)} en el feed)" + (" (caché caducada)" if r.stale else "")


def roads_view(conn) -> dict:
    data, updated = state_get(conn, "roads")
    roads = []
    for code in WATCH_ROADS:
        inc = [x for x in (data or {}).get("incidents", []) if x["road"] == code]
        roads.append({"road": code, "note": ROAD_NOTES[code], "incidents": inc, "worst": min((x["kind"] for x in inc), key=lambda k: SEVERITY[k], default=None)})
    return {"available": data is not None, "updated_at": updated, "roads": roads,
            "chains_note": "El feed del SCT no tiene un campo de cadenas: solo se detectan si la incidencia las menciona en su texto.",
            "andorra": {"available": False, "reason": "sin fuente abierta verificada (la web de Andorra Mobilitat no respondió a las pruebas)"}}


# ------------------------------------------------------------------ estaciones: vista combinada
def stations_view(conn, now: datetime | None = None) -> list[dict]:
    out = []
    for st in stations(conn):
        snow = station_snow(conn, st, now)
        out.append({**{k: st[k] for k in ("id", "name", "country", "elev", "powder_alert", "enabled", "link")}, "snow": snow, "avalanche": avalanche_for(conn, st),
                    "pistes": {"available": False, "reason": PISTES.get(st["id"], PISTES_DEFAULT), "link": st["link"]}})
    return out


# ------------------------------------------------------------------ diario de esquí
def season_of(day: str) -> str:
    y, m = int(day[:4]), int(day[5:7])
    return f"{y}-{y + 1}" if m >= 8 else f"{y - 1}-{y}"


_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def validate_diary(body: dict, partial: bool = False) -> dict:
    out: dict = {}
    if "day" in body or not partial:
        day = body.get("day")
        if not isinstance(day, str) or not _DAY.match(day):
            raise ValueError("day debe ser una fecha AAAA-MM-DD")
        try:
            datetime.strptime(day, "%Y-%m-%d")
        except ValueError:
            raise ValueError("day no es una fecha real")
        if day > (local_naive() + timedelta(days=1)).strftime("%Y-%m-%d"):
            raise ValueError("el día no puede estar en el futuro")
        out["day"] = day
    if "station_name" in body or not partial:
        n = body.get("station_name")
        if not isinstance(n, str) or not 1 <= len(n.strip()) <= 60:
            raise ValueError("station_name debe tener entre 1 y 60 caracteres")
        out["station_name"] = n.strip()
    if "conditions" in body:
        if body["conditions"] not in CONDITIONS:
            raise ValueError("conditions no válida: " + ", ".join(CONDITIONS))
        out["conditions"] = body["conditions"]
    if "rating" in body:
        v = body["rating"]
        if v is not None and (isinstance(v, bool) or not isinstance(v, int) or not 1 <= v <= 5):
            raise ValueError("rating debe ser un entero de 1 a 5 (o vacío)")
        out["rating"] = v
    if "spend_cents" in body:
        v = body["spend_cents"]
        if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= 1_000_000:
            raise ValueError("spend_cents debe ser un entero de céntimos entre 0 y 1.000.000")
        out["spend_cents"] = v
    if "notes" in body:
        v = body["notes"]
        if not isinstance(v, str) or len(v) > 500:
            raise ValueError("notes admite hasta 500 caracteres")
        out["notes"] = v.strip()
    return out


def diary_summary(conn, season: str | None = None) -> dict:
    rows = [dict(r) for r in conn.execute("SELECT * FROM ski_days ORDER BY day")]
    seasons = sorted({season_of(r["day"]) for r in rows}, reverse=True)
    season = season or (seasons[0] if seasons else season_of(f"{local_naive():%Y-%m-%d}"))
    sel = [r for r in rows if season_of(r["day"]) == season]
    by_station, by_cond, by_month = {}, {}, {}
    for r in sel:
        s = by_station.setdefault(r["station_name"], {"station": r["station_name"], "days": 0, "spend_cents": 0})
        s["days"] += 1; s["spend_cents"] += r["spend_cents"]
        by_cond[r["conditions"]] = by_cond.get(r["conditions"], 0) + 1
        by_month[r["day"][:7]] = by_month.get(r["day"][:7], 0) + 1
    spend = sum(r["spend_cents"] for r in sel)
    rated = [r["rating"] for r in sel if r["rating"]]
    return {"season": season, "seasons": seasons, "days": len(sel), "stations": len(by_station), "spend_cents": spend, "avg_spend_cents": round(spend / len(sel)) if sel else 0,
            "avg_rating": round(sum(rated) / len(rated), 1) if rated else None, "first": sel[0]["day"] if sel else None, "last": sel[-1]["day"] if sel else None,
            "by_station": sorted(by_station.values(), key=lambda x: (-x["days"], x["station"])), "by_conditions": by_cond, "by_month": dict(sorted(by_month.items()))}


def _csv_cell(v) -> str:
    s = "" if v is None else str(v)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s       # evita que una hoja de cálculo ejecute una «fórmula» de las notas


def diary_csv(conn, season: str | None = None) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(["dia", "estacion", "condiciones", "valoracion", "gasto_eur", "notas"])
    for r in conn.execute("SELECT * FROM ski_days ORDER BY day, id"):
        if season and season_of(r["day"]) != season:
            continue
        w.writerow([r["day"], _csv_cell(r["station_name"]), r["conditions"], r["rating"] or "", f"{r['spend_cents'] / 100:.2f}", _csv_cell(r["notes"])])
    return buf.getvalue()


# ------------------------------------------------------------------ tareas
def _j_nieve() -> str:
    from .. import db
    conn = db.connect()
    try:
        a = refresh_forecasts(conn)
        return f"{a} · {powder_check(conn)}"
    finally:
        conn.close()


def _j_lluvia() -> str:
    from .. import db
    conn = db.connect()
    try:
        return rain_check(conn)
    finally:
        conn.close()


def _j_aludes() -> str:
    from .. import db
    conn = db.connect()
    try:
        return refresh_avalanche(conn)
    finally:
        conn.close()


def _j_carreteras() -> str:
    from .. import db
    conn = db.connect()
    try:
        return refresh_roads(conn)
    finally:
        conn.close()


def register_jobs() -> None:
    scheduler.register("meteo_lluvia", "Meteo: aviso matinal de lluvia en Barcelona (07:30)", _j_lluvia, at="07:30", grace=3 * 3600, group="meteo")
    scheduler.register("meteo_nieve", "Meteo: previsión de nieve y alerta de powder", _j_nieve, every=3 * 3600, group="meteo")
    scheduler.register("meteo_aludes", "Meteo: peligro de aludes (boletines oficiales)", _j_aludes, every=3 * 3600, group="meteo")
    scheduler.register("meteo_carreteras", "Meteo: carreteras al Pirineo (SCT)", _j_carreteras, every=600, group="meteo")
