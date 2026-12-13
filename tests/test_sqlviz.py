import io
from pathlib import Path

import pytest

from app.services import sqlschema as S

HERE = Path(__file__).parent
MYSQL = (HERE.parent / "docs" / "ejemplo-tienda.sql").read_text(encoding="utf-8")
PG = (HERE / "fx_pg.sql").read_text(encoding="utf-8")
SQLITE = (HERE / "fx_sqlite.sql").read_text(encoding="utf-8")
API = "/api/sqlviz/scripts"


def tables(r):
    return {t["name"]: t for t in r["tables"]}


def rels(r):
    return {(x["from"], tuple(x["from_cols"]), x["to"], tuple(x["to_cols"]), x["card"]) for x in r["relations"] if not x["suggested"]}


# ------------------------------------------------------------ analizador
def test_mysql_dump():
    r = S.build(MYSQL)
    t = tables(r)
    assert r["dialect"] == "mysql" and set(t) == {"clientes", "categorias", "proveedores", "productos", "pedidos", "lineas_pedido", "resenas", "log_visitas", "cupones"}
    assert t["lineas_pedido"]["pk"] == ["pedido_id", "producto_id"] and t["clientes"]["comment"] == "Clientes registrados"
    cols = {c["name"]: c for c in t["clientes"]["columns"]}
    assert cols["id"]["pk"] and cols["id"]["auto"] and cols["id"]["type"] == "int unsigned" and not cols["id"]["nullable"] and cols["email"]["unique"]
    assert ("pedidos", ("cliente_id",), "clientes", ("id",), "N:1") in rels(r)
    assert ("categorias", ("padre_id",), "categorias", ("id",), "N:1") in rels(r)          # auto-referencia
    fk = next(f for f in t["pedidos"]["fks"] if f["cols"] == ["cliente_id"])
    assert fk["on_delete"] == "CASCADE" and fk["on_update"] == "CASCADE"
    # los INSERT (con ; y comillas dentro de cadenas) y el DROP no inventan tablas
    assert "viejo" not in t and "x" not in t


def test_postgres_dump():
    r = S.build(PG)
    t = tables(r)
    assert r["dialect"] == "postgres" and set(t) == {"usuarios", "perfiles", "mensajes"}      # CREATE TABLE dentro de $$..$$ y del COPY no cuenta
    assert t["usuarios"]["schema"] == "app" and t["usuarios"]["pk"] == ["id"]               # PK añadida con ALTER TABLE ONLY
    assert {c["name"]: c for c in t["usuarios"]["columns"]}["tags"]["type"] == "text[]"
    assert ("usuarios", ("perfil_id",), "perfiles", ("id",), "N:1") in rels(r)
    assert ("perfiles", ("usuario_id",), "usuarios", ("id",), "1:1") in rels(r)             # columna UNIQUE → 1:1
    assert ("mensajes", ("usuario_id",), "usuarios", ("id",), "N:1") in rels(r)
    assert {c["name"]: c for c in t["perfiles"]["columns"]}["id"]["auto"] is True            # bigserial
    assert r["views"] == ["v"] and any(i["name"] == "idx_email" and i["unique"] for i in t["usuarios"]["indexes"])


def test_sqlite_dump():
    r = S.build(SQLITE)
    t = tables(r)
    assert r["dialect"] == "sqlite" and set(t) == {"autor", "libro", "prestamo"}
    assert t["prestamo"]["pk"] == ["libro_id", "socio_id"]
    assert ("libro", ("autor_id",), "autor", ("id",), "N:1") in rels(r) and ("prestamo", ("libro_id",), "libro", ("id",), "N:1") in rels(r)


def test_recommendations():
    r = S.build(MYSQL)
    recs = {(x["level"], x["table"], x["column"]) for x in r["recommendations"]}
    assert ("error", "cupones", "campana") in recs                                           # FK a tabla y columna inexistentes
    assert ("aviso", "log_visitas", "") in recs                                              # sin clave primaria
    assert ("aviso", "productos", "precio") in recs                                          # dinero en float
    assert ("aviso", "clientes", "password") in recs                                         # contraseña en varchar(20)
    assert ("mejora", "resenas", "producto_id") in recs                                      # FK sin índice
    assert ("mejora", "pedidos", "cliente_id") not in recs                                   # esta sí tiene índice
    assert any(x["level"] == "mejora" and x["table"] == "productos" and x["column"] == "proveedor_id" for x in r["recommendations"])      # relación implícita
    assert [x["level"] for x in r["recommendations"]] == sorted((x["level"] for x in r["recommendations"]), key=["error", "aviso", "mejora"].index)


def test_type_mismatch_duplicates_and_cycle():
    r = S.build("""CREATE TABLE a (id int PRIMARY KEY, b_id int, FOREIGN KEY (b_id) REFERENCES b(id));
                   CREATE TABLE b (id bigint PRIMARY KEY, a_id int, FOREIGN KEY (a_id) REFERENCES a(id));
                   CREATE TABLE a (x int);
                   CREATE TABLE c (id int, id int);""")
    texts = " ".join(x["text"] for x in r["recommendations"])
    assert "tipos distintos" in texts and "definida más de una vez" in texts and "columna duplicada" in texts and "dependencia circular" in texts


def test_suggested_relations_are_marked_and_not_real():
    r = S.build("CREATE TABLE usuarios (id int PRIMARY KEY);\nCREATE TABLE pedido (id int PRIMARY KEY, usuario_id int, id_usuarios int);\nCREATE TABLE x (id int primary key);")
    sug = [x for x in r["relations"] if x["suggested"]]
    assert sug and all(s["to"] == "usuarios" and s["from"] == "pedido" for s in sug)
    assert r["stats"]["relations"] == 0 and r["stats"]["suggested"] == len(sug)


def test_tricky_text_does_not_hang_or_crash():
    nasty = ["CREATE TABLE t (a int, b varchar(10) DEFAULT 'x;y', /* ) */ c int -- )\n);",
             "CREATE TABLE u (a int" + "(" * 500, "CREATE TABLE v (a 'sin cerrar", "'" * 5000, "CREATE TABLE ´w´ (a int);", "/*" * 1000,
             "CREATE TABLE " + "x" * 100000, "$$" + "CREATE TABLE z (a int);", ";" * 10000, "\x00\x01"]
    for sql in nasty:
        S.build(sql)           # no debe lanzar ni quedarse colgado
    assert tables(S.build(nasty[0]))["t"]["columns"][1]["default"] == "'x;y'"


def test_big_script_is_fast():
    import time
    big = MYSQL + "INSERT INTO t VALUES " + ",".join("(%d,'a;b\\'c')" % i for i in range(150_000)) + ";"
    t0 = time.time()
    assert len(S.build(big)["tables"]) == 9
    assert time.time() - t0 < 5


# ------------------------------------------------------------ API
def up(client, name="tienda.sql", data=None, ctype="application/sql"):
    return client.post(API, files={"file": (name, io.BytesIO(data if data is not None else MYSQL.encode()), ctype)})


def test_upload_list_get_raw_delete(client):
    assert client.get(API).json() == {"scripts": []}
    r = up(client)
    assert r.status_code == 201
    m = r.json()
    assert m["tables_n"] == 9 and m["relations_n"] == 8 and m["dialect"] == "mysql" and m["duplicate"] is False and m["name"] == "tienda.sql"
    assert up(client).json()["duplicate"] is True and len(client.get(API).json()["scripts"]) == 1      # mismo contenido: no se guarda dos veces
    d = client.get(f"{API}/{m['id']}").json()
    assert len(d["schema"]["tables"]) == 9 and d["script"]["id"] == m["id"] and "content" not in d["script"]
    raw = client.get(f"{API}/{m['id']}/raw")
    assert raw.status_code == 200 and raw.text == MYSQL and raw.headers["content-type"].startswith("text/plain") and "attachment" in raw.headers["content-disposition"]
    assert client.delete(f"{API}/{m['id']}").status_code == 204
    assert client.get(API).json() == {"scripts": []} and client.get(f"{API}/{m['id']}").status_code == 404
    assert client.delete(f"{API}/{m['id']}").status_code == 404 and client.get(f"{API}/{m['id']}/raw").status_code == 404


def test_upload_rejections(client):
    assert up(client, data=b"").status_code == 422
    assert up(client, data=b"SELECT 1;").status_code == 422                                           # sin CREATE TABLE
    assert up(client, data=b"\x89PNG\r\n\x1a\n\x00\x00\x00").status_code == 415                        # binario
    assert up(client, data=b"PK\x03\x04" + bytes(range(256)) * 4).status_code == 415
    assert up(client, data=b"x" * (5 * 1024 * 1024 + 1)).status_code == 413                           # MAX_UPLOAD_MB=5 en los tests
    assert client.post(API).status_code == 422
    assert client.get(API).json() == {"scripts": []}                                                  # nada se guardó


def test_upload_limit_count_and_name_sanitised(client, monkeypatch):
    r = up(client, name="../../etc/pass wd?.sql", data=b"CREATE TABLE a (id int);")
    assert r.status_code == 201 and "/" not in r.json()["name"] and ".." not in r.json()["name"] and r.json()["name"].endswith(".sql")
    import app.routers.sqlviz as R
    monkeypatch.setattr(R, "MAX_SCRIPTS", 2)
    assert up(client, data=b"CREATE TABLE b (id int);").status_code == 201
    assert up(client, data=b"CREATE TABLE c (id int);").status_code == 409


def test_encodings(client):
    assert up(client, data="CREATE TABLE ñandú (id int);".encode("utf-16")).status_code == 201
    assert up(client, data="CREATE TABLE año (id int); -- é".encode("latin-1")).status_code == 201
    assert up(client, data=b"\xef\xbb\xbfCREATE TABLE bom (id int);").status_code == 201


def test_sql_is_never_executed(client, env):
    """Un script con sentencias destructivas solo se guarda y se dibuja: la BD del Hub sigue intacta."""
    evil = b"CREATE TABLE ok (id int);\nDROP TABLE sql_scripts;\nDELETE FROM schema_migrations;\nATTACH DATABASE '/tmp/x' AS x;\nPRAGMA writable_schema=1;"
    assert up(client, data=evil).status_code == 201
    assert client.get(API).json()["scripts"][0]["tables_n"] == 1
    from app import db
    c = db.connect()
    assert c.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0] >= 7
    c.close()


def test_allowlist_applies(make_client):
    from conftest import GRAFANA, OTHER, CADDY
    assert make_client(GRAFANA).get(API).status_code == 403 and make_client(OTHER).post(API).status_code == 403
    assert make_client(CADDY).get(API).status_code == 200
    assert make_client(CADDY).get("/sqlviz").status_code == 200                                        # ruta de la SPA


def test_info(client):
    assert client.get("/api/sqlviz/info").json() == {"max_mb": 5, "max_scripts": 50, "executes": False}
