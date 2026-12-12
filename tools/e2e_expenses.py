"""E2E de Gastos: UI real (movimientos, suscripción con calendario, categorías), gráficas y capturas en escritorio y móvil."""
import datetime, json, sys, urllib.request
from pathlib import Path
from playwright.sync_api import sync_playwright

BASE, OUT = sys.argv[1].rstrip("/"), Path(sys.argv[2]); OUT.mkdir(parents=True, exist_ok=True); bad = 0
DEFAULT = {"Nómina", "Otros ingresos", "Vivienda", "Suministros", "Seguros", "Suscripciones", "Alimentación", "Transporte", "Ocio", "Salud", "Compras", "Otros gastos"}

def call(method, path, body=None):
    req = urllib.request.Request(BASE + path, method=method, data=json.dumps(body).encode() if body is not None else None, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req) as r: return json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e: return {"error": e.code}

def clean():
    for t in call("GET", "/api/expenses/transactions?limit=1000")["transactions"]: call("DELETE", f"/api/expenses/transactions/{t['id']}")
    for s in call("GET", "/api/expenses/subscriptions")["subscriptions"]: call("DELETE", f"/api/expenses/subscriptions/{s['id']}")
    for c in call("GET", "/api/expenses/categories")["categories"]:
        if c["name"] not in DEFAULT: call("DELETE", f"/api/expenses/categories/{c['id']}")

def ok(cond, msg):
    global bad
    print(("OK   " if cond else "FALLO ") + msg); bad += (not cond)

def seed():
    cats = {c["name"]: c["id"] for c in call("GET", "/api/expenses/categories")["categories"]}
    t = datetime.date.today().replace(day=1)
    for back in range(0, 4):
        y, m = divmod(t.year * 12 + t.month - 1 - back, 12); d = lambda day: f"{y}-{m + 1:02d}-{day:02d}"
        for kind, cat, cents, day in [("income", "Nómina", 210000, 1), ("expense", "Vivienda", 80000, 2), ("expense", "Alimentación", 28000 + back * 3500, 9), ("expense", "Ocio", 9000 + back * 1500, 14), ("expense", "Transporte", 4500, 17), ("expense", "Salud", 3000 if back else 7000, 20)]:
            call("POST", "/api/expenses/transactions", {"date": d(day), "amount_cents": cents, "kind": kind, "category_id": cats[cat], "description": cat})
    due = (datetime.date.today() + datetime.timedelta(days=4)).isoformat()
    call("POST", "/api/expenses/subscriptions", {"name": "Netflix", "amount_cents": 1299, "category_id": cats["Suscripciones"], "period": "month", "next_due": due, "in_calendar": True})
    call("POST", "/api/expenses/subscriptions", {"name": "Seguro del coche", "amount_cents": 48000, "category_id": cats["Seguros"], "period": "year", "next_due": (datetime.date.today() + datetime.timedelta(days=120)).isoformat()})

with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/chromium", args=["--no-sandbox"])
    for name, (w, h) in {"desktop": (1440, 900), "mobile": (390, 844)}.items():
        clean()
        ctx = b.new_context(viewport={"width": w, "height": h}, reduced_motion="reduce"); pg = ctx.new_page(); errs = []
        pg.on("console", lambda m: errs.append(m.text) if m.type == "error" else None); pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(BASE + "/expenses", wait_until="networkidle")
        pg.wait_for_selector("text=Sin movimientos este mes"); pg.screenshot(path=str(OUT / f"expenses-vacio-{name}.png"), full_page=True); ok(True, f"{name}: estado vacío con acción")
        # alta por UI con coma decimal y validación
        pg.get_by_role("button", name="Nuevo movimiento").first.click()
        pg.fill("dialog input[inputmode=decimal]", "12,5x"); pg.get_by_role("button", name="Guardar").last.click(); pg.wait_for_selector("text=Importe no válido"); ok(True, f"{name}: importe inválido rechazado")
        pg.fill("dialog input[inputmode=decimal]", "12,50"); pg.fill("dialog input[maxlength='200']", "Cena"); pg.get_by_role("button", name="Guardar").last.click(); pg.wait_for_timeout(900)
        got = call("GET", "/api/expenses/transactions")["transactions"]; ok(len(got) == 1 and got[0]["amount_cents"] == 1250, f"{name}: 12,50 € guardado como {got[0]['amount_cents'] if got else None} céntimos")
        pg.get_by_role("tab", name="Movimientos").click(); pg.wait_for_selector("text=Cena"); ok(pg.locator("td", has_text="12,50").count() == 1, f"{name}: movimiento listado con formato €")
        pg.get_by_role("button", name="Editar Cena").click(); pg.fill("dialog input[inputmode=decimal]", "20"); pg.get_by_role("button", name="Guardar").last.click(); pg.wait_for_timeout(900)
        ok(call("GET", "/api/expenses/transactions")["transactions"][0]["amount_cents"] == 2000, f"{name}: edición a 20,00 € OK")
        pg.get_by_role("button", name="Editar Cena").click(); pg.get_by_role("button", name="Borrar").click(); pg.get_by_role("button", name="Borrar").last.click(); pg.wait_for_timeout(900)
        ok(call("GET", "/api/expenses/transactions")["transactions"] == [], f"{name}: borrado con confirmación")
        # categorías
        pg.get_by_role("tab", name="Categorías").click(); pg.fill("input[maxlength='40']", "Mascotas"); pg.get_by_role("button", name="Añadir").click(); pg.wait_for_selector("td:has-text('Mascotas')"); ok(True, f"{name}: categoría creada")
        pg.get_by_role("button", name="Borrar Mascotas").click(); pg.get_by_role("button", name="Borrar").last.click(); pg.wait_for_timeout(900); ok(pg.locator("td:has-text('Mascotas')").count() == 0, f"{name}: categoría borrada")
        # datos de ejemplo
        clean(); seed(); pg.reload(wait_until="networkidle"); pg.wait_for_selector("svg.chart"); pg.wait_for_selector("text=Netflix")
        ok(pg.locator("svg.chart").count() >= 2, f"{name}: gráficas del resumen ({pg.locator('svg.chart').count()} SVG)"); ok(pg.locator("text=En 4 d").count() == 1, f"{name}: alerta de renovación en 4 días")
        pg.screenshot(path=str(OUT / f"expenses-datos-{name}-resumen.png"), full_page=True)
        pg.get_by_role("tab", name="Movimientos").click(); pg.wait_for_selector("td"); pg.screenshot(path=str(OUT / f"expenses-datos-{name}-movimientos.png"), full_page=True)
        pg.get_by_role("tab", name="Suscripciones").click(); pg.wait_for_selector("text=Seguro del coche"); pg.screenshot(path=str(OUT / f"expenses-datos-{name}-suscripciones.png"), full_page=True)
        ev = call("GET", f"/api/calendar/events?from={datetime.date.today().isoformat()}&to={(datetime.date.today() + datetime.timedelta(days=100)).isoformat()}")["events"]
        ok(any(e["kind"] == "subscription" and "Netflix" in e["title"] for e in ev), f"{name}: renovación de Netflix visible en el calendario")
        ok(pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), f"{name}: sin scroll horizontal"); ok(not errs, f"{name}: sin errores de consola {errs or ''}")
        ctx.close()
    clean(); b.close()
sys.exit(1 if bad else 0)
