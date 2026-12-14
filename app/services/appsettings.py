"""Ajustes de la aplicación en la BD (clave/valor de texto) con valores por defecto declarados en un solo sitio."""
from __future__ import annotations

import re

DEFAULTS: dict[str, str] = {
    "quiet_enabled": "1",           # silencio de avisos
    "quiet_start": "23:00",
    "quiet_end": "07:30",
    "match_mode": "1",              # modo partido: se generan los avisos de alineación/gol/final del Barça
    "match_ignores_quiet": "1",     # los avisos de partido suenan aunque sea hora de silencio (solo con match_mode)
    "spoiler_free": "0",            # modo sin spoilers del Barça
    "rain_alert": "1",              # aviso matinal (07:30) solo si va a llover en Barcelona
    "rain_min_mm": "1.0",           # lluvia mínima del día (mm) para avisar
    "rain_min_prob": "50",          # probabilidad máxima del día (%) mínima para avisar
    "powder_cm": "20",              # nieve nueva prevista en 24 h (cm) que dispara la alerta de powder
}
BOOLS = {"quiet_enabled", "match_mode", "match_ignores_quiet", "spoiler_free", "rain_alert"}
NUMS = {"rain_min_mm": (0.1, 100.0), "rain_min_prob": (0.0, 100.0), "powder_cm": (0.5, 300.0)}   # (mínimo, máximo)
TIMES = {"quiet_start", "quiet_end"}
_HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def get(conn, key: str) -> str:
    r = conn.execute("SELECT value FROM app_settings WHERE key=?", (key,)).fetchone()
    return r["value"] if r else DEFAULTS[key]


def get_float(conn, key: str) -> float:
    return float(get(conn, key))


def get_bool(conn, key: str) -> bool:
    return get(conn, key) == "1"


def all_settings(conn) -> dict:
    out = {k: get(conn, k) for k in DEFAULTS}
    return {k: (v == "1" if k in BOOLS else float(v) if k in NUMS else v) for k, v in out.items()}


def validate(key: str, value) -> str:
    if key not in DEFAULTS:
        raise ValueError(f"ajuste desconocido: {key}")
    if key in BOOLS:
        if not isinstance(value, bool):
            raise ValueError(f"{key} debe ser verdadero o falso")
        return "1" if value else "0"
    if key in NUMS:
        lo, hi = NUMS[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not lo <= float(value) <= hi:
            raise ValueError(f"{key} debe ser un número entre {lo:g} y {hi:g}")
        return f"{float(value):g}"
    if not isinstance(value, str) or not _HHMM.match(value):
        raise ValueError(f"{key} debe ser una hora HH:MM")
    return value


def put(conn, key: str, value) -> None:
    v = validate(key, value)
    conn.execute("INSERT INTO app_settings(key, value, updated_at) VALUES (?,?,strftime('%Y-%m-%dT%H:%M:%SZ','now')) "
                 "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at", (key, v))
