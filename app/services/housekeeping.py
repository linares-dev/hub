"""Tareas periódicas y arranque/parada de workers; cada módulo se engancha si existe."""
from __future__ import annotations

import importlib
import logging

log = logging.getLogger("hub.housekeeping")


def _optional(name: str):
    try:
        return importlib.import_module(f"{__package__}.{name}")
    except ModuleNotFoundError as exc:
        if exc.name == f"{__package__}.{name}":
            return None
        raise


def start_workers() -> None:
    mod = _optional("ytqueue")
    if mod:
        mod.start()


def stop_workers() -> None:
    mod = _optional("ytqueue")
    if mod:
        mod.stop()


def run_once() -> None:
    yt = _optional("ytqueue")
    if yt:
        try:
            yt.cleanup_expired()
        except Exception:
            log.exception("limpieza de ytmp3")
    ex = _optional("expenses_svc")
    if ex:
        try:
            ex.apply_due_subscriptions()
        except Exception:
            log.exception("suscripciones vencidas")
