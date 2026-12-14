"""SQLite en modo WAL con migraciones simples y versionadas (app/migrations/NNN_nombre.sql)."""
from __future__ import annotations

import re
import sqlite3
from pathlib import Path
from typing import Iterator

from .config import get_settings

MIGRATIONS_DIR = Path(__file__).parent / "migrations"


def connect() -> sqlite3.Connection:
    s = get_settings()
    s.data_dir.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(s.db_path, timeout=15, check_same_thread=False, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=15000")
    return conn


def migrate(conn: sqlite3.Connection) -> int:
    """Aplica las migraciones pendientes en orden. Devuelve la versión actual."""
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY, name TEXT NOT NULL, "
        "applied_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')))"
    )
    done = {r["version"] for r in conn.execute("SELECT version FROM schema_migrations")}
    files = sorted(MIGRATIONS_DIR.glob("[0-9][0-9][0-9]_*.sql"))
    current = max(done, default=0)
    for f in files:
        m = re.match(r"(\d{3})_(.+)\.sql$", f.name)
        if not m:
            continue
        version = int(m.group(1))
        if version in done:
            continue
        conn.execute("BEGIN")
        try:
            for stmt in _split_statements(f.read_text(encoding="utf-8")):
                conn.execute(stmt)
            conn.execute("INSERT INTO schema_migrations(version, name) VALUES (?, ?)", (version, m.group(2)))
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        current = max(current, version)
    return current


def _split_statements(sql: str) -> list[str]:
    """Divide por ';' respetando que las migraciones no usan triggers con ';' internos."""
    out = []
    for part in sql.split(";\n"):
        part = part.strip().rstrip(";").strip()
        if part and not all(line.strip().startswith("--") for line in part.splitlines() if line.strip()):
            out.append(part)
    return out


def get_db() -> Iterator[sqlite3.Connection]:
    """Dependencia de FastAPI: una conexión por petición; transacción confirmada si no hay excepción."""
    conn = connect()
    try:
        # IMMEDIATE: toma el bloqueo de escritura al empezar y espera con busy_timeout. Con BEGIN diferido, leer y luego
        # escribir tras el commit de otra conexión falla al instante con «database is locked» (conflicto de snapshot en WAL).
        conn.execute("BEGIN IMMEDIATE")
        yield conn
        conn.execute("COMMIT")
    except Exception:
        try:
            conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        raise
    finally:
        conn.close()


def get_db_ro() -> Iterator[sqlite3.Connection]:
    """Conexión por petición SIN el bloqueo de escritura inicial (cada sentencia se confirma sola).
    Para manejadores que descargan datos externos: `netfetch` guarda su caché por otra conexión y, con `get_db` (BEGIN IMMEDIATE),
    esa escritura esperaría al `busy_timeout` completo («database is locked»)."""
    conn = connect()
    try:
        yield conn
    finally:
        conn.close()


def schema_version(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT MAX(version) AS v FROM schema_migrations").fetchone()
    return int(row["v"] or 0)
