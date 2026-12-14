"""Alta de las tareas programadas de cada módulo (un solo sitio; cada módulo expone `register_jobs()` si tiene tareas)."""
from __future__ import annotations

import importlib

MODULES = ("push", "inbox_svc", "fcb", "meteo", "radar", "eventos")


def register_all() -> None:
    for name in MODULES:
        try:
            mod = importlib.import_module(f"{__package__}.{name}")
        except ModuleNotFoundError as exc:
            if exc.name == f"{__package__}.{name}":
                continue
            raise
        reg = getattr(mod, "register_jobs", None)
        if reg:
            reg()
