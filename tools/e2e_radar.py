"""Radar en el navegador con datos reales: listas por tipo, perfil (rechazo de datos sensibles), fuentes y capturas.
Uso: python tools/e2e_radar.py BASE_URL DIR_CAPTURAS"""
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
    for name, (w, h_) in {"desktop": (1440, 900), "mobile": (390, 844)}.items():
        ctx = b.new_context(viewport={"width": w, "height": h_}, reduced_motion="reduce", **({"is_mobile": True, "has_touch": True} if name == "mobile" else {}))
        pg = ctx.new_page(); pg.set_default_timeout(20000); errs = []
        pg.on("console", lambda m: errs.append(m.text) if m.type == "error" and "status of 4" not in m.text else None)
        pg.on("pageerror", lambda e: errs.append(str(e)))
        api = lambda path, method="GET", **kw: getattr(pg.request, method.lower())(BASE + path, **kw)
        api("/api/radar/profile", "PUT", data={"groups_ok": ["B", "C1"]})
        noscroll = lambda: not pg.evaluate("document.documentElement.scrollWidth > window.innerWidth")
        shot = lambda n: pg.screenshot(path=str(OUT / f"radar-{n}-{name}.png"), full_page=True)
        pg.goto(BASE + "/radar", wait_until="networkidle"); pg.wait_for_selector(".rowitem, .empty")
        t = pg.inner_text("main").lower()
        check("plazas tic" in t and "ayudas y becas" in t and "formación" in t and "perfil" in t and "fuentes" in t, f"{name}: pestañas del Radar")
        check("c1" in t and "comprueba" in t, f"{name}: plazas con su grupo C1 y lo que debes comprobar")
        check(pg.locator("a.link[target=_blank][rel*=noopener]").count() >= 1, f"{name}: enlaces a la convocatoria con noopener")
        check(noscroll(), f"{name}: Plazas sin scroll horizontal"); shot("plazas")
        pg.get_by_role("button", name="Descartados").click(); pg.wait_for_selector("text=exige grupo")
        t = pg.inner_text("main").lower()
        check("exige grupo" in t and "descartado" in t, f"{name}: descartados con el motivo (grupo A1/A2/C2…)"); shot("descartados")
        pg.get_by_role("tab", name="Ayudas y becas").click(); pg.wait_for_selector(".rowitem, .empty")
        check(noscroll(), f"{name}: Ayudas sin scroll horizontal"); shot("ayudas")
        pg.get_by_role("button", name="Descartados").click(); pg.wait_for_selector(".rowitem, .empty")
        t = pg.inner_text("main").lower()
        check("alquiler" in t or "universit" in t or "fuera de barcelona" in t, f"{name}: ayudas descartadas con motivo"); shot("ayudas-descartadas")
        pg.get_by_role("tab", name="Formación").click(); pg.wait_for_selector(".rowitem, .empty")
        pg.get_by_role("button", name="Descartados").click(); pg.wait_for_selector(".rowitem")
        t = pg.inner_text("main").lower()
        check("ocupadas" in t and "tu perfil no trabaja" in t, f"{name}: cursos de Conforcat descartados porque son para ocupados"); shot("formacion")
        pg.get_by_role("tab", name="Perfil").click(); pg.wait_for_selector("text=Perfil por categorías")
        t = pg.inner_text("main").lower()
        check("nie" in t and "no se guarda" in t or "no se piden" in t, f"{name}: el perfil avisa de que no guarda datos personales")
        check(pg.locator("select").count() >= 5 and pg.locator("input[type=checkbox]").count() >= 10, f"{name}: perfil con categorías, sin campos libres de texto")
        check(pg.locator("input[type=text], input[type=number], textarea").count() == 0, f"{name}: ningún campo para escribir datos personales")
        check(noscroll(), f"{name}: Perfil sin scroll horizontal"); shot("perfil")
        pg.get_by_role("tab", name="Fuentes").click(); pg.wait_for_selector("text=Fuentes activas")
        t = pg.inner_text("main").lower()
        check(all(x in t for x in ("boe", "bdns", "cido", "raisc", "conforcat")) and "dogc" in t and "robots.txt" in t, f"{name}: fuentes activas y las que no hay, con el motivo")
        check("vouchers" in t, f"{name}: vouchers como revisión manual")
        check(noscroll(), f"{name}: Fuentes sin scroll horizontal"); shot("fuentes")
        check(not errs, f"{name}: sin errores de consola ({errs[:2]})")
        ctx.close()
    b.close()
print("FALLOS:", bad); sys.exit(1 if bad else 0)
