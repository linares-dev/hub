import sqlite3
from datetime import datetime, timedelta

from app.db import MIGRATIONS_DIR
import pytest

from app import backup, db
from app.config import get_settings


def test_hot_backup_is_consistent_and_restorable(client, env, tmp_path):
    client.post("/api/calendar/events", json={"title": "Antes de la copia", "kind": "event", "start": "2026-12-14T10:00"})
    conn = db.connect()                                                   # una conexión abierta y escribiendo (caliente)
    conn.execute("BEGIN IMMEDIATE"); conn.execute("INSERT INTO calendar_events(title, kind, start) VALUES ('sin confirmar','event','2026-12-14')")
    target = backup.backup(tmp_path / "bk")
    conn.execute("ROLLBACK"); conn.close()
    c = sqlite3.connect(target)
    assert c.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert [r[0] for r in c.execute("SELECT title FROM calendar_events")] == ["Antes de la copia"]            # solo lo confirmado
    assert c.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0] == max(int(f.name[:3]) for f in MIGRATIONS_DIR.glob("[0-9][0-9][0-9]_*.sql"))
    c.close()
    # restauración: copiar sobre hub.db y la app lo lee
    for ext in ("-wal", "-shm"):
        (get_settings().db_path.parent / f"hub.db{ext}").unlink(missing_ok=True)
    get_settings().db_path.write_bytes(target.read_bytes())
    assert client.get("/api/calendar/events?from=2026-12-14&to=2026-12-14").json()["events"][0]["title"] == "Antes de la copia"


def test_rotation_keeps_only_the_latest(env, tmp_path):
    base = datetime(2026, 12, 1, 3, 0, 0)
    for i in range(5):
        backup.backup(tmp_path / "bk", keep=3, now=base + timedelta(days=i))
    names = sorted(p.name for p in (tmp_path / "bk").glob("*"))
    assert names == ["hub-20261203-030000.db", "hub-20261204-030000.db", "hub-20261205-030000.db"]
    (tmp_path / "bk" / "otra-cosa.txt").write_text("no tocar")
    backup.backup(tmp_path / "bk", keep=1, now=base + timedelta(days=9))
    assert (tmp_path / "bk" / "otra-cosa.txt").exists()                  # solo rota ficheros hub-*.db


def test_errors(env, tmp_path):
    with pytest.raises(ValueError):
        backup.backup(tmp_path, keep=0)
    get_settings().db_path.unlink()
    with pytest.raises(FileNotFoundError):
        backup.backup(tmp_path)
    assert backup.main(["--dest", str(tmp_path)]) == 1


def test_cli_main(env, tmp_path, capsys):
    assert backup.main(["--dest", str(tmp_path / "x"), "--keep", "2"]) == 0
    assert "copia creada" in capsys.readouterr().out
