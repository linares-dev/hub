import io
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from app import db
from app.config import get_settings
from app.services import bgengine as E
from app.services import bgremove as svc

API = "/api/bgremove"
ALL = set(E.MODELS)


def pic(size=(240, 200), bg=(40, 90, 200), fg=(220, 60, 40), r=60, fmt="PNG", mode="RGB"):
    im = Image.new("RGB", size, bg)
    yy, xx = np.mgrid[:size[1], :size[0]]
    disc = (xx - size[0] / 2) ** 2 + (yy - size[1] / 2) ** 2 <= r * r
    a = np.asarray(im).copy(); a[disc] = fg
    im = Image.fromarray(a)
    if mode == "RGBA":
        im = im.convert("RGBA")
    b = io.BytesIO(); im.save(b, fmt); return b.getvalue()


def disc_alpha(shape, r=60, inv=False):
    h, w = shape
    yy, xx = np.mgrid[:h, :w]
    m = ((xx - w / 2) ** 2 + (yy - h / 2) ** 2 <= r * r).astype(np.float32)
    return 1 - m if inv else m


def up(client, data=None, name="foto.png", **form):
    return client.post(f"{API}/jobs", files={"file": (name, io.BytesIO(data if data is not None else pic()), "application/octet-stream")}, data=form)


def run(client, jid):
    svc.run_job(jid)
    return client.get(f"{API}/jobs/{jid}").json()


# ------------------------------------------------------------ validación de la imagen
@pytest.mark.parametrize("data", [b"hola, esto es texto", b"GIF89a" + bytes(64), b"%PDF-1.4 " + bytes(64), b"\x89PNG\r\n\x1a\n" + bytes(10), b"RIFF" + bytes(4) + b"WEBP" + bytes(4)])
def test_open_image_rejects_non_images(data):
    with pytest.raises(E.ImageRejected):
        E.open_image(data, 10_000_000)


def test_open_image_limits_and_orientation():
    with pytest.raises(E.ImageRejected, match="demasiado grande"):
        E.open_image(pic((300, 300)), 50_000)
    with pytest.raises(E.ImageRejected, match="pequeña"):
        E.open_image(pic((4, 4), r=1), 10_000_000)
    im = Image.new("RGB", (60, 30), (1, 2, 3))
    ex = im.getexif(); ex[0x0112] = 6                                # EXIF «girar 90°»
    b = io.BytesIO(); im.save(b, "JPEG", exif=ex)
    out, kind = E.open_image(b.getvalue(), 10_000_000)
    assert kind == "jpeg" and out.size == (30, 60)


def test_split_alpha_keeps_existing_transparency():
    im = Image.new("RGBA", (50, 50), (255, 0, 0, 255)); im.paste((0, 0, 0, 0), (0, 0, 25, 50))
    rgb, a = E.split_alpha(im)
    assert rgb.mode == "RGB" and a is not None and a[:, :10].max() == 0 and a[:, 40:].min() == 255
    assert E.split_alpha(Image.new("RGBA", (10, 10), (1, 2, 3, 255)))[1] is None


# ------------------------------------------------------------ métodos y comprobación
def test_color_method_removes_flat_background_and_keeps_enclosed_regions():
    a = np.full((200, 240, 3), (40, 90, 200), np.uint8)
    yy, xx = np.mgrid[:200, :240]
    ring = ((xx - 120) ** 2 + (yy - 100) ** 2 <= 70 ** 2) & ((xx - 120) ** 2 + (yy - 100) ** 2 >= 30 ** 2)
    a[ring] = (220, 60, 40)                                         # anillo rojo; el centro conserva el color del fondo
    al = E.color_alpha(Image.fromarray(a), 32)
    assert al[2, 2] < 0.05 and al[198, 238] < 0.05                  # esquinas: fondo
    assert al[100, 120 - 50] > 0.95                                 # el anillo se queda
    assert al[100, 120] > 0.95                                      # el hueco central NO está conectado con el borde: no se borra


def test_remove_islands_drops_specks_but_not_the_subject():
    al = disc_alpha((200, 240)); al[5:8, 5:8] = 1.0
    out, n = E.remove_islands(al)
    assert n == 1 and out[6, 6] == 0 and out[100, 120] == 1.0 and out.sum() >= al.sum() - 9 - 1


def test_assess_ok_and_failures():
    rgb = Image.open(io.BytesIO(pic()))
    ok = E.assess(disc_alpha((200, 240)), rgb, "silueta")
    assert ok["status"] == "ok" and ok["score"] == 100 and 70 < ok["stats"]["transparent_pct"] < 80
    nothing = E.assess(np.ones((200, 240), np.float32), rgb, "silueta")                      # no se ha quitado nada
    assert nothing["status"] == "fallo" and any(c["name"] == "Fondo quitado" and c["level"] == "fail" for c in nothing["checks"])
    everything = E.assess(np.zeros((200, 240), np.float32), rgb, "silueta")                   # se ha borrado todo
    assert everything["status"] == "fallo" and any(c["name"] == "Sujeto conservado" and c["level"] == "fail" for c in everything["checks"])
    inv = E.assess(disc_alpha((200, 240), inv=True), rgb, "silueta")                          # máscara invertida: fondo opaco, sujeto transparente
    assert inv["status"] == "fallo" and any(c["name"] == "Bordes de la imagen" and c["level"] == "fail" for c in inv["checks"])


def test_assess_detects_halo_and_fragmentation():
    bgc = (40, 90, 200)
    a = np.full((200, 240, 3), bgc, np.uint8); yy, xx = np.mgrid[:200, :240]
    d2 = (xx - 120) ** 2 + (yy - 100) ** 2
    a[d2 <= 66 ** 2] = bgc                                           # corona del color del fondo…
    a[d2 <= 50 ** 2] = (230, 200, 20)                                # …alrededor del sujeto real
    halo = E.assess(disc_alpha((200, 240), r=66), Image.fromarray(a), "silueta")
    assert any(c["name"] == "Halo en los bordes" and c["level"] == "warn" for c in halo["checks"]) and halo["status"] == "revisar"
    two = disc_alpha((200, 240), r=30); two[:, :] += np.roll(two, 90, axis=1)
    frag = E.assess(np.clip(two, 0, 1), Image.fromarray(a), "silueta")
    assert any(c["name"] == "Piezas sueltas" for c in frag["checks"])


def test_second_opinion_only_penalises_against_stronger_methods():
    rgb = Image.open(io.BytesIO(pic())); good = disc_alpha((200, 240)); other = disc_alpha((200, 240), r=25)
    lvl = lambda q: next(c["level"] for c in q["checks"] if c["name"] == "Segunda opinión")
    assert lvl(E.assess(good, rgb, "silueta", good, "isnet-general-use")) == "ok"
    assert lvl(E.assess(good, rgb, "u2netp", other, "silueta")) == "fail"                    # el método débil discrepa de uno fuerte
    assert lvl(E.assess(good, rgb, "isnet-general-use", other, "u2netp")) == "ok"            # el fuerte discrepa de uno débil: no cuenta
    assert lvl(E.assess(good, rgb, "color", disc_alpha((200, 240), r=45), "silueta")) == "warn"


def test_process_auto_falls_back_to_a_better_method(monkeypatch, tmp_path):
    rgb = Image.open(io.BytesIO(pic((240, 200), bg=(30, 30, 30), fg=(220, 200, 60))))
    calls = []

    def fake(rgb_, spec, md):
        calls.append(spec.name)
        return np.ones((rgb_.height, rgb_.width), np.float32) if spec.name == "silueta" else disc_alpha((rgb_.height, rgb_.width))
    monkeypatch.setattr(E, "predict_alpha", fake)
    used, alpha, q, att = E.process(rgb, "auto", tmp_path, ALL)
    assert used == "isnet-general-use" and q["status"] in ("ok", "revisar") and "silueta" in calls and "isnet-general-use" in calls
    assert any(a["method"] == "silueta" and a["status"] == "fallo" for a in att) and alpha[100, 120] > 0.9 and alpha[2, 2] < 0.1


def test_process_survives_a_broken_method_and_reports_when_all_fail(monkeypatch, tmp_path):
    flat = Image.open(io.BytesIO(pic()))
    def boom(*a, **k): raise RuntimeError("modelo dañado")
    monkeypatch.setattr(E, "predict_alpha", boom)
    used, _, q, att = E.process(flat, "auto", tmp_path, ALL)
    assert used == "color" and q["status"] == "ok" and [a["method"] for a in att] == ["color"]      # fondo liso: basta el método por color
    noisy = Image.fromarray(np.random.default_rng(1).integers(0, 255, (120, 160, 3), dtype=np.uint8))
    with pytest.raises(E.MethodUnavailable, match="modelo dañado"):
        E.process(noisy, "auto", tmp_path, ALL)                                                       # fondo no liso y todos los modelos rotos
    with pytest.raises(E.MethodUnavailable, match="no está instalado"):
        E.process(noisy, "silueta", tmp_path, set())
    # si solo falla el método de referencia, el candidato sigue siendo válido (la segunda opinión es opcional)
    def only_ref_fails(rgb, spec, md):
        if spec.name == "u2netp": raise RuntimeError("sin memoria")
        return disc_alpha((rgb.height, rgb.width))
    monkeypatch.setattr(E, "predict_alpha", only_ref_fails)
    used, _, q, _ = E.process(flat, "silueta", tmp_path, ALL)
    assert used == "silueta" and not any(c["name"] == "Segunda opinión" for c in q["checks"])


def test_trim_and_compose():
    rgb = Image.open(io.BytesIO(pic())); out = E.compose(rgb, disc_alpha((200, 240)))
    assert out.mode == "RGBA" and out.getpixel((2, 2))[3] == 0 and out.getpixel((120, 100))[3] == 255
    t = E.trim(out)
    assert t.size[0] < 130 and t.size[1] < 130
    keep = np.zeros((200, 240), np.uint8); keep[:, :60] = 0
    assert E.compose(rgb, np.ones((200, 240), np.float32), keep).getpixel((10, 10))[3] == 0      # conserva la transparencia previa


# ------------------------------------------------------------ API
def test_info_and_models(client):
    d = client.get(f"{API}/info").json()
    assert d["ttl_minutes"] == 30 and {m["id"] for m in d["methods"]} == set(E.METHODS) and {m["name"] for m in d["models"]} == set(E.MODELS)
    assert all(m["state"] == "missing" for m in d["models"]) and d["max_mpixels"] == 16 and d["formats"] == ["png", "webp"]


def test_lifecycle_download_and_formats(client):
    r = up(client, name="Mi foto (1).PNG", method="color")
    assert r.status_code == 202 and r.json()["status"] == "queued" and "/" not in r.json()["name"] and " " not in r.json()["name"]
    jid = r.json()["id"]
    assert client.get(f"{API}/jobs/{jid}/result").status_code == 409                                  # aún sin resultado
    job = run(client, jid)
    assert job["status"] == "done" and job["used_method"] == "color" and job["downloadable"] and job["quality"]["status"] == "ok"
    assert 0 < job["seconds_left"] <= 1800 and job["width"] == 240 and job["height"] == 200
    res = client.get(f"{API}/jobs/{jid}/result")
    img = Image.open(io.BytesIO(res.content))
    assert res.headers["content-type"] == "image/png" and res.headers["cache-control"] == "no-store" and img.mode == "RGBA"
    assert img.getpixel((2, 2))[3] == 0 and img.getpixel((120, 100)) == (220, 60, 40, 255)          # el fondo desaparece y el sujeto queda intacto
    dl = client.get(f"{API}/jobs/{jid}/result?download=true&format=webp&trim=true")
    w = Image.open(io.BytesIO(dl.content))
    assert dl.headers["content-type"] == "image/webp" and w.format == "WEBP" and w.size[0] < 130 and "-sin-fondo.webp" in dl.headers["content-disposition"] and "/" not in dl.headers["content-disposition"]
    assert client.get(f"{API}/jobs/{jid}/result?format=gif").status_code == 422
    assert client.get(f"{API}/jobs/{jid}/original").headers["content-type"] == "image/png"
    assert client.get(f"{API}/jobs").json()["jobs"][0]["id"] == jid


def test_rejections_save_nothing(client, monkeypatch):
    assert up(client, data=b"texto").status_code == 415 and up(client, data=b"GIF89a" + bytes(80)).status_code == 415
    assert client.post(f"{API}/jobs", files={"file": ("a.png", io.BytesIO(b""), "image/png")}).status_code == 422
    assert up(client, data=b"\x89PNG\r\n\x1a\n" + bytes(40)).status_code == 422                       # PNG roto
    assert up(client, method="magia").status_code == 422 and up(client, tol="999").status_code == 422 and up(client, edge="raro").status_code == 422
    assert up(client, method="silueta").status_code == 422                                              # modelo no instalado
    assert up(client, data=b"x" * (5 * 1024 * 1024 + 1)).status_code == 413
    monkeypatch.setenv("BG_MAX_MPIXELS", "1"); get_settings.cache_clear()
    assert up(client, data=pic((1500, 900))).status_code == 422 and "megapíxeles" in up(client, data=pic((1500, 900))).json()["detail"]
    assert client.get(f"{API}/jobs").json() == {"jobs": []} and not any(svc.root().iterdir())


def test_failed_job_reports_error_and_can_be_retried(client, monkeypatch):
    jid = up(client, method="color").json()["id"]
    monkeypatch.setattr(E, "process", lambda *a, **k: (_ for _ in ()).throw(MemoryError()))
    job = run(client, jid)
    assert job["status"] == "failed" and "memoria" in job["error"] and "Reduce" in job["hint"] and not job["downloadable"]
    assert client.get(f"{API}/jobs/{jid}/result").status_code == 409
    monkeypatch.undo()
    assert client.post(f"{API}/jobs/{jid}/reprocess", json={"method": "color", "tol": 40, "edge": "duro"}).status_code == 202
    again = run(client, jid)
    assert again["status"] == "done" and again["params"] == {"tol": 40, "edge": "duro"} and again["error"] is None
    assert client.post(f"{API}/jobs/{jid}/reprocess", json={"method": "x"}).status_code == 422
    assert client.post(f"{API}/jobs/{'0' * 32}/reprocess", json={"method": "color"}).status_code == 404


def test_bad_result_is_flagged_not_hidden(client):
    noisy = Image.fromarray(np.random.default_rng(3).integers(0, 255, (160, 200, 3), dtype=np.uint8)); b = io.BytesIO(); noisy.save(b, "PNG")
    job = run(client, up(client, data=b.getvalue(), method="color").json()["id"])
    assert job["status"] == "done" and job["quality"]["status"] in ("fallo", "revisar") and job["hint"] and job["quality"]["checks"]


def test_busy_state_and_limits(client, monkeypatch):
    j = up(client, method="color").json()["id"]
    assert client.post(f"{API}/jobs/{j}/reprocess", json={"method": "color"}).status_code == 409        # en cola: no se puede reprocesar
    monkeypatch.setattr(svc, "MAX_QUEUED", 2)
    assert up(client, data=pic(fg=(1, 2, 3))).status_code == 202 and up(client, data=pic(fg=(9, 9, 9))).status_code == 422
    monkeypatch.setattr(svc, "MAX_QUEUED", 99); monkeypatch.setattr(svc, "MAX_STORED", 2)
    assert up(client, data=pic(fg=(5, 5, 5))).status_code == 422 and "borra" in up(client, data=pic(fg=(5, 5, 5))).json()["detail"]


def test_delete_removes_files_and_record(client):
    jid = up(client, method="color").json()["id"]; run(client, jid)
    d = svc.job_dir(jid); assert (d / "result.png").is_file() and any(d.glob("original.*"))
    assert client.delete(f"{API}/jobs/{jid}").status_code == 204
    assert not d.exists() and client.get(f"{API}/jobs/{jid}").status_code == 404 and client.delete(f"{API}/jobs/{jid}").status_code == 404


def test_files_disappear_after_the_ttl(client, env):
    jid = up(client, method="color").json()["id"]; run(client, jid)
    d = svc.job_dir(jid)
    assert svc.cleanup_expired() == 0 and d.exists()                                                    # aún no ha caducado
    assert svc.cleanup_expired(datetime.now(timezone.utc) + timedelta(minutes=29)) == 0 and d.exists()
    assert svc.cleanup_expired(datetime.now(timezone.utc) + timedelta(minutes=31)) == 1                # pasados 30 min: se borra
    assert not d.exists() and client.get(f"{API}/jobs/{jid}").status_code == 404 and client.get(f"{API}/jobs/{jid}/result").status_code == 404
    orphan = svc.root() / ("a" * 32); orphan.mkdir(); (orphan / "x").write_bytes(b"1")
    old = time.time() - 7200; os.utime(orphan, (old, old))
    assert svc.cleanup_expired() == 1 and not orphan.exists()                                           # directorios huérfanos antiguos


def test_ttl_restarts_when_processing_finishes(client):
    jid = up(client, method="color").json()["id"]
    conn = db.connect(); conn.execute("UPDATE bg_jobs SET expires_at='2000-01-01T00:00:00Z' WHERE id=?", (jid,)); conn.close()
    assert svc.cleanup_expired() == 0                                                                    # en cola: no se borra aunque la fecha sea antigua
    assert run(client, jid)["seconds_left"] > 1700                                                       # al terminar se vuelve a contar el TTL completo


def test_stuck_and_interrupted_jobs_are_recovered(client, monkeypatch):
    a = up(client, method="color").json()["id"]
    conn = db.connect(); conn.execute("UPDATE bg_jobs SET status='running', started_at='2000-01-01T00:00:00Z' WHERE id=?", (a,)); conn.close()
    svc.cleanup_expired()
    j = client.get(f"{API}/jobs/{a}").json()
    assert j["status"] == "failed" and "tardado" in j["error"] and j["hint"]
    conn = db.connect(); conn.execute("UPDATE bg_jobs SET status='running' WHERE id=?", (a,)); conn.close()
    svc.start(); svc.stop()
    assert client.get(f"{API}/jobs/{a}").json()["error"] == "interrumpido por un reinicio"


def test_job_ids_cannot_escape_the_directory(client):
    for bad in ("..", "..%2f..%2fetc", "A" * 32, "g" * 32, "0" * 31):
        assert client.get(f"{API}/jobs/{bad}").status_code in (404, 422) and client.get(f"{API}/jobs/{bad}/result").status_code in (404, 422)
    with pytest.raises(svc.JobError):
        svc.job_dir("../../etc")


def test_allowlist_applies(make_client):
    from conftest import GRAFANA, OTHER, CADDY
    assert make_client(GRAFANA).get(f"{API}/info").status_code == 403 and make_client(OTHER).post(f"{API}/jobs").status_code == 403
    assert make_client(CADDY).get(f"{API}/info").status_code == 200 and make_client(CADDY).get("/bgremove").status_code == 200


# ------------------------------------------------------------ descarga de modelos
class _FakeResp(io.BytesIO):
    def __enter__(self): return self
    def __exit__(self, *a): return False


def _fake_opener(payload):
    class O:
        def open(self, req, timeout=0): return _FakeResp(payload)
    return lambda *h: O()


def test_model_download_verifies_hash_and_size(monkeypatch):
    import hashlib, urllib.request
    payload = os.urandom(5000)
    spec = E.ModelSpec("tiny", "t", "https://github.com/x/tiny.onnx", hashlib.sha256(payload).hexdigest(), len(payload), 320, (0, 0, 0), (1, 1, 1))
    monkeypatch.setitem(E.MODELS, "tiny", spec)
    monkeypatch.setattr(urllib.request, "build_opener", _fake_opener(payload))
    svc._download(spec)
    assert (svc.models_dir() / "tiny.onnx").read_bytes() == payload and "tiny" in svc.installed()
    (svc.models_dir() / "tiny.onnx").unlink(); svc._verified.clear()
    monkeypatch.setattr(urllib.request, "build_opener", _fake_opener(payload[:-1] + b"X"))             # contenido manipulado
    svc._download(spec)
    assert not (svc.models_dir() / "tiny.onnx").exists() and not list(svc.models_dir().glob("*.part")) and svc._dl_state["tiny"]["state"] == "error"
    bad = E.ModelSpec("evil", "e", "http://evil.example/x.onnx", "0" * 64, 10, 320, (0, 0, 0), (1, 1, 1))
    svc._download(bad)
    assert "no permitido" in svc._dl_state["evil"]["error"]


@pytest.mark.skipif(not (Path("/srv/homelab-hub/data/models/silueta.onnx").is_file() and Path("/srv/homelab-hub/data/models/u2netp.onnx").is_file()), reason="modelos reales no instalados")
def test_real_models_end_to_end(client, monkeypatch):
    monkeypatch.setenv("BG_MODELS_DIR", "/srv/homelab-hub/data/models"); get_settings.cache_clear()
    rng = np.random.default_rng(7)
    base = np.clip(rng.normal(110, 30, (300, 400, 3)), 0, 255).astype(np.uint8)
    yy, xx = np.mgrid[:300, :400]; base[((xx - 200) / 90) ** 2 + ((yy - 150) / 110) ** 2 <= 1] = (235, 170, 40)
    b = io.BytesIO(); Image.fromarray(base).save(b, "PNG")
    jid = up(client, data=b.getvalue(), method="auto").json()["id"]
    job = run(client, jid)
    assert job["status"] == "done" and job["quality"]["checks"] and job["attempts"] and job["used_method"] in E.METHODS


def test_static_and_spa_are_always_revalidated(client):
    for path in ("/static/js/main.js", "/static/css/app.css", "/bgremove"):
        assert client.get(path).headers["cache-control"] == "no-cache", path
    assert client.get("/api/bgremove/info").headers["cache-control"] == "no-store"
