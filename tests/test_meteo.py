"""Meteo con respuestas reales guardadas (Open-Meteo, boletines EAWS, feed del SCT) y una red simulada."""
import json
import re
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app import db
from app.config import get_settings
from app.services import appsettings, inbox_svc, meteo, netfetch, push, scheduler

FIX = Path(__file__).parent / "fixtures"
DROP = {"host": "drop.lab.home.arpa"}
NOW = datetime(2026, 12, 14, 12, 0)                                   # hora local de Madrid, sin zona
SNOWY = datetime(2026, 12, 17, 12, 0)                                 # día en que el modelo sí prevé algo de nieve
CALLS: list[str] = []
BCN = {}


def _load(name):
    return json.loads((FIX / name).read_text())


def fake(url, headers, timeout):
    CALLS.append(url)
    q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
    if "open-meteo.com" in url:
        if q["latitude"][0].startswith("41.3874"):
            return 200, json.dumps(BCN.get("data") or _load("om_bcn.json")).encode()
        base = _load("om_stations.json")
        n = len(q["latitude"][0].split(","))
        return 200, json.dumps([base[i % 3] for i in range(n)]).encode()
    m = re.search(r"/eaws_bulletins/(\d{4}-\d{2}-\d{2})/\1-([A-Za-z0-9-]+)\.ratings\.json", url)
    if m:
        day, cc = m.groups()
        if day != BCN.get("bulletin_day", "2026-12-15"):
            return 404, b""
        return 200, (FIX / f"ratings_{cc}.json").read_bytes()
    if url.endswith("gencat.cat/robots.txt"):
        return 200, b"User-agent: *\nDisallow: /diari/\n"
    if "incidenciesGML" in url:
        return 200, (FIX / "sct_incidencies.xml").read_bytes()
    return 404, b""


@pytest.fixture(autouse=True)
def red(monkeypatch, env):
    monkeypatch.setattr(netfetch, "transport", fake)
    monkeypatch.setattr(netfetch, "MIN_INTERVAL", {})
    monkeypatch.setattr(netfetch, "DEFAULT_INTERVAL", 0)
    monkeypatch.setattr(scheduler, "now", lambda: datetime(2026, 12, 14, 12, 0, tzinfo=scheduler.tz()))
    CALLS.clear(); BCN.clear()
    inbox_svc.reset_limits()
    yield
    monkeypatch.setattr(netfetch, "transport", None)


@pytest.fixture
def conn(env):
    c = db.connect()
    yield c
    c.close()


@pytest.fixture
def ntfy(monkeypatch, env):
    monkeypatch.setenv("NTFY_URL", "http://ntfy.test"); monkeypatch.setenv("NTFY_TOKEN", "tk"); get_settings.cache_clear()
    out = []
    monkeypatch.setattr(push, "_post", lambda topic, title, msg, prio, click, tags: out.append((topic, title, msg, prio)))
    return out


def rainy(mm=6.2, prob=80, hours=(14, 15, 16, 17), day=0):
    d = _load("om_bcn.json")
    d["daily"]["precipitation_sum"][day] = mm
    d["daily"]["precipitation_probability_max"][day] = prob
    d["hourly"]["precipitation"] = [(0.8 if i // 24 == day and i % 24 in hours else 0.0) for i in range(len(d["hourly"]["time"]))]
    return d


# ---------------------------------------------------------------- estaciones y ajustes
def test_trece_estaciones_con_su_region_y_powder_solo_en_las_cuatro_principales(conn):
    sts = {s["id"]: s for s in meteo.stations(conn)}
    assert len(sts) == 13
    assert {k for k, s in sts.items() if s["powder_alert"]} == {"lamolina", "masella", "grandvalira", "palarinsal"}
    esperado = {"baqueira": ("ES-CT-L", "ES-CT-L-01"), "lamolina": ("ES-CT", "ES-CT-VN"), "masella": ("ES-CT", "ES-CT-VN"), "boitaull": ("ES-CT", "ES-CT-RF"), "portaine": ("ES-CT", "ES-CT-PA"),
                "espot": ("ES-CT", "ES-CT-PA"), "grandvalira": ("AD", "AD-01"), "palarinsal": ("AD", "AD-02"), "chamonix": ("FR", "FR-03"), "valthorens": ("FR", "FR-10"),
                "stanton": ("AT-07", "AT-07-07"), "zermatt": ("CH", "CH-4222"), "cervinia": ("IT-23", "IT-23-AO-20")}
    assert {k: (s["region_cc"], s["region_id"]) for k, s in sts.items()} == esperado


def test_ajustes_numericos_validan_rango_y_tipo(conn):
    appsettings.put(conn, "powder_cm", 15)
    assert appsettings.get_float(conn, "powder_cm") == 15.0 and appsettings.all_settings(conn)["powder_cm"] == 15.0
    for k, bad in (("powder_cm", 0), ("powder_cm", 999), ("powder_cm", "20"), ("powder_cm", True), ("rain_min_prob", 101), ("rain_min_mm", -1), ("rain_alert", 1)):
        with pytest.raises(ValueError):
            appsettings.put(conn, k, bad)
    assert appsettings.get_float(conn, "powder_cm") == 15.0


def test_editar_estacion(client):
    assert client.put("/api/meteo/stations/espot", json={"powder_alert": True}).json()["powder_alert"] == 1
    assert client.put("/api/meteo/stations/espot", json={"elev": 2100}).json()["elev"] == 2100
    assert client.put("/api/meteo/stations/espot", json={"enabled": False}).json()["enabled"] == 0
    for body in ({"powder_alert": "si"}, {"elev": 9000}, {"elev": 2000.5}, {"lat": 1}, {}):
        assert client.put("/api/meteo/stations/espot", json=body).status_code == 422, body
    assert client.put("/api/meteo/stations/nada", json={"enabled": True}).status_code == 404


# ---------------------------------------------------------------- nieve y powder
def _esperado(sid, now, lo, hi):
    base = _load("om_stations.json")
    idx = [s[0] for s in meteo.STATIONS].index(sid) % 3
    h = base[idx]["hourly"]
    return round(sum(v for t, v in zip(h["time"], h["snowfall"]) if v and now + timedelta(hours=lo) < datetime.fromisoformat(t) <= now + timedelta(hours=hi)), 1)


def test_prevision_de_nieve_calcula_las_ventanas_a_partir_de_datos_reales(conn):
    assert meteo.refresh_forecasts(conn).startswith("13 estaciones")
    assert len([u for u in CALLS if "open-meteo" in u]) == 1                    # una sola petición para las 13 estaciones
    for sid in ("lamolina", "palarinsal", "chamonix", "baqueira"):
        st = next(s for s in meteo.stations(conn) if s["id"] == sid)
        s = meteo.station_snow(conn, st, SNOWY)
        assert s["next24"] == _esperado(sid, SNOWY, 0, 24) and s["next48"] == _esperado(sid, SNOWY, 0, 48) and s["next72"] == _esperado(sid, SNOWY, 0, 72) and s["last24"] == _esperado(sid, SNOWY, -24, 0)
        assert len(s["days"]) == 8 and s["tmin24"] is not None
    assert any(meteo.station_snow(conn, st, SNOWY)["next24"] > 0 for st in meteo.stations(conn))


def test_sin_umbral_alcanzado_no_hay_alerta_de_powder_real(conn, ntfy):
    meteo.refresh_forecasts(conn)
    assert "ninguna estación lo supera" in meteo.powder_check(conn, SNOWY) and ntfy == []      # con los 20 cm por defecto y estos datos reales


def test_alerta_de_powder_con_umbral_forzado_solo_en_las_cuatro_estaciones(conn, ntfy):
    meteo.refresh_forecasts(conn)
    appsettings.put(conn, "powder_cm", 1.0)
    res = meteo.powder_check(conn, SNOWY)
    esperados = {s["id"] for s in meteo.stations(conn) if s["powder_alert"] and meteo.station_snow(conn, s, SNOWY)["next24"] >= 1.0}
    assert esperados and "umbral 1 cm/24 h" in res
    titles = [t for _, t, _, _ in ntfy]
    assert len(titles) == len(esperados) and all(t.startswith("Powder en ") for t in titles)
    nombres = {s["name"] for s in meteo.stations(conn) if s["id"] in esperados}
    assert {t.split(": ")[0].removeprefix("Powder en ") for t in titles} == nombres
    assert "Baqueira Beret" not in " ".join(titles) and "Chamonix" not in " ".join(titles)       # hay nieve prevista pero esas estaciones son solo de consulta
    assert all(p == "hub-meteo" and prio == 4 for p, _, _, prio in ntfy)
    assert "meteo.powder" not in res and "cm de nieve nueva previstos en 24 h" in ntfy[0][2]
    meteo.powder_check(conn, SNOWY)
    assert len(ntfy) == len(esperados)                                                          # sin repetir el mismo día


def test_desactivar_el_powder_de_una_estacion_la_silencia(conn, ntfy):
    meteo.refresh_forecasts(conn); appsettings.put(conn, "powder_cm", 0.5)
    for s in meteo.stations(conn):
        meteo.update_station(conn, s["id"], {"powder_alert": False})
    meteo.powder_check(conn, SNOWY)
    assert ntfy == []
    meteo.update_station(conn, "palarinsal", {"powder_alert": True})
    meteo.powder_check(conn, SNOWY)
    assert [t for _, t, _, _ in ntfy] == [t for _, t, _, _ in ntfy if "Pal Arinsal" in t] and len(ntfy) == 1


def test_un_fallo_de_open_meteo_se_registra_y_conserva_lo_anterior(conn, monkeypatch):
    meteo.refresh_forecasts(conn)
    conn.execute("DELETE FROM http_cache")
    monkeypatch.setattr(netfetch, "transport", lambda u, h, t: (500, b"boom"))
    with pytest.raises(netfetch.FetchError):
        meteo.refresh_forecasts(conn)
    assert conn.execute("SELECT COUNT(*) FROM meteo_forecast").fetchone()[0] == 13
    assert "respondió 500" in conn.execute("SELECT last_error FROM source_status WHERE source='om'").fetchone()[0]
    monkeypatch.setattr(netfetch, "transport", lambda u, h, t: (200, json.dumps([{"hourly": {}}]).encode()))
    conn.execute("DELETE FROM http_cache")
    with pytest.raises(netfetch.FetchError):
        meteo.refresh_forecasts(conn)


# ---------------------------------------------------------------- lluvia en Barcelona
def test_con_el_dia_seco_no_se_manda_nada(conn, ntfy):
    res = meteo.rain_check(conn, NOW)
    assert "no llueve hoy" in res and "sin aviso" in res and ntfy == []


def test_si_llueve_avisa_una_vez_con_el_tramo_horario(conn, ntfy):
    BCN["data"] = rainy()
    res = meteo.rain_check(conn, NOW)
    assert "llueve hoy" in res and len(ntfy) == 1
    topic, title, msg, prio = ntfy[0]
    assert (topic, title) == ("hub-meteo", "Hoy llueve en Barcelona") and "6.2 mm" in msg and "80 %" in msg and "de 14:00 a 18:00" in msg
    meteo.rain_check(conn, NOW)
    assert len(ntfy) == 1                                                                       # un aviso por día


def test_umbrales_de_lluvia_configurables_y_desactivable(conn, ntfy):
    BCN["data"] = rainy(mm=0.4, prob=90)
    assert "sin aviso" in meteo.rain_check(conn, NOW) and ntfy == []                           # pocos mm
    BCN["data"] = rainy(mm=5, prob=30); conn.execute("DELETE FROM http_cache")
    assert "sin aviso" in meteo.rain_check(conn, NOW) and ntfy == []                           # poca probabilidad
    appsettings.put(conn, "rain_min_prob", 20); conn.execute("DELETE FROM http_cache")
    assert "llueve hoy" in meteo.rain_check(conn, NOW) and len(ntfy) == 1
    appsettings.put(conn, "rain_alert", False)
    assert meteo.rain_check(conn, datetime(2026, 12, 15, 7, 30)) == "aviso de lluvia desactivado"


def test_el_aviso_de_las_0730_suena_y_uno_de_madrugada_se_retiene(conn, ntfy, monkeypatch):
    BCN["data"] = rainy()
    monkeypatch.setattr(scheduler, "now", lambda: datetime(2026, 12, 14, 7, 30, 5, tzinfo=scheduler.tz()))
    meteo.rain_check(conn, datetime(2026, 12, 14, 7, 30))
    assert len(ntfy) == 1                                                                       # justo al acabar el silencio
    monkeypatch.setattr(scheduler, "now", lambda: datetime(2026, 12, 15, 6, 0, tzinfo=scheduler.tz()))
    conn.execute("DELETE FROM http_cache"); BCN["data"] = rainy(day=1)
    meteo.rain_check(conn, datetime(2026, 12, 15, 6, 0))
    assert len(ntfy) == 1 and conn.execute("SELECT status FROM notify_log WHERE dedupe_key='rain:2026-12-15'").fetchone()[0] == "held"


def test_tramos_de_lluvia():
    assert meteo._ranges([]) == "" and meteo._ranges([9]) == "09:00"
    assert meteo._ranges([14, 15, 16, 17]) == "de 14:00 a 18:00"
    assert meteo._ranges([3, 4, 20, 21, 23]) == "de 03:00 a 05:00, de 20:00 a 22:00, 23:00"


# ---------------------------------------------------------------- aludes
def test_peligro_de_aludes_de_las_13_estaciones_con_boletines_reales(conn):
    res = meteo.refresh_avalanche(conn, datetime(2026, 12, 14, 22, 0, tzinfo=timezone.utc))
    assert res.startswith("7/7 boletines") and "fallos" not in res
    got = {s["id"]: meteo.avalanche_for(conn, s) for s in meteo.stations(conn)}
    assert all(v["available"] and v["bulletin_day"] == "2026-12-15" for v in got.values())
    nivel = {k: v["level"] for k, v in got.items()}
    assert (nivel["chamonix"], nivel["valthorens"], nivel["stanton"], nivel["zermatt"], nivel["cervinia"]) == (3, 2, 3, 3, 2)
    assert nivel["grandvalira"] == 0 and nivel["palarinsal"] == 0 and nivel["baqueira"] == 1 and nivel["lamolina"] == 0
    assert got["chamonix"]["label"] == "3 · Notable" and got["grandvalira"]["label"].startswith("Sin valoración")
    assert got["lamolina"]["zone"] == "Vessant Nord Cadí-Moixeró" and got["baqueira"]["zone"] == "Nord i centre de l'Aran" and got["zermatt"]["zone"] is None
    assert got["lamolina"]["link"] == "https://bpa.icgc.cat/"


def test_aludes_usa_el_dia_anterior_si_el_de_hoy_aun_no_existe(conn):
    BCN["bulletin_day"] = "2026-12-14"
    meteo.refresh_avalanche(conn, datetime(2026, 12, 14, 22, 0, tzinfo=timezone.utc))
    assert meteo.avalanche_for(conn, meteo.stations(conn)[0])["bulletin_day"] == "2026-12-14"


def test_aludes_sin_boletin_se_dice_y_se_registra(conn):
    BCN["bulletin_day"] = "2025-01-01"
    with pytest.raises(netfetch.FetchError):
        meteo.refresh_avalanche(conn, datetime(2026, 12, 14, 22, 0, tzinfo=timezone.utc))
    assert meteo.avalanche_for(conn, meteo.stations(conn)[0]) | {} == meteo.avalanche_for(conn, meteo.stations(conn)[0])
    assert meteo.avalanche_for(conn, meteo.stations(conn)[0])["available"] is False
    assert "sin boletín publicado" in conn.execute("SELECT last_error FROM source_status WHERE source='eaws'").fetchone()[0]


def test_los_cambios_de_dia_eligen_la_carpeta_correcta(conn):
    antes = datetime(2026, 12, 15, 15, 0, tzinfo=timezone.utc)       # sigue vigente el boletín publicado el 14 a las 16:00 UTC (carpeta del 15)
    BCN["bulletin_day"] = "2026-12-15"
    meteo.refresh_avalanche(conn, antes)
    assert meteo.avalanche_for(conn, meteo.stations(conn)[0])["bulletin_day"] == "2026-12-15"
    conn.execute("DELETE FROM http_cache"); CALLS.clear(); BCN["bulletin_day"] = "2026-12-16"
    meteo.refresh_avalanche(conn, datetime(2026, 12, 15, 16, 30, tzinfo=timezone.utc))          # ya hay boletín nuevo
    assert any("/2026-12-16/" in u for u in CALLS)


# ---------------------------------------------------------------- carreteras
def test_incidencias_reales_del_sct_en_las_carreteras_vigiladas(conn):
    res = meteo.refresh_roads(conn)
    assert "incidencias en las carreteras vigiladas" in res
    v = meteo.roads_view(conn)
    assert [r["road"] for r in v["roads"]] == list(meteo.WATCH_ROADS) and v["available"]
    por = {r["road"]: r for r in v["roads"]}
    assert por["C-28"]["worst"] == "corte" and any("tallada" in i["description"].lower() for i in por["C-28"]["incidents"])
    assert por["C-28"]["incidents"][0]["detail"].startswith("FEINERS: TALLADA") or any(i["detail"].startswith("FEINERS") for i in por["C-28"]["incidents"])
    assert por["N-260"]["worst"] == "restriccion" and por["N-145"]["incidents"] == [] and por["N-145"]["worst"] is None
    assert v["andorra"]["available"] is False and "chains_note" in v
    assert all(i["road"] in meteo.WATCH_ROADS for r in v["roads"] for i in r["incidents"])
    assert not any(i["road"] in ("A-2", "B-20", "C-55") for r in v["roads"] for i in r["incidents"])    # otras carreteras del feed no se cuelan
    assert any("robots.txt" in u for u in CALLS)                                                  # se consultó robots.txt antes de pedir el feed


def test_clasificacion_de_incidencias():
    base = {"road": "C-16", "pk_from": "1", "pk_to": "2", "cause": "", "description": "", "detail": "", "direction": "", "level": "2", "type": "", "tipus": "3", "since": ""}
    c = lambda **kw: meteo.classify_road({**base, **kw})
    assert c(description="Calçada tallada") == "corte" and c(description="Calçada tallada. Desviaments") == "corte"
    assert c(description="Calçada restringida") == "restriccion"
    assert c(description="Ús obligatori de cadenes", cause="Neu") == "cadenas" and c(detail="CADENES OBLIGATÒRIES") == "cadenas"
    assert c(description="Boira densa", tipus="5", type="Meterologia") == "meteo"
    assert c(description="Circulació amb retencions", type="Retenció", tipus="2") == "retencion"
    assert c(description="Circulació intensa") == "retencion" and c(description="algo raro") == "otra"
    assert c(description="Circulació amb retencions", detail="MANRESA-UN CARRIL TALLAT") == "retencion"        # un carril cortado no es un corte total


def test_xml_hostil_o_roto_se_rechaza():
    with pytest.raises(netfetch.FetchError, match="DTD"):
        meteo.parse_sct(b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]><r/>')
    with pytest.raises(netfetch.FetchError, match="no válido"):
        meteo.parse_sct(b"<a><b></a>")
    assert meteo.parse_sct(b"<r/>") == []


def test_si_el_sct_falla_no_hay_datos_y_se_dice(conn, monkeypatch):
    monkeypatch.setattr(netfetch, "transport", lambda u, h, t: (200, b"User-agent: *\nDisallow: /\n") if u.endswith("robots.txt") else (503, b""))
    with pytest.raises(netfetch.FetchError):
        meteo.refresh_roads(conn)
    assert meteo.roads_view(conn)["available"] is False
    assert conn.execute("SELECT last_error FROM source_status WHERE source='sct'").fetchone()[0]


# ---------------------------------------------------------------- diario de esquí
def test_temporadas():
    assert [meteo.season_of(d) for d in ("2026-08-01", "2026-12-14", "2027-03-01", "2027-07-31", "2026-07-31")] == ["2026-2027", "2026-2027", "2026-2027", "2026-2027", "2025-2026"]


def test_diario_alta_edicion_y_borrado(client):
    r = client.post("/api/meteo/diary", json={"day": "2026-12-12", "station_name": " La Molina ", "conditions": "polvo", "rating": 5, "spend_cents": 4550, "notes": "Primer día"})
    assert r.status_code == 201
    d = r.json()
    assert (d["station_name"], d["conditions"], d["rating"], d["spend_cents"]) == ("La Molina", "polvo", 5, 4550)
    assert client.put(f"/api/meteo/diary/{d['id']}", json={"spend_cents": 5000, "rating": None}).json()["spend_cents"] == 5000
    assert client.get("/api/meteo/diary").json()["days"][0]["rating"] is None
    assert client.put(f"/api/meteo/diary/{d['id']}", json={}).status_code == 422
    assert client.put("/api/meteo/diary/999", json={"notes": "x"}).status_code == 404
    assert client.delete(f"/api/meteo/diary/{d['id']}").status_code == 204
    assert client.delete(f"/api/meteo/diary/{d['id']}").status_code == 404
    assert client.get("/api/meteo/diary").json()["days"] == []


@pytest.mark.parametrize("body", [
    {"station_name": "X"}, {"day": "12-12-2026", "station_name": "X"}, {"day": "2026-13-40", "station_name": "X"}, {"day": "2027-12-12", "station_name": "X"},
    {"day": "2026-12-12", "station_name": ""}, {"day": "2026-12-12", "station_name": "x" * 61}, {"day": "2026-12-12", "station_name": "X", "conditions": "nieve"},
    {"day": "2026-12-12", "station_name": "X", "rating": 6}, {"day": "2026-12-12", "station_name": "X", "rating": True}, {"day": "2026-12-12", "station_name": "X", "spend_cents": -1},
    {"day": "2026-12-12", "station_name": "X", "spend_cents": 12.5}, {"day": "2026-12-12", "station_name": "X", "spend_cents": True}, {"day": "2026-12-12", "station_name": "X", "notes": "n" * 501},
])
def test_diario_rechaza_entradas_invalidas(client, body):
    assert client.post("/api/meteo/diary", json=body).status_code == 422


def test_resumen_de_temporada(client):
    for day, st, cond, rt, cents in (("2026-12-12", "La Molina", "polvo", 5, 4000), ("2026-12-13", "La Molina", "dura", 3, 4000), ("2026-11-28", "Masella", "polvo", 4, 3500),
                                     ("2026-02-01", "Baqueira", "primavera", 4, 5000)):
        assert client.post("/api/meteo/diary", json={"day": day, "station_name": st, "conditions": cond, "rating": rt, "spend_cents": cents}).status_code == 201
    s = client.get("/api/meteo/diary/summary").json()
    assert s["season"] == "2026-2027" and s["seasons"] == ["2026-2027", "2025-2026"]
    assert (s["days"], s["stations"], s["spend_cents"], s["avg_spend_cents"], s["avg_rating"]) == (3, 2, 11500, 3833, 4.0)
    assert s["by_station"][0] == {"station": "La Molina", "days": 2, "spend_cents": 8000} and s["by_conditions"] == {"polvo": 2, "dura": 1}
    assert s["by_month"] == {"2026-11": 1, "2026-12": 2} and (s["first"], s["last"]) == ("2026-11-28", "2026-12-13")
    old = client.get("/api/meteo/diary/summary?season=2025-2026").json()
    assert (old["days"], old["spend_cents"]) == (1, 5000) and client.get("/api/meteo/diary/summary?season=hola").status_code == 422
    assert client.get("/api/meteo/diary/summary?season=2030-2031").json()["days"] == 0


def test_csv_del_diario_neutraliza_formulas_y_escapa(client):
    client.post("/api/meteo/diary", json={"day": "2026-12-12", "station_name": "=HYPERLINK(\"http://x\")", "notes": "dijo \"hola\", y\nadiós", "spend_cents": 1999, "rating": 2})
    client.post("/api/meteo/diary", json={"day": "2026-12-13", "station_name": "Masella", "notes": "+1+1"})
    r = client.get("/api/meteo/diary.csv")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv") and "attachment" in r.headers["content-disposition"]
    rows = list(__import__("csv").reader(__import__("io").StringIO(r.text)))
    assert rows[0] == ["dia", "estacion", "condiciones", "valoracion", "gasto_eur", "notas"]
    assert rows[1][1].startswith("'=") and rows[1][4] == "19.99" and rows[1][5] == 'dijo "hola", y\nadiós' and rows[2][5] == "'+1+1" and rows[2][3] == ""
    assert len(client.get("/api/meteo/diary.csv?season=2025-2026").text.strip().splitlines()) == 1


# ---------------------------------------------------------------- API, tareas y aislamiento
def test_overview_y_estaciones_via_api(client, conn):
    meteo.refresh_forecasts(conn); meteo.refresh_avalanche(conn, datetime(2026, 12, 14, 22, 0, tzinfo=timezone.utc)); meteo.refresh_roads(conn)
    conn.commit()
    o = client.get("/api/meteo/overview").json()
    assert o["rain"].get("available"), o["rain"]
    assert o["rain"]["rains"] is False and len(o["stations"]) == 13 and o["roads_available"] is True
    assert {s["id"] for s in o["sources"]} == {"om", "eaws", "sct"} and o["settings"]["powder_cm"] == 20.0 and any(c["road"] == "C-28" for c in o["roads_cuts"])
    sts = client.get("/api/meteo/stations").json()["stations"]
    pal = [s for s in sts if s["id"] == "palarinsal"][0]
    assert pal["pistes"]["available"] is False and pal["pistes"]["reason"] and pal["avalanche"]["available"] and pal["snow"]["days"]
    assert [s for s in sts if s["id"] == "lamolina"][0]["pistes"]["reason"].startswith("la web protege el acceso con el captcha")
    assert client.get("/api/meteo/stations/zermatt").json()["avalanche"]["level"] == 3 and client.get("/api/meteo/stations/zzz").status_code == 404
    a = client.get("/api/meteo/avalanche").json()
    assert len(a["stations"]) == 13 and a["scale"]["3"] == "3 · Notable"
    assert client.get("/api/meteo/roads").json()["roads"][0]["road"] == "C-16"


def test_vista_sin_datos_se_declara_no_disponible(client):
    o = client.get("/api/meteo/overview").json()
    assert all(s["snow"] is None and s["avalanche"]["available"] is False for s in o["stations"]) and o["roads_available"] is False


def test_tareas_de_meteo_registradas_y_ejecutables(client, ntfy):
    from app.services import jobs_defs
    jobs_defs.register_all()
    for j in ("meteo_lluvia", "meteo_nieve", "meteo_aludes", "meteo_carreteras"):
        assert j in scheduler.JOBS
    assert scheduler.JOBS["meteo_lluvia"].schedule.startswith("07:30") or "07:30" in scheduler.JOBS["meteo_lluvia"].schedule
    for j in ("meteo_nieve", "meteo_aludes", "meteo_carreteras", "meteo_lluvia"):
        r = scheduler.run_job(j)
        assert r["status"] == "ok", (j, r)
    assert client.post("/api/meteo/refresh").status_code == 202


def test_meteo_no_es_accesible_por_drop_ni_desde_otras_ips(client, make_client):
    for p in ("/api/meteo/overview", "/api/meteo/diary", "/meteo", "/api/meteo/diary.csv"):
        assert client.get(p, headers=DROP).status_code == 404, p
    c = make_client("192.168.1.105")
    assert c.get("/api/meteo/overview").status_code == 403 and c.post("/api/meteo/diary", json={}).status_code == 403
    assert make_client("10.9.9.9").get("/api/meteo/roads").status_code == 403


def test_los_manejadores_que_descargan_no_se_bloquean_con_la_escritura_de_cache(client, monkeypatch):
    """Regresión: get_db toma BEGIN IMMEDIATE y netfetch escribe su caché por otra conexión: esperaba el busy_timeout entero."""
    import time
    t0 = time.monotonic()
    o = client.get("/api/meteo/overview").json()
    assert o["rain"].get("available"), o["rain"]
    assert time.monotonic() - t0 < 5
    assert any("open-meteo" in u for u in CALLS)


def test_los_manejadores_que_descargan_usan_la_conexion_de_solo_lectura():
    import inspect
    from app.routers import fcb as rf, meteo as rm
    for fn in (rm.overview, rf.probe_af):
        dep = inspect.signature(fn).parameters["conn"].default.dependency.__name__
        assert dep == "get_db_ro", f"{fn.__name__} usa {dep}"
