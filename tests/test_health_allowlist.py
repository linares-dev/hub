import pytest

from app import db
from app.security import is_allowed
from conftest import CADDY, FULL, GRAFANA, OTHER, TOKEN


def test_health_ok_and_checks_db(client):
    r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok" and body["db"] == "ok" and body["schema"] >= 1


def test_health_503_if_db_fails(client, monkeypatch):
    def boom():
        raise RuntimeError("sin BD")
    monkeypatch.setattr(db, "connect", boom)
    assert client.get("/health").status_code == 503


def test_security_headers(client):
    r = client.get("/health")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["content-security-policy"].startswith("default-src 'self'")


@pytest.mark.parametrize("ip", [CADDY, FULL])
@pytest.mark.parametrize("method,path", [("GET", "/"), ("GET", "/pdf"), ("GET", "/health"), ("GET", "/static/css/app.css"), ("POST", "/api/webhooks/grafana")])
def test_full_ips_reach_everything(make_client, ip, method, path):
    assert make_client(ip).request(method, path).status_code != 403


@pytest.mark.parametrize("path", ["/", "/pdf", "/ytmp3", "/static/css/app.css", "/api/pdf/info", "/api/calendar/events", "/api/expenses/summary", "/api/ops/snippets"])
@pytest.mark.parametrize("method", ["GET", "POST", "PUT", "DELETE"])
def test_grafana_ip_only_gets_the_webhook(make_client, method, path):
    assert make_client(GRAFANA).request(method, path).status_code == 403


def test_grafana_ip_can_post_webhook_but_nothing_else_there(make_client):
    c = make_client(GRAFANA)
    assert c.post("/api/webhooks/grafana").status_code != 403          # pasa la allowlist (el token lo valida el router)
    assert c.get("/api/webhooks/grafana").status_code == 403           # método distinto
    assert c.put("/api/webhooks/grafana").status_code == 403
    assert c.post("/api/webhooks/grafana/").status_code == 403         # ruta distinta
    assert c.post("/api/webhooks/grafana/x").status_code == 403
    assert c.post("//api/webhooks/grafana").status_code == 403


def test_health_for_everyone_but_the_rest_is_forbidden(make_client):
    c = make_client(OTHER)
    assert c.get("/health").status_code == 200
    for path in ("/", "/pdf", "/api/pdf/info", "/static/css/app.css"):
        assert c.get(path).status_code == 403
    assert c.post("/api/webhooks/grafana", headers={"Authorization": f"Bearer {TOKEN}"}).status_code == 403


def test_spoofed_headers_do_not_grant_access(make_client):
    c = make_client(OTHER)
    hdrs = {"X-Forwarded-For": FULL, "X-Real-IP": FULL, "Forwarded": f"for={FULL}", "X-Forwarded-Host": "hub.lab.home.arpa"}
    assert c.get("/", headers=hdrs).status_code == 403
    assert make_client(GRAFANA).get("/", headers={"X-Forwarded-For": CADDY}).status_code == 403


def test_loopback_only_gets_health(make_client):
    c = make_client("127.0.0.1")
    assert c.get("/health").status_code == 200
    assert c.get("/").status_code == 403


def test_ipv4_mapped_addresses_are_normalized():
    assert is_allowed("::ffff:" + FULL, "GET", "/")
    assert not is_allowed("::ffff:" + OTHER, "GET", "/")
    assert not is_allowed("", "GET", "/")


def test_unknown_methods_on_health(make_client):
    assert make_client(OTHER).post("/health").status_code == 403
