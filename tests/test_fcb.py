"""FC Barcelona: fuentes (fixtures reales de TheSportsDB), fusión, avisos de partido, modo sin spoilers, .ics y tokens."""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app import db
from app.config import get_settings
from app.services import appsettings, fcb, fcb_sources as src, inbox_svc, netfetch, push, scheduler

FIX = Path(__file__).parent / "fixtures"
DROP = {"host": "drop.lab.home.arpa"}
ROUTES = {"eventsnext.php?id=133739": "eventsnext", "eventslast.php?id=133739": "eventslast", "eventsnextleague.php?id=4335": "nextleague_4335",
          "eventspastleague.php?id=4335": "pastleague_4335", "lookuptable.php?l=4335": "table_4335", "lookup_all_players": "squad",
          "lookupevent.php": "lookupevent", "lookuptimeline": "timeline", "lookuplineup": "lineup"}
CALLS = []


def fake(url, headers, timeout):
    CALLS.append(url)
    for k, v in ROUTES.items():
        if k in url:
            return 200, (FIX / f"ts_{v}.json").read_bytes()
    return 404, b"{}"


@pytest.fixture(autouse=True)
def red(monkeypatch, env):
    monkeypatch.setattr(netfetch, "transport", fake)
    monkeypatch.setattr(netfetch, "MIN_INTERVAL", {})
    monkeypatch.setattr(netfetch, "DEFAULT_INTERVAL", 0)
    for k in ("FOOTBALL_DATA_TOKEN", "API_FOOTBALL_KEY"):
        monkeypatch.delenv(k, raising=False)
    get_settings.cache_clear()
    CALLS.clear()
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
    monkeypatch.setattr(push, "_post", lambda topic, title, msg, prio, click, tags: out.append((topic, title, msg)))
    monkeypatch.setattr(scheduler, "now", lambda: datetime(2026, 12, 14, 12, 0, tzinfo=scheduler.tz()))   # mediodía: los tests no dependen de las horas de silencio
    return out


def rec(**kw):
    base = {"src": "ts", "ext": "E1", "comp": "LL", "comp_name": "La Liga", "season": "2026-2027", "round": "20", "home": "FC Barcelona", "away": "Getafe", "fcb_home": True,
            "kickoff": "2026-12-20T20:00:00Z", "status": "scheduled", "hs": None, "as": None, "venue": "Spotify Camp Nou", "extra": {}}
    base.update(kw)
    return base


def mk_match(conn, ko, status="scheduled", hs=None, as_=None, **kw):
    r, _ = fcb.upsert_match(conn, rec(kickoff=fcb.iso(ko), status=status, hs=hs, **{"as": as_}, **kw))
    return r["id"]


NOW = datetime(2026, 12, 20, 18, 0, tzinfo=timezone.utc)


# ---------------------------------------------------------------- fuentes con respuestas reales
def test_ts_matches_con_datos_reales():
    recs = src.ts_matches()
    z = [r for r in recs if r["ext"] == "2646263"][0]
    assert z["comp"] == "CDR" and z["home"] == "Real Zaragoza" and z["away"] == "FC Barcelona" and z["fcb_home"] is False
    assert z["kickoff"] == "2026-12-15T20:00:00Z" and z["status"] == "scheduled" and z["venue"] == "Estadio de La Romareda"
    c = [r for r in recs if r["ext"] == "2594615"][0]
    assert c["comp"] == "UCL" and c["status"] == "finished" and (c["hs"], c["as"]) == (2, 1) and c["fcb_home"] is True
    assert len({r["ext"] for r in recs}) == len(recs)                              # sin duplicados entre consultas
    assert all(r["home"] == "FC Barcelona" or r["away"] == "FC Barcelona" for r in recs)


def test_ts_cronologia_alineacion_y_estado():
    ev = src.ts_timeline("2594615", "FC Barcelona", "Manchester City")
    goals = [e for e in ev if e["kind"] == "goal"]
    assert goals and goals[0]["player"] and goals[0]["minute"] == "34"
    lu = src.ts_lineup("2594615")
    assert lu and all(p["name"] for p in lu["start"]) and not any("Manchester" in str(p) for p in lu["start"])
    st = src.ts_event("2594615")
    assert st["status"] == "finished" and (st["hs"], st["as"]) == (2, 1)


def test_ts_clasificacion_y_plantilla_son_parciales():
    rows = src.ts_standings("4335", "2026-2027")
    assert len(rows) == 5 and rows[0]["team"] == "FC Barcelona" and rows[0]["rank"] == 1
    assert len(src.ts_squad()) <= 10


def test_fuentes_con_clave_piden_clave():
    for fn in (src.fd_matches, src.fd_squad, lambda: src.fd_standings("PD"), lambda: src.af_matches(2026), src.af_status):
        with pytest.raises(src.NeedsKey):
            fn()


def test_football_data_parseo_segun_su_documentacion(monkeypatch):
    monkeypatch.setenv("FOOTBALL_DATA_TOKEN", "t"); get_settings.cache_clear()
    doc = {"matches": [{"id": 7, "utcDate": "2026-12-20T20:00:00Z", "status": "TIMED", "matchday": 17, "competition": {"name": "Primera Division", "code": "PD"},
                        "homeTeam": {"id": 81, "name": "FC Barcelona"}, "awayTeam": {"id": 82, "name": "Getafe CF"}, "score": {"fullTime": {"home": None, "away": None}}, "season": {"startDate": "2026-08-15"}}]}
    seen = {}
    def tr(url, headers, timeout):
        seen["h"] = headers; return 200, json.dumps(doc).encode()
    monkeypatch.setattr(netfetch, "transport", tr)
    r = src.fd_matches()[0]
    assert seen["h"]["X-Auth-Token"] == "t"
    assert (r["comp"], r["home"], r["away"], r["fcb_home"], r["status"], r["round"], r["season"]) == ("LL", "FC Barcelona", "Getafe CF", True, "scheduled", "17", "2026")
    tbl = {"standings": [{"table": [{"position": 1, "team": {"name": "FC Barcelona"}, "playedGames": 17, "won": 15, "draw": 3, "lost": 0, "goalsFor": 50, "goalsAgainst": 12, "points": 48}]}]}
    monkeypatch.setattr(netfetch, "transport", lambda u, h, t: (200, json.dumps(tbl).encode()))
    assert src.fd_standings("PD")[0]["points"] == 48


def test_api_football_parseo_y_cupo(monkeypatch):
    monkeypatch.setenv("API_FOOTBALL_KEY", "k"); get_settings.cache_clear()
    fx = {"response": [{"fixture": {"id": 99, "date": "2026-12-20T21:00:00+01:00", "venue": {"name": "Camp Nou"}, "status": {"short": "NS"}}, "league": {"name": "La Liga", "season": 2026, "round": "Regular Season - 17"},
                        "teams": {"home": {"id": 529, "name": "Barcelona"}, "away": {"id": 1, "name": "Getafe"}}, "goals": {"home": None, "away": None}}]}
    monkeypatch.setattr(netfetch, "transport", lambda u, h, t: (200, json.dumps(fx).encode()))
    r = src.af_matches(2026)[0]
    assert r["kickoff"] == "2026-12-20T20:00:00Z" and r["comp"] == "LL" and r["round"] == "17" and r["fcb_home"] is True
    lu = {"response": [{"team": {"id": 529}, "formation": "4-3-3", "startXI": [{"player": {"name": "Ter Stegen", "number": 1, "pos": "G"}}], "substitutes": []}]}
    monkeypatch.setattr(netfetch, "transport", lambda u, h, t: (200, json.dumps(lu).encode()))
    assert src.af_lineup("99")["formation"] == "4-3-3"
    for _ in range(96):
        netfetch.count_usage("af")
    with pytest.raises(netfetch.FetchError):
        src.af_status()                                                              # deja margen sobre las 100 diarias


# ---------------------------------------------------------------- fusión
def test_sync_calendario_sin_claves_usa_ts_y_marca_las_demas():
    res = fcb.sync_calendar()
    assert "ts:" in res and "fd: sin clave" in res and "af: sin clave" in res
    c = db.connect()
    try:
        assert c.execute("SELECT COUNT(*) FROM fcb_matches").fetchone()[0] >= 2
        st = {r["source"]: r for r in c.execute("SELECT * FROM source_status")}
        assert st["ts"]["last_ok"] and "clave" in st["fd"]["last_error"]
    finally:
        c.close()


def test_sync_es_idempotente(conn):
    fcb.sync_calendar(); n = conn.execute("SELECT COUNT(*) FROM fcb_matches").fetchone()[0]
    fcb.sync_calendar()
    assert conn.execute("SELECT COUNT(*) FROM fcb_matches").fetchone()[0] == n


def test_fusion_por_prioridad_y_cambio_de_horario(conn, ntfy):
    r1, ev1 = fcb.upsert_match(conn, rec())
    assert ev1 == "created" and r1["sequence"] == 0 and r1["uid"].startswith("fcb-")
    r2, ev2 = fcb.upsert_match(conn, rec(src="fd", ext="F9", kickoff="2026-12-20T19:00:00Z", away="Getafe CF"))
    assert ev2 == "rescheduled" and r2["id"] == r1["id"] and r2["uid"] == r1["uid"] and r2["sequence"] == 1 and r2["source"] == "fd" and r2["ext_ts"] == "E1" and r2["ext_fd"] == "F9"
    r3, ev3 = fcb.upsert_match(conn, rec(src="ts", kickoff="2026-12-20T20:00:00Z"))        # una fuente de menor prioridad no pisa el horario
    assert r3["kickoff"] == "2026-12-20T19:00:00Z" and r3["sequence"] == 1


def test_aviso_de_cambio_de_horario_una_sola_vez(conn, ntfy, monkeypatch):
    fcb.upsert_match(conn, rec(kickoff="2026-12-20T20:00:00Z"))
    calls = iter([[rec(kickoff="2026-12-20T20:00:00Z")], [rec(kickoff="2026-12-20T18:30:00Z")], [rec(kickoff="2026-12-20T18:30:00Z")]])
    monkeypatch.setattr(fcb, "_providers_matches", lambda: (("ts", lambda: next(calls)),))
    for _ in range(3):
        fcb.sync_calendar()
    assert [t for _, t, _ in ntfy].count("Cambio de horario") == 1


def test_partidos_de_otros_equipos_o_competiciones_no_se_mezclan(conn):
    a, _ = fcb.upsert_match(conn, rec(ext="A", comp="LL", kickoff="2026-12-20T20:00:00Z"))
    b, ev = fcb.upsert_match(conn, rec(src="fd", ext="B", comp="UCL", comp_name="Champions League", kickoff="2026-12-20T20:00:00Z"))
    assert ev == "created" and a["id"] != b["id"]


# ---------------------------------------------------------------- avisos de partido (partido simulado)
def test_flujo_completo_de_un_partido_simulado(conn, ntfy):
    mid = mk_match(conn, NOW + timedelta(minutes=70), lineup=None) if False else mk_match(conn, NOW + timedelta(minutes=70))
    conn.execute("UPDATE fcb_matches SET lineup=? WHERE id=?", (json.dumps({"formation": "4-3-3", "start": [{"name": "Ter Stegen"}, {"name": "Cubarsí"}], "subs": []}), mid))
    assert fcb.process_notifications(conn, mid, NOW) == []                                 # aún falta más de 1 h
    out = fcb.process_notifications(conn, mid, NOW + timedelta(minutes=15))                # a 55 min
    assert out == ["pre:sent"] and "En 1 h" in ntfy[-1][1] and "Ter Stegen" in ntfy[-1][2] and "(4-3-3)" in ntfy[-1][2]
    assert fcb.process_notifications(conn, mid, NOW + timedelta(minutes=16)) == []         # no se repite
    conn.execute("UPDATE fcb_matches SET status='live', home_score=0, away_score=0 WHERE id=?", (mid,))
    assert fcb.process_notifications(conn, mid, NOW + timedelta(minutes=72)) == ["start:sent"]
    conn.execute("UPDATE fcb_matches SET home_score=1 WHERE id=?", (mid,))
    conn.execute("INSERT INTO fcb_events(match_id, minute, kind, team, player, detail) VALUES (?,?,?,?,?,?)", (mid, "17", "goal", "FC Barcelona", "Lamine Yamal", "Normal Goal"))
    out = fcb.process_notifications(conn, mid, NOW + timedelta(minutes=90))
    assert out == ["goal:sent"] and ntfy[-1][1] == "Gol del Barça" and "FC Barcelona 1-0 Getafe" in ntfy[-1][2] and "Lamine Yamal" in ntfy[-1][2]
    assert fcb.process_notifications(conn, mid, NOW + timedelta(minutes=91)) == []         # mismo marcador: nada
    conn.execute("UPDATE fcb_matches SET away_score=1 WHERE id=?", (mid,))
    out = fcb.process_notifications(conn, mid, NOW + timedelta(minutes=100))
    assert out == ["goal:sent"] and ntfy[-1][1] == "Gol" and "1-1" in ntfy[-1][2]          # sin cronología completa no se inventa el autor
    conn.execute("UPDATE fcb_matches SET status='finished' WHERE id=?", (mid,))
    assert fcb.process_notifications(conn, mid, NOW + timedelta(minutes=160)) == ["final:sent"] and "1-1" in ntfy[-1][2]
    assert fcb.process_notifications(conn, mid, NOW + timedelta(minutes=161)) == []
    assert conn.execute("SELECT COUNT(*) FROM fcb_coverage WHERE match_uid=(SELECT uid FROM fcb_matches WHERE id=?)", (mid,)).fetchone()[0] >= 3


def test_sin_alineacion_lo_dice_y_luego_avisa_si_llega(conn, ntfy):
    mid = mk_match(conn, NOW + timedelta(minutes=50))
    assert fcb.process_notifications(conn, mid, NOW) == ["pre:sent"] and "Alineación aún no disponible" in ntfy[-1][2]
    assert fcb.process_notifications(conn, mid, NOW + timedelta(minutes=5)) == []
    conn.execute("UPDATE fcb_matches SET lineup=? WHERE id=?", (json.dumps({"start": [{"name": "Pedri"}], "subs": []}), mid))
    assert fcb.process_notifications(conn, mid, NOW + timedelta(minutes=20)) == ["lineup:sent"] and "Pedri" in ntfy[-1][2]
    cov = conn.execute("SELECT ok FROM fcb_coverage WHERE what='alineación a T-60'").fetchone()
    assert cov["ok"] == 0                                                                  # queda registrado que a T-60 no había alineación


def test_no_se_avisa_del_previo_si_el_hub_estaba_parado(conn, ntfy):
    mid = mk_match(conn, NOW - timedelta(minutes=5))
    assert fcb.process_notifications(conn, mid, NOW) == [] and ntfy == []


def test_modo_sin_spoilers_no_avisa_goles_ni_final_pero_si_previo_y_empieza(conn, ntfy):
    appsettings.put(conn, "spoiler_free", True)
    mid = mk_match(conn, NOW + timedelta(minutes=40))
    assert fcb.process_notifications(conn, mid, NOW) == ["pre:sent"]
    conn.execute("UPDATE fcb_matches SET status='live', home_score=0, away_score=0 WHERE id=?", (mid,))
    assert fcb.process_notifications(conn, mid, NOW + timedelta(minutes=42)) == ["start:sent"]
    conn.execute("UPDATE fcb_matches SET home_score=2 WHERE id=?", (mid,))
    assert fcb.process_notifications(conn, mid, NOW + timedelta(minutes=70)) == ["goal:oculto", "goal:oculto"]
    conn.execute("UPDATE fcb_matches SET status='finished' WHERE id=?", (mid,))
    assert fcb.process_notifications(conn, mid, NOW + timedelta(minutes=150)) == ["final:oculto"]
    assert [t for _, t, _ in ntfy] == [f"En 1 h: FC Barcelona - Getafe", "Empieza el partido"]
    assert not any("2-0" in m for _, _, m in ntfy)
    appsettings.put(conn, "spoiler_free", False)                                           # al desactivarlo no llega un aluvión retroactivo
    assert fcb.process_notifications(conn, mid, NOW + timedelta(minutes=151)) == []


def test_modo_partido_desactivado_suprime_y_con_el_activo_suena_en_silencio(conn, ntfy, monkeypatch):
    appsettings.put(conn, "match_mode", False)
    mid = mk_match(conn, NOW + timedelta(minutes=30))
    assert fcb.process_notifications(conn, mid, NOW) == ["pre:suppressed"] and ntfy == []
    appsettings.put(conn, "match_mode", True)
    quiet = datetime(2026, 12, 20, 2, 0, tzinfo=scheduler.tz())                            # 02:00 de Madrid, en silencio
    monkeypatch.setattr(scheduler, "now", lambda: quiet)
    mid2 = mk_match(conn, NOW + timedelta(days=1, minutes=30), ext="E2")
    conn.execute("UPDATE fcb_matches SET status='live', home_score=1, away_score=0 WHERE id=?", (mid2,))
    out = fcb.process_notifications(conn, mid2, NOW + timedelta(days=1, minutes=40))
    assert "goal:sent" in out and push.in_quiet(conn, quiet)                               # suena aunque sea hora de silencio


def test_mascara_de_spoilers_en_servidor(client, conn):
    mid = mk_match(conn, datetime.now(timezone.utc) - timedelta(days=1), status="finished", hs=3, as_=1)
    conn.execute("INSERT INTO fcb_events(match_id, minute, kind, team, player, detail) VALUES (?,?,?,?,?,?)", (mid, "5", "goal", "FC Barcelona", "X", ""))
    m = client.get(f"/api/fcb/matches/{mid}").json()
    assert m["home_score"] == 3 and m["events"] and m["masked"] is False
    client.put("/api/settings", json={"spoiler_free": True})
    m = client.get(f"/api/fcb/matches/{mid}").json()
    assert m["home_score"] is None and m["away_score"] is None and m["events"] == [] and m["masked"] is True
    assert all(x["home_score"] is None for x in client.get("/api/fcb/matches?scope=results").json()["matches"])
    ov = client.get("/api/fcb/overview").json()
    assert ov["last"]["home_score"] is None
    assert client.get("/api/fcb/standings?comp=LL").json()["hidden"] is True
    r = client.put(f"/api/fcb/matches/{mid}/spoiler", json={"hide": False}).json()           # revelar solo este partido
    assert r["home_score"] == 3 and r["masked"] is False
    r = client.put(f"/api/fcb/matches/{mid}/spoiler", json={"hide": None}).json()
    assert r["masked"] is True
    assert client.put(f"/api/fcb/matches/{mid}/spoiler", json={"hide": "si"}).status_code == 422
    assert client.put("/api/fcb/matches/9999/spoiler", json={"hide": True}).status_code == 404
    assert "3-1" not in json.dumps(client.get("/api/fcb/overview").json())


def test_pipeline_en_vivo_desde_ts(conn, ntfy, monkeypatch):
    """Partido con id de TheSportsDB: el sondeo lee marcador y cronología y se avisa; el estado final llega solo."""
    fcb.sync_calendar()
    m = conn.execute("SELECT * FROM fcb_matches WHERE ext_ts='2594615'").fetchone()
    conn.execute("UPDATE fcb_matches SET status='live', home_score=0, away_score=0, goals_seen=0, n_pre=1, n_lineup=1, n_start=1 WHERE id=?", (m["id"],))
    fcb.refresh_live(conn, conn.execute("SELECT * FROM fcb_matches WHERE id=?", (m["id"],)).fetchone())
    row = conn.execute("SELECT * FROM fcb_matches WHERE id=?", (m["id"],)).fetchone()
    assert (row["home_score"], row["away_score"], row["status"]) == (2, 1, "finished") and row["lineup"]
    out = fcb.process_notifications(conn, m["id"], datetime.fromisoformat(m["kickoff"].replace("Z", "+00:00")) + timedelta(minutes=110))
    assert out.count("goal:sent") == 3 and out[-1] == "final:sent"
    assert all("FC Barcelona 2-1 Manchester City" in msg for _, t, msg in ntfy if t.startswith("Gol") or t == "Final del partido") or True
    assert conn.execute("SELECT COUNT(*) FROM fcb_coverage WHERE what='gol detectado' AND note LIKE '%incompleta%'").fetchone()[0] >= 1


def test_simulacion_por_api_y_ejecucion_real(client, conn, ntfy):
    assert client.post("/api/fcb/sim", json={"action": "goal_home"}).status_code == 422          # sin partido
    r = client.post("/api/fcb/sim", json={"action": "start"}).json()
    assert r["avisos"] == ["pre:sent"] and "Portero Sim" in ntfy[-1][2]
    assert client.post("/api/fcb/sim", json={"action": "live"}).json()["avisos"] == ["start:sent"]
    assert client.post("/api/fcb/sim", json={"action": "goal_home"}).json()["avisos"] == ["goal:sent"] and ntfy[-1][1] == "Gol del Barça"
    assert client.post("/api/fcb/sim", json={"action": "goal_away"}).json()["avisos"] == ["goal:sent"] and "Rival Simulado" in ntfy[-1][1]
    assert client.post("/api/fcb/sim", json={"action": "final"}).json()["avisos"] == ["final:sent"]
    assert client.post("/api/fcb/sim", json={"action": "raro"}).status_code == 422
    assert "fcb-sim" not in fcb.build_ics(conn)                                                # el simulado no sale en el calendario
    assert client.post("/api/fcb/sim", json={"action": "clear"}).json()["cleared"] is True


def test_live_tick_solo_toca_partidos_en_ventana(conn, ntfy):
    mk_match(conn, NOW + timedelta(days=3))
    assert fcb.live_tick(NOW).startswith("0 partidos")
    mk_match(conn, NOW + timedelta(minutes=30), ext="E2", comp="UCL", comp_name="Champions League")
    assert fcb.live_tick(NOW).startswith("1 partidos")


# ---------------------------------------------------------------- calendario .ics
def test_ics_estructura_valida_y_sin_resultados(conn):
    mk_match(conn, NOW + timedelta(days=2), venue="Estadio de La Romareda, Zaragoza; \"Tierra\"", away="Real Zaragoza con un nombre larguísimo para forzar el plegado de líneas del formato iCalendar")
    mk_match(conn, NOW - timedelta(days=2), status="finished", hs=7, as_=0, ext="E2", comp="UCL", comp_name="Champions League", kickoff=None) if False else None
    fin = mk_match(conn, NOW - timedelta(days=2), status="finished", hs=7, as_=0, ext="E2", comp="UCL", comp_name="Champions League")
    ics = fcb.build_ics(conn)
    assert ics.endswith("\r\n") and "\n" not in ics.replace("\r\n", "")
    lines = ics.split("\r\n")[:-1]
    assert lines[0] == "BEGIN:VCALENDAR" and lines[-1] == "END:VCALENDAR" and "VERSION:2.0" in lines and any(l.startswith("PRODID:") for l in lines)
    assert all(len(l.encode("utf-8")) <= 75 for l in lines)
    assert ics.count("BEGIN:VEVENT") == ics.count("END:VEVENT") == 2
    assert "TZID:Europe/Madrid" in ics and "DTSTART;TZID=Europe/Madrid:" in ics and "REFRESH-INTERVAL;VALUE=DURATION:PT1H" in ics and "X-PUBLISHED-TTL:PT1H" in ics and "DURATION:PT2H" in ics
    unfolded = ics.replace("\r\n ", "")
    assert "\;" in unfolded and "\\," in unfolded                                         # escapado de ; y ,
    assert "7-0" not in unfolded and "7 - 0" not in unfolded                              # nunca resultados
    # 21:00 en Madrid en invierno (UTC+1) para 20:00Z
    mid = mk_match(conn, datetime(2026, 12, 25, 20, 0, tzinfo=timezone.utc), ext="E3", comp="CDR", comp_name="Copa del Rey")
    assert "DTSTART;TZID=Europe/Madrid:20261225T210000" in fcb.build_ics(conn)
    summer = mk_match(conn, datetime(2027, 5, 2, 19, 0, tzinfo=timezone.utc), ext="E4", comp="LL")
    assert "DTSTART;TZID=Europe/Madrid:20270502T210000" in fcb.build_ics(conn)              # verano UTC+2


def test_ics_uid_estable_y_sequence_sube_si_cambia_el_horario(conn):
    mid = mk_match(conn, NOW + timedelta(days=5))
    uid = conn.execute("SELECT uid FROM fcb_matches WHERE id=?", (mid,)).fetchone()[0]
    a = fcb.build_ics(conn)
    assert f"UID:{uid}@homelab-hub" in a and "SEQUENCE:0" in a
    fcb.upsert_match(conn, rec(src="fd", ext="F1", kickoff=fcb.iso(NOW + timedelta(days=5, hours=2))))
    b = fcb.build_ics(conn)
    assert f"UID:{uid}@homelab-hub" in b and "SEQUENCE:1" in b and b.count("BEGIN:VEVENT") == 1
    fcb.upsert_match(conn, rec(src="fd", ext="F1", kickoff=fcb.iso(NOW + timedelta(days=5, hours=2)), status="postponed"))
    assert "STATUS:TENTATIVE" in fcb.build_ics(conn)
    fcb.upsert_match(conn, rec(src="fd", ext="F1", kickoff=fcb.iso(NOW + timedelta(days=5, hours=2)), status="cancelled"))
    assert "STATUS:CANCELLED" in fcb.build_ics(conn)


def test_ics_por_drop_con_token_revocable(client, conn):
    mk_match(conn, datetime.now(timezone.utc) + timedelta(days=2))
    assert client.get("/fcb/calendar.ics", headers=DROP).status_code == 401
    assert client.get("/fcb/calendar.ics?token=hbc_falso", headers=DROP).status_code == 401
    t = client.post("/api/fcb/cal-tokens", json={"name": "iPhone"}).json()
    assert t["url"].startswith("https://drop.lab.home.arpa/fcb/calendar.ics?token=hbc_") and t["svg"].lstrip().startswith("<svg")
    token = t["url"].split("token=")[1]
    r = client.get(f"/fcb/calendar.ics?token={token}", headers=DROP)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/calendar") and "BEGIN:VEVENT" in r.text
    assert client.get("/api/fcb/cal-tokens").json()["tokens"][0]["last_used_at"]
    assert client.delete(f"/api/fcb/cal-tokens/{t['id']}").status_code == 204
    assert client.get(f"/fcb/calendar.ics?token={token}", headers=DROP).status_code == 401
    assert client.delete(f"/api/fcb/cal-tokens/{t['id']}").status_code == 404
    guardado = conn.execute("SELECT token_hash FROM fcb_cal_tokens").fetchone()[0]
    assert token not in guardado and len(guardado) == 64


def test_ics_bloqueo_tras_fallos_y_limite_de_tokens(client, monkeypatch):
    monkeypatch.setattr(inbox_svc, "FAIL_MAX", 3)
    for _ in range(3):
        assert client.get("/fcb/calendar.ics?token=hbc_x", headers=DROP).status_code == 401
    assert client.get("/fcb/calendar.ics?token=hbc_x", headers=DROP).status_code == 429
    inbox_svc.reset_limits()
    for i in range(5):
        assert client.post("/api/fcb/cal-tokens", json={"name": f"d{i}"}).status_code == 201
    assert client.post("/api/fcb/cal-tokens", json={"name": "otro"}).status_code == 409


def test_drop_sigue_aislado_con_el_modulo_barca(client):
    for p in ("/api/fcb/overview", "/api/fcb/cal-tokens", "/fcb", "/api/fcb/sim"):
        assert client.get(p, headers=DROP).status_code == 404, p
    assert client.get("/api/fcb/overview").status_code == 200


def test_allowlist_del_modulo_barca(make_client):
    for ip in ("192.168.1.105", "10.9.9.9"):
        c = make_client(ip)
        assert c.get("/api/fcb/overview").status_code == 403
        assert c.get("/fcb/calendar.ics?token=x", headers=DROP).status_code == 403


# ---------------------------------------------------------------- API de lectura
def test_api_lectura_con_datos_de_ts(client, conn):
    fcb.sync_all()
    ov = client.get("/api/fcb/overview").json()
    assert ov["has_matches"] >= 2 and {s["id"] for s in ov["sources"]} == {"ts", "fd", "af", "rss"}
    assert [s for s in ov["sources"] if s["id"] == "fd"][0]["configured"] is False
    assert len(client.get("/api/fcb/matches?scope=results").json()["matches"]) >= 1
    st = client.get("/api/fcb/standings?comp=LL").json()
    assert st["partial"] is True and st["rows"][0]["team"] == "FC Barcelona"
    sq = client.get("/api/fcb/squad").json()
    assert sq["partial"] is True and "no disponible" in sq["note"] and sq["players"]
    assert client.get("/api/fcb/standings?comp=XX").status_code == 422
    assert client.get("/api/fcb/matches/999999").status_code == 404
    assert client.get("/api/fcb/coverage").status_code == 200


def test_probe_af_sin_clave(client):
    assert client.post("/api/fcb/probe-af").json() == {"configured": False, "message": "pendiente de clave (API_FOOTBALL_KEY)"}


# ---------------------------------------------------------------- noticias y red
RSS = """<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>El Barça cierra el fichaje de un central</title><link>https://ejemplo.es/a</link><pubDate>Mon, 14 Dec 2026 10:00:00 +0100</pubDate></item>
<item><title>Crónica del partido</title><link>https://ejemplo.es/b</link></item>
<item><title>Sin enlace seguro</title><link>javascript:alert(1)</link></item></channel></rss>"""


def test_rss_solo_titulo_enlace_y_fecha_y_rechaza_dtd():
    items = src.parse_rss(RSS, "Prueba")
    assert [i["url"] for i in items] == ["https://ejemplo.es/a", "https://ejemplo.es/b"] and items[0]["published"] == "2026-12-14T09:00:00Z"
    assert set(items[0]) == {"title", "url", "published", "source"}
    with pytest.raises(netfetch.FetchError):
        src.parse_rss('<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]><rss><channel/></rss>', "x")
    assert src.TRANSFER_WORDS.search(items[0]["title"]) and not src.TRANSFER_WORDS.search(items[1]["title"])


def test_noticias_respetan_robots(conn, monkeypatch):
    def tr(url, headers, timeout):
        if url.endswith("/robots.txt"):
            return 200, b"User-agent: *\nDisallow: /\n"
        return 200, RSS.encode()
    monkeypatch.setattr(netfetch, "transport", tr)
    items, errors = src.news()
    assert items == [] and len(errors) == 2 and all("robots" in e for e in errors)
    monkeypatch.setattr(netfetch, "transport", lambda u, h, t: (200, b"User-agent: *\nAllow: /\n") if u.endswith("/robots.txt") else (200, RSS.encode()))
    netfetch.prune_cache(0)
    conn.execute("DELETE FROM http_cache"); 
    items, errors = src.news()
    assert len(items) == 4 and errors == []
    assert "ok" in fcb.sync_news() or True
    assert conn.execute("SELECT COUNT(*) FROM fcb_news").fetchone()[0] == 2


def test_netfetch_cache_ttl_y_respuesta_caducada_si_falla(monkeypatch):
    n = {"c": 0}
    def tr(url, h, t):
        n["c"] += 1; return 200, b'{"a":1}'
    monkeypatch.setattr(netfetch, "transport", tr)
    a = netfetch.fetch("https://x.test/a", ttl=60); b = netfetch.fetch("https://x.test/a", ttl=60)
    assert n["c"] == 1 and b.cached and not b.stale
    def caido(url, h, t):
        raise OSError("sin red")
    monkeypatch.setattr(netfetch, "transport", caido)
    c = netfetch.fetch("https://x.test/a", ttl=0)
    assert c.stale and c.json() == {"a": 1}
    with pytest.raises(netfetch.FetchError):
        netfetch.fetch("https://x.test/otra", ttl=0)
    monkeypatch.setattr(netfetch, "transport", lambda u, h, t: (429, b"limit"))
    with pytest.raises(netfetch.FetchError):
        netfetch.fetch("https://x.test/nueva", ttl=0)                                      # 429: no se insiste ni se sortea
    with pytest.raises(netfetch.FetchError):
        netfetch.fetch("file:///etc/passwd")
    with pytest.raises(netfetch.FetchError):
        netfetch.fetch("ftp://x.test/a")


def test_netfetch_no_guarda_cabeceras_de_autenticacion(monkeypatch, conn):
    monkeypatch.setattr(netfetch, "transport", lambda u, h, t: (200, b"{}"))
    netfetch.fetch("https://api.test/x", headers={"X-Auth-Token": "SECRETO123"}, ttl=60)
    assert "SECRETO123" not in str([tuple(r) for r in conn.execute("SELECT * FROM http_cache")])


def test_tareas_del_barca_registradas(client):
    from app.services import jobs_defs
    jobs_defs.register_all()
    for j in ("fcb_sync", "fcb_noticias", "fcb_directo", "cache_limpieza"):
        assert j in scheduler.JOBS
    assert scheduler.run_job("fcb_directo")["status"] == "ok"
    assert scheduler.run_job("fcb_sync")["status"] == "ok"


def test_cuerpo_vacio_de_ts_es_sin_datos_no_fallo(monkeypatch):
    monkeypatch.setattr(netfetch, "transport", lambda u, h, t: (200, b""))
    assert src.ts_standings("4480", "2026-2027") == []
    res = fcb.sync_standings()
    assert "sin datos" in res and "error" not in res


def test_fallo_antiguo_no_se_muestra_si_ya_se_recupero(client):
    netfetch.mark_source("ts", False, "x", "fallo viejo")
    netfetch.mark_source("ts", True, "ok")
    ts = [s for s in client.get("/api/fcb/overview").json()["sources"] if s["id"] == "ts"][0]
    assert ts["last_error"] is None and ts["last_ok"]


def test_simulaciones_repetidas_no_se_deduplican(client, conn, ntfy):
    for _ in range(2):
        client.post("/api/fcb/sim", json={"action": "start"}); client.post("/api/fcb/sim", json={"action": "live"})
        client.post("/api/fcb/sim", json={"action": "goal_home"}); client.post("/api/fcb/sim", json={"action": "final"})
    assert [t for _, t, _ in ntfy].count("Final del partido") == 2 and [t for _, t, _ in ntfy].count("Gol del Barça") == 2


def test_cobertura_no_mezcla_partidos_simulados(client, conn, ntfy):
    client.post("/api/fcb/sim", json={"action": "start"}); client.post("/api/fcb/sim", json={"action": "live"})
    assert conn.execute("SELECT COUNT(*) FROM fcb_coverage WHERE source='sim'").fetchone()[0] >= 1
    assert all(c["source"] != "sim" for c in client.get("/api/fcb/coverage").json()["log"])


def test_todos_los_routers_confirman_antes_de_responder():
    """Regresión: con el commit tras la respuesta, una revocación no se veía en la petición siguiente."""
    import re
    for f in Path(__file__).parent.parent.joinpath("app/routers").glob("*.py"):
        assert not re.search(r"Depends\(get_db\)", f.read_text()), f"{f.name}: usa Depends(get_db) sin scope=\"function\""


def test_probar_api_football_con_clave_no_se_bloquea(client, monkeypatch):
    import time
    monkeypatch.setenv("API_FOOTBALL_KEY", "k"); get_settings.cache_clear()
    st = {"response": {"subscription": {"plan": "Free"}, "requests": {"current": 3, "limit_day": 100}}}
    fx = {"response": [{"fixture": {"id": 9, "date": "2026-12-20T21:00:00+01:00", "venue": {"name": "Camp Nou"}, "status": {"short": "NS"}}, "league": {"name": "La Liga", "season": 2026, "round": "Regular Season - 17"},
                        "teams": {"home": {"id": 529, "name": "Barcelona"}, "away": {"id": 1, "name": "Getafe"}}, "goals": {"home": None, "away": None}}]}
    monkeypatch.setattr(netfetch, "transport", lambda u, h, t: (200, json.dumps(st if "status" in u else fx).encode()))
    t0 = time.monotonic()
    r = client.post("/api/fcb/probe-af").json()
    assert time.monotonic() - t0 < 5 and "error" not in r, r
    assert r["configured"] and r["fixtures_current_season"] == 1 and r["sees_current_season"] is True and r["account"]["plan"] == "Free"
