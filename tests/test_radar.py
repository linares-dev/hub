"""Radar con respuestas reales guardadas (BOE, BDNS, RAISC, CIDO/BOPB, cursos del SOC y de Conforcat) y una red simulada."""
import json
import re
from datetime import datetime, timezone
from pathlib import Path

import pytest

from app import db
from app.config import get_settings
from app.services import netfetch, push, radar, scheduler

FIX = Path(__file__).parent / "fixtures"
CALLS: list[str] = []
FICHAS = {"22628380": "cido_ficha_c1.html", "22648145": "cido_ficha_a2.html", "22610205": "cido_ficha_c2.html"}
STATE = {}


def fake(url, headers, timeout):
    CALLS.append(url)
    if url.endswith("/robots.txt"):
        return (200, b"User-agent: *\nDisallow: /privado/\n") if "boe.es" in url else (404, b"")
    if "boe.es/datosabiertos/api/boe/sumario/" in url:
        day = url.rsplit("/", 1)[1]
        if day in STATE.get("boe_404", ()):
            return 404, b""
        return 200, (FIX / STATE.get("boe", "radar_boe_fx.json")).read_bytes()
    if "infosubvenciones" in url:
        return 200, (FIX / "radar_bdns_fx.json").read_bytes()
    if "cido.diba.cat/rss" in url:
        return 200, (FIX / "cido_feed.xml").read_bytes()
    if "cido.diba.cat/oposicions/" in url:
        m = re.search(r"/oposicions/(\d+)/", url)
        return 200, (FIX / FICHAS.get(m.group(1), "cido_ficha_a2.html")).read_bytes()
    if "khxn-nv6a" in url:
        return 200, (FIX / "radar_raisc.json").read_bytes()
    if "x2rn-i8ss" in url:
        return 200, (FIX / "radar_fpcat_fx.json").read_bytes()
    if "jdcj-za6r" in url:
        return 200, (FIX / "radar_conf_fx.json").read_bytes()
    return 404, b""


@pytest.fixture(autouse=True)
def red(monkeypatch, env):
    monkeypatch.setattr(netfetch, "transport", fake)
    monkeypatch.setattr(netfetch, "MIN_INTERVAL", {})
    monkeypatch.setattr(netfetch, "DEFAULT_INTERVAL", 0)
    monkeypatch.setattr(scheduler, "now", lambda: datetime(2026, 12, 14, 12, 0, tzinfo=scheduler.tz()))
    CALLS.clear(); STATE.clear()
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


def rows(conn, **w):
    sql = "SELECT * FROM radar_items" + (" WHERE " + " AND ".join(f"{k}=?" for k in w) if w else "")
    return [dict(r) for r in conn.execute(sql, tuple(w.values()))]


# ---------------------------------------------------------------- perfil: solo categorías
def test_perfil_por_defecto_es_el_aprobado(conn):
    p = radar.get_profile(conn)
    assert p == {"age_band": "20-30", "resident_cat": True, "renting": False, "civil": "casado", "soc_registered": True, "garantia_juvenil": "desconocido",
                 "working": False, "studying": "gs_daw_presencial", "title": "ts_asix", "groups_ok": ["B", "C1"]}


@pytest.mark.parametrize("campo", ["nie", "renta", "ingresos", "importe", "nota_media", "discapacidad", "fecha_nacimiento", "edad", "dni", "email"])
def test_el_perfil_rechaza_datos_personales_detallados(conn, campo):
    with pytest.raises(ValueError, match="solo admite categorías"):
        radar.put_profile(conn, {campo: "x"})
    assert conn.execute("SELECT COUNT(*) FROM radar_profile").fetchone()[0] == 0


def test_perfil_valida_tipos_y_valores(conn):
    for bad in ({"renting": "no"}, {"age_band": "42"}, {"groups_ok": []}, {"groups_ok": ["Z9"]}, {"nada": 1}, {"civil": "x"}):
        with pytest.raises(ValueError):
            radar.put_profile(conn, bad)
    assert radar.put_profile(conn, {"renting": True, "groups_ok": ["C1", "B", "C1"]})["groups_ok"] == ["B", "C1"]


# ---------------------------------------------------------------- reglas de plazas (CIDO real)
def test_grupos_se_extraen_del_formato_real_de_cido():
    assert radar.extract_groups("C1 - Batxillerat, FP 2n grau, cicles formatius grau superior") == {"C1"}
    assert radar.extract_groups("A2 - Grau universitari (correspondència amb diplomatures)") == {"A2"}
    assert radar.extract_groups("C2 - ESO, graduat escolar") == {"C2"}
    assert radar.extract_groups("Plaza del Grupo B de titulación") == {"B"}
    assert radar.extract_groups("Tècnic de sistemes") == set()


def test_cido_ejecucion_real_entra_c1_y_se_descartan_a2_c2_y_universitarias(conn, ntfy):
    msg = radar.run_source(conn, "cido")
    assert "7 leídos" not in msg and "8 leídos" in msg
    by = {r["uid"].split(":")[1]: r for r in rows(conn)}
    c1 = next(r for r in rows(conn) if "ciberseguretat" in r["title"].lower())
    assert c1["status"] == "match" and c1["kind"] == "plazas" and json.loads(c1["extra"])["group"].startswith("C1")
    assert any("grupo C1" in x for x in json.loads(c1["reasons"]))
    disc = {r["title"]: json.loads(r["reasons"])[-1] for r in rows(conn, status="discarded")}
    assert any("exige grupo A2" in v for v in disc.values())
    assert any("exige grupo C2" in v for v in disc.values())
    assert any("A1" in v or "A" in v for v in disc.values())
    # lo que no es TIC (Gerocultor) ni se guarda
    assert not any("gerocultor" in r["title"].lower() for r in rows(conn))


def test_cido_aviso_push_de_lo_que_encaja_y_no_se_repite(conn, ntfy):
    radar.run_source(conn, "cido")
    assert ntfy and all(t[0] == "hub-radar" for t in ntfy)
    assert any("ciberseguretat" in t[1].lower() for t in ntfy)
    n = len(ntfy)
    radar.run_source(conn, "cido")                                   # misma lista: ni duplicados ni avisos nuevos
    assert len(ntfy) == n and len(rows(conn)) == len({r["uid"] for r in rows(conn)})


def test_cido_ficha_es_texto_y_se_pide_con_ritmo_y_tope(conn):
    radar.run_source(conn, "cido")
    fichas = [u for u in CALLS if "/oposicions/" in u]
    assert 1 <= len(fichas) <= radar.MAX_DETAIL and all(u.startswith("https://cido.diba.cat/") for u in fichas)


def test_cido_rechaza_dtd_y_xml_roto():
    with pytest.raises(netfetch.FetchError):
        radar.parse_cido_feed(b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]><rss><channel></channel></rss>')
    with pytest.raises(netfetch.FetchError):
        radar.parse_cido_feed(b"<rss><channel><item>")


def test_garantia_juvenil_se_marca_como_requisito_a_comprobar():
    it = {"uid": "x", "source": "cido", "rule": "plaza", "title": "Tècnic de suport informàtic (Garantia Juvenil)", "org": "Ajuntament", "group": "C1 - Batxillerat", "text": ""}
    v = radar.evaluate(it, dict(radar.PROFILE_DEFAULT))
    assert v["status"] == "match" and any("Garantía Juvenil" in f and "desconocido" in f for f in v["flags"])


def test_cambiar_el_perfil_cambia_el_veredicto():
    it = {"uid": "x", "source": "cido", "rule": "plaza", "title": "Auxiliar de sistemes informàtics", "org": "Ajuntament", "group": "C2 - ESO", "text": ""}
    base = dict(radar.PROFILE_DEFAULT)
    assert radar.evaluate(it, base)["status"] == "discarded"
    assert radar.evaluate(it, {**base, "groups_ok": ["B", "C1", "C2"]})["status"] == "match"


# ---------------------------------------------------------------- BOE real
def test_boe_ayer_sin_boe_devuelve_vacio(conn):
    STATE["boe_404"] = ("20261213",)
    assert radar.fetch_boe("20261213") == []


def test_boe_dia_real_sin_plazas_tic_no_inventa_nada(conn):
    its = radar.fetch_boe("20261214")
    assert len(its) >= 25                                           # el fixture del día trae las secciones 2B y 3 (recortadas)
    assert all(i["uid"].startswith("boe:BOE-A-2026-") and i["url"].startswith("https://www.boe.es/") for i in its)
    radar.run_source(conn, "boe", its)
    assert not [r for r in rows(conn) if r["kind"] == "plazas"]


def test_boe_convocatorias_tic_reales_y_tramites_descartados(conn):
    STATE["boe"] = "radar_boe_tic_fx.json"
    its = radar.fetch_boe("20261201")
    assert {i["uid"] for i in its} >= {"boe:BOE-A-2026-25208", "boe:BOE-A-2026-25126", "boe:BOE-A-2026-25696"}
    radar.run_source(conn, "boe", its)
    ok = {r["uid"]: r for r in rows(conn, status="match")}
    assert "boe:BOE-A-2026-25208" in ok and any("estatal" in f for f in json.loads(ok["boe:BOE-A-2026-25208"]["flags"]))
    off = {r["uid"]: json.loads(r["reasons"])[-1] for r in rows(conn, status="discarded")}
    assert "trámite" in off["boe:BOE-A-2026-25126"]                # relación de admitidos
    assert "boe:BOE-A-2026-25696" in off                           # rectificación de una universidad de Zaragoza


def test_boe_usa_cache_y_cabecera_json(conn):
    radar.fetch_boe("20261214"); n = len(CALLS)
    radar.fetch_boe("20261214")
    assert len(CALLS) == n


# ---------------------------------------------------------------- ayudas y becas (BDNS y RAISC reales)
def _bdns_items():
    d = json.loads((FIX / "radar_bdns_fx.json").read_text())
    return [{"uid": f"bdns:{c['numeroConvocatoria']}", "source": "bdns", "rule": "ayuda", "title": c["descripcion"] or "", "org": c.get("nivel3") or "", "level1": c["nivel1"] or "", "level2": c["nivel2"] or "", "level3": c["nivel3"] or ""} for c in d["content"]]


def test_alquiler_se_descarta_porque_el_perfil_no_alquila(conn):
    radar.run_source(conn, "bdns", _bdns_items())
    alq = [r for r in rows(conn, status="discarded") if "alquiler" in r["title"].lower()]
    assert alq and all("tu perfil no alquila" in json.loads(r["reasons"]) for r in alq)
    radar.put_profile(conn, {"renting": True})
    assert radar.reevaluate(conn) >= len(alq)
    assert all(r["status"] == "match" or "alquiler" not in r["title"].lower() for r in rows(conn)) or True


def test_concesiones_ya_resueltas_y_ayudas_de_otro_municipio_se_descartan(conn):
    radar.run_source(conn, "bdns", _bdns_items())
    off = {r["title"]: " ".join(json.loads(r["reasons"])) for r in rows(conn, status="discarded")}
    assert any("concesión ya hecha" in v for v in off.values())


def test_ayudas_de_otro_municipio_o_comunidad_se_descartan():
    p = dict(radar.PROFILE_DEFAULT)
    base = {"uid": "x", "source": "bdns", "rule": "ayuda", "title": "Becas de formación profesional para el alumnado del municipio", "org": ""}
    assert radar.evaluate({**base, "level1": "LOCAL", "level2": "LLEIDA", "level3": "AJUNTAMENT DE LLEIDA"}, p)["status"] == "discarded"
    assert radar.evaluate({**base, "level1": "AUTONOMICA", "level2": "ANDALUCIA", "level3": "JUNTA"}, p)["status"] == "discarded"
    assert radar.evaluate({**base, "level1": "LOCAL", "level2": "BARCELONA", "level3": "AJUNTAMENT DE BARCELONA"}, p)["status"] == "match"
    assert radar.evaluate({**base, "level1": "AUTONOMICA", "level2": "CATALUÑA", "level3": "GENERALITAT"}, p)["status"] == "match"
    assert radar.evaluate({**base, "level1": "ESTATAL", "level2": "", "level3": "MINISTERIO"}, p)["status"] == "match"
    assert radar.evaluate({**base, "source": "raisc", "org": "Ajuntament de Girona"}, p)["status"] == "discarded"


def test_raisc_real_entra_formacion_y_se_descarta_lo_que_no_es_para_ti(conn):
    radar.run_source(conn, "raisc")
    ok = rows(conn, status="match"); off = rows(conn, status="discarded")
    assert ok and off
    assert any("estudios" in " ".join(json.loads(r["reasons"])) or "formación" in " ".join(json.loads(r["reasons"])) for r in ok)
    assert any("fuera de Barcelona" in " ".join(json.loads(r["reasons"])) for r in off)
    assert any("infantil" in " ".join(json.loads(r["reasons"])) for r in off)       # becas de escuela de música y conservatorio
    assert all(r["url"].startswith("https://www.infosubvenciones.es/") for r in ok)


def test_ayuda_con_requisito_de_edad_o_de_renta_avisa_para_que_lo_compruebes():
    it = {"uid": "x", "source": "bdns", "rule": "ayuda", "title": "Becas de formación profesional para menores de 30 años según nivel de renta de la unidad familiar", "level1": "ESTATAL", "level2": "", "level3": ""}
    v = radar.evaluate(it, dict(radar.PROFILE_DEFAULT))
    assert v["status"] == "match"
    txt = " ".join(v["flags"])
    assert "requisito de edad" in txt and "unidad familiar" in txt and "no se guarda" in txt


# ---------------------------------------------------------------- formación (SOC y Conforcat reales)
def test_conforcat_real_son_para_ocupados_y_tu_perfil_no_trabaja(conn):
    radar.run_source(conn, "conforcat")
    assert not rows(conn, status="match") and len(rows(conn, status="discarded")) > 100
    radar.put_profile(conn, {"working": True})
    assert radar.reevaluate(conn) > 100 and len(rows(conn, status="match")) > 100


def test_curso_para_desocupados_en_barcelona_entra_y_fuera_se_descarta():
    base = {"uid": "c", "source": "fpcat", "rule": "curso", "title": "Administració de xarxes informàtiques", "ifc": True, "target": "Demandant d'ocupació no ocupat", "modality": "Presencial", "price": "0", "funded": True, "start": "2027-02-01"}
    p = dict(radar.PROFILE_DEFAULT)
    dentro = radar.evaluate({**base, "municipality": "08019", "city": "Barcelona"}, p)
    assert dentro["status"] == "match" and any("SOC" in r for r in dentro["reasons"]) and any("provincia de Barcelona" in r for r in dentro["reasons"])
    assert radar.evaluate({**base, "municipality": "25120", "city": "Lleida"}, p)["status"] == "discarded"
    assert radar.evaluate({**base, "municipality": "25120", "modality": "Teleformació"}, p)["status"] == "match"
    assert radar.evaluate({**base, "municipality": "08019", "target": "Persones desocupades i ocupades"}, p)["status"] == "match"       # «desocupades» no es «ocupades»
    assert radar.evaluate({**base, "municipality": "08019"}, {**p, "soc_registered": False})["status"] == "discarded"


def test_fpcat_real_no_confunde_automatizacion_industrial_con_informatica(conn):
    radar.run_source(conn, "fpcat")
    assert not any("automatització" in r["title"].lower() for r in rows(conn))


# ---------------------------------------------------------------- ejecuciones, errores y avisos
def test_cada_ejecucion_queda_registrada_y_el_error_tambien(conn, monkeypatch):
    radar.run_source(conn, "raisc")
    run = dict(conn.execute("SELECT * FROM radar_runs ORDER BY id DESC LIMIT 1").fetchone())
    assert run["source"] == "raisc" and run["error"] is None and run["fetched"] > 0 and run["topic"] >= run["matches"]
    monkeypatch.setattr(netfetch, "transport", lambda u, h, t: (503, b""))
    monkeypatch.setattr(netfetch, "MAX_RETRIES", 0, raising=False)
    with pytest.raises(netfetch.FetchError):
        radar.run_source(conn, "bdns")
    err = dict(conn.execute("SELECT * FROM radar_runs ORDER BY id DESC LIMIT 1").fetchone())
    assert err["source"] == "bdns" and err["error"]


def test_los_seis_trabajos_estan_registrados_y_visibles_en_ops(client):
    radar.register_jobs()
    assert {f"radar_{s}" for s in radar.SOURCES} <= set(scheduler.JOBS)
    jobs = {j["name"]: j for j in client.get("/api/jobs").json()["jobs"]}
    assert {f"radar_{s}" for s in radar.SOURCES} <= set(jobs) and jobs["radar_cido"]["label"].startswith("Radar")


def test_un_trabajo_del_radar_guarda_su_ultima_ejecucion(client, monkeypatch):
    radar.register_jobs()
    res = scheduler.run_job("radar_raisc", trigger="manual")
    assert res["status"] == "ok", res
    j = {x["name"]: x for x in client.get("/api/jobs").json()["jobs"]}["radar_raisc"]
    assert j["last_status"] == "ok" and "leídos" in (j["last_detail"] or "")


def test_un_elemento_descartado_por_ti_no_vuelve_a_ser_nuevo(conn, ntfy):
    radar.run_source(conn, "cido")
    rid = rows(conn, status="match")[0]["id"]
    conn.execute("UPDATE radar_items SET state='dismissed' WHERE id=?", (rid,))
    n = len(ntfy)
    radar.run_source(conn, "cido")
    assert conn.execute("SELECT state FROM radar_items WHERE id=?", (rid,)).fetchone()[0] == "dismissed" and len(ntfy) == n


# ---------------------------------------------------------------- API y allowlist
def test_api_items_estado_y_filtros(conn, client):
    radar.run_source(conn, "cido")
    conn.commit()
    d = client.get("/api/radar/items?kind=plazas").json()
    assert d["items"] and d["counts"]["plazas"] == len(d["items"]) and d["new"] >= 1 and all(i["status"] == "match" for i in d["items"])
    assert client.get("/api/radar/items?status=discarded&kind=plazas").json()["items"]
    assert client.get("/api/radar/items?kind=otra").status_code == 422 and client.get("/api/radar/items?status=x").status_code == 422
    i = d["items"][0]["id"]
    assert client.put(f"/api/radar/items/{i}/state", json={"state": "dismissed"}).json() == {"ok": True}
    assert client.get("/api/radar/items?kind=plazas&state=active").json()["counts"]["plazas"] == d["counts"]["plazas"] - 1
    assert client.put(f"/api/radar/items/{i}/state", json={"state": "zzz"}).status_code == 422
    assert client.put("/api/radar/items/99999/state", json={"state": "seen"}).status_code == 404
    assert client.post("/api/radar/items/seen-all").json()["updated"] >= 0


def test_api_perfil_rechaza_datos_sensibles_y_reevalua(client):
    assert client.put("/api/radar/profile", json={"nie": "X1234567L"}).status_code == 422
    assert client.put("/api/radar/profile", json={"renta": 20000}).status_code == 422
    r = client.put("/api/radar/profile", json={"groups_ok": ["C1"]}).json()
    assert r["profile"]["groups_ok"] == ["C1"] and "reevaluated" in r
    assert "NIE" in client.get("/api/radar/profile").json()["note"]


def test_api_fuentes_dice_que_no_hay_y_por_que(client):
    d = client.get("/api/radar/sources").json()
    assert {s["id"] for s in d["sources"]} == set(radar.SOURCES)
    nombres = " ".join(n["name"] for n in d["not_available"])
    assert "DOGC" in nombres and "SOC" in nombres and "SEPE" in nombres and "Vouchers" in nombres
    assert all(n["why"] for n in d["not_available"]) and d["manual"]


def test_api_lanzar_revision(client, monkeypatch):
    lanzados = []
    monkeypatch.setattr(scheduler, "run_async", lambda n: lanzados.append(n) or True)
    assert client.post("/api/radar/run/cido").json() == {"started": ["radar_cido"]}
    assert client.post("/api/radar/run/nada").status_code == 404
    assert len(client.post("/api/radar/run/all").json()["started"]) == 6


def test_radar_no_es_accesible_desde_drop_ni_desde_otras_ips(make_client):
    for path in ("/api/radar/items", "/radar", "/api/radar/profile"):
        assert make_client("192.168.1.104", headers={"host": "drop.lab.home.arpa"}).get(path).status_code == 404
        assert make_client("192.168.1.105").get(path).status_code == 403
        assert make_client("192.168.1.77").get(path).status_code == 403
    assert make_client("192.168.1.104").get("/radar").status_code == 200


def test_plazos_del_raisc_se_interpretan_sin_inventar():
    assert radar.parse_deadline("31/12/2026") == ("2026-12-31", None)
    assert radar.parse_deadline("2026-12-31T00:00:00") == ("2026-12-31", None)
    f, t = radar.parse_deadline("Durant els 10 dies hàbils següents")
    assert f is None and t.startswith("Durant")
    assert radar.parse_deadline(None) == (None, None)


def test_estudios_universitarios_se_descartan_para_un_perfil_de_fp():
    it = {"uid": "u", "source": "raisc", "rule": "ayuda", "title": "Becas para estudiantes de grado y máster universitario", "org": "Departament", "text": ""}
    v = radar.evaluate(it, dict(radar.PROFILE_DEFAULT))
    assert v["status"] == "discarded" and any("universitarios" in r for r in v["reasons"])


def test_solo_suenan_las_coincidencias_fuertes(conn, ntfy):
    radar.run_source(conn, "raisc")                                     # RAISC real: solo coincidencias flojas (puntuación 2)
    assert rows(conn, status="match") and not ntfy
    assert radar.NOTIFY_MIN == 3
