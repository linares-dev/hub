"""Capturas y comprobaciones de las vistas con Playwright (headless).
Uso: python tools/visual_check.py BASE_URL OUT_DIR [ruta ...]
Falla (exit 1) si hay errores de consola, excepciones de página, peticiones fallidas o scroll horizontal."""
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = sys.argv[1].rstrip("/")
OUT = Path(sys.argv[2]); OUT.mkdir(parents=True, exist_ok=True)
ROUTES = sys.argv[3:] or ["/", "/pdf", "/ytmp3", "/calendar", "/calisthenics", "/expenses", "/ops"]
VIEWPORTS = {"desktop": (1440, 900), "mobile": (390, 844)}
problems = []

with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/chromium", args=["--no-sandbox"])
    for vname, (w, h) in VIEWPORTS.items():
        ctx = b.new_context(viewport={"width": w, "height": h}, device_scale_factor=1, reduced_motion="reduce")
        for route in ROUTES:
            page = ctx.new_page()
            errs = []
            page.on("console", lambda m, e=errs: e.append(f"console.{m.type}: {m.text}") if m.type in ("error", "warning") else None)
            page.on("pageerror", lambda x, e=errs: e.append(f"pageerror: {x}"))
            page.on("requestfailed", lambda r, e=errs: e.append(f"requestfailed: {r.url}"))
            page.on("response", lambda r, e=errs: e.append(f"http {r.status}: {r.url}") if r.status >= 400 else None)
            page.goto(BASE + route, wait_until="networkidle")
            page.wait_for_timeout(300)
            over = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
            if over > 0:
                errs.append(f"scroll horizontal: +{over}px")
            name = (route.strip("/") or "home").replace("/", "_")
            page.screenshot(path=str(OUT / f"{name}-{vname}.png"), full_page=True)
            status = "OK" if not errs else "FALLO"
            print(f"{status:5} {vname:7} {route:14} {len(errs)} problemas")
            for e in errs:
                print("      ", e); problems.append((vname, route, e))
            page.close()
        ctx.close()
    b.close()
sys.exit(1 if problems else 0)
