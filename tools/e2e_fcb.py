"""Barça en el navegador con datos reales (TheSportsDB + RSS) y el partido simulado: pestañas, modo sin spoilers, avisos y capturas.
Uso: python tools/e2e_fcb.py BASE_URL DIR_CAPTURAS"""
import sys, time
from pathlib import Path
from playwright.sync_api import sync_playwright

BASE, OUT = sys.argv[1].rstrip("/"), Path(sys.argv[2]); OUT.mkdir(parents=True, exist_ok=True)
bad = 0
def check(c, m):
    global bad
    print(("OK    " if c else "FALLO ") + m); bad += not c

with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/chromium", args=["--no-sandbox"])
    for name, (w, h_) in {"desktop": (1440, 900), "mobile": (390, 844)}.items():
        ctx = b.new_context(viewport={"width": w, "height": h_}, reduced_motion="reduce", **({"is_mobile": True, "has_touch": True} if name == "mobile" else {}))
        pg = ctx.new_page(); pg.set_default_timeout(20000); errs = []
        pg.on("console", lambda m: errs.append(m.text) if m.type == "error" and "status of 4" not in m.text else None)
        pg.on("pageerror", lambda e: errs.append(str(e)))
        api = lambda path, method="GET", **kw: getattr(pg.request, method.lower())(BASE + path, **kw)
        api("/api/fcb/sim", "POST", data={"action": "clear"}); api("/api/settings", "PUT", data={"spoiler_free": False, "match_mode": True})
        for m in api("/api/fcb/matches?scope=all").json()["matches"]:
            api(f"/api/fcb/matches/{m['id']}/spoiler", "PUT", data={"hide": None})
        pg.goto(BASE + "/fcb", wait_until="networkidle"); pg.wait_for_selector("text=Siguiente partido")
        t = pg.inner_text("main")
        check("Real Zaragoza" in t and "Copa del Rey" in t, f"{name}: siguiente partido real (Zaragoza, Copa del Rey)")
        check("Manchester City" in t and "2 - 1" in t, f"{name}: último resultado real (Barça 2-1 City)")
        check("no disponible" in t.lower() or "pendiente de clave" in t.lower(), f"{name}: lo que falta se dice como no disponible/pendiente de clave")
        check(not pg.evaluate("document.documentElement.scrollWidth > window.innerWidth"), f"{name}: Partidos sin scroll horizontal")
        pg.screenshot(path=str(OUT / f"fcb-partidos-{name}.png"), full_page=True)
        # sin spoilers
        pg.locator("label.switch", has_text="Modo sin spoilers").click()
        pg.wait_for_timeout(1200)
        t = pg.inner_text("main").lower()
        check("resultado oculto" in t and "2 - 1" not in t, f"{name}: con sin spoilers el resultado no aparece en la página")
        pg.screenshot(path=str(OUT / f"fcb-sin-spoilers-{name}.png"), full_page=True)
        pg.get_by_role("button", name="Mostrar").first.click(); pg.wait_for_timeout(1000)
        check("2 - 1" in pg.inner_text("main"), f"{name}: «Mostrar» revela solo ese partido")
        api("/api/settings", "PUT", data={"spoiler_free": False}); pg.reload(wait_until="networkidle"); pg.wait_for_selector("text=Siguiente partido")
        # clasificación
        pg.get_by_role("tab", name="Clasificación").click(); pg.wait_for_selector(".fcb-table")
        t = pg.inner_text("main")
        check("FC Barcelona" in t and "Fuente gratuita" in t, f"{name}: clasificación con aviso de tabla parcial")
        check(not pg.evaluate("document.documentElement.scrollWidth > window.innerWidth"), f"{name}: Clasificación sin scroll horizontal")
        pg.screenshot(path=str(OUT / f"fcb-clasificacion-{name}.png"), full_page=True)
        # plantilla
        pg.get_by_role("tab", name="Plantilla").click(); pg.wait_for_timeout(900)
        check("Plantilla parcial" in pg.inner_text("main") and "no disponible" in pg.inner_text("main").lower(), f"{name}: plantilla parcial y lesionados «no disponible»")
        pg.screenshot(path=str(OUT / f"fcb-plantilla-{name}.png"), full_page=True)
        # fichajes
        pg.get_by_role("tab", name="Fichajes").click(); pg.wait_for_timeout(900)
        check(pg.locator("a[rel*=noopener][target=_blank]").count() >= 1, f"{name}: titulares de prensa con enlace seguro")
        pg.screenshot(path=str(OUT / f"fcb-fichajes-{name}.png"), full_page=True)
        # sistema + simulación
        pg.get_by_role("tab", name="Calendario y fuentes").click(); pg.wait_for_selector("text=Fuentes y qué cubre cada una")
        t = pg.inner_text("main").lower()
        check("pendiente de clave" in t and "thesportsdb" in t, f"{name}: fuentes con claves pendientes visibles")
        for btn, want in (("Crear (empieza en 55 min)", "pre:sent"), ("Empezar", "start:sent"), ("Gol del Barça", "goal:sent"), ("Final", "final:sent")):
            pg.evaluate("document.querySelectorAll('.toast').forEach((t) => t.remove())")
            pg.get_by_role("button", name=btn, exact=True).click(); pg.wait_for_selector(".toast"); txt = pg.inner_text(".toast")
            check(want in txt, f"{name}: simulación «{btn}» → {txt[:40]!r}"); pg.wait_for_timeout(600)
        pg.screenshot(path=str(OUT / f"fcb-sistema-{name}.png"), full_page=True)
        api("/api/fcb/sim", "POST", data={"action": "clear"})
        check(not pg.evaluate("document.documentElement.scrollWidth > window.innerWidth"), f"{name}: Calendario y fuentes sin scroll horizontal")
        check(errs == [], f"{name}: sin errores de consola {errs[:2]}")
        ctx.close()
    b.close()
print("TOTAL FALLOS:", bad); sys.exit(1 if bad else 0)
