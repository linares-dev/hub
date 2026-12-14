"""Ajustes (avisos, silencio, modo partido) y pestaña Tareas de /ops: cargan sin errores de consola y se pueden usar.
Uso: python tools/e2e_avisos.py BASE_URL DIR_CAPTURAS"""
import sys
from pathlib import Path
from playwright.sync_api import sync_playwright

BASE, OUT = sys.argv[1].rstrip("/"), Path(sys.argv[2]); OUT.mkdir(parents=True, exist_ok=True)
bad = 0
def check(c, m):
    global bad
    print(("OK    " if c else "FALLO ") + m); bad += not c

with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/chromium", args=["--no-sandbox"])
    for name, (w, h) in {"desktop": (1440, 900), "mobile": (390, 844)}.items():
        ctx = b.new_context(viewport={"width": w, "height": h}, reduced_motion="reduce")
        pg = ctx.new_page(); pg.set_default_timeout(15000); errs = []
        pg.on("console", lambda m: errs.append(m.text) if m.type == "error" and "status of 4" not in m.text else None)
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(BASE + "/settings", wait_until="networkidle"); pg.wait_for_timeout(900)
        t = pg.inner_text("main")
        check("ntfy conectado" in t and "23:00" in pg.content() or "07:30" in pg.content(), f"{name}: Ajustes muestra el canal y el silencio 23:00–07:30")
        check(pg.get_by_role("button", name="Enviar aviso de prueba").count() == 1, f"{name}: botón de aviso de prueba")
        pg.get_by_role("button", name="Enviar aviso de prueba").click(); pg.wait_for_selector(".toast")
        check("Aviso:" in pg.inner_text(".toast"), f"{name}: la prueba responde ({pg.inner_text('.toast')[:40]!r})")
        pg.wait_for_timeout(700)
        check("Hub: aviso de prueba" in pg.inner_text("main"), f"{name}: el aviso sale en el historial")
        check(not pg.evaluate("document.documentElement.scrollWidth > window.innerWidth"), f"{name}: Ajustes sin scroll horizontal")
        pg.screenshot(path=str(OUT / f"ajustes-{name}.png"), full_page=True)
        # Tareas
        pg.goto(BASE + "/ops", wait_until="networkidle"); pg.get_by_role("tab", name="Tareas").click(); pg.wait_for_timeout(900)
        t = pg.inner_text("main")
        check("tareas programadas" in t.lower() and "avisos_resumen" in t, f"{name}: pestaña Tareas lista las tareas")
        check(not pg.evaluate("document.documentElement.scrollWidth > window.innerWidth"), f"{name}: Tareas sin scroll horizontal")
        pg.screenshot(path=str(OUT / f"ops-tareas-{name}.png"), full_page=True)
        check(errs == [], f"{name}: sin errores de consola {errs[:2]}")
        ctx.close()
    b.close()
print("TOTAL FALLOS:", bad); sys.exit(1 if bad else 0)
