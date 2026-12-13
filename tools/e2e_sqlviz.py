"""E2E del módulo Esquema SQL con Playwright: subir, dibujar, seleccionar, arrastrar, zoom, recomendaciones (cerradas al inicio) y borrar.
Uso: python tools/e2e_sqlviz.py BASE_URL DIR_CAPTURAS"""
import json, re, sys, tempfile, urllib.request
from pathlib import Path
from playwright.sync_api import sync_playwright

BASE, OUT = sys.argv[1].rstrip("/"), Path(sys.argv[2]); OUT.mkdir(parents=True, exist_ok=True)
EJEMPLO = Path(__file__).resolve().parent.parent / "docs" / "ejemplo-tienda.sql"
bad = 0

def check(cond, msg):
    global bad
    print(("OK    " if cond else "FALLO ") + msg)
    bad += not cond

def api(method, path):
    req = urllib.request.Request(BASE + path, method=method)
    with urllib.request.urlopen(req) as r: return json.loads(r.read() or b"null")

for s in api("GET", "/api/sqlviz/scripts")["scripts"]: api("DELETE", f"/api/sqlviz/scripts/{s['id']}")
tmp = Path(tempfile.mkdtemp()); (tmp / "falso.sql").write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00binario")
with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/chromium", args=["--no-sandbox"])
    for name, (w, h) in {"desktop": (1440, 900), "mobile": (390, 844)}.items():
        ctx = b.new_context(viewport={"width": w, "height": h}, reduced_motion="reduce")
        pg = ctx.new_page(); pg.set_default_timeout(15000); errs = []
        pg.on("console", lambda m: errs.append(m.text) if m.type == "error" and "status of 4" not in m.text else None)
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(BASE + "/sqlviz", wait_until="networkidle"); pg.evaluate("localStorage.removeItem('hub.sql.last')")
        pg.wait_for_selector("text=Aún no hay scripts"); check(True, f"{name}: estado vacío")
        pg.screenshot(path=str(OUT / f"sqlviz-vacio-{name}.png"), full_page=True)

        # subida rechazada (binario) → mensaje claro y nada guardado
        pg.locator("input[type=file]").set_input_files(str(tmp / "falso.sql")); pg.wait_for_selector(".toast.err")
        check(len(api("GET", "/api/sqlviz/scripts")["scripts"]) == 0, f"{name}: el archivo binario se rechaza y no se guarda")

        # subida correcta → diagrama
        pg.locator("input[type=file]").set_input_files(str(EJEMPLO)); pg.wait_for_selector("svg.erd .erd-node")
        n_nodes, n_edges = pg.locator(".erd-node").count(), pg.locator(".erd-edge:not(.sug)").count()
        check(n_nodes == 9 and n_edges == 8, f"{name}: {n_nodes} tablas y {n_edges} relaciones dibujadas (esperado 9 y 8)")
        check(not pg.evaluate("document.documentElement.scrollWidth > window.innerWidth"), f"{name}: sin scroll horizontal")
        boxes = pg.eval_on_selector_all(".erd-node", "els => els.map(e => { const r = e.getBoundingClientRect(); return [r.x, r.y, r.width, r.height]; })")
        W = pg.evaluate("document.querySelector('svg.erd').getBoundingClientRect().width")
        check(all(bx[0] >= -2 and bx[0] + bx[2] <= W + 600 for bx in boxes), f"{name}: tablas dentro del lienzo tras ajustar")

        # recomendaciones: desplegable cerrado y vacío hasta abrirlo
        reco = pg.locator("details.reco")
        check(not reco.evaluate("d => d.open") and pg.locator(".reco-item").count() == 0, f"{name}: recomendaciones cerradas y sin construir al inicio")
        reco.locator("summary").click(); pg.wait_for_selector(".reco-item")
        txt = reco.inner_text()
        check(reco.evaluate("d => d.open") and "campanas" in txt and "clave primaria" in txt and "float" in txt and "proveedor_id" in txt, f"{name}: al abrir salen errores, avisos y mejoras ({pg.locator('.reco-item').count()})")
        reco.get_by_role("button", name="Errores").click()
        check(pg.locator(".reco-item.error").count() >= 2 and pg.locator(".reco-item.aviso").count() == 0, f"{name}: filtro por errores")
        reco.get_by_role("button", name="Todas").click()
        pg.locator(".reco-item", has_text="campanas").first.get_by_role("button").click()
        pg.wait_for_timeout(200)
        check(pg.locator(".erd-node.sel").get_attribute("data-t") == "cupones", f"{name}: «Ver tabla» selecciona la tabla en el diagrama")

        # selección, resaltado y detalle
        pg.locator(".erd-node[data-t=pedidos]").dispatch_event("keydown", {"key": "Enter"}); pg.wait_for_timeout(150)
        check(pg.locator(".erd-node.sel").get_attribute("data-t") == "pedidos" and pg.locator(".erd-edge.hl").count() == 3, f"{name}: pedidos seleccionada, 3 relaciones resaltadas")
        check("lineas_pedido" in pg.locator(".erd-detail").inner_text() and "cliente_id" in pg.locator(".erd-detail").inner_text(), f"{name}: panel de detalle con columnas y relaciones")
        pg.keyboard.press("Escape"); pg.locator("svg.erd").press("Escape")
        # relaciones sugeridas
        pg.get_by_text("Relaciones sugeridas").click(); pg.wait_for_timeout(200)
        check(pg.locator(".erd-edge.sug").count() == 1, f"{name}: la relación sugerida aparece discontinua")
        pg.get_by_text("Relaciones sugeridas").click()

        # arrastrar una tabla y hacer zoom
        sv = pg.locator("svg.erd").bounding_box()          # una tabla que esté a la vista (en móvil el diagrama no cabe entero)
        vis = pg.evaluate("""(r) => [...document.querySelectorAll('.erd-node')].find((e) => { const b = e.getBoundingClientRect(); return b.left > r.x + 5 && b.right < r.x + r.width - 60 && b.top > r.y + 5 && b.bottom < r.y + r.height - 60; })?.dataset.t""", sv)
        node = pg.locator(f".erd-node[data-t={vis}]"); before = node.get_attribute("transform"); bb = node.bounding_box()
        pg.mouse.move(bb["x"] + 30, bb["y"] + 10); pg.mouse.down(); pg.mouse.move(bb["x"] + 80, bb["y"] + 60, steps=6); pg.mouse.up()
        check(node.get_attribute("transform") != before, f"{name}: la tabla se puede arrastrar")
        vp0 = pg.locator(".erd-vp").get_attribute("transform"); pg.get_by_role("button", name="Acercar").click()
        check(pg.locator(".erd-vp").get_attribute("transform") != vp0, f"{name}: el zoom cambia la vista")
        pg.get_by_role("button", name="Ajustar a la pantalla").click(); pg.get_by_role("button", name="Recolocar las tablas").click()
        pg.locator(".erd-node[data-t=pedidos]").dispatch_event("keydown", {"key": "Enter"}); pg.get_by_role("button", name="Ajustar a la pantalla").click(); pg.wait_for_timeout(250)
        pg.evaluate("document.getElementById('toasts').replaceChildren()")
        pg.screenshot(path=str(OUT / f"sqlviz-datos-{name}.png"), full_page=True)

        # recarga: se recuerda el último script abierto; descarga y borrado desde la web
        pg.reload(wait_until="networkidle"); pg.wait_for_selector("svg.erd .erd-node")
        check(pg.locator(".erd-node").count() == 9, f"{name}: tras recargar vuelve a abrir el último script")
        with pg.expect_download() as d: pg.get_by_role("button", name=re.compile("Descargar")).click()
        check(d.value.suggested_filename == "ejemplo-tienda.sql", f"{name}: se puede descargar el script ({d.value.suggested_filename})")
        pg.get_by_role("button", name=re.compile("Borrar ejemplo")).click(); pg.wait_for_selector("dialog[open]")
        pg.get_by_role("button", name="Cancelar").click(); pg.wait_for_timeout(200)
        check(len(api("GET", "/api/sqlviz/scripts")["scripts"]) == 1, f"{name}: cancelar no borra")
        pg.get_by_role("button", name=re.compile("Borrar ejemplo")).click(); pg.locator("dialog[open]").get_by_role("button", name="Borrar").click()
        pg.wait_for_selector("text=Aún no hay scripts")
        check(len(api("GET", "/api/sqlviz/scripts")["scripts"]) == 0 and pg.locator("svg.erd").count() == 0, f"{name}: borrado desde la web (BD vacía y diagrama retirado)")
        check(not errs, f"{name}: sin errores de consola ({errs[:2]})")
        ctx.close()
    b.close()
print("RESULTADO:", "todo OK" if not bad else f"{bad} fallos"); sys.exit(1 if bad else 0)
