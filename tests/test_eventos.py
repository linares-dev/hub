"""Eventos tech con respuestas reales guardadas (CTFtime, Devpost, agenda de Catalunya) y una red simulada."""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app import db
from app.config import get_settings
from app.services import eventos, netfetch, push, scheduler

FIX = Path(__file__).parent / "fixtures"
CALLS: list[str] = []
NOW = datetime(2026, 12, 14, 22, 0, tzinfo=timezone.utc)
STATE = {}


def fake(url, headers, timeout):
    CALLS.append(url)
    if url.endswith("/robots.txt"):
        return (200, b"User-agent: *\nCrawl-delay: 10\nDisallow: /user/\n") if "ctftime" in url else (404, b"")
    if "ctftime.org/api" in url:
        return 200, (FIX / "eventos_ct.json").read_bytes()
    if "devpost.com/api" in url:
        return 200, (FIX / ("eventos_dp2.json" if "page=2" in url else "eventos_dp1.json")).read_bytes()
    if "rhpv-yr4f" in url:
        return 200, STATE.get("agenda", (FIX / "eventos_ag.json").read_bytes())
    return 404, b""


@pytest.fixture(autouse=True)
def red(monkeypatch, env):
    monkeypatch.setattr(netfetch, "transport", fake)
    monkeypatch.setattr(netfetch, "MIN_INTERVAL", {})
    monkeypatch.setattr(netfetch, "DEFAULT_INTERVAL", 0)
    monkeypatch.setattr(scheduler, "now", lambda: datetime(2026, 12, 14, 23, 0, tzinfo=scheduler.tz()) - timedelta(hours=11))   # 12:00 Madrid
    monkeypatch.setattr(eventos, "utcnow", lambda: NOW)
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
    sql = "SELECT * FROM eventos_items" + (" WHERE " + " AND ".join(f"{k}=?" for k in w) if w else "")
    return [dict(r) for r in conn.execute(sql, tuple(w.values()))]


def ctf(**kw):
    base = {"uid": "ctftime:1", "source": "ctftime", "kind": "ctf", "title": "Prueba CTF", "online": True, "location": "", "restrictions": "Open", "weight": 30.0, "format": "Jeopardy",
            "starts_at": "2026-12-20T10:00:00Z", "ends_at": "2026-12-21T10:00:00Z", "url": "https://ctftime.org/event/1"}
    return {**base, **kw}


# ---------------------------------------------------------------- reglas
def test_ctf_online_abierto_y_reconocido_entra_con_aviso():
    v = eventos.evaluate(ctf())
    assert v["status"] == "match" and v["score"] >= eventos.NOTIFY_MIN
    assert eventos.evaluate(ctf(weight=5.0))["score"] < eventos.NOTIFY_MIN                # online sin peso: entra en la lista pero no suena
    assert eventos.evaluate(ctf(restrictions="Academic"))["flags"]                       # académico: se señala


def test_ctf_prequalified_o_invitado_se_descarta():
    for r in ("Prequalified", "Invite"):
        v = eventos.evaluate(ctf(restrictions=r))
        assert v["status"] == "discarded" and "clasificados" in v["reasons"][0]


def test_ctf_presencial_solo_en_barcelona():
    dentro = eventos.evaluate(ctf(online=False, location="Barcelona, Spain"))
    assert dentro["status"] == "match" and dentro["score"] >= 5
    assert eventos.evaluate(ctf(online=False, location="Cataluña"))["status"] == "match"
    fuera = eventos.evaluate(ctf(online=False, location="UAE, Dubai"))
    assert fuera["status"] == "discarded" and "fuera de Barcelona" in fuera["reasons"][0]
    assert eventos.evaluate(ctf(online=False, location="Madrid, Spain"))["status"] == "discarded"


def test_hackathon_solo_espana_y_barcelona_destaca():
    h = {"uid": "devpost:1", "source": "devpost", "kind": "hackathon", "title": "HackBCN", "online": False, "location": "Universitat Politècnica de Catalunya, Barcelona", "open_state": "open"}
    v = eventos.evaluate(h)
    assert v["status"] == "match" and "inscripción abierta" in v["reasons"]
    assert eventos.evaluate({**h, "location": "Madrid, Spain"})["status"] == "discarded"
    assert eventos.evaluate({**h, "location": "Boston, MA"}) is None                       # fuera de España: ni se guarda


def test_agenda_solo_con_terminos_tech_estrictos():
    a = {"uid": "agenda:1", "source": "agenda", "kind": "actividad", "title": "Taller de ciberseguretat per a famílies", "location": "Biblioteca, Barcelona", "text": ""}
    assert eventos.evaluate(a)["status"] == "match"
    assert eventos.evaluate({**a, "title": "Concert de primavera", "text": "música"}) is None
    assert eventos.evaluate({**a, "title": "Programació d'espectacles"}) is None


def test_fechas_de_devpost():
    assert eventos.parse_devpost_dates("Jan 15 - 17, 2027") == ("2027-01-15T00:00:00Z", "2027-01-17T00:00:00Z")
    assert eventos.parse_devpost_dates("Dec 22 - Jan 03, 2027") == ("2026-12-22T00:00:00Z", "2027-01-03T00:00:00Z")
    assert eventos.parse_devpost_dates("Dec 20, 2027") == ("2027-12-20T00:00:00Z", "2027-12-20T00:00:00Z")
    assert eventos.parse_devpost_dates("pronto") == (None, None) and eventos.parse_devpost_dates("") == (None, None)


# ---------------------------------------------------------------- ejecución real (fixtures reales)
def test_ctftime_real_guarda_online_y_descarta_presenciales_fuera(conn, ntfy):
    msg = eventos.run_source(conn, "ctftime")
    assert "21 leídos" in msg
    ok = rows(conn, status="match"); off = rows(conn, status="discarded")
    assert len(ok) >= 10 and all(r["online"] == 1 for r in ok)
    assert off and all(not r["online"] or "clasificados" in " ".join(json.loads(r["reasons"])) for r in off)
    assert any("fuera de Barcelona" in " ".join(json.loads(r["reasons"])) for r in off)       # Dubái, Túnez, Bucarest
    assert any("clasificados" in " ".join(json.loads(r["reasons"])) for r in off)             # «Prequalified» real
    assert all(r["url"].startswith("https://ctftime.org/event/") for r in ok)


def test_ctftime_avisa_solo_de_lo_fuerte_y_no_repite(conn, ntfy):
    eventos.run_source(conn, "ctftime")
    assert ntfy and all(t[0] == "hub-eventos" for t in ntfy) and "Inscripción abierta" in ntfy[0][2]
    n = len(ntfy)
    eventos.run_source(conn, "ctftime")
    assert len(ntfy) == n


def test_ctftime_respeta_robots_y_usa_cache(conn):
    eventos.run_source(conn, "ctftime"); n = len(CALLS)
    assert any(u.endswith("/robots.txt") for u in CALLS)
    eventos.fetch_ctftime(NOW)
    assert len(CALLS) == n
    assert netfetch.MIN_INTERVAL is not None


def test_ritmo_de_ctftime_es_el_de_su_robots():
    import importlib
    nf = importlib.reload(netfetch)
    assert nf.MIN_INTERVAL["ctftime.org"] >= 10


def test_devpost_real_sin_espana_no_inventa_nada(conn):
    msg = eventos.run_source(conn, "devpost")
    assert "59 leídos" in msg and not rows(conn)                                   # 59 presenciales, ninguno en España
    assert sum("devpost.com/api" in u for u in CALLS) == 2                           # paginación: 2 páginas de 40


def test_agenda_real_y_vacia(conn):
    msg = eventos.run_source(conn, "agenda")
    assert "1 leídos" in msg and not rows(conn)                                     # el único registro real no tiene términos tech
    STATE["agenda"] = b"[]"
    conn.execute("DELETE FROM http_cache")                                           # sin caché para ver la respuesta vacía
    assert "0 leídos" in eventos.run_source(conn, "agenda")


def test_evento_terminado_no_se_guarda(conn):
    it = ctf(ends_at="2026-12-01T10:00:00Z", starts_at="2026-11-30T10:00:00Z")
    eventos.run_source(conn, "ctftime", [it])
    assert not rows(conn)


def test_ejecucion_registrada_y_error_tambien(conn, monkeypatch):
    eventos.run_source(conn, "ctftime")
    run = dict(conn.execute("SELECT * FROM eventos_runs ORDER BY id DESC LIMIT 1").fetchone())
    assert run["source"] == "ctftime" and run["error"] is None and run["fetched"] == 21
    monkeypatch.setattr(netfetch, "transport", lambda u, h, t: (503, b""))
    with pytest.raises(netfetch.FetchError):
        eventos.run_source(conn, "devpost")
    assert dict(conn.execute("SELECT * FROM eventos_runs ORDER BY id DESC LIMIT 1").fetchone())["error"]


# ---------------------------------------------------------------- recordatorio 24 h
def test_recordatorio_solo_de_lo_que_sigues_y_una_vez(conn, ntfy):
    eventos.run_source(conn, "ctftime", [ctf(starts_at="2026-12-15T12:00:00Z", ends_at="2026-12-16T12:00:00Z")])
    ntfy.clear()
    assert eventos.remind(conn, NOW) == 0 and not ntfy                           # sin seguir, nada
    conn.execute("UPDATE eventos_items SET follow=1")
    assert eventos.remind(conn, NOW) == 1 and "Mañana" in ntfy[0][1] and ntfy[0][0] == "hub-eventos"
    assert eventos.remind(conn, NOW) == 0 and len(ntfy) == 1                     # una sola vez


def test_no_recuerda_si_falta_mas_de_un_dia(conn, ntfy):
    eventos.run_source(conn, "ctftime", [ctf(starts_at="2026-12-20T12:00:00Z")])
    conn.execute("UPDATE eventos_items SET follow=1"); ntfy.clear()
    assert eventos.remind(conn, NOW) == 0


def test_los_cuatro_trabajos_estan_en_ops(client):
    eventos.register_jobs()
    assert {"eventos_ctftime", "eventos_devpost", "eventos_agenda", "eventos_recordatorios"} <= set(scheduler.JOBS)
    jobs = {j["name"]: j for j in client.get("/api/jobs").json()["jobs"]}
    assert {"eventos_ctftime", "eventos_recordatorios"} <= set(jobs)


def test_trabajo_guarda_su_ultima_ejecucion(client):
    eventos.register_jobs()
    assert scheduler.run_job("eventos_ctftime", trigger="manual")["status"] == "ok"
    j = {x["name"]: x for x in client.get("/api/jobs").json()["jobs"]}["eventos_ctftime"]
    assert j["last_status"] == "ok" and "leídos" in (j["last_detail"] or "")


# ---------------------------------------------------------------- API y allowlist
def test_api_items_estado_seguir_y_filtros(conn, client):
    eventos.run_source(conn, "ctftime"); conn.commit()
    d = client.get("/api/eventos/items?kind=ctf").json()
    assert d["items"] and d["counts"]["ctf"] == len(d["items"]) and d["new"] >= 1
    i = d["items"][0]["id"]
    assert client.put(f"/api/eventos/items/{i}/follow", json={"follow": True}).json() == {"ok": True}
    assert [x["id"] for x in client.get("/api/eventos/items?only_follow=true").json()["items"]] == [i]
    assert client.put(f"/api/eventos/items/{i}/follow", json={"follow": "si"}).status_code == 422
    assert client.put(f"/api/eventos/items/{i}/state", json={"state": "dismissed"}).json() == {"ok": True}
    assert client.get("/api/eventos/items?kind=ctf&state=active").json()["counts"]["ctf"] == d["counts"]["ctf"] - 1
    assert client.get("/api/eventos/items?kind=x").status_code == 422 and client.get("/api/eventos/items?status=x").status_code == 422
    assert client.put("/api/eventos/items/99999/state", json={"state": "seen"}).status_code == 404
    assert client.put("/api/eventos/items/99999/follow", json={"follow": True}).status_code == 404
    assert client.post("/api/eventos/items/seen-all").json()["updated"] >= 0


def test_api_fuentes_dice_que_no_hay_y_por_que(client):
    d = client.get("/api/eventos/sources").json()
    assert {s["id"] for s in d["sources"]} == set(eventos.SOURCES)
    nombres = " ".join(n["name"] for n in d["not_available"])
    assert "Meetup" in nombres and "Eventbrite" in nombres and all(n["why"] for n in d["not_available"]) and d["manual"]


def test_api_lanzar_revision(client, monkeypatch):
    lanzados = []
    monkeypatch.setattr(scheduler, "run_async", lambda n: lanzados.append(n) or True)
    assert client.post("/api/eventos/run/ctftime").json() == {"started": ["eventos_ctftime"]}
    assert client.post("/api/eventos/run/nada").status_code == 404
    assert len(client.post("/api/eventos/run/all").json()["started"]) == 3


def test_eventos_no_accesible_desde_drop_ni_otras_ips(make_client):
    for path in ("/api/eventos/items", "/eventos", "/api/eventos/sources"):
        assert make_client("192.168.1.104", headers={"host": "drop.lab.home.arpa"}).get(path).status_code == 404
        assert make_client("192.168.1.105").get(path).status_code == 403
        assert make_client("192.168.1.77").get(path).status_code == 403
    assert make_client("192.168.1.104").get("/eventos").status_code == 200
