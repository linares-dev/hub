import pytest

from app.services.cali_data import MOVEMENTS, TRACKS

S = "/api/calisthenics/sessions"


def session(sets, date="2026-12-01", kind="workout", **kw):
    return {"date": date, "kind": kind, "sets": sets, **kw}


def reps(m, n, kg=0):
    return {"movement": m, "reps": n, "weight_kg": kg}


def hold(m, s):
    return {"movement": m, "seconds": s}


def track(client, tid):
    return next(t for t in client.get("/api/calisthenics/map").json()["tracks"] if t["id"] == tid)


def test_catalog_is_consistent():
    assert len(TRACKS) == 7 and len(MOVEMENTS) == sum(len(t["levels"]) for t in TRACKS)       # ids únicos
    for t in TRACKS:
        for lv in t["levels"]:
            assert lv["metric"] in ("reps", "hold") and lv["target"] > 0 and lv["name"]


def test_catalog_endpoint(client):
    d = client.get("/api/calisthenics/catalog").json()
    assert {t["id"] for t in d["tracks"]} >= {"push", "pull", "legs", "core", "handstand", "lever", "planche"}
    assert [w["day"] for w in d["week"]] == [1, 2, 3, 4, 5, 6, 7]


# ------------------------------------------------------------------ evaluación y mapa de progresión
def test_map_without_data_starts_at_first_level(client):
    for t in client.get("/api/calisthenics/map").json()["tracks"]:
        assert t["current"] is None and t["next"] == t["levels"][0]["id"] and not t["complete"]
        assert [lv["state"] for lv in t["levels"]][:2] == ["next", "locked"]


def test_assessment_sets_current_and_next_level(client):
    r = client.post(S, json=session([reps("wall_pushup", 20), reps("incline_pushup", 16), reps("pushup", 9), hold("plank", 75)], kind="assessment", bodyweight_kg=78))
    assert r.status_code == 201 and r.json()["kind"] == "assessment" and r.json()["bodyweight_kg"] == 78
    push = track(client, "push")
    assert push["current"] == "incline_pushup" and push["next"] == "pushup"
    states = {lv["id"]: lv["state"] for lv in push["levels"]}
    assert states["wall_pushup"] == "done" and states["incline_pushup"] == "current" and states["pushup"] == "next" and states["diamond_pushup"] == "locked"
    assert next(lv for lv in push["levels"] if lv["id"] == "pushup")["best"] == 9
    core = track(client, "core")
    assert core["current"] == "plank" and core["next"] == "hanging_knee_raise"


def test_best_of_all_sessions_counts_and_level_advances(client):
    client.post(S, json=session([reps("pushup", 10)]))
    assert track(client, "push")["current"] is None                # 10 < 15 y no hay marcas de niveles previos
    client.post(S, json=session([reps("pushup", 15)], date="2026-12-05"))
    assert track(client, "push")["current"] == "pushup"


def test_weighted_level_requires_minimum_load(client):
    client.post(S, json=session([reps("pullup_weighted", 8, 0), reps("pullup_weighted", 8, 5)]))
    assert track(client, "pull")["current"] is None                # sin el lastre mínimo (10 kg) no cuenta
    client.post(S, json=session([reps("pullup_weighted", 5, 10)], date="2026-12-02"))
    assert track(client, "pull")["current"] == "pullup_weighted"
    rec = {r["movement"]: r for r in client.get("/api/calisthenics/records").json()["records"]}
    assert rec["pullup_weighted"]["best"] == 5 and rec["pullup_weighted"]["added_kg"] == 10


def test_top_level_marks_track_complete(client):
    client.post(S, json=session([hold("planche_lean", 20), hold("tuck_planche", 15), hold("adv_tuck_planche", 10), hold("straddle_planche", 5)]))
    p = track(client, "planche")
    assert p["complete"] and p["next"] is None and p["current"] == "straddle_planche"


# ------------------------------------------------------------------ validación
@pytest.mark.parametrize("body", [
    {"date": "ayer", "sets": [reps("pushup", 5)]}, {"date": "2026-02-30", "sets": [reps("pushup", 5)]}, {"date": "2026-12-01", "sets": []},
    {"date": "2026-12-01", "kind": "otro", "sets": [reps("pushup", 5)]}, {"date": "2026-12-01", "focus": "brazos", "sets": [reps("pushup", 5)]},
    {"date": "2026-12-01", "sets": [reps("no_existe", 5)]}, {"date": "2026-12-01", "sets": [{"movement": "pushup"}]},
    {"date": "2026-12-01", "sets": [{"movement": "pushup", "seconds": 30}]},                  # flexiones van en reps
    {"date": "2026-12-01", "sets": [{"movement": "plank", "reps": 30}]},                       # la plancha va en segundos
    {"date": "2026-12-01", "sets": [{"movement": "pushup", "reps": 5, "seconds": 5}]},
    {"date": "2026-12-01", "sets": [reps("pushup", 0)]}, {"date": "2026-12-01", "sets": [reps("pushup", 501)]}, {"date": "2026-12-01", "sets": [reps("pushup", -3)]},
    {"date": "2026-12-01", "sets": [reps("pushup", 5, -1)]}, {"date": "2026-12-01", "sets": [reps("pushup", 5, 301)]},
    {"date": "2026-12-01", "bodyweight_kg": 5, "sets": [reps("pushup", 5)]}, {"date": "2026-12-01", "notes": "n" * 1001, "sets": [reps("pushup", 5)]},
    {"date": "2026-12-01", "sets": [reps("pushup", 5)] * 201}, {"sets": [reps("pushup", 5)]},
])
def test_session_validation(client, body):
    assert client.post(S, json=body).status_code == 422
    assert client.get(S).json()["sessions"] == []


# ------------------------------------------------------------------ registro y progreso
def test_session_crud_and_set_numbering(client):
    r = client.post(S, json=session([reps("pushup", 12), reps("pushup", 10), reps("dip", 8)], focus="push", notes="bien"))
    sid = r.json()["id"]
    assert [(s["movement"], s["set_no"]) for s in r.json()["sets"]] == [("pushup", 1), ("pushup", 2), ("dip", 1)]
    assert client.get(f"{S}/{sid}").json()["notes"] == "bien"
    client.post(S, json=session([reps("pushup", 14)], date="2026-12-09"))
    assert [x["date"] for x in client.get(S).json()["sessions"]] == ["2026-12-09", "2026-12-01"]
    assert len(client.get(S + "?limit=1").json()["sessions"]) == 1
    assert len(client.get(S + "?kind=assessment").json()["sessions"]) == 0
    assert client.delete(f"{S}/{sid}").status_code == 204
    assert client.get(f"{S}/{sid}").status_code == 404 and client.delete(f"{S}/{sid}").status_code == 404
    assert client.get(S + "?kind=raro").status_code == 422


def test_deleting_session_removes_its_sets(client, raw_db):
    sid = client.post(S, json=session([reps("pushup", 12), reps("pushup", 10)])).json()["id"]
    client.delete(f"{S}/{sid}")
    assert raw_db.execute("SELECT COUNT(*) FROM cali_sets").fetchone()[0] == 0


def test_progress_series(client):
    client.post(S, json=session([reps("pushup", 8), reps("pushup", 6)], date="2026-12-01"))
    client.post(S, json=session([reps("pushup", 12), reps("pushup", 9)], date="2026-12-08"))
    client.post(S, json=session([reps("dip", 5)], date="2026-12-08"))
    p = client.get("/api/calisthenics/progress/pushup").json()
    assert p["personal_record"] == 12 and p["target"] == 15 and p["metric"] == "reps"
    assert p["points"] == [{"date": "2026-12-01", "best": 8, "volume": 14, "max_weight_kg": 0, "sets": 2},
                           {"date": "2026-12-08", "best": 12, "volume": 21, "max_weight_kg": 0, "sets": 2}]
    assert client.get("/api/calisthenics/progress/plank").json()["points"] == []
    assert client.get("/api/calisthenics/progress/nope").status_code == 404
    assert client.get("/api/calisthenics/progress/..%2f..%2fetc").status_code == 404


def test_progress_tracks_weight(client):
    client.post(S, json=session([reps("dip", 8, 5), reps("dip", 6, 10)]))
    assert client.get("/api/calisthenics/progress/dip").json()["points"][0]["max_weight_kg"] == 10


# ------------------------------------------------------------------ generador de rutinas
def test_routine_for_new_user_uses_first_levels(client):
    r = client.get("/api/calisthenics/routine?focus=push&minutes=45").json()
    assert r["focus"] == "push" and not r["rest_day"] and r["blocks"] and r["warmup"] and r["cooldown"]
    assert r["blocks"][0]["movement"] == "wall_pushup" and r["blocks"][0]["role"] == "work"
    assert all(b["prescription"] and b["sets"] >= 3 for b in r["blocks"])


def test_routine_adapts_to_level_and_prescribes_from_best(client):
    client.post(S, json=session([reps("wall_pushup", 20), reps("incline_pushup", 16), reps("pushup", 12)]))
    r = client.get("/api/calisthenics/routine?focus=push&minutes=60").json()
    work = next(b for b in r["blocks"] if b["role"] == "work")
    assert work["movement"] == "incline_pushup" and work["reps"] == 12                  # 75 % de 16
    goal = next(b for b in r["blocks"] if b["role"] == "goal")
    assert goal["movement"] == "pushup" and "máximo" in goal["prescription"]


def test_routine_holds_use_seconds(client):
    client.post(S, json=session([hold("tuck_fl", 20)]))
    r = client.get("/api/calisthenics/routine?focus=skills&minutes=90").json()
    fl = next(b for b in r["blocks"] if b["movement"] == "tuck_fl")
    assert fl["seconds"] == 15 and fl["reps"] is None and "s" in fl["prescription"]


def test_routine_by_day_and_rest_days(client):
    assert client.get("/api/calisthenics/routine?day=1").json()["focus"] == "push"
    assert client.get("/api/calisthenics/routine?day=2").json()["focus"] == "pull"
    d6 = client.get("/api/calisthenics/routine?day=6").json()
    assert d6["rest_day"] and d6["blocks"] == [] and d6["day_name"] == "sábado"
    full = client.get("/api/calisthenics/routine?focus=full").json()
    assert {MOVEMENTS[b["movement"]]["track"] for b in full["blocks"]} >= {"push", "pull"}


def test_routine_length_scales_with_minutes(client):
    short = client.get("/api/calisthenics/routine?focus=full&minutes=20").json()
    long = client.get("/api/calisthenics/routine?focus=full&minutes=90").json()
    assert len(short["blocks"]) < len(long["blocks"]) <= 9
    assert short["estimated_minutes"] <= long["estimated_minutes"]
    assert len({b["movement"] for b in long["blocks"]}) == len(long["blocks"])          # sin repetidos


def test_routine_is_deterministic(client):
    client.post(S, json=session([reps("pushup", 15), reps("pullup", 8)]))
    a = client.get("/api/calisthenics/routine?focus=full&minutes=60").json()
    assert a == client.get("/api/calisthenics/routine?focus=full&minutes=60").json()


@pytest.mark.parametrize("q", ["", "?focus=brazos", "?focus=push&minutes=5", "?focus=push&minutes=500", "?day=0", "?day=8", "?focus=push&minutes=abc", "?day=x"])
def test_routine_validation(client, q):
    assert client.get("/api/calisthenics/routine" + q).status_code == 422
