from datetime import datetime

import pytest

from app.config import get_settings
from app.services import logparse
from conftest import GRAFANA, TOKEN

L = "/api/ops/logs"
LOG_TOKEN = "log-test-0123456789abcdef"


@pytest.fixture
def logfile(tmp_path, monkeypatch, env):
    def make(lines, name="app.log", scan_mb=None):
        p = tmp_path / name
        p.write_text("\n".join(lines) + "\n", encoding="utf-8")
        monkeypatch.setenv("LOG_SOURCES", f"app={p}")
        if scan_mb:
            monkeypatch.setenv("LOG_MAX_SCAN_MB", str(scan_mb))
        get_settings.cache_clear()
        return p
    return make


# ------------------------------------------------------------------ parser
@pytest.mark.parametrize("line,ts,level,service,msg", [
    ("2026-12-12T21:00:01Z ERROR caddy: upstream down", "2026-12-12T22:00:01", "ERROR", "caddy", "ERROR caddy: upstream down"),
    ("2026-12-12 21:00:01,123 WARNING [authelia] intento fallido", "2026-12-12T21:00:01", "WARN", "authelia", "WARNING [authelia] intento fallido"),
    ("2026-12-12T21:00:01+01:00 INFO nginx[321]: reload ok", "2026-12-12T21:00:01", "INFO", "nginx", "INFO nginx[321]: reload ok"),
    ("Dec 12 21:00:01 pvt pvedaemon[1234]: worker failed: error al iniciar", "2026-12-12T21:00:01", "ERROR", "pvedaemon", "pvedaemon[1234]: worker failed: error al iniciar"),
    ("Dec  3 07:05:09 atlas sshd[9]: Accepted publickey", "2026-12-03T07:05:09", "INFO", "sshd", "sshd[9]: Accepted publickey"),
    ('{"ts":"2026-12-12T21:00:00Z","level":"warn","service":"api","msg":"lento"}', "2026-12-12T22:00:00", "WARN", "api", "lento"),
    ('{"time":"2026-12-12 10:00:00","severity":"CRITICAL","app":"db","message":"caído"}', "2026-12-12T10:00:00", "ERROR", "db", "caído"),
    ("sin fecha y con level=error dentro", None, "ERROR", "", "sin fecha y con level=error dentro"),
    ("línea normal sin nada", None, "INFO", "", "línea normal sin nada"),
    ("2026-12-12T21:00:01Z terror_handler ok", "2026-12-12T22:00:01", "INFO", "", "terror_handler ok"),         # «error» dentro de otra palabra no cuenta
])
def test_parse_line(env, line, ts, level, service, msg):
    e = logparse.parse_line(line, datetime(2026, 12, 12, 23, 0))
    assert (e["ts"], e["level"], e["service"], e["message"]) == (ts, level, service, msg)


def test_parse_line_caps_length_and_survives_junk(env):
    assert len(logparse.parse_line("x" * 100_000)["message"]) <= logparse.MAX_LINE + 1
    for junk in ("{", "{not json", "\x00\x01", "[]", "{}", '{"msg": 5}', "Foo 99 99:99:99 h x: y"):
        assert logparse.parse_line(junk)["level"] in logparse.LEVELS


def test_date_bounds(env):
    assert logparse.norm_bound("2026-12-12", False) == "2026-12-12T00:00:00" and logparse.norm_bound("2026-12-12", True) == "2026-12-12T23:59:59"
    assert logparse.norm_bound("2026-12-12T10:30", False) == "2026-12-12T10:30:00" and logparse.norm_bound("2026-12-12 10:30", True) == "2026-12-12T10:30:59"
    assert logparse.norm_bound(None, False) is None
    for bad in ("ayer", "2026-13-01x", "12/12/2026"):
        with pytest.raises(ValueError):
            logparse.norm_bound(bad, False)


# ------------------------------------------------------------------ lectura de ficheros
def sample(n=300):
    lv = ["INFO", "WARNING", "ERROR"]
    return [f"2026-12-{1 + i // 24:02d}T{i % 24:02d}:00:00 {lv[i % 3]} svc{i % 2}: evento {i}" for i in range(n)]


def test_newest_first_and_pagination_walks_every_line_once(client, logfile):
    logfile(sample(300))
    seen, cursor = [], None
    for _ in range(20):
        r = client.get(L, params={"source": "app", "limit": 70, **({"cursor": cursor} if cursor is not None else {})}).json()
        seen += [e["message"].split("evento ")[1] for e in r["entries"]]
        cursor = r["next_cursor"]
        if cursor is None:
            break
    assert seen == [str(i) for i in range(299, -1, -1)]


def test_pagination_with_filters(client, logfile):
    logfile(sample(300))
    got, cursor = [], None
    while True:
        r = client.get(L, params={"source": "app", "level": "ERROR", "limit": 25, **({"cursor": cursor} if cursor is not None else {})}).json()
        got += [int(e["message"].split("evento ")[1]) for e in r["entries"]]
        cursor = r["next_cursor"]
        if cursor is None:
            break
    assert got == [i for i in range(299, -1, -1) if i % 3 == 2] and all(e["level"] == "ERROR" for e in r["entries"])


def test_filters_level_service_text_and_dates(client, logfile):
    logfile(sample(72))
    q = lambda **p: client.get(L, params={"source": "app", "limit": 500, **p}).json()["entries"]
    assert {e["level"] for e in q(level="WARN")} == {"WARN"} and len(q(level="warn")) == 24                        # sin distinguir mayúsculas
    assert len(q(level="ERROR,WARN")) == 48
    assert {e["service"] for e in q(service="SVC1")} == {"svc1"} and len(q(service="svc1")) == 36
    assert [e["message"].endswith("evento 40") for e in q(q="EVENTO 40")] == [True]
    assert len(q(**{"from": "2026-12-02", "to": "2026-12-02"})) == 24 and len(q(**{"from": "2026-12-03"})) == 24
    assert len(q(**{"from": "2026-12-02T10:00", "to": "2026-12-02T12:00"})) == 3
    assert len(q(level="ERROR", service="svc0", q="evento")) == 12                                                 # i%3==2 y i par


def test_scan_is_bounded_and_resumable(client, logfile, monkeypatch):
    """Con tope de 1 MB, un fichero de ~3 MB no se lee entero; el cursor permite seguir donde se quedó."""
    lines = [f"2026-12-12T10:00:00 INFO svc: relleno {i} " + "x" * 90 for i in range(30_000)] + ["2026-12-12T10:00:00 ERROR svc: la aguja"]
    p = logfile(lines)
    monkeypatch.setenv("LOG_MAX_SCAN_MB", "1"); get_settings.cache_clear()
    assert p.stat().st_size > 3_000_000
    r = client.get(L, params={"source": "app", "q": "aguja"}).json()
    assert len(r["entries"]) == 1 and r["entries"][0]["level"] == "ERROR"                                   # la aguja está al final
    r = client.get(L, params={"source": "app", "q": "no-existe"}).json()
    assert r["entries"] == [] and r["truncated"] is True and r["scanned_bytes"] <= 1_000_000 + logparse.CHUNK and r["next_cursor"] > 0
    total, cursor, rounds = 0, None, 0
    while True:
        r = client.get(L, params={"source": "app", "q": "relleno", "limit": 500, **({"cursor": cursor} if cursor is not None else {})}).json()
        total += len(r["entries"]); cursor = r["next_cursor"]; rounds += 1
        if cursor is None or rounds > 100:
            break
    assert total == 30_000                                                                                    # ni una línea repetida ni perdida


def test_file_edge_cases(client, logfile):
    p = logfile(["2026-12-12T10:00:00 INFO a: uno", "2026-12-12T10:00:01 INFO a: dos"])
    p.write_bytes(b"2026-12-12T10:00:00 INFO a: uno\n2026-12-12T10:00:01 WARN a: sin salto final")              # sin \n al final
    assert [e["message"].endswith("final") for e in client.get(L, params={"source": "app"}).json()["entries"]][0]
    p.write_bytes(b"")
    assert client.get(L, params={"source": "app"}).json()["entries"] == []
    p.write_bytes(b"\n\n\n   \n")
    assert client.get(L, params={"source": "app"}).json()["entries"] == []
    p.write_bytes(b"2026-12-12T10:00:00 INFO a: bytes \xff\xfe rotos\n")
    assert "rotos" in client.get(L, params={"source": "app"}).json()["entries"][0]["message"]
    p.write_bytes(b"2026-12-12T10:00:00 INFO a: " + b"y" * 3_000_000 + b"\n2026-12-12T10:00:01 INFO a: cola\n")      # una línea gigante
    r = client.get(L, params={"source": "app", "limit": 5}).json()
    assert [e["message"].endswith("cola") for e in r["entries"]][0] and len(r["entries"]) == 2 and len(r["entries"][1]["message"]) <= logparse.MAX_LINE + 1


def test_unknown_missing_and_traversal_sources(client, logfile, tmp_path):
    logfile(["2026-12-12T10:00:00 INFO a: x"])
    for src in ("otra", "../etc/passwd", "/etc/passwd", "app/../app", "..", "APP", ""):
        assert client.get(L, params={"source": src}).status_code in (404, 422), src
    (tmp_path / "app.log").unlink()
    assert client.get(L, params={"source": "app"}).status_code == 404
    src = {s["name"]: s for s in client.get(f"{L}/sources").json()["sources"]}
    assert src["app"]["exists"] is False and src["api"]["kind"] == "api"


def test_sources_endpoint_lists_files_and_api(client, logfile):
    logfile(sample(10))
    s = client.get(f"{L}/sources").json()["sources"]
    assert [x["name"] for x in s] == ["app", "api"] and s[0]["exists"] and s[0]["size"] > 0 and s[0]["modified"]


@pytest.mark.parametrize("params", [{"level": "FATALITY"}, {"from": "ayer"}, {"to": "2026-13-45x"}, {"limit": 0}, {"limit": 501}, {"cursor": -1}, {"q": "x" * 101}, {"service": "s" * 61}])
def test_read_validation(client, logfile, params):
    logfile(sample(5))
    assert client.get(L, params={"source": "app", **params}).status_code == 422


def test_log_sources_config_parsing(monkeypatch, env):
    monkeypatch.setenv("LOG_SOURCES", "uno=/logs/a.log; dos = /logs/b.log ;malformado;=/x;tres=")
    get_settings.cache_clear()
    assert {k: str(v) for k, v in get_settings().log_sources.items()} == {"uno": "/logs/a.log", "dos": "/logs/b.log"}


# ------------------------------------------------------------------ API de ingesta
AUTH = {"Authorization": f"Bearer {LOG_TOKEN}"}


def test_ingest_requires_token(client):
    body = {"entries": [{"message": "hola"}]}
    assert client.post(f"{L}/ingest", json=body).status_code == 401
    for hdr in ({"Authorization": "Bearer mal"}, {"X-Log-Token": "mal"}, {"X-Webhook-Token": TOKEN}, {"Authorization": f"Bearer {TOKEN}"}, {"X-Log-Token": ""}):
        assert client.post(f"{L}/ingest", json=body, headers=hdr).status_code == 401
    assert client.get(L, params={"source": "api"}).json()["entries"] == []
    for hdr in (AUTH, {"X-Log-Token": LOG_TOKEN}):
        assert client.post(f"{L}/ingest", json=body, headers=hdr).status_code == 201


def test_ingest_fails_closed_without_configured_token(client, monkeypatch):
    monkeypatch.setenv("LOG_TOKEN", ""); get_settings.cache_clear()
    assert client.post(f"{L}/ingest", json={"entries": [{"message": "x"}]}, headers={"X-Log-Token": ""}).status_code == 401


def test_ingest_and_read_api_source(client):
    entries = [{"message": "disco al 95%", "level": "error", "service": "pve", "ts": "2026-12-12T10:00:00Z"}, {"message": "todo bien", "level": "INFO", "service": "pve"},
               {"message": "latencia alta", "level": "warning", "service": "caddy", "ts": "2026-12-12T09:00:00"}]
    r = client.post(f"{L}/ingest", json={"entries": entries}, headers=AUTH)
    assert r.status_code == 201 and r.json() == {"accepted": 3}
    q = lambda **p: client.get(L, params={"source": "api", **p}).json()
    got = q()["entries"]
    assert [e["message"] for e in got] == ["latencia alta", "todo bien", "disco al 95%"]                       # más recientes primero (orden de llegada)
    assert got[2]["ts"] == "2026-12-12T11:00:00" and got[2]["level"] == "ERROR"                                # Z → hora de Madrid
    assert [e["level"] for e in q(level="ERROR,WARN")["entries"]] == ["WARN", "ERROR"]
    assert [e["message"] for e in q(service="PVE")["entries"]] == ["todo bien", "disco al 95%"]
    assert [e["message"] for e in q(q="95%")["entries"]] == ["disco al 95%"]                                  # % literal
    assert [e["message"] for e in q(**{"from": "2026-12-12T10:30"})["entries"]][-1] == "disco al 95%" and len(q(**{"to": "2026-12-12T09:30"})["entries"]) == 1
    p1 = q(limit=2); assert len(p1["entries"]) == 2 and p1["next_cursor"]
    p2 = q(limit=2, cursor=p1["next_cursor"]); assert [e["message"] for e in p2["entries"]] == ["disco al 95%"] and p2["next_cursor"] is None


@pytest.mark.parametrize("entry", [{"message": ""}, {"message": "x" * 4001}, {"message": "m", "level": "SUPER"}, {"message": "m", "ts": "ayer"}, {"message": "m", "service": "s" * 61}, {}])
def test_ingest_validation(client, entry):
    assert client.post(f"{L}/ingest", json={"entries": [entry]}, headers=AUTH).status_code == 422
    assert client.get(L, params={"source": "api"}).json()["entries"] == []


def test_ingest_batch_limits_and_retention(client, raw_db, monkeypatch):
    assert client.post(f"{L}/ingest", json={"entries": []}, headers=AUTH).status_code == 422
    assert client.post(f"{L}/ingest", json={"entries": [{"message": "m"}] * 501}, headers=AUTH).status_code == 422
    from app.routers import logs
    monkeypatch.setattr(logs, "KEEP_ROWS", 10)
    for _ in range(3):
        assert client.post(f"{L}/ingest", json={"entries": [{"message": f"m{i}"} for i in range(8)]}, headers=AUTH).status_code == 201
    assert raw_db.execute("SELECT COUNT(*) FROM ops_logs").fetchone()[0] == 10                                  # se queda con los 10 últimos


def test_ingested_text_is_stored_verbatim(client):
    evil = "<script>alert(1)</script> \"; DROP TABLE ops_logs; --"
    client.post(f"{L}/ingest", json={"entries": [{"message": evil, "service": "<b>x</b>"}]}, headers=AUTH)
    r = client.get(L, params={"source": "api"})
    assert r.headers["content-type"].startswith("application/json") and r.json()["entries"][0]["message"] == evil


# ------------------------------------------------------------------ allowlist por IP
def test_grafana_ip_cannot_reach_ops_or_logs(make_client, logfile):
    logfile(sample(3))
    g = make_client(GRAFANA)
    assert g.get(L, params={"source": "app"}).status_code == 403
    assert g.post(f"{L}/ingest", json={"entries": [{"message": "x"}]}, headers=AUTH).status_code == 403
    assert g.get("/api/ops/snippets").status_code == 403
    other = make_client("10.9.9.9")
    assert other.get(f"{L}/sources").status_code == 403 and other.post(f"{L}/ingest", json={"entries": [{"message": "x"}]}, headers=AUTH).status_code == 403
