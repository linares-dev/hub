"""E2E de Ops Hub: snippets (CRUD, búsqueda, etiquetas, copiar, PRUEBA DE XSS) y Log-Lens (filtros, paginación, API con token)."""
import json, sys, urllib.request
from pathlib import Path
from playwright.sync_api import sync_playwright

BASE, OUT, LOG_TOKEN = sys.argv[1].rstrip("/"), Path(sys.argv[2]), sys.argv[3]
OUT.mkdir(parents=True, exist_ok=True); bad = 0
XSS = """# Título <img src=x onerror="window.__pwned=1">
<script>window.__pwned=2</script>
<img src=x onerror="window.__pwned=3"> <svg onload="window.__pwned=4"></svg>
[clic](javascript:window.__pwned=5) [datos](data:text/html,<script>1</script>) [ok](https://example.com/x)
**negrita** y `codigo <b>x</b>`

```bash
echo "<script>window.__pwned=6</script>"
systemctl restart nginx
```
"""

def call(method, path, body=None, hdr=None):
    req = urllib.request.Request(BASE + path, method=method, data=json.dumps(body).encode() if body is not None else None, headers={"Content-Type": "application/json", **(hdr or {})})
    try:
        with urllib.request.urlopen(req) as r: return json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e: return {"error": e.code}

def clean():
    for s in call("GET", "/api/ops/snippets?limit=500")["snippets"]: call("DELETE", f"/api/ops/snippets/{s['id']}")

def ok(cond, msg):
    global bad
    print(("OK   " if cond else "FALLO ") + msg); bad += (not cond)

with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/chromium", args=["--no-sandbox"])
    for name, (w, h) in {"desktop": (1440, 900), "mobile": (390, 844)}.items():
        clean()
        ctx = b.new_context(viewport={"width": w, "height": h}, reduced_motion="reduce"); pg = ctx.new_page(); errs = []; dialogs = []
        pg.on("console", lambda m: errs.append(m.text) if m.type == "error" else None); pg.on("pageerror", lambda e: errs.append(str(e))); pg.on("dialog", lambda d: (dialogs.append(d.message), d.dismiss()))
        pg.goto(BASE + "/ops", wait_until="networkidle")
        pg.wait_for_selector("text=Aún no hay snippets"); pg.screenshot(path=str(OUT / f"ops-snippets-vacio-{name}.png"), full_page=True); ok(True, f"{name}: estado vacío de snippets")
        # --- XSS
        pg.get_by_role("button", name="Nuevo snippet").click(); pg.fill("dialog input[maxlength='120']", "Prueba XSS"); pg.fill("dialog input[placeholder*=nginx]", "Seguridad, XSS"); pg.fill("dialog textarea", XSS)
        pg.get_by_role("button", name="Guardar").last.click(); pg.wait_for_selector(".md strong"); pg.wait_for_timeout(500)
        pwned = pg.evaluate("window.__pwned"); ok(pwned is None, f"{name}: ningún script del contenido se ejecutó (window.__pwned={pwned})"); ok(not dialogs, f"{name}: sin diálogos alert ({dialogs})")
        bad_nodes = pg.evaluate("document.querySelectorAll('.md script, .md img, .md iframe, .md object, .md embed, .md [onerror], .md [onload], .md svg[onload]').length"); ok(bad_nodes == 0, f"{name}: 0 nodos peligrosos dentro del Markdown renderizado")
        hrefs = pg.evaluate("[...document.querySelectorAll('.md a')].map(a => a.href)"); ok(hrefs == ["https://example.com/x"], f"{name}: solo el enlace https se convirtió en <a> {hrefs}")
        ok(pg.locator(".md").inner_text().count("<script>") >= 1 and "<img" in pg.locator(".md").inner_text(), f"{name}: el HTML aparece como texto literal")
        # copiar
        pg.get_by_role("button", name="Copiar bloque de código").click(); pg.wait_for_selector("text=Copiado al portapapeles"); ok(True, f"{name}: copiar bloque de código")
        pg.get_by_role("button", name="Copiar contenido").click(); pg.wait_for_timeout(300); ok(True, f"{name}: copiar contenido")
        # --- CRUD y búsqueda
        for t, body, tags, kind in [("Reiniciar nginx", "```\\nsystemctl restart nginx\\n```", "nginx, web", "snippet"), ("Restaurar backup SQLite", "1. Parar el servicio\\n2. Copiar el .db\\n3. Arrancar", "sqlite, backup", "runbook")]:
            call("POST", "/api/ops/snippets", {"title": t, "body": body.replace("\\n", "\n"), "tags": [x.strip() for x in tags.split(",")], "kind": kind})
        pg.reload(wait_until="networkidle"); pg.wait_for_selector("text=Reiniciar nginx")
        pg.fill("input[type=search]", "sqlite"); pg.wait_for_timeout(700); n = pg.locator(".list-item").count(); ok(n == 1, f"{name}: búsqueda por texto/etiqueta -> {n} resultado")
        pg.fill("input[type=search]", ""); pg.wait_for_timeout(700); pg.locator("button.chip", has_text="#nginx").click(); pg.wait_for_timeout(500); ok(pg.locator(".list-item").count() == 1, f"{name}: filtro por etiqueta")
        pg.locator("button.chip", has_text="#nginx").click(); pg.wait_for_timeout(500)
        pg.fill("input[type=search]", "zzz-nada"); pg.wait_for_selector("text=Sin resultados"); ok(True, f"{name}: estado sin resultados"); pg.fill("input[type=search]", ""); pg.wait_for_selector(".list-item")
        pg.screenshot(path=str(OUT / f"ops-snippets-datos-{name}.png"), full_page=True)
        pg.locator(".list-item", has_text="Prueba XSS").click(); pg.wait_for_selector("text=Prueba XSS >> nth=1")
        pg.get_by_role("button", name="Editar").click(); pg.fill("dialog input[maxlength='120']", "Prueba renombrada"); pg.get_by_role("button", name="Guardar").last.click(); pg.wait_for_selector(".list-item:has-text('Prueba renombrada')"); ok(True, f"{name}: edición")
        pg.get_by_role("button", name="Borrar", exact=True).click(); pg.get_by_role("button", name="Borrar").last.click(); pg.wait_for_timeout(900)
        ok(not any(s["title"].startswith("Prueba") for s in call("GET", "/api/ops/snippets")["snippets"]), f"{name}: borrado con confirmación")
        # --- Log-Lens
        pg.get_by_role("tab", name="Log-Lens").click(); pg.wait_for_selector("table.logs")
        ok(pg.locator("table.logs tbody tr").count() == 100, f"{name}: primera página de 100 líneas"); pg.screenshot(path=str(OUT / f"ops-logs-datos-{name}.png"), full_page=True)
        pg.get_by_role("button", name="Cargar más").click(); pg.wait_for_timeout(700); ok(pg.locator("table.logs tbody tr").count() == 200, f"{name}: 'Cargar más' añade 100")
        pg.locator("button.chip", has_text="INFO").click(); pg.locator("button.chip", has_text="WARN").click(); pg.get_by_role("button", name="Buscar", exact=True).click(); pg.wait_for_timeout(900)
        levels = set(pg.locator("table.logs tbody tr td:nth-child(2)").all_inner_texts()); ok(levels == {"ERROR"}, f"{name}: filtro de nivel ERROR -> {levels}")
        pg.fill("input[placeholder='p. ej. caddy']", "caddy"); pg.get_by_role("button", name="Buscar", exact=True).click(); pg.wait_for_timeout(900)
        svcs = set(pg.locator("table.logs tbody tr td:nth-child(3)").all_inner_texts()); ok(svcs == {"caddy"}, f"{name}: filtro de servicio -> {svcs}")
        pg.fill("input[placeholder='texto del mensaje']", "usb"); pg.get_by_role("button", name="Buscar", exact=True).click(); pg.wait_for_timeout(900)
        txt = pg.locator("table.logs tbody").inner_text().lower() if pg.locator("table.logs").count() else ""; ok(("usb" in txt) or pg.locator("text=it's always DNS").count() == 1, f"{name}: filtro de texto")
        pg.fill("input[placeholder='texto del mensaje']", "no-existe-xyz"); pg.get_by_role("button", name="Buscar", exact=True).click(); pg.wait_for_selector("text=it's always DNS"); ok(True, f"{name}: estado vacío de Log-Lens")
        pg.screenshot(path=str(OUT / f"ops-logs-vacio-{name}.png"), full_page=True)
        # API con token
        r = call("POST", "/api/ops/logs/ingest", {"entries": [{"message": "alerta de prueba <b>x</b>", "level": "error", "service": "e2e"}]}, {"X-Log-Token": LOG_TOKEN}); ok(r.get("accepted") == 1, f"{name}: ingesta con token -> {r}")
        ok(call("POST", "/api/ops/logs/ingest", {"entries": [{"message": "x"}]}).get("error") == 401, f"{name}: ingesta sin token -> 401")
        pg.reload(wait_until="networkidle"); pg.get_by_role("tab", name="Log-Lens").click(); pg.wait_for_selector("table.logs"); pg.select_option("select", label=pg.locator("select option").nth(1).inner_text()); pg.get_by_role("button", name="Buscar", exact=True).click(); pg.wait_for_selector("td:has-text('alerta de prueba <b>x</b>')"); ok(pg.locator("table.logs b").count() == 0, f"{name}: mensaje de la API mostrado como texto")
        ok(pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), f"{name}: sin scroll horizontal"); ok(not errs, f"{name}: sin errores de consola {errs or ''}")
        ctx.close()
    clean(); b.close()
sys.exit(1 if bad else 0)
