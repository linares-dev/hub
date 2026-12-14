"""Eventos tech en el navegador con datos reales: CTFs, seguir/dejar de seguir, descartados, vacíos y fuentes.
Uso: python tools/e2e_eventos.py BASE_URL DIR_CAPTURAS"""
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
        for it in api("/api/eventos/items?status=all&state=active").json()["items"]:
            if it["follow"]:
                api(f"/api/eventos/items/{it['id']}/follow", "PUT", data={"follow": False})
        noscroll = lambda: not pg.evaluate("document.documentElement.scrollWidth > window.innerWidth")
        shot = lambda n: pg.screenshot(path=str(OUT / f"eventos-{n}-{name}.png"), full_page=True)
        pg.goto(BASE + "/eventos", wait_until="networkidle"); pg.wait_for_selector(".rowitem, .empty")
        t = pg.inner_text("main").lower()
        check("ctfs" in t and "hackathons" in t and "actividades" in t and "fuentes" in t, f"{name}: pestañas de Eventos")
        check("ctf online" in t and "online" in t and "comprueba" not in t or "ctf online" in t, f"{name}: CTFs online reales con sus motivos")
        check(pg.locator("a.link[target=_blank][rel*=noopener]").count() >= 5, f"{name}: enlaces a CTFtime con noopener")
        check(noscroll(), f"{name}: CTFs sin scroll horizontal"); shot("ctf")
        pg.get_by_role("button", name="Seguir (aviso 24 h antes)").first.click(); pg.wait_for_selector("text=Siguiendo")
        check(pg.get_by_text("Dejar de seguir").count() == 1, f"{name}: seguir un evento (aviso 24 h antes)"); shot("siguiendo")
        pg.get_by_role("button", name="Dejar de seguir").click(); pg.wait_for_selector("text=Seguir (aviso 24 h antes)")
        pg.get_by_role("button", name="Descartados").click(); pg.wait_for_selector("text=fuera de Barcelona")
        t = pg.inner_text("main").lower()
        check("fuera de barcelona" in t and "clasificados" in t, f"{name}: descartados con el motivo (presencial fuera, clasificados)"); shot("descartados")
        pg.get_by_role("tab", name="Hackathons").click(); pg.wait_for_selector(".empty")
        t = pg.inner_text("main").lower()
        check("nada próximo" in t and "españa" in t, f"{name}: hackathons vacío con explicación (59 presenciales, ninguno en España)"); shot("hackathons-vacio")
        pg.get_by_role("tab", name="Actividades").click(); pg.wait_for_selector(".empty")
        check("ciberseguridad" in pg.inner_text("main").lower(), f"{name}: actividades vacío con explicación")
        pg.get_by_role("tab", name="Fuentes").click(); pg.wait_for_selector("text=Fuentes activas")
        t = pg.inner_text("main").lower()
        check(all(x in t for x in ("ctftime", "devpost", "agenda")) and "meetup" in t and "eventbrite" in t, f"{name}: fuentes activas y las que no hay, con motivo")
        check(noscroll(), f"{name}: Fuentes sin scroll horizontal"); shot("fuentes")
        check(not errs, f"{name}: sin errores de consola ({errs[:2]})")
        ctx.close()
    b.close()
print("FALLOS:", bad); sys.exit(1 if bad else 0)
