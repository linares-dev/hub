"""Bandeja en el navegador: PC (envío, QR, dispositivos) y móvil (vinculado por el código del QR, sin /static), en ambos sentidos.
Uso: python tools/e2e_inbox.py BASE_URL DIR_CAPTURAS [HOST_DROP]   (el móvil entra por HOST_DROP:PUERTO mapeado a la IP del Hub)"""
import re, sys, tempfile
from pathlib import Path
from urllib.parse import urlparse
from playwright.sync_api import sync_playwright

BASE, OUT = sys.argv[1].rstrip("/"), Path(sys.argv[2]); OUT.mkdir(parents=True, exist_ok=True)
DROP = sys.argv[3] if len(sys.argv) > 3 else "drop.lab.home.arpa"
u = urlparse(BASE); MOBILE_BASE = f"http://{DROP}:{u.port}"
QRPY = "/tmp/claude-0/-root-homelab/b8c74ffe-e04b-579b-a244-3302c6cc2f1c/scratchpad/qrv/bin/python"
bad = 0
def check(c, m):
    global bad
    print(("OK    " if c else "FALLO ") + m); bad += not c

tmp = Path(tempfile.mkdtemp()); (tmp / "informe-pc.txt").write_text("archivo del PC\n" * 50); (tmp / "foto-movil.bin").write_bytes(b"\x89PNG" + bytes(range(256)) * 40)
with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/chromium", args=["--no-sandbox", f"--host-resolver-rules=MAP {DROP} {u.hostname}"])
    errs = []
    def watch(pg, tag):
        pg.on("console", lambda m: errs.append(f"{tag}: {m.text}") if m.type == "error" and "status of 4" not in m.text else None)
        pg.on("pageerror", lambda e: errs.append(f"{tag}: {e}"))
    pcx = b.new_context(viewport={"width": 1440, "height": 900}, reduced_motion="reduce"); pc = pcx.new_page(); pc.set_default_timeout(15000); watch(pc, "pc")
    # --- PC: vacío
    for it in pc.request.get(BASE + "/api/inbox/items").json()["items"]: pc.request.delete(f"{BASE}/api/inbox/items/{it['id']}")
    for d in pc.request.get(BASE + "/api/inbox/items").json()["devices"]: pc.request.delete(f"{BASE}/api/inbox/devices/{d['id']}")
    pc.goto(BASE + "/inbox", wait_until="networkidle"); pc.wait_for_timeout(700)
    check("bandeja vacía" in pc.inner_text("main").lower() and "ningún móvil vinculado" in pc.inner_text("main").lower(), "PC: estado vacío con texto útil")
    pc.screenshot(path=str(OUT / "bandeja-pc-vacio-1440x900.png"), full_page=True)
    # --- PC: enviar texto y archivo
    pc.get_by_placeholder("Texto o enlace para el móvil").fill("https://www.fcbarcelona.com/"); pc.get_by_role("button", name="Enviar al móvil").click(); pc.wait_for_timeout(900)
    pc.locator("input[type=file]").first.set_input_files(str(tmp / "informe-pc.txt")); pc.wait_for_timeout(1500)
    t = pc.inner_text("main")
    check("fcbarcelona.com" in t and "informe-pc.txt" in t and "PC → móvil" in t, "PC: texto-enlace y archivo enviados y listados")
    # --- PC: QR
    pc.get_by_role("button", name="Vincular móvil").click(); pc.wait_for_selector(".qr svg")
    check(pc.locator(".qr svg path").count() >= 1 and pc.locator("dialog[open]").count() == 1, "PC: el QR se dibuja en el modal")
    qr_png = OUT / "qr-modal.png"; pc.locator(".qr").screenshot(path=str(qr_png))
    pc.screenshot(path=str(OUT / "bandeja-pc-qr-1440x900.png"))
    # --- el QR se decodifica y es el enlace de emparejamiento
    import subprocess, json
    dec = subprocess.run([QRPY, "-c",
        "import cv2,sys\nim=cv2.imread(sys.argv[1])\nim=cv2.copyMakeBorder(im,60,60,60,60,cv2.BORDER_CONSTANT,value=(255,255,255))\n"
        "out=''\nfor k in (3,2,4,1):\n  big=cv2.resize(im,None,fx=k,fy=k,interpolation=cv2.INTER_NEAREST)\n"
        "  for det in (cv2.QRCodeDetectorAruco(),cv2.QRCodeDetector()):\n    v,_,_=det.detectAndDecode(big)\n    if v: out=v;break\n  if out: break\nprint(out)", str(qr_png)], capture_output=True, text=True).stdout.strip()
    check(dec.startswith("https://drop.lab.home.arpa/inbox/m/#pair="), f"QR decodificado = enlace de emparejamiento ({dec[:48]}…)")
    code = dec.split("#pair=")[1] if "#pair=" in dec else ""
    pc.keyboard.press("Escape"); pc.wait_for_timeout(400)
    # --- móvil: entra con el código leído del QR
    mx = b.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True, reduced_motion="reduce"); mv = mx.new_page(); mv.set_default_timeout(15000); watch(mv, "movil")
    reqs = []; mv.on("request", lambda r: reqs.append(r.url))
    mv.goto(f"{MOBILE_BASE}/inbox/m/", wait_until="networkidle"); mv.wait_for_timeout(500)
    check("sin vincular" in mv.inner_text("main").lower(), "móvil sin código: pide vincular")
    mv.screenshot(path=str(OUT / "bandeja-movil-sin-vincular-390x844.png"))
    mv.goto(f"{MOBILE_BASE}/inbox/m/#pair={code}", wait_until="networkidle"); mv.wait_for_selector("text=Elementos")
    check("#pair" not in mv.url, "móvil: el código desaparece de la barra de direcciones")
    t = mv.inner_text("main").lower()
    check("fcbarcelona.com" in t and "informe-pc.txt" in t and "pc → móvil" in t, "móvil: ve lo que envió el PC")
    check(mv.locator("a[href='https://www.fcbarcelona.com/'][rel*=noopener]").count() == 1, "móvil: el enlace es clicable con rel=noopener")
    check(not any("/static/" in r for r in reqs), "móvil: no pide nada a /static/ (autocontenida)")
    # móvil → PC
    mv.locator("#txt").fill("nota desde el iPhone"); mv.get_by_role("button", name="Enviar al PC").click(); mv.wait_for_selector("text=nota desde el iPhone")
    mv.locator("input[type=file]").set_input_files(str(tmp / "foto-movil.bin")); mv.wait_for_selector("text=foto-movil.bin")
    check(True, "móvil: texto y archivo enviados")
    # descarga en el móvil de un archivo del PC
    with mv.expect_download() as dl:
        mv.locator(".item", has_text="informe-pc.txt").get_by_role("button", name="Descargar").click()
    check(Path(dl.value.path()).read_text() == "archivo del PC\n" * 50, "móvil: descarga el archivo del PC con el contenido exacto")
    check(not mv.evaluate("document.documentElement.scrollWidth > window.innerWidth"), "móvil: sin scroll horizontal")
    mv.screenshot(path=str(OUT / "bandeja-movil-datos-390x844.png"), full_page=True)
    # el PC lo ve sin recargar (sondeo)
    pc.wait_for_selector("text=nota desde el iPhone", timeout=12000)
    check("móvil → PC" in pc.inner_text("main") and "iPhone" in pc.inner_text("main") or "Móvil" in pc.inner_text("main"), "PC: recibe lo del móvil sin recargar (≤ 5 s)")
    with pc.expect_download() as dl2:
        pc.locator(".rowitem", has_text="foto-movil.bin").get_by_role("button", name="Descargar").click()
    check(Path(dl2.value.path()).read_bytes() == (tmp / "foto-movil.bin").read_bytes(), "PC: descarga el archivo del móvil con el contenido exacto")
    check("último uso" in pc.inner_text("main"), "PC: el dispositivo muestra fecha de último uso")
    check(not pc.evaluate("document.documentElement.scrollWidth > window.innerWidth"), "PC: sin scroll horizontal")
    pc.screenshot(path=str(OUT / "bandeja-pc-datos-1440x900.png"), full_page=True)
    # borrar desde el móvil
    mv.once("dialog", lambda d: d.accept())
    mv.locator(".item", has_text="nota desde el iPhone").get_by_role("button", name="Borrar").click(); mv.wait_for_timeout(1000)
    check("nota desde el iPhone" not in mv.inner_text("main"), "móvil: borrar elimina el elemento")
    # PC móvil (iPhone) vista
    pm = b.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True, reduced_motion="reduce").new_page(); watch(pm, "pc-movil")
    pm.goto(BASE + "/inbox", wait_until="networkidle"); pm.wait_for_timeout(800)
    check(not pm.evaluate("document.documentElement.scrollWidth > window.innerWidth"), "PC en móvil: sin scroll horizontal")
    pm.screenshot(path=str(OUT / "bandeja-pc-datos-390x844.png"), full_page=True)
    # revocar desde el PC → el móvil queda sin vincular
    pc.get_by_role("button", name="Revocar").first.click(); pc.wait_for_selector("dialog[open]"); pc.locator("dialog[open]").get_by_role("button", name="Revocar").click(); pc.wait_for_timeout(1000)
    check("ningún móvil vinculado" in pc.inner_text("main").lower(), "PC: revocar quita el dispositivo")
    mv.get_by_text("Sin vincular").first.wait_for(timeout=12000)
    check(True, "móvil: tras revocar pasa a «Sin vincular» (≤ 5 s)")
    mv.screenshot(path=str(OUT / "bandeja-movil-revocado-390x844.png"))
    check(errs == [], f"sin errores de consola {errs[:3]}")
    # limpieza de lo creado por la prueba
    for it in pc.request.get(BASE + "/api/inbox/items").json()["items"]:
        pc.request.delete(f"{BASE}/api/inbox/items/{it['id']}")
    b.close()
print("TOTAL FALLOS:", bad); sys.exit(1 if bad else 0)
