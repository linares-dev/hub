"""Comprueba en el navegador la biblioteca de snippets de Ops Hub: se listan, se filtran por etiqueta y texto, se renderizan los
bloques de código con su botón de copiar, y no hay errores de consola. Uso: python tools/e2e_ops_snippets.py BASE_URL DIR_CAPTURAS"""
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
        pg.goto(BASE + "/ops", wait_until="networkidle")
        pg.wait_for_timeout(1200)
        txt = pg.inner_text("main")
        check("Identificar el sistema" in txt and "nmap" in txt.lower(), f"{name}: se listan los snippets cargados")
        pg.screenshot(path=str(OUT / f"ops-snippets-{name}.png"), full_page=True)
        check(not pg.evaluate("document.documentElement.scrollWidth > window.innerWidth"), f"{name}: sin scroll horizontal")
        # filtro por etiqueta nmap
        pg.get_by_role("button", name="nmap").first.click(); pg.wait_for_timeout(600)
        t = pg.inner_text("main")
        check("nmap: descubrir equipos vivos" in t and "Docker: contenedores" not in t, f"{name}: filtro por etiqueta «nmap»")
        pg.get_by_role("button", name="nmap").first.click(); pg.wait_for_timeout(300)
        # búsqueda de texto
        box = pg.get_by_placeholder("Buscar").first
        box.fill("journalctl"); pg.wait_for_timeout(700)
        t = pg.inner_text("main")
        check("Logs: errores recientes" in t and "nmap: descubrir" not in t, f"{name}: búsqueda de texto «journalctl»")
        # abrir uno y ver bloques con copiar
        pg.get_by_text("Logs: errores recientes del sistema con journalctl").first.click(); pg.wait_for_selector(".codeblock")
        check(pg.locator(".codeblock").count() >= 1 and pg.locator(".code-copy").count() >= 1, f"{name}: bloque de código con botón de copiar")
        pg.locator(".code-copy").first.click(); pg.wait_for_selector(".toast")   # en http no hay navigator.clipboard: la app usa execCommand y avisa con un toast
        check("opiado" in pg.inner_text(".toast").lower(), f"{name}: «copiar» confirma con un aviso ({pg.inner_text('.toast')[:40]!r})")
        pg.screenshot(path=str(OUT / f"ops-snippet-detalle-{name}.png"), full_page=True)
        check(errs == [], f"{name}: sin errores de consola {errs[:2]}")
        ctx.close()
    b.close()
print("TOTAL FALLOS:", bad); sys.exit(1 if bad else 0)
