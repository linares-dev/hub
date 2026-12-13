"""Verificación final: las 6 vistas (y el inicio) cargan sin errores de consola/red ni scroll horizontal, en 1440×900 y 390×844.
Uso: python tools/check_views.py BASE_URL   → código de salida 0 si todo está limpio."""
import sys
from playwright.sync_api import sync_playwright

BASE = sys.argv[1].rstrip("/")
VIEWS = [("/", "Homelab Hub"), ("/pdf", "PDFs"), ("/ytmp3", "YouTube a MP3"), ("/calendar", "Calendario"), ("/calisthenics", "Calistenia Pro"), ("/expenses", "Gastos"), ("/ops", "Ops Hub")]
problems = 0
with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/chromium", args=["--no-sandbox"])
    for vp, (w, h) in {"1440x900": (1440, 900), "390x844": (390, 844)}.items():
        ctx = b.new_context(viewport={"width": w, "height": h}); pg = ctx.new_page(); pg.set_default_timeout(15000)
        for path, title in VIEWS:
            errs = []
            pg.on("console", lambda m, e=errs: e.append(f"console.{m.type}: {m.text}") if m.type in ("error", "warning") else None)
            pg.on("pageerror", lambda x, e=errs: e.append(f"pageerror: {x}"))
            pg.on("requestfailed", lambda r, e=errs: e.append(f"requestfailed: {r.url}"))
            pg.on("response", lambda r, e=errs: e.append(f"http {r.status}: {r.url}") if r.status >= 400 else None)
            pg.goto(BASE + path, wait_until="networkidle"); pg.wait_for_timeout(300)
            heading = pg.locator("main h1").first.inner_text().strip() if pg.locator("main h1").count() else ""
            overflow = pg.evaluate("document.documentElement.scrollWidth > window.innerWidth")
            boxed = pg.locator(".err-box, .error-box").count()
            ok = not errs and not overflow and title.lower() in heading.lower() and not boxed
            problems += not ok
            print(f"{'OK   ' if ok else 'FALLO'} {vp} {path:<14} h1={heading!r} consola/red={len(errs)} scroll-x={overflow}" + (f"  {errs[:3]}" if errs else ""))
        ctx.close()
    b.close()
print("RESULTADO:", "todo limpio" if not problems else f"{problems} problemas")
sys.exit(1 if problems else 0)
