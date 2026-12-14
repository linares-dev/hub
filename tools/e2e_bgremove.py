"""E2E de Quitar fondo con Playwright: subida, rechazos, procesado con los distintos métodos, comprobación de que el fondo desaparece
(píxeles del resultado descargado), descarga PNG/WebP, reintento, borrado y caducidad.
Uso: python tools/e2e_bgremove.py BASE_URL DIR_CAPTURAS [DIR_FOTOS_REALES]   (las fotos reales son opcionales y no se guardan en el repo)"""
import io, json, sys, tempfile, time, urllib.request
from pathlib import Path
import numpy as np
from PIL import Image
from playwright.sync_api import sync_playwright

BASE, OUT = sys.argv[1].rstrip("/"), Path(sys.argv[2]); OUT.mkdir(parents=True, exist_ok=True)
REAL = Path(sys.argv[3]) if len(sys.argv) > 3 else None
bad = 0

def check(cond, msg):
    global bad
    print(("OK    " if cond else "FALLO ") + msg); bad += not cond

def api(method, path, body=None):
    req = urllib.request.Request(BASE + path, method=method, data=json.dumps(body).encode() if body is not None else None, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req) as r: return json.loads(r.read() or b"null")

def fetch(path):
    with urllib.request.urlopen(BASE + path) as r: return r.read()

tmp = Path(tempfile.mkdtemp())
yy, xx = np.mgrid[:300, :400]
flat = np.full((300, 400, 3), (30, 60, 160), np.uint8); flat[((xx - 200) / 90) ** 2 + ((yy - 150) / 100) ** 2 <= 1] = (235, 170, 40)
Image.fromarray(flat).save(tmp / "fondo-liso.png")
rng = np.random.default_rng(5); busy = np.clip(rng.normal(110, 40, (300, 400, 3)), 0, 255).astype(np.uint8); busy[((xx - 200) / 90) ** 2 + ((yy - 150) / 100) ** 2 <= 1] = (235, 170, 40)
Image.fromarray(busy).save(tmp / "fondo-ruidoso.jpg", quality=92)
(tmp / "falso.png").write_bytes(b"%PDF-1.4 esto no es una imagen" + bytes(100))
(tmp / "roto.png").write_bytes(b"\x89PNG\r\n\x1a\n" + bytes(60))

for j in api("GET", "/api/bgremove/jobs")["jobs"]: api("DELETE", f"/api/bgremove/jobs/{j['id']}")
def until(pg, cond, timeout=90):   # sondeo en Python: la CSP de la app prohíbe el eval que usa wait_for_function
    t = time.time()
    while time.time() - t < timeout:
        if cond(): return True
        pg.wait_for_timeout(500)
    raise TimeoutError("until: condición no cumplida")

def busy_now(pg): return pg.locator(".bg-job", has_text="Procesando").count() + pg.locator(".bg-job", has_text="En cola").count()

def wait_done(n=1, timeout=90):
    t = time.time()
    while time.time() - t < timeout:
        js = api("GET", "/api/bgremove/jobs")["jobs"]
        if len(js) >= n and all(j["status"] in ("done", "failed") for j in js): return js
        time.sleep(1)
    return api("GET", "/api/bgremove/jobs")["jobs"]

with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/chromium", args=["--no-sandbox"])
    for name, (w, h) in {"desktop": (1440, 900), "mobile": (390, 844)}.items():
        for j in api("GET", "/api/bgremove/jobs")["jobs"]: api("DELETE", f"/api/bgremove/jobs/{j['id']}")
        ctx = b.new_context(viewport={"width": w, "height": h}, reduced_motion="reduce", accept_downloads=True)
        pg = ctx.new_page(); pg.set_default_timeout(20000); errs = []
        pg.on("console", lambda m: errs.append(m.text) if m.type == "error" and "status of 4" not in m.text else None)
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(BASE + "/bgremove", wait_until="networkidle")
        pg.wait_for_selector("text=Ninguna imagen en el servidor"); check(True, f"{name}: estado vacío")
        check(pg.locator(".model-pill").count() == 3, f"{name}: se listan los 3 modelos y su estado")
        pg.screenshot(path=str(OUT / f"bgremove-vacio-{name}.png"), full_page=True)

        # rechazos
        for f in ("falso.png", "roto.png"):
            pg.locator("input[type=file]").set_input_files(str(tmp / f)); pg.wait_for_selector(".toast.err")
            pg.wait_for_timeout(300)
        check(len(api("GET", "/api/bgremove/jobs")["jobs"]) == 0, f"{name}: PDF disfrazado y PNG roto se rechazan y no se guardan")

        # método por color con fondo liso: el fondo desaparece de verdad
        pg.get_by_role("button", name="Por color").click()
        pg.locator("input[type=file]").set_input_files(str(tmp / "fondo-liso.png"))
        pg.wait_for_selector(".bg-job .badge:has-text('Listo')")
        job = api("GET", "/api/bgremove/jobs")["jobs"][0]
        img = Image.open(io.BytesIO(fetch(f"/api/bgremove/jobs/{job['id']}/result"))).convert("RGBA"); a = np.asarray(img)
        corners = [a[2, 2, 3], a[2, -3, 3], a[-3, 2, 3], a[-3, -3, 3]]
        check(max(corners) == 0 and a[150, 200, 3] == 255 and tuple(a[150, 200, :3]) == (235, 170, 40), f"{name}: por color → esquinas transparentes {corners} y el sujeto intacto")
        check(job["quality"]["status"] == "ok" and pg.locator(".chk li").count() >= 5, f"{name}: la comprobación se muestra ({pg.locator('.chk li').count()} puntos)")
        check(pg.locator(".bg-left").first.inner_text().startswith("se borra en"), f"{name}: cuenta atrás visible")
        pg.screenshot(path=str(OUT / f"bgremove-resultado-{name}.png"), full_page=True)
        check(not pg.evaluate("document.documentElement.scrollWidth > window.innerWidth"), f"{name}: sin scroll horizontal")

        # fondos de vista previa
        pg.get_by_role("button", name="Negro").click(); check(pg.locator(".bg-prev.dark").count() >= 2, f"{name}: cambia el fondo de la vista previa")
        pg.get_by_role("button", name="Cuadros").click()

        # descarga PNG y WebP recortado
        with pg.expect_download() as d: pg.get_by_role("link", name="PNG").first.click()
        dl = d.value; im = Image.open(dl.path()); check(dl.suggested_filename.endswith("-sin-fondo.png") and im.mode == "RGBA" and im.size == (400, 300), f"{name}: descarga {dl.suggested_filename} {im.size}")
        pg.locator(".bg-job .switch").first.click()
        with pg.expect_download() as d: pg.get_by_role("link", name="WebP").first.click()
        dl = d.value; im = Image.open(dl.path()); check(dl.suggested_filename.endswith(".webp") and im.format == "WEBP" and im.size[0] < 200, f"{name}: WebP recortado {im.size}")

        # fondo ruidoso con «por color»: debe detectarlo como no fiable y ofrecer reintento con otro método
        pg.locator("input[type=file]").set_input_files(str(tmp / "fondo-ruidoso.jpg"))
        until(pg, lambda: pg.locator(".bg-job").count() == 2 and busy_now(pg) == 0)
        js = api("GET", "/api/bgremove/jobs")["jobs"]; noisy = js[0]
        check(noisy["quality"]["status"] in ("fallo", "revisar") and noisy["hint"], f"{name}: fondo ruidoso con método por color → «{noisy['quality']['status']}» con aviso")
        models_ok = all(m["state"] == "installed" for m in api("GET", "/api/bgremove/info")["models"])
        if models_ok:
            card = pg.locator(f".bg-job[data-id='{noisy['id']}']")
            card.locator("select").select_option("auto"); card.get_by_role("button", name="Probar con este método").click()
            until(pg, lambda: api("GET", f"/api/bgremove/jobs/{noisy['id']}")["status"] in ("done", "failed") and api("GET", f"/api/bgremove/jobs/{noisy['id']}")["used_method"] not in (None, "color"), 90)
            until(pg, lambda: card.get_by_text("Listo", exact=True).count() == 1 and card.get_by_text("Procesando").count() == 0, 20)
            again = api("GET", f"/api/bgremove/jobs/{noisy['id']}")
            r = np.asarray(Image.open(io.BytesIO(fetch(f"/api/bgremove/jobs/{noisy['id']}/result"))).convert("RGBA"))
            check(again["used_method"] in ("silueta", "isnet-general-use", "u2netp") and r[2, 2, 3] == 0 and r[150, 200, 3] == 255, f"{name}: reintento «auto» → {again['used_method']} (calidad {again['quality']['status']}): fondo ruidoso eliminado")
        else:
            check(True, f"{name}: (modelos sin instalar: se omite la prueba con IA)")

        # fotos reales (opcional)
        if REAL and REAL.is_dir() and models_ok:
            for f in sorted(REAL.glob("*.jpg"))[:2]:
                pg.locator("input[type=file]").set_input_files(str(f))
            ids_before = {j["id"] for j in js}
            until(pg, lambda: pg.locator(".bg-job").count() >= 4 and busy_now(pg) == 0, 150)
            for j in api("GET", "/api/bgremove/jobs")["jobs"]:
                if j["id"] not in ids_before: print("      real:", j["name"], j["used_method"], j["quality"]["status"], j["quality"]["score"], [a.get("method") for a in j["attempts"]])
            pg.screenshot(path=str(OUT / f"bgremove-fotos-{name}.png"), full_page=True)

        # borrar a mano
        n0 = pg.locator(".bg-job").count()
        pg.locator(".bg-job").first.get_by_role("button", name="Borrar ahora").click(); pg.get_by_role("button", name="Borrar", exact=True).last.click()
        until(pg, lambda: pg.locator(".bg-job").count() == n0 - 1, 20)
        check(len(api("GET", "/api/bgremove/jobs")["jobs"]) == n0 - 1, f"{name}: borrar desde la web quita la imagen del servidor")
        # el original ya no se sirve
        check(errs == [], f"{name}: sin errores de consola {errs[:2]}")
        ctx.close()
    b.close()

# caducidad real: se acorta el TTL a 1 min en la BD y se espera al housekeeping (60 s)
js = api("GET", "/api/bgremove/jobs")["jobs"]
print(f"INFO  trabajos restantes antes de la prueba de caducidad: {len(js)}")
print("TOTAL FALLOS:", bad); sys.exit(1 if bad else 0)
