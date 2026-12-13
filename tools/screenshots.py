"""Capturas finales para docs/screenshots/: cada vista a 1440×900 y 390×844, en estado vacío y con datos de ejemplo.
Uso: python tools/screenshots.py BASE_URL DIR_SALIDA LOG_TOKEN   (limpia y siembra datos de ejemplo vía API; al final vuelve a limpiar)"""
import datetime as dt, json, sys, tempfile, time, urllib.request
from pathlib import Path
from playwright.sync_api import sync_playwright

BASE, OUT, LOG_TOKEN = sys.argv[1].rstrip("/"), Path(sys.argv[2]), sys.argv[3]
OUT.mkdir(parents=True, exist_ok=True)
import os
if os.environ.get("HUB_SCREENSHOTS_WIPE") != "1":
    sys.exit("Este script BORRA los datos de todos los módulos (eventos, gastos, sesiones, snippets, scripts SQL) para sembrar los de ejemplo.\n"
             "Úsalo solo contra una instancia de pruebas y con HUB_SCREENSHOTS_WIPE=1.")
TODAY = dt.date.today()
DEFAULT_CATS = {"Nómina", "Otros ingresos", "Vivienda", "Suministros", "Seguros", "Suscripciones", "Alimentación", "Transporte", "Ocio", "Salud", "Compras", "Otros gastos"}

def call(method, path, body=None, hdr=None):
    req = urllib.request.Request(BASE + path, method=method, data=json.dumps(body).encode() if body is not None else None, headers={"Content-Type": "application/json", **(hdr or {})})
    try:
        with urllib.request.urlopen(req) as r: return json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e: return {"error": e.code}

def pdf(pages):
    objs, kids = [b"<</Type/Catalog/Pages 2 0 R>>", f"<</Type/Pages/Kids[{' '.join(f'{3 + i} 0 R' for i in range(pages))}]/Count {pages}>>".encode()], None
    objs += [b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 200]>>"] * pages
    out, offs = b"%PDF-1.4\n", []
    for n, o in enumerate(objs, 1): offs.append(len(out)); out += b"%d 0 obj\n" % n + o + b"\nendobj\n"
    x = len(out); out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + b"".join(b"%010d 00000 n \n" % o for o in offs)
    return out + b"trailer\n<</Size %d/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, x)

def clean():
    for j in call("GET", "/api/ytmp3/jobs")["jobs"]: call("DELETE", f"/api/ytmp3/jobs/{j['id']}")
    for a in call("GET", "/api/calendar/alerts?limit=200")["alerts"]: call("DELETE", f"/api/calendar/alerts/{a['id']}")
    for e in call("GET", f"/api/calendar/events?from={TODAY.year - 1}-01-01&to={TODAY.year + 1}-12-31")["events"]:
        if e["editable"]: call("DELETE", f"/api/calendar/events/{e['id']}")
    for s in call("GET", "/api/calisthenics/sessions?limit=200")["sessions"]: call("DELETE", f"/api/calisthenics/sessions/{s['id']}")
    for t in call("GET", "/api/expenses/transactions?limit=1000")["transactions"]: call("DELETE", f"/api/expenses/transactions/{t['id']}")
    for s in call("GET", "/api/expenses/subscriptions")["subscriptions"]: call("DELETE", f"/api/expenses/subscriptions/{s['id']}")
    for c in call("GET", "/api/expenses/categories")["categories"]:
        if c["name"] not in DEFAULT_CATS: call("DELETE", f"/api/expenses/categories/{c['id']}")
    for s in call("GET", "/api/ops/snippets?limit=500")["snippets"]: call("DELETE", f"/api/ops/snippets/{s['id']}")
    for s in call("GET", "/api/sqlviz/scripts")["scripts"]: call("DELETE", f"/api/sqlviz/scripts/{s['id']}")

def seed():
    d = lambda n: (TODAY + dt.timedelta(days=n)).isoformat()
    for title, kind, start, end, notes in [("Ventana: actualizar el host Proxmox", "maintenance", d(2) + "T02:00", d(2) + "T04:00", "dist-upgrade y reinicio"), ("Revisión de backups", "event", d(5) + "T10:00", None, "Comprobar el último vzdump"),
                                           ("Cambio de certificado CA", "maintenance", d(9) + "T01:00", d(9) + "T02:00", None), ("Cena de equipo", "event", d(-3) + "T21:00", None, None)]:
        call("POST", "/api/calendar/events", {"title": title, "kind": kind, "start": start, "end": end, "notes": notes})
    call("POST", "/api/webhooks/grafana", {"alerts": [{"status": "firing", "labels": {"alertname": "usb-backup-down", "severity": "critical"}, "annotations": {"summary": "El USB de backup no está montado"}, "startsAt": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "fingerprint": "demo-1"}]}, {"X-Webhook-Token": WEBHOOK_TOKEN})
    sets = lambda *r: [{"movement": m, ("seconds" if h else "reps"): v, "weight_kg": kg} for m, v, h, kg in r]
    call("POST", "/api/calisthenics/sessions", {"date": d(-45), "kind": "assessment", "bodyweight_kg": 78, "sets": sets(("wall_pushup", 20, 0, 0), ("incline_pushup", 15, 0, 0), ("pushup", 6, 0, 0), ("inverted_row", 15, 0, 0), ("negative_pullup", 5, 0, 0), ("plank", 70, 1, 0), ("tuck_fl", 8, 1, 0))})
    for i, n in enumerate([7, 9, 10, 12, 14, 15]):
        call("POST", "/api/calisthenics/sessions", {"date": d(-40 + i * 7), "kind": "workout", "focus": "push", "sets": sets(("pushup", n, 0, 0), ("pushup", n - 2, 0, 0), ("pushup", n - 3, 0, 0))})
    cats = {c["name"]: c["id"] for c in call("GET", "/api/expenses/categories")["categories"]}
    base = TODAY.replace(day=1)
    for back in range(4):
        y, m = divmod(base.year * 12 + base.month - 1 - back, 12)
        for kind, cat, cents, day in [("income", "Nómina", 210000, 1), ("expense", "Vivienda", 80000, 2), ("expense", "Alimentación", 28000 + back * 3500, 9), ("expense", "Ocio", 9000 + back * 1500, 14), ("expense", "Transporte", 4500, 17), ("expense", "Salud", 3000 if back else 7000, 20)]:
            call("POST", "/api/expenses/transactions", {"date": f"{y}-{m + 1:02d}-{day:02d}", "amount_cents": cents, "kind": kind, "category_id": cats[cat], "description": cat})
    call("POST", "/api/expenses/subscriptions", {"name": "Netflix", "amount_cents": 1299, "category_id": cats["Suscripciones"], "period": "month", "next_due": d(4), "in_calendar": True})
    call("POST", "/api/expenses/subscriptions", {"name": "Seguro del coche", "amount_cents": 48000, "category_id": cats["Seguros"], "period": "year", "next_due": d(120)})
    for title, kind, tags, body in [("Reiniciar nginx en el 102", "snippet", ["nginx", "web"], "Comprueba la configuración antes de recargar:\n\n```bash\nnginx -t && systemctl reload nginx\n```"),
                                    ("Restaurar el backup de SQLite", "runbook", ["sqlite", "backup"], "## Pasos\n\n1. Parar el contenedor: `docker compose stop`\n2. Copiar el `.db` del backup a `/srv/homelab-hub/data/hub.db`\n3. Arrancar y comprobar `/health`\n\n> Haz antes una copia del fichero actual."),
                                    ("Limpiar imágenes de Docker", "snippet", ["docker"], "```bash\ndocker image prune -af --filter until=168h\n```")]:
        call("POST", "/api/ops/snippets", {"title": title, "kind": kind, "tags": tags, "body": body})

WEBHOOK_TOKEN = sys.argv[4]
EJEMPLO = Path(__file__).resolve().parent.parent / "docs" / "ejemplo-tienda.sql"
tmp = Path(tempfile.mkdtemp()); (tmp / "informe-2026.pdf").write_bytes(pdf(2)); (tmp / "anexo.pdf").write_bytes(pdf(3))
clean()
with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/chromium", args=["--no-sandbox"])
    for vp, (w, h) in {"1440x900": (1440, 900), "390x844": (390, 844)}.items():
        ctx = b.new_context(viewport={"width": w, "height": h}, reduced_motion="reduce"); pg = ctx.new_page(); pg.set_default_timeout(15000)
        def shot(name, full=True): pg.wait_for_timeout(350); pg.screenshot(path=str(OUT / f"{name}-{vp}.png"), full_page=full)
        def visit(path, wait=None):
            pg.goto(BASE + path, wait_until="networkidle")
            if wait: pg.wait_for_selector(wait)
        clean(); visit("/", "text=Homelab Hub"); shot("home")
        visit("/pdf", "input[type=file]"); shot("pdf-vacio")
        pg.locator("input[type=file]").set_input_files([str(tmp / "informe-2026.pdf"), str(tmp / "anexo.pdf")]); shot("pdf-datos")
        visit("/ytmp3", "text=Sin descargas"); shot("ytmp3-vacio")
        j = call("POST", "/api/ytmp3/jobs", {"url": "https://www.youtube.com/watch?v=jNQXAC9IVRw", "bitrate": 192})
        for _ in range(60):
            if call("GET", f"/api/ytmp3/jobs/{j['id']}")["status"] in ("done", "error"): break
            time.sleep(2)
        visit("/ytmp3", "text=Listo"); shot("ytmp3-datos")
        visit("/calendar", ".cal-grid"); shot("calendar-vacio")
        visit("/calisthenics", "text=Aún sin evaluación"); shot("calisthenics-vacio")
        visit("/expenses", "text=Sin movimientos este mes"); shot("expenses-vacio")
        visit("/ops", "text=Aún no hay snippets"); shot("ops-snippets-vacio")
        pg.get_by_role("tab", name="Log-Lens").click(); pg.wait_for_selector("table.logs"); pg.fill("input[placeholder='texto del mensaje']", "no-existe-xyz"); pg.get_by_role("button", name="Buscar", exact=True).click(); pg.wait_for_selector("text=it's always DNS"); shot("ops-logs-vacio")
        clean(); seed()
        visit("/calendar", ".ev"); shot("calendar-datos")
        visit("/calisthenics", "text=Nivel actual"); shot("calisthenics-mapa-datos")
        pg.get_by_role("tab", name="Rutina").click(); pg.get_by_role("button", name="L", exact=True).click(); pg.wait_for_selector("text=Trabajo principal"); shot("calisthenics-rutina-datos")
        pg.get_by_role("tab", name="Progreso").click(); pg.select_option("select", label="Flexiones"); pg.wait_for_selector("svg.chart"); shot("calisthenics-progreso-datos")
        visit("/expenses", "svg.chart"); shot("expenses-datos")
        visit("/ops", ".md"); shot("ops-snippets-datos")
        pg.get_by_role("tab", name="Log-Lens").click(); pg.wait_for_selector("table.logs"); shot("ops-logs-datos", full=False)
        clean(); visit("/sqlviz", "text=Aún no hay scripts"); shot("sqlviz-vacio")
        pg.locator("input[type=file]").set_input_files(str(EJEMPLO)); pg.wait_for_selector("svg.erd .erd-node")
        pg.locator(".erd-node[data-t=pedidos]").dispatch_event("keydown", {"key": "Enter"}); pg.locator("details.reco summary").click(); pg.wait_for_selector(".reco-item"); pg.evaluate("document.getElementById('toasts').replaceChildren()"); shot("sqlviz-datos")
        clean()
        ctx.close()
    b.close()
clean()
print("capturas:", len(list(OUT.glob("*.png"))))
