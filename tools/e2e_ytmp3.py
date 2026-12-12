"""E2E de YouTube a MP3: URL inválida (error en línea), descarga real, bajada del MP3 y estado vacío."""
import os, sys
from pathlib import Path
from playwright.sync_api import sync_playwright

BASE, OUT = sys.argv[1].rstrip("/"), Path(sys.argv[2]); OUT.mkdir(parents=True, exist_ok=True)
URL = "https://www.youtube.com/watch?v=jNQXAC9IVRw"
bad = 0
with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/chromium", args=["--no-sandbox"])
    for name, (w, h) in {"desktop": (1440, 900), "mobile": (390, 844)}.items():
        ctx = b.new_context(viewport={"width": w, "height": h}, accept_downloads=True, reduced_motion="reduce")
        pg = ctx.new_page(); errs = []
        pg.on("console", lambda m: errs.append(m.text) if m.type == "error" and "status of 4" not in m.text else None)
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(BASE + "/ytmp3", wait_until="networkidle")
        # limpiar restos de ejecuciones anteriores para ver el estado vacío
        while pg.locator("button[aria-label='Quitar de la lista']").count():
            pg.locator("button[aria-label='Quitar de la lista']").first.click(); pg.wait_for_timeout(700)
        pg.screenshot(path=str(OUT / f"ytmp3-vacio-{name}.png"), full_page=True)
        pg.fill("input[type=text]", "https://evil.example/watch?v=abc"); pg.get_by_role("button", name="Añadir a la cola").click()
        pg.wait_for_selector(".err-msg >> text=dominio no permitido", timeout=5000); print(f"{name}: URL no permitida -> error en línea OK")
        pg.fill("input[type=text]", URL); pg.get_by_role("button", name="Añadir a la cola").click()
        pg.wait_for_selector("text=Listo", timeout=90000); pg.wait_for_timeout(300)
        pg.screenshot(path=str(OUT / f"ytmp3-datos-{name}.png"), full_page=True)
        with pg.expect_download() as d:
            pg.get_by_role("button", name="MP3").click()
        path = d.value.path(); head = open(path, "rb").read(3)
        print(f"{name}: descarga {d.value.suggested_filename} {os.path.getsize(path)} bytes cabecera={head!r}")
        if head != b"ID3": bad += 1
        pg.locator("button[aria-label='Quitar de la lista']").first.click(); pg.wait_for_timeout(700)
        print(f"{name}: tras quitar -> vacío:", pg.locator("text=Sin descargas").count() == 1)
        if errs: print("errores de consola:", errs); bad += 1
        ctx.close()
    b.close()
sys.exit(1 if bad else 0)
