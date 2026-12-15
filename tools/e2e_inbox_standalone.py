"""Bandeja: vinculación por código corto desde la app anclada de iOS (modo standalone, almacenamiento propio) y avisos.
Uso: python tools/e2e_inbox_standalone.py BASE_URL DIR_CAPTURAS [HOST_DROP] [COMANDO_SQL_STALE]
Debe apuntar a una instancia DESECHABLE (borra dispositivos y elementos)."""
import re, subprocess, sys
from pathlib import Path
from urllib.parse import urlparse
from playwright.sync_api import sync_playwright

BASE, OUT = sys.argv[1].rstrip("/"), Path(sys.argv[2]); OUT.mkdir(parents=True, exist_ok=True)
DROP = sys.argv[3] if len(sys.argv) > 3 else "drop.lab.home.arpa"
STALE = sys.argv[4] if len(sys.argv) > 4 else ""        # comando que envejece last_used_at en la BD de la instancia de prueba
u = urlparse(BASE); MB = f"http://{DROP}:{u.port}"
IOS = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_2 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148"
SAFARI = IOS + " Version/18.2 Mobile Safari/604.1"
bad = 0
def check(c, m):
    global bad
    print(("OK    " if c else "FALLO ") + m); bad += not c

with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/chromium", args=["--no-sandbox", f"--host-resolver-rules=MAP {DROP} {u.hostname}"])
    errs = []
    def watch(pg, tag):
        pg.on("console", lambda m: errs.append(f"{tag}: {m.text}") if m.type == "error" and "status of 4" not in m.text else None)
        pg.on("pageerror", lambda e: errs.append(f"{tag}: {e}"))
    pcx = b.new_context(viewport={"width": 1440, "height": 900}, reduced_motion="reduce"); pc = pcx.new_page(); pc.set_default_timeout(15000); watch(pc, "pc")
    for d in pc.request.get(BASE + "/api/inbox/items").json()["devices"]: pc.request.delete(f"{BASE}/api/inbox/devices/{d['id']}")
    pc.goto(BASE + "/inbox", wait_until="networkidle"); pc.wait_for_timeout(500)

    def short_code():
        pc.get_by_role("button", name="Vincular móvil").first.click(); pc.wait_for_selector("dialog[open] .paircode")
        return pc.inner_text("dialog[open] .paircode").strip()

    # --- 1) el modal del PC muestra el código corto con la forma esperada
    code = short_code()
    check(re.fullmatch(r"[2-9A-HJKMNP-Z]{4}-[2-9A-HJKMNP-Z]{4}", code) is not None, f"PC: el modal muestra un código corto con forma XXXX-XXXX ({code})")
    pc.screenshot(path=str(OUT / "bandeja-pc-codigo-1440x900.png"))

    # --- 2) app anclada (standalone, almacenamiento vacío): pantalla «Sin vincular» con campo de código
    app_ctx = b.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True, user_agent=IOS, reduced_motion="reduce")
    app_ctx.add_init_script("Object.defineProperty(navigator,'standalone',{get:()=>true})")
    mv = app_ctx.new_page(); mv.set_default_timeout(15000); watch(mv, "app-anclada")
    mv.goto(f"{MB}/inbox/m/", wait_until="networkidle"); mv.wait_for_selector("#pairCode")
    t = mv.inner_text("main")
    t = t.lower()
    check("sin vincular" in t and "app anclada guarda su propia vinculación" in t, "app anclada sin token: dice que se vincula aparte de Safari")
    check("escanear el qr" not in t, "app anclada: no ofrece el QR (la cámara abre Safari, no la app)")
    check(not mv.evaluate("document.documentElement.scrollWidth > window.innerWidth"), "app anclada: sin scroll horizontal a 390 px")
    mv.screenshot(path=str(OUT / "bandeja-movil-anclada-sin-vincular-390x844.png"))

    # --- 3) código erróneo: mensaje claro y el campo sigue ahí
    mv.fill("#pairCode", "AAAA-AAAA"); mv.get_by_role("button", name="Vincular").click(); mv.wait_for_selector("text=No se pudo vincular")
    check(mv.locator("#pairCode").count() == 1, "código erróneo: «No se pudo vincular…» y el campo sigue disponible")

    # --- 4) código bueno, en minúsculas y sin guion: vincula dentro de la propia app
    mv.fill("#pairCode", code.lower().replace("-", "")); mv.get_by_role("button", name="Vincular").click(); mv.wait_for_selector("text=Elementos")
    check("app anclada" in mv.inner_text("#status").lower(), f"app anclada vinculada por código corto (estado: {mv.inner_text('#status')})")
    tok = mv.evaluate("localStorage.getItem('hub.inbox.token')")
    check(bool(tok) and tok.startswith("hbx_"), "app anclada: el token queda en SU almacenamiento")
    mv.screenshot(path=str(OUT / "bandeja-movil-anclada-vinculada-390x844.png"))

    # --- 5) reabrir la app anclada: sigue vinculada (el token persiste en su almacenamiento)
    mv.reload(wait_until="networkidle"); mv.wait_for_selector("text=Elementos")
    check("sin vincular" not in mv.inner_text("main").lower(), "app anclada reabierta: sigue vinculada")

    # --- 6) enviar desde la app anclada y verlo en el PC
    mv.fill("#txt", "hola desde la app anclada"); mv.get_by_role("button", name="Enviar al PC").click(); mv.wait_for_timeout(900)
    pc.keyboard.press("Escape"); pc.reload(wait_until="networkidle"); pc.wait_for_timeout(500)
    check("hola desde la app anclada" in pc.inner_text("main") and "iPhone (app anclada)" in pc.inner_text("main"), "PC: ve el mensaje y el dispositivo «iPhone (app anclada)»")

    # --- 7) el código corto es de un solo uso (el QR del mismo emparejamiento tampoco sirve ya)
    code2 = short_code()
    pc.keyboard.press("Escape")
    safari = b.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True, user_agent=SAFARI, reduced_motion="reduce").new_page(); watch(safari, "safari")
    safari.goto(f"{MB}/inbox/m/", wait_until="networkidle"); safari.wait_for_selector("#pairCode")
    check("escanear el qr" in safari.inner_text("main").lower(), "Safari (no anclada): sigue ofreciendo el QR además del código")
    safari.fill("#pairCode", code2); safari.get_by_role("button", name="Vincular").click(); safari.wait_for_selector("text=Elementos")
    check("anclas esta página" in safari.inner_text("main").lower(), "Safari vinculado: avisa de que la app anclada se vincula aparte")
    safari.screenshot(path=str(OUT / "bandeja-movil-safari-aviso-390x844.png"), full_page=True)
    safari.goto(f"{MB}/inbox/m/", wait_until="networkidle")
    safari.fill("#pairCode", code2) if safari.locator("#pairCode").count() else None
    st = pc.evaluate("async (c) => (await fetch('/inbox/m/api/pair', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({code:c, name:'x'})})).status", code2)
    check(st == 400, f"el código ya usado se rechaza ({st})")

    # --- 8) aviso en el PC de un dispositivo sin uso
    if STALE:
        subprocess.run(STALE, shell=True, check=False)
    pc.reload(wait_until="networkidle"); pc.wait_for_timeout(600)
    main = pc.inner_text("main").lower()
    check(("sin uso desde hace" in main) == bool(STALE), f"PC: aviso «sin uso desde hace…» {'presente' if STALE else 'ausente (dispositivos recientes)'}")
    pc.screenshot(path=str(OUT / "bandeja-pc-dispositivo-sin-uso-1440x900.png"), full_page=True)
    check(errs == [], f"sin errores de consola {errs[:3]}")
    try:    # limpieza (la instancia es desechable; un corte de conexión aquí no invalida la prueba)
        for d in pc.request.get(BASE + "/api/inbox/items", headers={"Connection": "close"}).json()["devices"]: pc.request.delete(f"{BASE}/api/inbox/devices/{d['id']}")
    except Exception as e:
        print("(limpieza omitida:", str(e).splitlines()[0], ")")
    b.close()
print("TOTAL FALLOS:", bad); sys.exit(1 if bad else 0)
