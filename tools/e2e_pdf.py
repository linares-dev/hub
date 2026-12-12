"""E2E del módulo PDFs con Playwright: sube 2 PDFs, los une, comprueba la descarga y guarda capturas con datos."""
import sys, tempfile, os
from pathlib import Path
from playwright.sync_api import sync_playwright

BASE, OUT = sys.argv[1].rstrip("/"), Path(sys.argv[2]); OUT.mkdir(parents=True, exist_ok=True)

def pdf(pages):
    objs, kids = [], " ".join(f"{3 + i} 0 R" for i in range(pages))
    objs.append(b"<</Type/Catalog/Pages 2 0 R>>"); objs.append(f"<</Type/Pages/Kids[{kids}]/Count {pages}>>".encode())
    for _ in range(pages):
        objs.append(b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 200]>>")
    out, offs = b"%PDF-1.4\n", []
    for n, o in enumerate(objs, 1):
        offs.append(len(out)); out += b"%d 0 obj\n" % n + o + b"\nendobj\n"
    x = len(out); out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + b"".join(b"%010d 00000 n \n" % o for o in offs)
    return out + b"trailer\n<</Size %d/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, x)

tmp = Path(tempfile.mkdtemp())
(tmp / "informe-2026.pdf").write_bytes(pdf(2)); (tmp / "anexo.pdf").write_bytes(pdf(3)); (tmp / "falso.pdf").write_bytes(b"esto no es un pdf")
bad = 0
with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/chromium", args=["--no-sandbox"])
    for name, (w, h) in {"desktop": (1440, 900), "mobile": (390, 844)}.items():
        ctx = b.new_context(viewport={"width": w, "height": h}, accept_downloads=True, reduced_motion="reduce")
        pg = ctx.new_page(); errs = []
        pg.on("console", lambda m: errs.append(m.text) if m.type == "error" and "status of 4" not in m.text else None)
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(BASE + "/pdf", wait_until="networkidle")
        pg.locator("input[type=file]").set_input_files([str(tmp / "informe-2026.pdf"), str(tmp / "anexo.pdf")])
        pg.wait_for_timeout(200); pg.screenshot(path=str(OUT / f"pdf-datos-{name}.png"), full_page=True)
        with pg.expect_download() as d:
            pg.get_by_role("button", name="Procesar").click()
        dl = d.value; path = dl.path(); size = os.path.getsize(path)
        head = open(path, "rb").read(5)
        print(f"{name}: descarga {dl.suggested_filename} {size} bytes cabecera={head!r}")
        if head != b"%PDF-" or size < 200: bad += 1
        # archivo falso: error claro
        pg.locator("input[type=file]").set_input_files([str(tmp / "falso.pdf")])
        pg.get_by_role("button", name="Procesar").click(); pg.wait_for_selector(".toast.err", timeout=5000)
        print(f"{name}: aviso de error ->", pg.locator(".toast.err").first.inner_text().strip()[:90])
        pg.screenshot(path=str(OUT / f"pdf-error-{name}.png"))
        # dividir con rango inválido -> toast de error
        pg.get_by_role("tab", name="Dividir").click()
        pg.locator("input[type=file]").set_input_files([str(tmp / "anexo.pdf")]); pg.fill("input[placeholder='1-3,5,8-']", "9")
        pg.get_by_role("button", name="Procesar").click(); pg.wait_for_selector(".toast.err >> text=rango", timeout=5000)
        print(f"{name}: rango inválido -> error mostrado")
        if errs: print("errores de consola:", errs); bad += 1
        ctx.close()
    b.close()
sys.exit(1 if bad else 0)
