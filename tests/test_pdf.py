import io
import zipfile

import pytest
from PIL import Image
from pypdf import PdfReader, PdfWriter

from app.security import resolve_inside, safe_filename
from app.services import pdfops


def make_pdf(pages=3, size=(200, 200)):
    w = PdfWriter()
    for i in range(pages):
        w.add_blank_page(width=size[0] + i, height=size[1])
    b = io.BytesIO()
    w.write(b)
    return b.getvalue()


def _build_text_pdf(text="Hola Hub"):
    stream = f"BT /F1 18 Tf 20 150 Td ({text}) Tj ET".encode()
    objs = [b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 300 300]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>",
            b"<</Length %d>>\nstream\n" % len(stream) + stream + b"\nendstream",
            b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>"]
    out, offs = b"%PDF-1.4\n", []
    for n, o in enumerate(objs, 1):
        offs.append(len(out))
        out += b"%d 0 obj\n" % n + o + b"\nendobj\n"
    x = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offs)
    return out + b"trailer\n<</Size %d/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, x)


TEXT_PDF = _build_text_pdf()


def pdf_file(name="a.pdf", data=None):
    return ("files", (name, data if data is not None else make_pdf(), "application/pdf"))


def png_bytes(color=(255, 0, 0), mode="RGB"):
    b = io.BytesIO()
    Image.new(mode, (40, 30), color).save(b, "PNG")
    return b.getvalue()


def jpg_bytes():
    b = io.BytesIO()
    Image.new("RGB", (50, 20), (0, 128, 255)).save(b, "JPEG")
    return b.getvalue()


def n_pages(data):
    return len(PdfReader(io.BytesIO(data)).pages)


def test_merge(client):
    r = client.post("/api/pdf/merge", files=[pdf_file("a.pdf", make_pdf(2)), pdf_file("b.pdf", make_pdf(3))])
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    assert n_pages(r.content) == 5


def test_merge_needs_two(client):
    assert client.post("/api/pdf/merge", files=[pdf_file()]).status_code == 422


def test_split_ranges_one_pdf(client):
    f = ("file", ("x.pdf", make_pdf(6), "application/pdf"))
    r = client.post("/api/pdf/split", files=[f], data={"ranges": "1-2,5,6-"})
    assert r.status_code == 200 and n_pages(r.content) == 4


def test_split_separate_zip(client):
    f = ("file", ("x.pdf", make_pdf(6), "application/pdf"))
    r = client.post("/api/pdf/split", files=[f], data={"ranges": "1-3,4-6", "separate": "true"})
    assert r.status_code == 200
    z = zipfile.ZipFile(io.BytesIO(r.content))
    assert len(z.namelist()) == 2 and all(n.endswith(".pdf") for n in z.namelist())
    assert all(n_pages(z.read(n)) == 3 for n in z.namelist())


@pytest.mark.parametrize("spec", ["", "0", "9", "3-1", "a", "1-2-3", "1,,2", "-", ",", "1;2", "../etc", "99999999999999999999"])
def test_split_rejects_bad_ranges(client, spec):
    f = ("file", ("x.pdf", make_pdf(6), "application/pdf"))
    assert client.post("/api/pdf/split", files=[f], data={"ranges": spec}).status_code == 422


def test_reorder_and_rotate(client):
    f = ("file", ("x.pdf", make_pdf(3), "application/pdf"))
    r = client.post("/api/pdf/reorder", files=[f], data={"order": "3@90,1,2@-90"})
    assert r.status_code == 200
    pages = PdfReader(io.BytesIO(r.content)).pages
    assert [int(p.mediabox.width) for p in pages] == [202, 200, 201]
    assert [p.get("/Rotate", 0) % 360 for p in pages] == [90, 0, 270]


@pytest.mark.parametrize("spec", ["", "4", "0", "1@45", "1@x", "x", "1,2,,3"])
def test_reorder_rejects_bad_order(client, spec):
    f = ("file", ("x.pdf", make_pdf(3), "application/pdf"))
    assert client.post("/api/pdf/reorder", files=[f], data={"order": spec}).status_code == 422


def test_extract_text(client):
    r = client.post("/api/pdf/extract-text", files=[("file", ("t.pdf", TEXT_PDF, "application/pdf"))])
    assert r.status_code == 200
    assert "Hola Hub" in r.json()["pages"][0]["text"]


def test_images_to_pdf_png_and_jpg(client):
    files = [("files", ("a.png", png_bytes(), "image/png")), ("files", ("b.jpg", jpg_bytes(), "image/jpeg")),
             ("files", ("c.png", png_bytes(mode="RGBA", color=(0, 0, 0, 0)), "image/png"))]
    r = client.post("/api/pdf/images-to-pdf", files=files)
    assert r.status_code == 200 and n_pages(r.content) == 3


def test_magic_bytes_beat_name_and_content_type(client):
    fake = ("files", ("evil.pdf", b"MZ\x90\x00 esto no es un pdf", "application/pdf"))
    assert client.post("/api/pdf/merge", files=[fake, pdf_file()]).status_code == 415
    png_as_pdf = ("files", ("x.pdf", png_bytes(), "application/pdf"))
    assert client.post("/api/pdf/merge", files=[png_as_pdf, pdf_file()]).status_code == 415
    pdf_as_img = ("files", ("x.png", make_pdf(), "image/png"))
    assert client.post("/api/pdf/images-to-pdf", files=[pdf_as_img]).status_code == 415
    ok = ("files", ("sin_extension.txt", make_pdf(), "text/plain"))
    assert client.post("/api/pdf/merge", files=[ok, pdf_file()]).status_code == 200


def test_corrupt_and_encrypted_pdfs_are_rejected(client):
    broken = b"%PDF-1.4\nesto esta roto"
    assert client.post("/api/pdf/merge", files=[("files", ("a.pdf", broken, "application/pdf")), pdf_file()]).status_code == 422
    w = PdfWriter(); w.add_blank_page(100, 100); w.encrypt("secreto")
    b = io.BytesIO(); w.write(b)
    assert client.post("/api/pdf/merge", files=[("files", ("e.pdf", b.getvalue(), "application/pdf")), pdf_file()]).status_code == 422


def test_upload_size_limit(client):
    big = make_pdf(1) + b"\n%" + b"0" * (6 * 1024 * 1024)
    r = client.post("/api/pdf/info", files=[("file", ("big.pdf", big, "application/pdf"))])
    assert r.status_code == 413


def test_info(client):
    r = client.post("/api/pdf/info", files=[("file", ("../../x y.pdf", make_pdf(4), "application/pdf"))])
    assert r.json() == {"name": "x_y.pdf", "pages": 4}


# --- anti path traversal ---
@pytest.mark.parametrize("raw,expected", [("../../etc/passwd", "passwd"), ("..\\..\\win.ini", "win.ini"), ("/abs/path/a b.pdf", "a_b.pdf"),
                                           ("", "archivo"), ("....", "archivo"), (".env", "env"), ("a\x00b.pdf", "a_b.pdf"), ("ñandú.pdf", "nandu.pdf")])
def test_safe_filename(raw, expected):
    assert safe_filename(raw) == expected


def test_resolve_inside(tmp_path):
    (tmp_path / "ok").mkdir()
    assert resolve_inside(tmp_path, "ok") == (tmp_path / "ok").resolve()
    for bad in ("..", "../x", "ok/../../x", "/etc/passwd"):
        with pytest.raises(Exception):
            resolve_inside(tmp_path, bad)
    (tmp_path / "link").symlink_to("/etc")
    with pytest.raises(Exception):
        resolve_inside(tmp_path, "link", "passwd")


@pytest.mark.parametrize("path", ["/static/../app/config.py", "/static/%2e%2e/app/config.py", "/static/..%2fapp/config.py",
                                  "/static/css/../../../etc/passwd", "/static//etc/passwd"])
def test_static_path_traversal(client, path):
    r = client.get(path)
    assert r.status_code in (400, 404) and "get_settings" not in r.text and "root:" not in r.text
