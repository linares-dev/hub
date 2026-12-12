"""E2E de Calistenia Pro: evaluación, mapa, rutina, registro, progreso (UI real en escritorio y móvil) y capturas."""
import json, sys, urllib.request
from pathlib import Path
from playwright.sync_api import sync_playwright

BASE, OUT = sys.argv[1].rstrip("/"), Path(sys.argv[2]); OUT.mkdir(parents=True, exist_ok=True); bad = 0

def call(method, path, body=None):
    req = urllib.request.Request(BASE + path, method=method, data=json.dumps(body).encode() if body is not None else None, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req) as r: return json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e: return {"error": e.code}

def clean():
    for s in call("GET", "/api/calisthenics/sessions?limit=200")["sessions"]: call("DELETE", f"/api/calisthenics/sessions/{s['id']}")

def ok(cond, msg):
    global bad
    print(("OK   " if cond else "FALLO ") + msg); bad += (not cond)

with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/chromium", args=["--no-sandbox"])
    for name, (w, h) in {"desktop": (1440, 900), "mobile": (390, 844)}.items():
        clean()
        ctx = b.new_context(viewport={"width": w, "height": h}, reduced_motion="reduce"); pg = ctx.new_page(); errs = []
        pg.on("console", lambda m: errs.append(m.text) if m.type == "error" else None); pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(BASE + "/calisthenics", wait_until="networkidle")
        pg.wait_for_selector("text=Aún sin evaluación"); pg.screenshot(path=str(OUT / f"calisthenics-vacio-{name}.png"), full_page=True)
        ok(True, f"{name}: mapa vacío con acción de evaluación")
        # Evaluación por la UI
        pg.get_by_role("tab", name="Evaluación").click(); pg.wait_for_selector("text=Peso corporal")
        pg.get_by_role("button", name="Guardar evaluación").click(); pg.wait_for_selector("text=Introduce al menos una marca"); ok(True, f"{name}: evaluación vacía rechazada")
        rows = {"Flexiones en pared": "20", "Flexiones inclinadas": "16", "Flexiones": "9", "Remo invertido": "15", "Dominadas negativas": "6", "Plancha": "75", "Front lever tuck": "10"}
        for label, v in rows.items():
            pg.locator("div.row.between", has=pg.locator(f"strong:text-is('{label}')")).locator("input").first.fill(v)
        pg.get_by_role("button", name="Guardar evaluación").click(); pg.wait_for_selector("text=Nivel actual: Flexiones inclinadas")
        ok(True, f"{name}: mapa tras evaluar -> empuje en 'Flexiones inclinadas'")
        pg.screenshot(path=str(OUT / f"calisthenics-datos-{name}-mapa.png"), full_page=True)
        # Rutina
        pg.get_by_role("tab", name="Rutina").click(); pg.wait_for_selector("text=Descanso activo") if __import__("datetime").date.today().isoweekday() > 5 else None
        pg.get_by_role("button", name="L", exact=True).click(); pg.wait_for_selector("text=Trabajo principal")
        ok(pg.locator("text=Flexiones").count() > 0, f"{name}: rutina del día generada")
        pg.get_by_role("button", name="Por foco").click(); pg.get_by_role("button", name="Tracción").click(); pg.wait_for_selector("text=Dominadas")
        pg.screenshot(path=str(OUT / f"calisthenics-datos-{name}-rutina.png"), full_page=True)
        pg.get_by_role("button", name="Usar en el registro").click(); pg.wait_for_selector("text=Guardar sesión")
        pg.get_by_role("button", name="Guardar sesión").click(); pg.wait_for_selector("text=Hay series sin", timeout=3000); ok(True, f"{name}: series de objetivo sin resultado rechazadas")
        for inp in pg.locator("input[aria-label*='serie']").all():
            if inp.input_value() == "": inp.fill("4")
        pg.get_by_role("button", name="Guardar sesión").click(); pg.wait_for_timeout(1000)
        sess = call("GET", "/api/calisthenics/sessions?kind=workout")["sessions"]; ok(len(sess) == 1 and len(sess[0]["sets"]) >= 3, f"{name}: rutina volcada al registro y guardada ({len(sess[0]['sets']) if sess else 0} series)")
        # Registro manual
        pg.get_by_role("tab", name="Registro").click(); pg.wait_for_selector("text=Historial")
        pg.locator("label:has-text('Reps / segundos') >> xpath=following-sibling::input").fill("14"); pg.get_by_role("button", name="Añadir serie").click()
        pg.get_by_role("button", name="Guardar sesión").click(); pg.wait_for_timeout(1000)
        ok(len(call("GET", "/api/calisthenics/sessions?kind=workout")["sessions"]) == 2, f"{name}: sesión manual guardada")
        pg.screenshot(path=str(OUT / f"calisthenics-datos-{name}-registro.png"), full_page=True)
        # Progreso
        pg.get_by_role("tab", name="Progreso").click(); pg.wait_for_selector("svg.chart", timeout=5000)
        ok(pg.locator("svg.chart").count() >= 1, f"{name}: gráfica de progreso renderizada")
        pg.screenshot(path=str(OUT / f"calisthenics-datos-{name}-progreso.png"), full_page=True)
        ok(pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), f"{name}: sin scroll horizontal")
        ok(not errs, f"{name}: sin errores de consola {errs or ''}")
        ctx.close()
    clean(); b.close()
sys.exit(1 if bad else 0)
