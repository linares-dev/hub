"""Bandeja: emparejamiento por código de un solo uso, token por dispositivo (hash, revocable, último uso), límites de uso,
subidas (tamaño, cupo, nombres), caducidad y aislamiento del vhost público `drop.lab`."""
import io
from datetime import datetime, timedelta, timezone

import pytest

from app import db
from app.config import get_settings
from app.services import inbox_svc as svc

DROP = {"host": "drop.lab.home.arpa"}
CADDY = "192.168.1.104"


@pytest.fixture(autouse=True)
def limpiar_limites():
    svc.reset_limits()
    yield
    svc.reset_limits()


def pair(client, name="iPhone"):
    """Flujo real: el PC genera el código y el móvil lo canjea por drop.lab. Devuelve cabeceras Bearer del móvil."""
    r = client.post("/api/inbox/pair")
    assert r.status_code == 200, r.text
    code = r.json()["url"].split("#pair=")[1]
    t = client.post("/inbox/m/api/pair", json={"code": code, "name": name}, headers=DROP)
    assert t.status_code == 200, t.text
    return {"Authorization": f"Bearer {t.json()['token']}", **DROP}, t.json(), code


def test_pair_devuelve_qr_y_url_de_drop(client):
    r = client.post("/api/inbox/pair").json()
    assert r["url"].startswith("https://drop.lab.home.arpa/inbox/m/#pair=") and r["expires_in"] == 120
    assert r["svg"].lstrip().startswith("<svg") and "<script" not in r["svg"]


def test_codigo_de_un_solo_uso_y_token_solo_como_hash(client, raw_db):
    hdr, data, code = pair(client)
    assert data["token"].startswith("hbx_") and len(data["token"]) >= 43      # 256 bits
    assert client.post("/inbox/m/api/pair", json={"code": code, "name": "otro"}, headers=DROP).status_code == 400
    guardado = raw_db.execute("SELECT token_hash FROM inbox_devices").fetchone()[0]
    assert guardado != data["token"] and len(guardado) == 64
    assert data["token"] not in str([tuple(r) for r in raw_db.execute("SELECT * FROM inbox_devices")])


def test_codigo_caducado(client, raw_db):
    code = client.post("/api/inbox/pair").json()["url"].split("#pair=")[1]
    raw_db.execute("UPDATE inbox_pairings SET expires_at='2000-01-01T00:00:00Z'"); raw_db.commit()
    assert client.post("/inbox/m/api/pair", json={"code": code, "name": "x"}, headers=DROP).status_code == 400


def test_maximo_de_dispositivos(client):
    for i in range(5):
        pair(client, f"m{i}")
    assert client.post("/api/inbox/pair").status_code == 409


def test_sin_token_o_con_token_falso_401(client):
    assert client.get("/inbox/m/api/items", headers=DROP).status_code == 401
    assert client.get("/inbox/m/api/items", headers={**DROP, "Authorization": "Bearer hbx_falso"}).status_code == 401
    assert client.get("/inbox/m/api/items", headers={**DROP, "Authorization": "Bearer otro"}).status_code == 401


def test_revocar_desde_el_pc_corta_el_acceso(client):
    hdr, data, _ = pair(client)
    assert client.get("/inbox/m/api/items", headers=hdr).status_code == 200
    assert client.delete(f"/api/inbox/devices/{data['device_id']}").status_code == 204
    assert client.get("/inbox/m/api/items", headers=hdr).status_code == 401
    assert client.delete(f"/api/inbox/devices/{data['device_id']}").status_code == 404


def test_ultimo_uso_se_actualiza(client, raw_db):
    hdr, data, _ = pair(client)
    raw_db.execute("UPDATE inbox_devices SET last_used_at='2000-01-01T00:00:00Z'"); raw_db.commit()
    client.get("/inbox/m/api/items", headers=hdr)
    assert raw_db.execute("SELECT last_used_at FROM inbox_devices").fetchone()[0] > "2020"
    assert client.get("/api/inbox/items").json()["devices"][0]["last_used_at"] > "2020"


def test_bloqueo_tras_fallos_de_token(client, monkeypatch):
    hdr, _, _ = pair(client)
    monkeypatch.setattr(svc, "FAIL_MAX", 3)
    for _ in range(3):
        assert client.get("/inbox/m/api/items", headers={**DROP, "Authorization": "Bearer hbx_mal"}).status_code == 401
    r = client.get("/inbox/m/api/items", headers=hdr)          # ni siquiera el token bueno pasa desde esa IP
    assert r.status_code == 429 and int(r.headers["retry-after"]) > 0


def test_bloqueo_tras_fallos_de_emparejamiento(client, monkeypatch):
    monkeypatch.setattr(svc, "PAIR_FAIL_MAX", 3)
    for _ in range(3):
        assert client.post("/inbox/m/api/pair", json={"code": "mal", "name": "x"}, headers=DROP).status_code == 400
    assert client.post("/inbox/m/api/pair", json={"code": "mal", "name": "x"}, headers=DROP).status_code == 429


def test_rate_limit_por_token(client, monkeypatch):
    hdr, _, _ = pair(client)
    monkeypatch.setattr(svc, "LIMIT_TOKEN", 3)
    codes = [client.get("/inbox/m/api/rev", headers=hdr).status_code for _ in range(5)]
    assert codes == [200, 200, 200, 429, 429]


def test_rate_limit_por_ip(client, monkeypatch):
    monkeypatch.setattr(svc, "LIMIT_IP", 2)
    codes = [client.get("/inbox/m/api/rev", headers=DROP).status_code for _ in range(4)]
    assert codes == [401, 401, 429, 429]


def test_rate_limit_de_subidas(client, monkeypatch):
    hdr, _, _ = pair(client)
    monkeypatch.setattr(svc, "LIMIT_UPLOAD", 2)
    ok = [client.post("/inbox/m/api/file", files={"file": ("a.txt", b"x")}, headers=hdr).status_code for _ in range(3)]
    assert ok == [201, 201, 429]


# ---------------------------------------------------------------- elementos
def test_texto_enlace_y_direcciones(client):
    hdr, _, _ = pair(client)
    t = client.post("/inbox/m/api/text", json={"text": "hola\nsegunda línea"}, headers=hdr).json()
    assert t["kind"] == "text" and t["direction"] == "m2pc" and t["title"] == "hola" and t["device"] == "iPhone"
    l = client.post("/inbox/m/api/text", json={"text": "https://example.com/a?b=1"}, headers=hdr).json()
    assert l["kind"] == "link" and l["url"] == "https://example.com/a?b=1" and l["title"] == "example.com"
    j = client.post("/inbox/m/api/text", json={"text": "javascript:alert(1)"}, headers=hdr).json()
    assert j["kind"] == "text" and j["url"] is None                      # nunca se trata como enlace
    p = client.post("/api/inbox/text", json={"text": "del pc"}).json()
    assert p["direction"] == "pc2m"
    assert {i["id"] for i in client.get("/inbox/m/api/items", headers=hdr).json()["items"]} == {t["id"], l["id"], j["id"], p["id"]}
    assert client.post("/api/inbox/text", json={"text": "   "}).status_code == 422
    assert client.post("/api/inbox/text", json={"text": "a" * (100 * 1024 + 1)}).status_code == 413


def test_archivo_de_ida_y_vuelta_siempre_como_descarga(client, env):
    hdr, _, _ = pair(client)
    contenido = b"<html><script>alert(1)</script></html>"
    up = client.post("/inbox/m/api/file", files={"file": ("../../etc/pas swd.html", contenido)}, headers=hdr)
    assert up.status_code == 201
    it = up.json()
    assert it["kind"] == "file" and it["filename"] == "pas_swd.html" and it["size"] == len(contenido)
    d = client.get(f"/api/inbox/items/{it['id']}/file")
    assert d.status_code == 200 and d.content == contenido
    assert d.headers["content-type"] == "application/octet-stream" and d.headers["content-disposition"].startswith("attachment")
    assert d.headers["x-content-type-options"] == "nosniff"
    assert client.get(f"/inbox/m/api/items/{it['id']}/file", headers=hdr).content == contenido
    # y al revés: PC → móvil
    pc = client.post("/api/inbox/file", files={"file": ("nota.txt", b"hola")}).json()
    assert pc["direction"] == "pc2m" and client.get(f"/inbox/m/api/items/{pc['id']}/file", headers=hdr).content == b"hola"
    guardado = (env / "data" / "inbox" / str(it["id"]) / "pas_swd.html")
    assert guardado.is_file() and "homelab" not in str(guardado.parent.parent).replace("/data/inbox", "")


def test_archivo_vacio_y_sin_campo(client):
    assert client.post("/api/inbox/file", files={"file": ("a.txt", b"")}).status_code == 422
    assert client.post("/api/inbox/file", files={"otro": ("a.txt", b"x")}).status_code == 422


def test_limite_de_tamano_de_archivo(client, monkeypatch):
    monkeypatch.setenv("INBOX_MAX_MB", "1"); get_settings.cache_clear()
    assert client.post("/api/inbox/file", files={"file": ("ok.bin", b"x" * 1024 * 512)}).status_code == 201
    r = client.post("/api/inbox/file", files={"file": ("grande.bin", b"x" * (1024 * 1024 + 10))})
    assert r.status_code == 413
    assert client.get("/api/inbox/items").json()["usage"]["count"] == 1     # no queda nada a medias
    r = client.post("/api/inbox/file", files={"file": ("enorme.bin", b"x" * (3 * 1024 * 1024))})
    assert r.status_code == 413                                            # cortado ya por Content-Length


def test_cupo_total_y_maximo_de_elementos(client, monkeypatch):
    monkeypatch.setenv("INBOX_QUOTA_MB", "10"); get_settings.cache_clear()
    assert client.post("/api/inbox/file", files={"file": ("a.bin", b"x" * 6 * 1024 * 1024)}).status_code == 201
    r = client.post("/api/inbox/file", files={"file": ("b.bin", b"x" * 6 * 1024 * 1024)})
    assert r.status_code == 413 and "cupo" in r.json()["detail"]
    monkeypatch.setenv("INBOX_MAX_ITEMS", "5"); get_settings.cache_clear()
    for i in range(4):
        assert client.post("/api/inbox/text", json={"text": f"t{i}"}).status_code == 201
    assert client.post("/api/inbox/text", json={"text": "uno más"}).status_code == 409


def test_fijar_borrar_y_marcar_leido(client, env):
    it = client.post("/api/inbox/file", files={"file": ("a.txt", b"x")}).json()
    assert client.patch(f"/api/inbox/items/{it['id']}", json={"pinned": True, "read": True}).json()["pinned"] is True
    carpeta = env / "data" / "inbox" / str(it["id"])
    assert carpeta.is_dir()
    assert client.delete(f"/api/inbox/items/{it['id']}").status_code == 204
    assert not carpeta.exists() and client.delete(f"/api/inbox/items/{it['id']}").status_code == 404
    assert client.get(f"/api/inbox/items/{it['id']}/file").status_code == 404


def test_caducidad_borra_fichero_y_fila_pero_no_lo_fijado(client, raw_db, env):
    a = client.post("/api/inbox/file", files={"file": ("a.txt", b"x")}).json()
    b = client.post("/api/inbox/file", files={"file": ("b.txt", b"y")}).json()
    c = client.post("/api/inbox/text", json={"text": "vigente"}).json()
    client.patch(f"/api/inbox/items/{b['id']}", json={"pinned": True})
    pasado = (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    raw_db.execute("UPDATE inbox_items SET expires_at=? WHERE id IN (?,?)", (pasado, a["id"], b["id"])); raw_db.commit()
    r = svc.cleanup_expired()
    assert r["removed"] == 1
    ids = {i["id"] for i in client.get("/api/inbox/items").json()["items"]}
    assert ids == {b["id"], c["id"]}
    assert not (env / "data" / "inbox" / str(a["id"])).exists() and (env / "data" / "inbox" / str(b["id"]) / "b.txt").is_file()


def test_aviso_al_movil_cuando_el_pc_deja_algo(client, raw_db):
    client.post("/api/inbox/text", json={"text": "para el móvil"})
    fila = raw_db.execute("SELECT topic, status, click FROM notify_log").fetchone()
    assert fila["topic"] == "hub-bandeja" and fila["status"] in ("dry-run", "held") and fila["click"].endswith("/inbox/m/")
    hdr, _, _ = pair(client)
    client.post("/inbox/m/api/text", json={"text": "del móvil"}, headers=hdr)
    assert raw_db.execute("SELECT COUNT(*) FROM notify_log").fetchone()[0] == 1     # lo que envía el móvil no se le avisa al móvil


def test_logout_del_movil_revoca(client):
    hdr, _, _ = pair(client)
    assert client.post("/inbox/m/api/logout", headers=hdr).status_code == 204
    assert client.get("/inbox/m/api/items", headers=hdr).status_code == 401


def test_renombrar_dispositivo(client):
    _, data, _ = pair(client)
    assert client.put(f"/api/inbox/devices/{data['device_id']}", json={"name": "Mi iPhone"}).json()["name"] == "Mi iPhone"
    assert client.put(f"/api/inbox/devices/{data['device_id']}", json={"name": "  "}).status_code == 422


# ---------------------------------------------------------------- aislamiento de drop.lab
def test_drop_solo_expone_la_bandeja_movil(client):
    for path in ("/", "/api/settings", "/api/inbox/items", "/api/jobs", "/static/js/main.js", "/ops", "/health", "/inbox", "/inbox/", "/pair", "/inbox/mx", "/fcb/otra"):
        assert client.get(path, headers=DROP).status_code == 404, path
    assert client.get("/inbox/m/", headers=DROP).status_code == 200
    assert client.get("/inbox/m", headers=DROP).status_code == 200
    for a in ("app.js", "app.css", "manifest.webmanifest", "icon-180.png"):
        assert client.get(f"/inbox/m/a/{a}", headers=DROP).status_code == 200, a
    # por hub.lab (Authelia) el resto sí funciona
    assert client.get("/api/settings").status_code == 200


def test_drop_no_acepta_peticiones_del_pc_ni_con_token(client):
    hdr, _, _ = pair(client)
    assert client.get("/api/inbox/items", headers=hdr).status_code == 404
    assert client.post("/api/inbox/pair", headers=DROP).status_code == 404


def test_assets_solo_los_de_la_lista(client):
    for bad in ("../../app/config.py", "..%2f..%2fapp%2fconfig.py", "index.html", "fonts%2f..%2fapp.js", "fonts/x.woff2", "%2e%2e/app.js"):
        assert client.get(f"/inbox/m/a/{bad}", headers=DROP).status_code in (404, 400), bad


def test_pagina_movil_autocontenida(client):
    html = client.get("/inbox/m/", headers=DROP).text
    assert "/static/" not in html and "http://" not in html and "https://" not in html
    css = client.get("/inbox/m/a/app.css", headers=DROP).text
    assert "/static/" not in css and "http" not in css.replace("font-display", "")
    js = client.get("/inbox/m/a/app.js", headers=DROP).text
    assert "/static/" not in js
    csp = client.get("/inbox/m/", headers=DROP).headers["content-security-policy"]
    assert "default-src 'self'" in csp


def test_allowlist_por_ip_tambien_en_la_bandeja(make_client):
    for ip in ("192.168.1.105", "10.9.9.9"):
        c = make_client(ip)
        assert c.get("/inbox/m/", headers=DROP).status_code == 403
        assert c.post("/inbox/m/api/pair", json={"code": "x"}, headers=DROP).status_code == 403
        assert c.get("/api/inbox/items").status_code == 403


def test_ip_real_solo_se_confia_si_viene_de_caddy(make_client):
    from app.security import client_ip
    from starlette.requests import Request

    def req(sock, real):
        return Request({"type": "http", "headers": [(b"x-real-ip", real.encode())], "client": (sock, 1), "method": "GET", "path": "/", "query_string": b""})
    assert client_ip(req(CADDY, "100.64.1.2")) == "100.64.1.2"
    assert client_ip(req("192.168.1.105", "100.64.1.2")) == "192.168.1.105"
    assert client_ip(req(CADDY, "no-es-ip!")) == CADDY


def test_migracion_y_tarea_registradas(client):
    from app.services import jobs_defs, scheduler
    jobs_defs.register_all()
    assert "bandeja_limpieza" in scheduler.JOBS and scheduler.run_job("bandeja_limpieza")["status"] == "ok"


def test_revocar_surte_efecto_antes_de_responder(client, raw_db):
    """La transacción debe confirmarse ANTES de enviar el 204: si se hace después, la primera petición posterior aún ve el token vivo."""
    hdr, data, _ = pair(client)
    seen = {}
    import app.routers.inbox as r
    orig = r.svc.revoke_device
    def spy(conn, did):
        res = orig(conn, did)
        seen["tras_revocar_en_otra_conexion"] = None
        return res
    r.svc.revoke_device = spy
    try:
        assert client.delete(f"/api/inbox/devices/{data['device_id']}").status_code == 204
    finally:
        r.svc.revoke_device = orig
    # sin ninguna espera: la lectura inmediata desde otra conexión ya ve la revocación
    assert raw_db.execute("SELECT revoked_at FROM inbox_devices WHERE id=?", (data["device_id"],)).fetchone()[0] is not None
    assert client.get("/inbox/m/api/items", headers=hdr).status_code == 401


# ------------------------------------------------------------------ código corto (app anclada de iOS)
def _pair_codes(client):
    r = client.post("/api/inbox/pair").json()
    return r["url"].split("#pair=")[1], r["short_code"]


def test_codigo_corto_tiene_forma_y_alfabeto_sin_ambiguos(client):
    assert not set("01OIL") & set(svc.SHORT_ALPHABET)
    _, short = _pair_codes(client)
    assert len(short) == 9 and short[4] == "-"
    assert set(short.replace("-", "")) <= set(svc.SHORT_ALPHABET) and not set("01OIL") & set(short)


def test_codigo_corto_vincula_y_da_token_valido(client):
    _, short = _pair_codes(client)
    t = client.post("/inbox/m/api/pair", json={"code": short, "name": "iPhone (app anclada)"}, headers=DROP)
    assert t.status_code == 200, t.text
    hdr = {"Authorization": f"Bearer {t.json()['token']}", **DROP}
    assert client.get("/inbox/m/api/items", headers=hdr).status_code == 200


def test_codigo_corto_acepta_minusculas_espacios_y_sin_guion(client):
    _, short = _pair_codes(client)
    escrito = " " + short.lower().replace("-", " ") + " "
    assert client.post("/inbox/m/api/pair", json={"code": escrito, "name": "x"}, headers=DROP).status_code == 200


def test_codigo_corto_y_largo_son_de_un_solo_uso_conjunto(client):
    largo, short = _pair_codes(client)
    assert client.post("/inbox/m/api/pair", json={"code": short, "name": "a"}, headers=DROP).status_code == 200
    # el QR del mismo emparejamiento ya no sirve, ni el corto otra vez
    assert client.post("/inbox/m/api/pair", json={"code": largo, "name": "b"}, headers=DROP).status_code == 400
    assert client.post("/inbox/m/api/pair", json={"code": short, "name": "c"}, headers=DROP).status_code == 400
    # y al revés
    largo2, short2 = _pair_codes(client)
    assert client.post("/inbox/m/api/pair", json={"code": largo2, "name": "d"}, headers=DROP).status_code == 200
    assert client.post("/inbox/m/api/pair", json={"code": short2, "name": "e"}, headers=DROP).status_code == 400


def test_codigo_corto_caduca(client, raw_db):
    _, short = _pair_codes(client)
    raw_db.execute("UPDATE inbox_pairings SET expires_at='2000-01-01T00:00:00Z'"); raw_db.commit()
    assert client.post("/inbox/m/api/pair", json={"code": short, "name": "x"}, headers=DROP).status_code == 400


def test_se_puede_pegar_el_enlace_entero(client):
    largo, _ = _pair_codes(client)
    enlace = f"https://drop.lab.home.arpa/inbox/m/#pair={largo}"
    assert client.post("/inbox/m/api/pair", json={"code": enlace, "name": "x"}, headers=DROP).status_code == 200


def test_codigo_corto_erroneo_cuenta_para_el_bloqueo(client, monkeypatch):
    monkeypatch.setattr(svc, "PAIR_FAIL_MAX", 3)
    _pair_codes(client)
    for _ in range(3):
        assert client.post("/inbox/m/api/pair", json={"code": "AAAA-AAAA", "name": "x"}, headers=DROP).status_code == 400
    assert client.post("/inbox/m/api/pair", json={"code": "AAAA-AAAA", "name": "x"}, headers=DROP).status_code == 429


def test_la_bd_solo_guarda_hashes_de_los_codigos(client, raw_db):
    largo, short = _pair_codes(client)
    guardado = " ".join(r[0] for r in raw_db.execute("SELECT code_hash FROM inbox_pairings"))
    assert largo not in guardado and short.replace("-", "") not in guardado


def test_pagina_movil_incluye_campo_de_codigo(client):
    html = client.get("/inbox/m/a/app.js", headers=DROP).text
    assert "pairCode" in html and "navigator.standalone" in html
