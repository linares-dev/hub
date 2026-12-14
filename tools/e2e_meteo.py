"""Meteo en el navegador con datos reales: pestañas, diario (alta, edición, CSV y borrado), umbrales y capturas.
Uso: python tools/e2e_meteo.py BASE_URL DIR_CAPTURAS"""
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
        ctx = b.new_context(viewport={"width": w, "height": h_}, reduced_motion="reduce", accept_downloads=True, **({"is_mobile": True, "has_touch": True} if name == "mobile" else {}))
        pg = ctx.new_page(); pg.set_default_timeout(20000); errs = []
        pg.on("console", lambda m: errs.append(m.text) if m.type == "error" and "status of 4" not in m.text else None)
        pg.on("pageerror", lambda e: errs.append(str(e)))
        api = lambda path, method="GET", **kw: getattr(pg.request, method.lower())(BASE + path, **kw)
        for d in api("/api/meteo/diary").json()["days"]:
            api(f"/api/meteo/diary/{d['id']}", "DELETE")
        api("/api/settings", "PUT", data={"powder_cm": 20, "rain_alert": True})
        noscroll = lambda: not pg.evaluate("document.documentElement.scrollWidth > window.innerWidth")
        shot = lambda n: pg.screenshot(path=str(OUT / f"meteo-{n}-{name}.png"), full_page=True)
        pg.goto(BASE + "/meteo", wait_until="networkidle"); pg.wait_for_selector("text=Lluvia en Barcelona hoy")
        t = pg.inner_text("main")
        check("mm" in t and "Prob. máxima" in t.lower() or "prob. máxima" in t.lower(), f"{name}: resumen con la lluvia de hoy en Barcelona (datos reales)")
        check("powder previsto" in t.lower() and "20" in t, f"{name}: resumen con powder y el umbral de 20 cm")
        check("aludes" in t.lower() and "carreteras" in t.lower(), f"{name}: resumen con aludes y carreteras")
        check(noscroll(), f"{name}: Resumen sin scroll horizontal"); shot("resumen")
        # nieve
        pg.get_by_role("tab", name="Nieve").click(); pg.wait_for_selector("text=Nieve nueva prevista")
        t = pg.inner_text("main")
        names = ["Baqueira Beret", "La Molina", "Masella", "Boí Taüll", "Port Ainé", "Espot", "Grandvalira", "Pal Arinsal", "Chamonix", "Val Thorens", "St. Anton", "Zermatt", "Cervinia"]
        check(all(n.lower() in t.lower() for n in names), f"{name}: las 13 estaciones en Nieve")
        check(t.lower().count("alerta powder") == 4, f"{name}: alerta de powder solo en 4 estaciones")
        check("no disponible" in t.lower() and "captcha" in t.lower(), f"{name}: estado de pistas «no disponible» con el motivo")
        pg.get_by_role("button", name="Ver 7 días").nth(1).click(); pg.wait_for_selector("svg.chart")
        check(pg.locator("svg.chart rect").count() >= 8, f"{name}: gráfica de 8 días de nieve")
        check(noscroll(), f"{name}: Nieve sin scroll horizontal"); shot("nieve")
        # aludes
        pg.get_by_role("tab", name="Aludes").click(); pg.wait_for_selector("text=Peligro de aludes por estación")
        t = pg.inner_text("main")
        check(all(n.lower() in t.lower() for n in names), f"{name}: las 13 estaciones en Aludes")
        check("notable" in t.lower() or "limitado" in t.lower() or "débil" in t.lower(), f"{name}: niveles de peligro de boletines reales")
        check(pg.locator("a[rel*=noopener][target=_blank]").count() >= 5, f"{name}: enlaces a los boletines oficiales")
        check(noscroll(), f"{name}: Aludes sin scroll horizontal"); shot("aludes")
        # carreteras
        pg.get_by_role("tab", name="Carreteras").click(); pg.wait_for_selector("text=Carreteras al Pirineo")
        t = pg.inner_text("main")
        check(all(r in t for r in ("C-16", "C-17", "N-260", "N-145", "C-14", "N-152", "N-230", "C-28", "C-13", "L-500")), f"{name}: las 10 carreteras vigiladas")
        check("andorra" in t.lower() and "no disponible" in t.lower(), f"{name}: Andorra «no disponible»")
        n_all = pg.locator(".incident").count(); pg.locator("label.switch", has_text="Solo cortes y cadenas").click(); pg.wait_for_timeout(300)
        n_cut = pg.locator(".incident").count()
        check(0 < n_cut < n_all, f"{name}: el filtro «solo cortes» reduce {n_all} → {n_cut} incidencias")
        check(noscroll(), f"{name}: Carreteras sin scroll horizontal"); shot("carreteras")
        # diario vacío
        pg.get_by_role("tab", name="Diario").click(); pg.wait_for_selector("text=Aún no hay días en esta temporada")
        check("sin días registrados" in pg.inner_text("main").lower(), f"{name}: diario vacío con texto útil")
        shot("diario-vacio")
        # alta, edición, CSV, borrado
        pg.fill("input[list=est-list]", "La Molina"); pg.select_option("select >> nth=0", "polvo"); pg.fill("input[inputmode=decimal]", "45,50")
        pg.fill("textarea", "Primer día de la temporada"); pg.get_by_role("button", name="Añadir día").click(); pg.wait_for_selector(".rowitem:has-text('La Molina')")
        t = pg.inner_text("main")
        check("la molina" in t.lower() and "45,50" in t and "primer día de la temporada" in t.lower(), f"{name}: día añadido con importe 45,50 €")
        pg.get_by_role("button", name="Editar").first.click(); pg.fill("input[inputmode=decimal]", "52,00"); pg.get_by_role("button", name="Guardar cambios").click(); pg.wait_for_timeout(900)
        check("52,00" in pg.inner_text("main"), f"{name}: edición del importe a 52,00 €")
        with pg.expect_download() as dl: pg.get_by_role("button", name="Descargar CSV").click()
        csv = Path(dl.value.path()).read_text()
        check(csv.startswith("dia,estacion,condiciones,valoracion,gasto_eur,notas") and "La Molina" in csv and "52.00" in csv, f"{name}: CSV descargado con las columnas y el gasto")
        for d, st, cond, cents in (("2026-12-13", "Masella", "dura", 3800), ("2026-12-06", "Grandvalira", "primavera", 6200)):
            api("/api/meteo/diary", "POST", data={"day": d, "station_name": st, "conditions": cond, "rating": 4, "spend_cents": cents})
        pg.reload(wait_until="networkidle"); pg.get_by_role("tab", name="Diario").click(); pg.wait_for_selector("text=Temporada"); pg.wait_for_timeout(500)
        check("3" in pg.inner_text(".stat-v >> nth=0"), f"{name}: resumen de temporada con 3 días")
        check(noscroll(), f"{name}: Diario sin scroll horizontal"); shot("diario")
        pg.get_by_role("button", name="Borrar").first.click(); pg.locator("dialog[open] button", has_text="Borrar").click(); pg.wait_for_timeout(900)
        check(len(api("/api/meteo/diary").json()["days"]) == 2, f"{name}: borrado con confirmación")
        # ajustes
        pg.get_by_role("tab", name="Ajustes").click(); pg.wait_for_selector("text=Alerta de powder por estación")
        pg.fill("input[step='0.5']", "25"); pg.get_by_role("button", name="Guardar umbrales").click(); pg.wait_for_timeout(900)
        check(api("/api/settings").json()["settings"]["powder_cm"] == 25.0, f"{name}: umbral de powder guardado en 25 cm")
        api("/api/settings", "PUT", data={"powder_cm": 20})
        t = pg.inner_text("main").lower()
        check("open-meteo" in t and "servei català de trànsit" in t and "boletines de aludes" in t, f"{name}: fuentes con qué cubren")
        check(noscroll(), f"{name}: Ajustes sin scroll horizontal"); shot("ajustes")
        check(errs == [], f"{name}: sin errores de consola {errs[:2]}")
        for d in api("/api/meteo/diary").json()["days"]:
            api(f"/api/meteo/diary/{d['id']}", "DELETE")
        ctx.close()
    b.close()
print("TOTAL FALLOS:", bad); sys.exit(1 if bad else 0)
