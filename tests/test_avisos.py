"""Avisos push (ntfy): silencio 23:00–07:30, excepción de partido, deduplicación, resumen, dry-run y planificador."""
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from app import db
from app.config import get_settings
from app.services import appsettings, push, scheduler

MAD = ZoneInfo("Europe/Madrid")


def at(h, m=0):
    return datetime(2026, 12, 14, h, m, tzinfo=MAD)


@pytest.fixture
def conn(env):
    c = db.connect()
    yield c
    c.close()


@pytest.fixture
def sent(monkeypatch, env):
    """ntfy «configurado» con un envío simulado que recoge lo publicado."""
    monkeypatch.setenv("NTFY_URL", "http://ntfy.test")
    monkeypatch.setenv("NTFY_TOKEN", "tk_test")
    get_settings.cache_clear()
    out = []
    monkeypatch.setattr(push, "_post", lambda topic, title, msg, prio, click, tags: out.append((topic, title, msg)))
    return out


def test_silencio_ventana_que_cruza_medianoche(conn):
    assert push.in_quiet(conn, at(23, 0)) and push.in_quiet(conn, at(3, 0)) and push.in_quiet(conn, at(7, 29))
    assert not push.in_quiet(conn, at(7, 30)) and not push.in_quiet(conn, at(12, 0)) and not push.in_quiet(conn, at(22, 59))


def test_silencio_configurable_y_desactivable(conn):
    appsettings.put(conn, "quiet_start", "01:00"); appsettings.put(conn, "quiet_end", "02:00")
    assert not push.in_quiet(conn, at(23, 30)) and push.in_quiet(conn, at(1, 30))
    appsettings.put(conn, "quiet_enabled", False)
    assert not push.in_quiet(conn, at(1, 30))


def test_sin_ntfy_es_dry_run(conn):
    r = push.send(conn, "hub-test", "t", "m", at=at(12))
    assert r["status"] == "dry-run"
    assert conn.execute("SELECT status FROM notify_log").fetchone()[0] == "dry-run"


def test_aviso_normal_en_silencio_se_retiene_y_no_se_envia(conn, sent):
    assert push.send(conn, "hub-meteo", "Lluvia", "mañana llueve", at=at(2))["status"] == "held"
    assert sent == []


def test_aviso_normal_fuera_de_silencio_se_envia(conn, sent):
    assert push.send(conn, "hub-meteo", "Lluvia", "x", at=at(9))["status"] == "sent"
    assert sent == [("hub-meteo", "Lluvia", "x")]


def test_partido_suena_en_silencio_solo_con_modo_partido(conn, sent):
    assert push.send(conn, "hub-fcb", "Gol", "1-0", kind="match", at=at(2))["status"] == "sent"
    appsettings.put(conn, "match_mode", False)
    assert push.send(conn, "hub-fcb", "Gol", "2-0", kind="match", at=at(2))["status"] == "suppressed"
    assert len(sent) == 1


def test_partido_respeta_silencio_si_se_configura(conn, sent):
    appsettings.put(conn, "match_ignores_quiet", False)
    assert push.send(conn, "hub-fcb", "Gol", "1-0", kind="match", at=at(2))["status"] == "held"
    assert sent == []


def test_urgente_siempre_suena(conn, sent):
    assert push.send(conn, "hub-sistema", "Fallo", "x", kind="urgent", at=at(3))["status"] == "sent"


def test_dedupe_por_clave(conn, sent):
    assert push.send(conn, "hub-radar", "Beca", "x", key="beca-1", at=at(10))["status"] == "sent"
    assert push.send(conn, "hub-radar", "Beca", "x", key="beca-1", at=at(10))["status"] == "duplicate"
    assert len(sent) == 1


def test_resumen_al_acabar_el_silencio(conn, sent):
    for i in range(3):
        push.send(conn, "hub-meteo", f"Aviso {i}", "detalle", at=at(1))
    assert push.flush_held(conn, at(3))["digested"] == 0            # sigue en silencio
    r = push.flush_held(conn, at(8))
    assert r["digested"] == 3 and r["status"] == "sent"
    assert len(sent) == 1 and "3 avisos" in sent[0][1] and "Aviso 2" in sent[0][2]
    assert conn.execute("SELECT COUNT(*) FROM notify_log WHERE status='held'").fetchone()[0] == 0
    assert push.flush_held(conn, at(9))["digested"] == 0            # no se repite


def test_error_de_ntfy_no_lanza_y_queda_registrado(conn, monkeypatch, env):
    monkeypatch.setenv("NTFY_URL", "http://ntfy.test"); monkeypatch.setenv("NTFY_TOKEN", "tk"); get_settings.cache_clear()
    def boom(*a): raise OSError("sin red")
    monkeypatch.setattr(push, "_post", boom)
    r = push.send(conn, "hub-test", "t", "m", at=at(12))
    assert r["status"] == "error" and "sin red" in r["error"]


def test_topic_invalido(conn):
    with pytest.raises(ValueError):
        push.send(conn, "otra-cosa", "t", "m")
    with pytest.raises(ValueError):
        push.send(conn, "hub-x", "t", "m", kind="raro")


# ---------------------------------------------------------------- API
def test_api_ajustes(client):
    s = client.get("/api/settings").json()
    assert s["settings"]["quiet_start"] == "23:00" and s["settings"]["quiet_end"] == "07:30" and s["ntfy"]["configured"] is False
    assert client.put("/api/settings", json={"quiet_end": "08:15", "spoiler_free": True}).status_code == 200
    assert client.get("/api/settings").json()["settings"]["quiet_end"] == "08:15"
    assert client.put("/api/settings", json={"quiet_end": "25:99"}).status_code == 422
    assert client.put("/api/settings", json={"nada": True}).status_code == 422
    assert client.put("/api/settings", json={"match_mode": "si"}).status_code == 422


def test_api_aviso_de_prueba_y_log(client):
    assert client.post("/api/notify/test", json={"topic": "hub-test"}).json()["status"] in ("dry-run", "held")
    assert client.post("/api/notify/test", json={"topic": "raro"}).status_code == 422
    assert len(client.get("/api/notify/log").json()["log"]) == 1


# ---------------------------------------------------------------- planificador
def _reg(name, func, **kw):
    scheduler.JOBS[name] = scheduler.Job(name, name, func, **kw)


@pytest.fixture
def jobs_clean():
    antes = dict(scheduler.JOBS)
    scheduler.JOBS.clear()
    yield
    scheduler.JOBS.clear(); scheduler.JOBS.update(antes)


def test_tarea_ok_y_error_quedan_registradas(client, jobs_clean):
    _reg("buena", lambda: "3 filas", every=60)
    def mala(): raise RuntimeError("fuente caída")
    _reg("mala", mala, every=60)
    assert scheduler.run_job("buena")["status"] == "ok"
    r = scheduler.run_job("mala")
    assert r["status"] == "error" and "fuente caída" in r["error"]
    rows = {j["name"]: j for j in client.get("/api/jobs").json()["jobs"]}
    assert rows["buena"]["last_status"] == "ok" and rows["buena"]["last_detail"] == "3 filas" and rows["buena"]["errors"] == 0
    assert rows["mala"]["last_status"] == "error" and "fuente caída" in rows["mala"]["last_error"] and rows["mala"]["errors"] == 1
    runs = client.get("/api/jobs/mala/runs").json()["runs"]
    assert runs[0]["status"] == "error" and runs[0]["trigger"] == "schedule"


def test_una_tarea_rota_no_afecta_a_las_demas(client, jobs_clean):
    def mala(): raise ValueError("x")
    _reg("a", mala, every=60); _reg("b", lambda: "ok", every=60)
    scheduler.run_job("a"); assert scheduler.run_job("b")["status"] == "ok"


def test_programacion_periodica(client, jobs_clean, raw_db):
    _reg("p", lambda: None, every=3600)
    c = db.connect(); scheduler.sync_registry(c); c.close()
    row = lambda: raw_db.execute("SELECT * FROM sched_jobs WHERE name='p'").fetchone()
    job = scheduler.JOBS["p"]
    assert scheduler.is_due(job, row(), at(10))                       # nunca ejecutada
    scheduler.run_job("p")
    assert not scheduler.is_due(job, row(), scheduler.now())          # recién ejecutada


def test_programacion_diaria_con_margen(client, jobs_clean, raw_db):
    _reg("d", lambda: None, at="04:10", grace=60)
    c = db.connect(); scheduler.sync_registry(c); c.close()
    row = raw_db.execute("SELECT * FROM sched_jobs WHERE name='d'").fetchone()
    job = scheduler.JOBS["d"]
    assert not scheduler.is_due(job, row, at(4, 9))
    assert scheduler.is_due(job, row, at(4, 10)) and scheduler.is_due(job, row, at(5, 9))
    assert not scheduler.is_due(job, row, at(5, 11))                  # pasado el margen no recupera


def test_pausar_una_tarea(client, jobs_clean, raw_db):
    _reg("z", lambda: None, every=60)
    c = db.connect(); scheduler.sync_registry(c); c.close()
    assert client.put("/api/jobs/z", json={"enabled": False}).status_code == 200
    row = raw_db.execute("SELECT * FROM sched_jobs WHERE name='z'").fetchone()
    assert not scheduler.is_due(scheduler.JOBS["z"], row, at(10))
    assert client.put("/api/jobs/nope", json={"enabled": True}).status_code == 404
    assert client.post("/api/jobs/nope/run").status_code == 404


def test_rutas_de_ajustes_respetan_la_allowlist(make_client):
    for path in ("/api/settings", "/api/jobs", "/api/notify/log"):
        assert make_client("192.168.1.105").get(path).status_code == 403
        assert make_client("10.9.9.9").get(path).status_code == 403
        assert make_client("192.168.1.104").get(path).status_code == 200
