import sqlite3

import pytest
from fastapi.testclient import TestClient

from app import db
from app.config import get_settings

FULL = "192.168.1.200"
CADDY = "192.168.1.104"
GRAFANA = "192.168.1.105"
OTHER = "10.9.9.9"
TOKEN = "tok-test-0123456789abcdef"


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("TMP_DIR", str(tmp_path / "tmp"))
    monkeypatch.setenv("WEBHOOK_TOKEN", TOKEN)
    monkeypatch.setenv("LOG_TOKEN", "log-test-0123456789abcdef")
    monkeypatch.setenv("ALLOW_FULL_IPS", f"{CADDY},{FULL}")
    monkeypatch.setenv("ALLOW_WEBHOOK_IPS", GRAFANA)
    monkeypatch.setenv("SMTP_HOST", "")
    monkeypatch.setenv("MAX_UPLOAD_MB", "5")
    monkeypatch.setenv("BG_AUTO_DOWNLOAD", "0")
    monkeypatch.setenv("BG_MODELS_DIR", str(tmp_path / "models"))
    monkeypatch.setenv("BG_TTL_MINUTES", "30")
    monkeypatch.setenv("TZ", "Europe/Madrid")
    get_settings.cache_clear()
    conn = db.connect()
    db.migrate(conn)
    conn.close()
    yield tmp_path
    get_settings.cache_clear()


@pytest.fixture
def app(env):
    from app.main import create_app
    return create_app()


@pytest.fixture
def make_client(app):
    def make(ip=FULL, **kw):
        return TestClient(app, client=(ip, 50000), raise_server_exceptions=True, **kw)
    return make


@pytest.fixture
def client(make_client):
    return make_client(FULL)


@pytest.fixture
def raw_db(env):
    conn = sqlite3.connect(get_settings().db_path)
    conn.row_factory = sqlite3.Row
    yield conn
    conn.close()
