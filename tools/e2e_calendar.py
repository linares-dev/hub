"""E2E del calendario: evento CRUD por UI, alerta por webhook (token), vistas mes/semana/agenda, capturas."""
import json, sys, urllib.request
from pathlib import Path
from playwright.sync_api import sync_playwright

BASE, OUT, TOKEN = sys.argv[1].rstrip("/"), Path(sys.argv[2]), sys.argv[3]
OUT.mkdir(parents=True, exist_ok=True); bad = 0

def call(method, path, body=None, token=True):
    req = urllib.request.Request(BASE + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json", **({"Authorization": f"Bearer {TOKEN}"} if token else {})})
    try:
        with urllib.request.urlopen(req) as r: return r.status, r.read()
    except urllib.error.HTTPError as e: return e.code, e.read()

def clean():
    for a in json.loads(call("GET", "/api/calendar/alerts?limit=200")[1])["alerts"]: call("DELETE", f"/api/calendar/alerts/{a['id']}")
    import datetime
    t = datetime.date.today()
    for e in json.loads(call("GET", f"/api/calendar/events?from={t.year-1}-01-01&to={t.year+1}-12-31")[1])["events"]: call("DELETE", f"/api/calendar/events/{e['id']}")

with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/chromium", args=["--no-sandbox"])
    for name, (w, h) in {"desktop": (1440, 900), "mobile": (390, 844)}.items():
        clean()
        ctx = b.new_context(viewport={"width": w, "height": h}, reduced_motion="reduce"); pg = ctx.new_page(); errs = []
        pg.on("console", lambda m: errs.append(m.text) if m.type == "error" else None); pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(BASE + "/calendar", wait_until="networkidle")
        pg.screenshot(path=str(OUT / f"calendar-vacio-{name}.png"), full_page=True)
        pg.get_by_role("button", name="Nuevo evento").first.click()
        pg.fill("dialog input[type=text], dialog input[type=text]", "Ventana de mantenimiento")
        pg.get_by_role("button", name="Guardar").last.click()
        pg.wait_for_selector(".ev.event >> text=Ventana de mantenimiento", timeout=5000); print(f"{name}: evento creado en el calendario OK")
        # alerta por webhook (sin token -> 401, con token -> 200)
        code, _ = call("POST", "/api/webhooks/grafana", {"alerts": []}, token=False); assert code == 401, code
        a = {"status": "firing", "labels": {"alertname": "usb-backup-down", "severity": "critical"}, "annotations": {"summary": "USB de backup caído"},
             "startsAt": __import__("datetime").datetime.now(__import__("datetime").timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "fingerprint": "e2e-1"}
        code, body = call("POST", "/api/webhooks/grafana", {"alerts": [a]}); print(f"{name}: webhook con token ->", code, body.decode())
        pg.reload(wait_until="networkidle")
        try: pg.wait_for_selector("table >> text=usb-backup-down", timeout=5000)
        except Exception: pg.screenshot(path=str(OUT / "fallo.png"), full_page=True); print("body:", pg.inner_text("main")[-500:]); raise; print(f"{name}: alerta visible en el panel OK")
        pg.screenshot(path=str(OUT / f"calendar-datos-{name}-mes.png"), full_page=True)
        for label in ("Semana", "Agenda"):
            pg.get_by_role("button", name=label).click(); pg.wait_for_timeout(500)
            pg.screenshot(path=str(OUT / f"calendar-datos-{name}-{label.lower()}.png"), full_page=True)
        pg.get_by_role("button", name="Mes").click(); pg.wait_for_timeout(300)
        # edición y borrado
        pg.locator(".ev.event").first.click(); pg.fill("dialog input[type=text]", "Ventana cambiada"); pg.get_by_role("button", name="Guardar").last.click()
        pg.wait_for_selector(".ev.event >> text=Ventana cambiada", timeout=5000); print(f"{name}: edición OK")
        pg.locator(".ev.event").first.click(); pg.get_by_role("button", name="Borrar").click(); pg.get_by_role("button", name="Borrar").last.click()
        pg.wait_for_timeout(800); n = pg.locator(".ev.event").count(); print(f"{name}: tras borrar quedan {n} eventos"); bad += n != 0
        sw = pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth"); print(f"{name}: sin scroll horizontal:", sw); bad += not sw
        if errs: print("errores de consola:", errs); bad += 1
        ctx.close()
    clean(); b.close()
sys.exit(1 if bad else 0)
