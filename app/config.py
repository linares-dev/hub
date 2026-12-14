"""Configuración del Hub: todo sale del entorno (.env), nada hardcodeado."""
from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path


def _csv(value: str) -> tuple[str, ...]:
    return tuple(x.strip() for x in value.split(",") if x.strip())


def _int(name: str, default: int, lo: int, hi: int) -> int:
    try:
        v = int(os.environ.get(name, default))
    except ValueError:
        v = default
    return max(lo, min(hi, v))


def _sources(value: str) -> dict[str, Path]:
    """LOG_SOURCES="nombre=/ruta/fichero.log;otro=/ruta/otro.log" (rutas concretas, nunca un directorio entero)."""
    out: dict[str, Path] = {}
    for part in value.split(";"):
        if "=" in part:
            name, path = part.split("=", 1)
            name = name.strip()
            if name and path.strip():
                out[name] = Path(path.strip())
    return out


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    tmp_dir: Path
    tz: str
    max_upload_mb: int
    full_ips: tuple[str, ...]          # acceso total (Caddy y pruebas)
    webhook_ips: tuple[str, ...]       # solo POST /api/webhooks/grafana (Grafana)
    webhook_token: str
    log_token: str
    smtp_host: str
    smtp_port: int
    smtp_user: str
    smtp_password: str
    smtp_from: str
    smtp_to: tuple[str, ...]
    smtp_starttls: bool
    yt_ttl_minutes: int
    yt_concurrency: int
    yt_timeout_minutes: int
    yt_tools_dir: Path
    log_sources: dict[str, Path]
    log_max_scan_mb: int
    sql_max_mb: int
    bg_ttl_minutes: int
    bg_max_mpixels: int
    bg_concurrency: int
    bg_models_dir: Path
    bg_auto_download: bool
    ntfy_url: str = ""
    ntfy_token: str = ""
    drop_host: str = "drop.lab.home.arpa"
    drop_url: str = "https://drop.lab.home.arpa"
    inbox_max_mb: int = 100
    inbox_quota_mb: int = 2048
    inbox_ttl_days: int = 7
    inbox_max_items: int = 200
    inbox_max_devices: int = 5
    football_data_token: str = ""
    api_football_key: str = ""
    meteofrance_api_key: str = ""

    @property
    def sql_max_bytes(self) -> int:
        return min(self.sql_max_mb, self.max_upload_mb) * 1024 * 1024

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    @property
    def inbox_dir(self) -> Path:
        return self.data_dir / "inbox"

    @property
    def inbox_max_bytes(self) -> int:
        return self.inbox_max_mb * 1024 * 1024

    @property
    def db_path(self) -> Path:
        return self.data_dir / "hub.db"


@lru_cache
def get_settings() -> Settings:
    e = os.environ.get
    data_dir = Path(e("DATA_DIR", "/data"))
    return Settings(
        data_dir=data_dir,
        tmp_dir=Path(e("TMP_DIR", "/tmp/hub")),
        tz=e("TZ", "Europe/Madrid"),
        max_upload_mb=_int("MAX_UPLOAD_MB", 50, 1, 1024),
        full_ips=_csv(e("ALLOW_FULL_IPS", "192.168.1.104,192.168.1.200")),
        webhook_ips=_csv(e("ALLOW_WEBHOOK_IPS", "192.168.1.105")),
        webhook_token=e("WEBHOOK_TOKEN", ""),
        log_token=e("LOG_TOKEN", ""),
        smtp_host=e("SMTP_HOST", ""),
        smtp_port=_int("SMTP_PORT", 587, 1, 65535),
        smtp_user=e("SMTP_USER", ""),
        smtp_password=e("SMTP_PASSWORD", ""),
        smtp_from=e("SMTP_FROM", ""),
        smtp_to=_csv(e("SMTP_TO", "")),
        smtp_starttls=e("SMTP_STARTTLS", "1") != "0",
        yt_ttl_minutes=_int("YT_TTL_MINUTES", 60, 1, 7 * 24 * 60),
        yt_concurrency=_int("YT_CONCURRENCY", 1, 1, 2),
        yt_timeout_minutes=_int("YT_TIMEOUT_MINUTES", 15, 1, 120),
        yt_tools_dir=Path(e("YT_TOOLS_DIR", str(data_dir / "tools"))),
        log_sources=_sources(e("LOG_SOURCES", "")),
        log_max_scan_mb=_int("LOG_MAX_SCAN_MB", 16, 1, 512),
        sql_max_mb=_int("SQL_MAX_MB", 10, 1, 100),
        bg_ttl_minutes=_int("BG_TTL_MINUTES", 30, 1, 24 * 60),
        bg_max_mpixels=_int("BG_MAX_MPIXELS", 16, 1, 64),
        bg_concurrency=_int("BG_CONCURRENCY", 1, 1, 2),
        bg_models_dir=Path(e("BG_MODELS_DIR", str(data_dir / "models"))),
        bg_auto_download=e("BG_AUTO_DOWNLOAD", "1") != "0",
        ntfy_url=e("NTFY_URL", "").rstrip("/"),
        ntfy_token=e("NTFY_TOKEN", ""),
        drop_host=e("DROP_HOST", "drop.lab.home.arpa").strip().lower(),
        drop_url=e("DROP_URL", "https://drop.lab.home.arpa").rstrip("/"),
        inbox_max_mb=_int("INBOX_MAX_MB", 100, 1, 1024),
        inbox_quota_mb=_int("INBOX_QUOTA_MB", 2048, 10, 20480),
        inbox_ttl_days=_int("INBOX_TTL_DAYS", 7, 1, 30),
        inbox_max_items=_int("INBOX_MAX_ITEMS", 200, 5, 5000),
        inbox_max_devices=_int("INBOX_MAX_DEVICES", 5, 1, 20),
        football_data_token=e("FOOTBALL_DATA_TOKEN", "").strip(),
        api_football_key=e("API_FOOTBALL_KEY", "").strip(),
        meteofrance_api_key=e("METEOFRANCE_API_KEY", "").strip(),
    )
