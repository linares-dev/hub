"""Copia en caliente de la base SQLite (API de backup: consistente aunque la app esté escribiendo).

Uso dentro del contenedor:  python -m app.backup [--dest DIR] [--keep N]
Deja `hub-AAAAMMDD-HHMMSS.db` en BACKUP_DIR (por defecto /data/backups), comprueba su integridad y conserva las N más recientes."""
from __future__ import annotations

import argparse
import os
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

from .config import get_settings


def backup(dest: Path | None = None, keep: int = 14, now: datetime | None = None) -> Path:
    s = get_settings()
    if not s.db_path.is_file():
        raise FileNotFoundError(f"no existe la base de datos: {s.db_path}")
    if keep < 1:
        raise ValueError("--keep debe ser ≥ 1")
    dest = dest or Path(os.environ.get("BACKUP_DIR", str(s.data_dir / "backups")))
    dest.mkdir(parents=True, exist_ok=True)
    now = now or datetime.now()
    target = dest / f"hub-{now:%Y%m%d-%H%M%S}.db"
    partial = target.with_suffix(".db.parcial")
    src = sqlite3.connect(f"file:{s.db_path}?mode=ro", uri=True, timeout=30)
    try:
        dst = sqlite3.connect(partial)
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()
    chk = sqlite3.connect(partial)
    try:
        result = chk.execute("PRAGMA integrity_check").fetchone()[0]
    finally:
        chk.close()
    if result != "ok":
        partial.unlink(missing_ok=True)
        raise RuntimeError(f"la copia no pasa la comprobación de integridad: {result}")
    partial.replace(target)
    for old in sorted(dest.glob("hub-*.db"))[:-keep]:      # rotación: solo borra copias propias de este script
        old.unlink()
    for stale in dest.glob("hub-*.db.parcial"):
        stale.unlink(missing_ok=True)
    return target


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Copia en caliente de la base de datos del Hub")
    ap.add_argument("--dest", type=Path, help="directorio de destino (por defecto BACKUP_DIR o /data/backups)")
    ap.add_argument("--keep", type=int, default=14, help="copias que se conservan (14)")
    a = ap.parse_args(argv)
    try:
        t = backup(a.dest, a.keep)
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    print(f"copia creada: {t} ({t.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
