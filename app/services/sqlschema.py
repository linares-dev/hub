"""Análisis estático de scripts SQL para dibujar el esquema. NUNCA ejecuta nada: solo lee texto.

Extrae CREATE TABLE (columnas, claves primarias/foráneas, únicos, índices) y ALTER TABLE ... ADD (PK/FK/UNIQUE),
CREATE INDEX y CREATE VIEW (solo el nombre). Todo lo demás (INSERT, COPY, DROP, funciones, etc.) se ignora.
Dialectos reconocidos: MySQL/MariaDB, PostgreSQL, SQLite (y lo básico de SQL Server)."""
from __future__ import annotations

import re
from collections import defaultdict

PARSER_VERSION = 1
MAX_TABLES = 600
MAX_COLUMNS = 400

# ---------------------------------------------------------------- troceado en sentencias
# Los bucles internos están «desenrollados» ([^x]*(?:\\.[^x]*)*) para que una cadena sin cerrar no provoque
# retroceso catastrófico.
_Q_SQ_BS = r"'[^'\\]*(?:(?:\\.|'')[^'\\]*)*'"       # MySQL: la barra invertida escapa
_Q_SQ = r"'[^']*(?:''[^']*)*'"                       # estándar: solo '' escapa
_COMMON = r"""
  (?P<lc>--[^\n]*|\#[^\n]*)
 |(?P<bc>/\*.*?\*/)
 |(?P<dq>"[^"]*(?:""[^"]*)*")
 |(?P<bt>`[^`]*(?:``[^`]*)*`)
 |(?P<dol>\$(?:[A-Za-z_]\w*)?\$)
 |(?P<semi>;)
 |(?P<chunk>[^'"`;#/$\-]+)
 |(?P<other>.)
"""
_TOK = {
    True: re.compile(rf"(?P<sq>{_Q_SQ_BS})|{_COMMON}", re.X | re.S),
    False: re.compile(rf"(?P<sq>{_Q_SQ})|{_COMMON}", re.X | re.S),
}
_COPY_BLOCK = re.compile(r"^COPY\s[^\n]*FROM\s+stdin;[^\n]*\n.*?^\\\.[ \t]*$", re.M | re.S | re.I)
_INTERESTING = {"create", "alter"}


def detect_dialect(text: str) -> str:
    head = text[:200_000]
    if re.search(r"\bENGINE\s*=|AUTO_INCREMENT|mysqldump|MariaDB dump|/\*!\d{5}|\bUNSIGNED\b", head, re.I) or head.count("`") > 6:
        return "mysql"
    if re.search(r"PostgreSQL database dump|\bSERIAL\b|\bBIGSERIAL\b|::\w+|COPY\s+\S+.*FROM stdin|\bCREATE\s+SCHEMA\b|\bpg_catalog\b|\bGENERATED\b.*\bIDENTITY\b", head, re.I):
        return "postgres"
    if re.search(r"\bPRAGMA\b|\bAUTOINCREMENT\b|sqlite_sequence|WITHOUT ROWID", head, re.I):
        return "sqlite"
    if re.search(r"\bIDENTITY\s*\(|\bNVARCHAR\b|^\s*GO\s*$|\[dbo\]", head, re.I | re.M):
        return "sqlserver"
    return "generic"


def split_statements(text: str, dialect: str) -> list[str]:
    """Devuelve el texto (sin comentarios) de las sentencias CREATE/ALTER; descarta el resto al vuelo."""
    text = _COPY_BLOCK.sub("", text)
    tok = _TOK[dialect == "mysql"]
    out: list[str] = []
    cur: list[str] = []
    keep: bool | None = None            # None = aún no sabemos qué sentencia es
    first = ""
    pos, n = 0, len(text)
    while pos < n:
        m = tok.match(text, pos)
        if m is None:  # no debería ocurrir: «other» casa con cualquier carácter
            pos += 1
            continue
        pos = m.end()
        kind = m.lastgroup
        s = m.group()
        if kind in ("lc", "bc"):
            if keep:                    # los comentarios (también /*!40101 ... */ de MySQL) no son esquema
                cur.append(" ")
            continue
        if kind == "dol":               # $$ ... $$ o $tag$ ... $tag$ (cuerpos de funciones de PostgreSQL)
            end = text.find(s, pos)
            pos = n if end < 0 else end + len(s)
            if keep:
                cur.append("''")
            continue
        if kind == "semi":
            if keep and cur:
                out.append("".join(cur).strip())
            cur, keep, first = [], None, ""
            continue
        if keep is None:
            if kind in ("chunk", "other"):
                w = re.match(r"\s*([A-Za-z]+)", s)
                if w:
                    first = w.group(1).lower()
                    keep = first in _INTERESTING
                    if keep:
                        cur.append(s)
                # espacios en blanco iniciales: seguimos sin decidir
            else:
                keep = False            # empieza por una cadena o un identificador entre comillas: no nos interesa
            continue
        if keep:
            cur.append(s)
    if keep and cur:
        out.append("".join(cur).strip())
    return out


# ---------------------------------------------------------------- léxico de una sentencia
_ID_QUOTED = re.compile(r'`(?:[^`]|``)*`|"(?:[^"]|"")*"|\[[^\]]*\]')
_WORD = re.compile(r"[A-Za-z_À-￿0-9$@#][\w$@#À-￿]*")


def lex(s: str) -> list[tuple[str, str]]:
    """Tokens de una sentencia: ('id'|'word'|'paren'|'str'|'sym', texto). Un paréntesis equilibrado es un único token."""
    toks: list[tuple[str, str]] = []
    i, n = 0, len(s)
    while i < n:
        c = s[i]
        if c.isspace():
            i += 1
        elif c == "(":
            depth, j = 0, i
            while j < n:
                ch = s[j]
                if ch in "'\"`":
                    q = ch
                    j += 1
                    while j < n and s[j] != q:
                        j += 2 if (q == "'" and s[j] == "\\") else 1
                elif ch == "(":
                    depth += 1
                elif ch == ")":
                    depth -= 1
                    if depth == 0:
                        break
                j += 1
            toks.append(("paren", s[i + 1:j]))
            i = j + 1
        elif c == "'":
            j = i + 1
            while j < n:
                if s[j] == "\\":
                    j += 2
                    continue
                if s[j] == "'":
                    if j + 1 < n and s[j + 1] == "'":
                        j += 2
                        continue
                    break
                j += 1
            toks.append(("str", s[i + 1:j]))
            i = j + 1
        elif c in '`"[':
            m = _ID_QUOTED.match(s, i)
            if m:
                toks.append(("id", m.group()))
                i = m.end()
            else:
                toks.append(("sym", c))
                i += 1
        elif c == ".":
            toks.append(("sym", "."))
            i += 1
        else:
            m = _WORD.match(s, i)
            if m:
                toks.append(("word", m.group()))
                i = m.end()
            else:
                toks.append(("sym", c))
                i += 1
    return toks


def unq(t: str) -> str:
    if len(t) >= 2 and ((t[0], t[-1]) in (("`", "`"), ('"', '"'), ("[", "]"))):
        q = t[0]
        return t[1:-1].replace(q * 2, q) if q in "`\"" else t[1:-1]
    return t


def split_top(s: str, sep: str = ",") -> list[str]:
    """Parte por `sep` fuera de paréntesis y comillas."""
    parts, depth, cur, i, n = [], 0, [], 0, len(s)
    while i < n:
        c = s[i]
        if c in "'\"`":
            j = i + 1
            while j < n and s[j] != c:
                j += 2 if (c == "'" and s[j] == "\\") else 1
            cur.append(s[i:j + 1])
            i = j + 1
            continue
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
        if c == sep and depth == 0:
            parts.append("".join(cur))
            cur = []
        else:
            cur.append(c)
        i += 1
    if "".join(cur).strip():
        parts.append("".join(cur))
    return [p.strip() for p in parts if p.strip()]


def name_list(inner: str) -> list[str]:
    """Columnas de «(a, b DESC, `c`(10))» → ['a','b','c']."""
    out = []
    for part in split_top(inner):
        t = lex(part)
        if t and t[0][0] in ("id", "word"):
            out.append(unq(t[0][1]))
    return out


def read_name(toks: list[tuple[str, str]], i: int) -> tuple[str, str, int]:
    """Lee [esquema.]nombre desde toks[i]; devuelve (esquema, nombre, siguiente)."""
    parts = []
    while i < len(toks) and toks[i][0] in ("id", "word"):
        parts.append(unq(toks[i][1]))
        i += 1
        if i < len(toks) and toks[i] == ("sym", "."):
            i += 1
            continue
        break
    if not parts:
        return "", "", i
    return (parts[-2] if len(parts) > 1 else ""), parts[-1], i


def _kw(toks, i):
    return toks[i][1].upper() if 0 <= i < len(toks) and toks[i][0] == "word" else ""


# ---------------------------------------------------------------- CREATE TABLE
_COL_STOP = {"NOT", "NULL", "DEFAULT", "PRIMARY", "UNIQUE", "REFERENCES", "CHECK", "AUTO_INCREMENT", "AUTOINCREMENT", "GENERATED",
             "COLLATE", "COMMENT", "CONSTRAINT", "CHARSET", "AS", "IDENTITY", "ON", "KEY", "VISIBLE", "INVISIBLE", "STORED", "VIRTUAL"}
_TABLE_ITEM_START = {"PRIMARY", "FOREIGN", "UNIQUE", "KEY", "INDEX", "CONSTRAINT", "CHECK", "FULLTEXT", "SPATIAL", "EXCLUDE", "LIKE", "PERIOD"}


def _fk_actions(toks, i):
    on_del = on_upd = ""
    while i < len(toks):
        if _kw(toks, i) == "ON" and _kw(toks, i + 1) in ("DELETE", "UPDATE"):
            which = _kw(toks, i + 1)
            j = i + 2
            act = []
            while j < len(toks) and _kw(toks, j) in ("CASCADE", "RESTRICT", "SET", "NO", "ACTION", "NULL", "DEFAULT"):
                act.append(_kw(toks, j))
                j += 1
            if which == "DELETE":
                on_del = " ".join(act)
            else:
                on_upd = " ".join(act)
            i = j
        else:
            i += 1
    return on_del, on_upd


def _parse_references(toks, i):
    """toks[i] es REFERENCES. Devuelve (esquema, tabla, [cols], on_delete, on_update)."""
    sch, tbl, j = read_name(toks, i + 1)
    cols: list[str] = []
    if j < len(toks) and toks[j][0] == "paren":
        cols = name_list(toks[j][1])
        j += 1
    od, ou = _fk_actions(toks, j)
    return sch, tbl, cols, od, ou


def _new_table(schema: str, name: str) -> dict:
    return {"name": name, "schema": schema, "columns": [], "pk": [], "fks": [], "uniques": [], "indexes": [], "comment": ""}


def _col(t: dict, name: str) -> dict | None:
    low = name.lower()
    return next((c for c in t["columns"] if c["name"].lower() == low), None)


def _parse_column(item_toks, tbl: dict, issues: list) -> None:
    name = unq(item_toks[0][1])
    i = 1
    type_parts: list[str] = []
    while i < len(item_toks):
        kind, txt = item_toks[i]
        up = txt.upper() if kind == "word" else ""
        if kind == "word" and up in _COL_STOP:
            break
        if kind == "word" and up == "CHARACTER" and _kw(item_toks, i + 1) == "SET":
            break
        if kind == "paren":
            type_parts.append("(" + re.sub(r"\s+", "", txt) + ")")
        elif kind == "id" and txt.startswith("[") and txt.endswith("]") and type_parts:
            type_parts.append(txt)                       # sufijo de array de PostgreSQL: text[] / int[3]
        elif kind in ("word", "id"):
            type_parts.append(unq(txt))
        elif kind == "sym" and txt in "[]":
            type_parts.append(txt)
        else:
            break
        i += 1
    ctype = " ".join(type_parts).replace(" (", "(")
    ctype = re.sub(r"\s+\[", "[", ctype)
    col = {"name": name, "type": ctype or "?", "nullable": True, "pk": False, "unique": False, "auto": False, "default": None, "comment": ""}
    if re.match(r"(?i)(big|small)?serial\d*", ctype or ""):
        col["auto"] = True
        col["nullable"] = False
    while i < len(item_toks):
        kw = _kw(item_toks, i)
        if kw == "NOT" and _kw(item_toks, i + 1) == "NULL":
            col["nullable"] = False
            i += 2
        elif kw == "NULL":
            i += 1
        elif kw == "PRIMARY":
            col["pk"], col["nullable"] = True, False
            i += 2 if _kw(item_toks, i + 1) == "KEY" else 1
        elif kw == "UNIQUE":
            col["unique"] = True
            i += 2 if _kw(item_toks, i + 1) == "KEY" else 1
        elif kw in ("AUTO_INCREMENT", "AUTOINCREMENT"):
            col["auto"] = True
            i += 1
        elif kw == "IDENTITY" or (kw == "GENERATED" and "IDENTITY" in [_kw(item_toks, j) for j in range(i, min(i + 6, len(item_toks)))]):
            col["auto"] = True
            i += 1
        elif kw == "DEFAULT":
            j = i + 1
            val = []
            while j < len(item_toks) and _kw(item_toks, j) not in ("NOT", "NULL", "PRIMARY", "UNIQUE", "REFERENCES", "COMMENT", "CHECK", "COLLATE", "AUTO_INCREMENT", "ON", "CONSTRAINT"):
                k, tx = item_toks[j]
                val.append(("(" + tx + ")") if k == "paren" else ("'" + tx + "'") if k == "str" else unq(tx))
                j += 1
                if len(val) >= 4:
                    break
            col["default"] = " ".join(val)[:60] or None
            i = j
        elif kw == "COMMENT" and i + 1 < len(item_toks) and item_toks[i + 1][0] == "str":
            col["comment"] = item_toks[i + 1][1][:200]
            i += 2
        elif kw == "REFERENCES":
            sch, tgt, rcols, od, ou = _parse_references(item_toks, i)
            if tgt:
                tbl["fks"].append({"cols": [name], "ref_schema": sch, "ref_table": tgt, "ref_cols": rcols, "on_delete": od, "on_update": ou, "name": ""})
            i += 1
        else:
            i += 1
    if len(tbl["columns"]) >= MAX_COLUMNS:
        issues.append(("aviso", tbl["name"], "", f"la tabla tiene más de {MAX_COLUMNS} columnas; se muestran las primeras"))
        return
    if _col(tbl, name):
        issues.append(("error", tbl["name"], name, f"columna duplicada «{name}» en la tabla «{tbl['name']}»"))
        return
    tbl["columns"].append(col)


def _parse_table_constraint(toks, tbl: dict, issues: list) -> bool:
    """Interpreta PRIMARY KEY / FOREIGN KEY / UNIQUE / KEY / INDEX / CHECK. True si lo era."""
    i = 0
    cname = ""
    if _kw(toks, 0) == "CONSTRAINT":
        i = 1
        if i < len(toks) and toks[i][0] in ("id", "word") and _kw(toks, i) not in ("PRIMARY", "FOREIGN", "UNIQUE", "CHECK"):
            cname = unq(toks[i][1])
            i += 1
    kw = _kw(toks, i)
    if kw == "PRIMARY" and _kw(toks, i + 1) == "KEY":
        j = i + 2
        while j < len(toks) and toks[j][0] != "paren":
            j += 1
        if j < len(toks):
            tbl["pk"] = name_list(toks[j][1])
        return True
    if kw == "FOREIGN" and _kw(toks, i + 1) == "KEY":
        j = i + 2
        while j < len(toks) and toks[j][0] != "paren":
            j += 1
        cols = name_list(toks[j][1]) if j < len(toks) else []
        while j < len(toks) and _kw(toks, j) != "REFERENCES":
            j += 1
        if j < len(toks):
            sch, tgt, rcols, od, ou = _parse_references(toks, j)
            if tgt and cols:
                tbl["fks"].append({"cols": cols, "ref_schema": sch, "ref_table": tgt, "ref_cols": rcols, "on_delete": od, "on_update": ou, "name": cname})
        return True
    if kw in ("UNIQUE", "KEY", "INDEX", "FULLTEXT", "SPATIAL"):
        j = i + (1 if kw in ("UNIQUE", "FULLTEXT", "SPATIAL") else 0)
        if _kw(toks, j) in ("KEY", "INDEX"):
            j += 1
        iname = cname
        if j < len(toks) and toks[j][0] in ("id", "word") and _kw(toks, j) not in ("USING",):
            iname = unq(toks[j][1])
            j += 1
        while j < len(toks) and toks[j][0] != "paren":
            j += 1
        if j < len(toks):
            cols = name_list(toks[j][1])
            if cols:
                uniq = kw == "UNIQUE"
                tbl["indexes"].append({"name": iname, "cols": cols, "unique": uniq})
                if uniq:
                    tbl["uniques"].append(cols)
        return True
    return kw in ("CHECK", "EXCLUDE", "LIKE", "PERIOD")


def parse_create_table(stmt: str, issues: list) -> dict | None:
    toks = lex(stmt)
    i = 1                                        # tras CREATE
    while i < len(toks) and _kw(toks, i) in ("OR", "REPLACE", "TEMP", "TEMPORARY", "GLOBAL", "LOCAL", "UNLOGGED", "VIRTUAL", "EXTERNAL"):
        i += 1
    if _kw(toks, i) != "TABLE":
        return None
    i += 1
    if _kw(toks, i) == "IF" and _kw(toks, i + 1) == "NOT" and _kw(toks, i + 2) == "EXISTS":
        i += 3
    schema, name, i = read_name(toks, i)
    if not name:
        return None
    t = _new_table(schema, name)
    if i >= len(toks) or toks[i][0] != "paren":
        issues.append(("aviso", name, "", f"«{name}» se crea con LIKE/AS SELECT y no se puede dibujar con sus columnas"))
        return t
    for item in split_top(toks[i][1]):
        it = lex(item)
        if not it:
            continue
        first = _kw(it, 0)
        if first in _TABLE_ITEM_START and it[0][0] == "word":
            # una columna llamada «key»/«index» sin comillas es rara; con comillas llega como 'id' y va por la rama de columnas
            if _parse_table_constraint(it, t, issues):
                continue
        if it[0][0] in ("id", "word"):
            _parse_column(it, t, issues)
    # opciones tras el paréntesis: COMMENT='...'
    for j in range(i + 1, len(toks) - 1):
        if _kw(toks, j) == "COMMENT" and toks[j + 1][0] == "str":
            t["comment"] = toks[j + 1][1][:200]
        elif _kw(toks, j) == "COMMENT" and j + 2 < len(toks) and toks[j + 1] == ("sym", "=") and toks[j + 2][0] == "str":
            t["comment"] = toks[j + 2][1][:200]
    return t


# ---------------------------------------------------------------- ALTER TABLE / CREATE INDEX / VIEW
def apply_alter(stmt: str, tables: dict[str, dict]) -> None:
    toks = lex(stmt)
    i = 1
    if _kw(toks, i) != "TABLE":
        return
    i += 1
    while _kw(toks, i) in ("ONLY", "IF", "EXISTS"):
        i += 1
    _s, name, j = read_name(toks, i)
    t = tables.get(name.lower())
    if not t:
        return
    rest = stmt
    # recorta hasta después del nombre y reparte las acciones por comas de primer nivel
    m = re.search(r"\bADD\b", rest, re.I)
    if not m:
        return
    for act in split_top(rest[m.start():]):
        at = lex(act)
        if _kw(at, 0) != "ADD":
            continue
        at = at[1:]
        if at and _kw(at, 0) == "COLUMN":
            at = at[1:]
        first = _kw(at, 0)
        if first in ("CONSTRAINT", "PRIMARY", "FOREIGN", "UNIQUE", "KEY", "INDEX", "FULLTEXT"):
            _parse_table_constraint(at, t, [])
        elif first == "CHECK":
            continue
        elif at and at[0][0] in ("id", "word") and len(at) > 1:
            pass   # ADD columna: se ignora (los volcados la declaran en CREATE TABLE)


def apply_create_index(stmt: str, tables: dict[str, dict]) -> None:
    toks = lex(stmt)
    i = 1
    uniq = False
    if _kw(toks, i) == "UNIQUE":
        uniq = True
        i += 1
    if _kw(toks, i) != "INDEX":
        return
    i += 1
    if _kw(toks, i) == "CONCURRENTLY":
        i += 1
    if _kw(toks, i) == "IF":
        i += 3
    iname = ""
    if _kw(toks, i) != "ON":
        _s, iname, i = read_name(toks, i)
    if _kw(toks, i) != "ON":
        return
    i += 1
    if _kw(toks, i) == "ONLY":
        i += 1
    _s, tname, i = read_name(toks, i)
    t = tables.get(tname.lower())
    if not t:
        return
    while i < len(toks) and toks[i][0] != "paren":
        i += 1
    if i < len(toks):
        cols = name_list(toks[i][1])
        if cols:
            t["indexes"].append({"name": iname, "cols": cols, "unique": uniq})
            if uniq:
                t["uniques"].append(cols)


# ---------------------------------------------------------------- resultado final
def _norm_type(t: str) -> str:
    t = t.lower()
    t = re.sub(r"\(.*?\)", "", t)
    t = re.sub(r"\b(unsigned|zerofill|signed)\b", "", t).strip()
    groups = {"int": "int", "integer": "int", "int4": "int", "serial": "int", "mediumint": "int", "smallint": "int", "int2": "int", "tinyint": "int",
              "bigint": "bigint", "int8": "bigint", "bigserial": "bigint",
              "varchar": "text", "character varying": "text", "char": "text", "character": "text", "text": "text", "citext": "text", "nvarchar": "text", "mediumtext": "text", "longtext": "text", "tinytext": "text",
              "uuid": "uuid", "binary(16)": "uuid"}
    return groups.get(t, t)


def build(text: str) -> dict:
    """Analiza el script y devuelve el esquema, las relaciones y las recomendaciones."""
    dialect = detect_dialect(text)
    stmts = split_statements(text, dialect)
    issues: list[tuple[str, str, str, str]] = []
    tables: dict[str, dict] = {}
    order: list[dict] = []
    views: list[str] = []
    ignored = 0
    for s in stmts:
        kw = _kw(lex(s[:300]), 0)
        head = re.match(r"\s*CREATE\s+(?:OR\s+REPLACE\s+)?(?:(?:TEMP|TEMPORARY|GLOBAL|LOCAL|UNLOGGED|MATERIALIZED|UNIQUE)\s+)*(\w+)", s, re.I)
        what = head.group(1).upper() if head else ""
        if kw == "CREATE" and what == "TABLE":
            t = parse_create_table(s, issues)
            if t is None:
                continue
            key = t["name"].lower()
            if key in tables:
                issues.append(("error", t["name"], "", f"la tabla «{t['name']}» está definida más de una vez"))
                continue
            if len(order) >= MAX_TABLES:
                issues.append(("aviso", "", "", f"el script tiene más de {MAX_TABLES} tablas; se dibujan las primeras"))
                break
            tables[key] = t
            order.append(t)
        elif kw == "CREATE" and what in ("VIEW", "MATERIALIZED"):
            vt = lex(s)
            j = next((k for k, x in enumerate(vt) if _kw(vt, k) == "VIEW"), -1)
            if j >= 0:
                if _kw(vt, j + 1) == "IF":
                    j += 3
                _s, vn, _ = read_name(vt, j + 1)
                if vn:
                    views.append(vn)
        elif kw == "CREATE" and what in ("INDEX",):
            apply_create_index(s, tables)
        elif kw == "ALTER":
            apply_alter(s, tables)
        else:
            ignored += 1
    for t in order:                                   # clave primaria declarada en las columnas
        inline = [c["name"] for c in t["columns"] if c["pk"]]
        if inline and not t["pk"]:
            t["pk"] = inline
        for c in t["columns"]:
            c["pk"] = any(c["name"].lower() == p.lower() for p in t["pk"])
            if c["pk"]:
                c["nullable"] = False
        for u in t["uniques"]:
            if len(u) == 1 and _col(t, u[0]):
                _col(t, u[0])["unique"] = True
        for c in t["columns"]:
            if c["unique"] and not any(u == [c["name"]] for u in t["uniques"]):
                t["uniques"].append([c["name"]])
    return _finish(order, tables, views, dialect, len(stmts), ignored, issues)


def _finish(order, tables, views, dialect, nstmts, ignored, issues) -> dict:
    relations = []
    for t in order:
        for fk in t["fks"]:
            ref = tables.get(fk["ref_table"].lower())
            fk["resolved"] = ref is not None
            if ref and not fk["ref_cols"] and ref["pk"]:
                fk["ref_cols"] = list(ref["pk"][:len(fk["cols"])])
            for cn in fk["cols"]:
                c = _col(t, cn)
                if c:
                    c["fk"] = True
            one = any(sorted(u) == sorted(fk["cols"]) for u in t["uniques"]) or (sorted(t["pk"]) == sorted(fk["cols"]) and bool(t["pk"]))
            if ref:
                relations.append({"from": t["name"], "from_cols": fk["cols"], "to": ref["name"], "to_cols": fk["ref_cols"],
                                  "card": "1:1" if one else "N:1", "on_delete": fk["on_delete"], "on_update": fk["on_update"], "name": fk["name"], "suggested": False})
    recs = _recommend(order, tables, relations, issues)
    relations += _suggested(order, tables, relations)
    return {
        "version": PARSER_VERSION, "dialect": dialect,
        "tables": order, "relations": relations, "views": views[:200],
        "stats": {"statements": nstmts, "tables": len(order), "relations": sum(1 for r in relations if not r["suggested"]),
                  "suggested": sum(1 for r in relations if r["suggested"]), "columns": sum(len(t["columns"]) for t in order), "ignored": ignored},
        "recommendations": recs,
    }


_MONEY = re.compile(r"(price|precio|amount|importe|total|cost|coste|saldo|balance|salary|sueldo|tarifa|fee|tax|iva|impuesto)", re.I)


def _suggested(order, tables, relations) -> list[dict]:
    """Relaciones implícitas: columnas «x_id» / «id_x» sin FK cuya tabla «x» (o «xs») existe en el script."""
    have = {(r["from"].lower(), c.lower()) for r in relations for c in r["from_cols"]}
    out = []
    for t in order:
        for c in t["columns"]:
            if c.get("fk") or c["pk"] or (t["name"].lower(), c["name"].lower()) in have:
                continue
            m = re.match(r"^(.+?)_?id$", c["name"], re.I) or re.match(r"^id_?(.+)$", c["name"], re.I)
            if not m or not m.group(1):
                continue
            base = m.group(1).lower().strip("_")
            for cand in (base, base + "s", base + "es", base[:-1] if base.endswith("s") else "", base[:-3] + "y" if base.endswith("ies") else ""):
                ref = tables.get(cand) if cand else None
                if ref and ref is not t and ref["pk"]:
                    out.append({"from": t["name"], "from_cols": [c["name"]], "to": ref["name"], "to_cols": list(ref["pk"][:1]), "card": "N:1",
                                "on_delete": "", "on_update": "", "name": "", "suggested": True})
                    break
    return out


def _recommend(order, tables, relations, issues) -> list[dict]:
    recs: list[dict] = [{"level": lv, "table": tb, "column": co, "text": tx} for lv, tb, co, tx in issues]

    def add(level, table, column, text):
        recs.append({"level": level, "table": table, "column": column, "text": text})

    sugg_cols = set()
    for t in order:
        if not t["pk"]:
            add("aviso", t["name"], "", f"«{t['name']}» no tiene clave primaria: sin ella no hay forma fiable de identificar filas ni de referenciarlas.")
        for p in t["pk"]:
            if not _col(t, p):
                add("error", t["name"], p, f"la clave primaria de «{t['name']}» usa la columna «{p}», que no existe.")
        for ix in t["indexes"]:
            for cn in ix["cols"]:
                if not _col(t, cn):
                    add("error", t["name"], cn, f"el índice «{ix['name'] or '(sin nombre)'}» de «{t['name']}» usa la columna «{cn}», que no existe.")
        for fk in t["fks"]:
            label = ", ".join(fk["cols"])
            for cn in fk["cols"]:
                if not _col(t, cn):
                    add("error", t["name"], cn, f"la clave foránea de «{t['name']}» usa la columna «{cn}», que no existe.")
            ref = tables.get(fk["ref_table"].lower())
            if ref is None:
                add("error", t["name"], label, f"«{t['name']}.{label}» referencia a la tabla «{fk['ref_table']}», que no está definida en el script.")
                continue
            if fk["ref_cols"] and len(fk["ref_cols"]) != len(fk["cols"]):
                add("error", t["name"], label, f"la clave foránea «{t['name']}({label})» tiene {len(fk['cols'])} columna(s) y referencia a {len(fk['ref_cols'])}.")
            for a, b in zip(fk["cols"], fk["ref_cols"]):
                ca, cb = _col(t, a), _col(ref, b)
                if cb is None:
                    add("error", t["name"], a, f"«{t['name']}.{a}» referencia a «{ref['name']}.{b}», que no existe.")
                elif ca and _norm_type(ca["type"]) != _norm_type(cb["type"]):
                    add("error", t["name"], a, f"tipos distintos en la relación «{t['name']}.{a}» ({ca['type']}) → «{ref['name']}.{b}» ({cb['type']}): puede fallar o impedir el uso de índices.")
            if fk["ref_cols"] and ref["pk"] and sorted(x.lower() for x in fk["ref_cols"]) != sorted(x.lower() for x in ref["pk"]) \
                    and not any(sorted(u) == sorted(fk["ref_cols"]) for u in ref["uniques"]):
                add("aviso", t["name"], label, f"«{t['name']}.{label}» no apunta a la clave primaria ni a un único de «{ref['name']}»; PostgreSQL lo rechaza y es frágil en otros motores.")
            first = fk["cols"][0].lower()
            covered = (t["pk"] and t["pk"][0].lower() == first) or any(ix["cols"][0].lower() == first for ix in t["indexes"]) or any(u[0].lower() == first for u in t["uniques"])
            if not covered:
                add("mejora", t["name"], label, f"«{t['name']}.{label}» es clave foránea sin índice: los JOIN y los borrados en cascada recorrerán toda la tabla. Añade un índice.")
        ixs = [(ix, [c.lower() for c in ix["cols"]]) for ix in t["indexes"]]
        for a, ca in ixs:
            for b, cb in ixs:
                if a is not b and ca == cb[:len(ca)] and (len(ca) < len(cb) or (a["name"] > b["name"])) and not a["unique"]:
                    add("mejora", t["name"], "", f"el índice «{a['name'] or ', '.join(a['cols'])}» de «{t['name']}» es redundante: lo cubre «{b['name'] or ', '.join(b['cols'])}».")
                    break
        for c in t["columns"]:
            ty = c["type"].lower()
            if _MONEY.search(c["name"]) and re.match(r"(float|double|real)", ty):
                add("aviso", t["name"], c["name"], f"«{t['name']}.{c['name']}» guarda dinero como {c['type']}: los decimales binarios dan errores de redondeo. Usa DECIMAL/NUMERIC o enteros en céntimos.")
            if re.search(r"pass(word)?|contrase", c["name"], re.I) and re.match(r"(var)?char\((\d+)\)", ty):
                n = int(re.match(r"(?:var)?char\((\d+)\)", ty).group(1))
                if n < 60:
                    add("aviso", t["name"], c["name"], f"«{t['name']}.{c['name']}» tiene solo {n} caracteres: un hash seguro (bcrypt/argon2) no cabe. Si guardas contraseñas en claro, cámbialo.")
    # relaciones sugeridas y tablas aisladas
    sug = _suggested(order, tables, relations)
    for s in sug:
        sugg_cols.add((s["from"], s["from_cols"][0]))
        add("mejora", s["from"], s["from_cols"][0], f"«{s['from']}.{s['from_cols'][0]}» parece apuntar a «{s['to']}» pero no hay clave foránea. Declararla garantiza la integridad referencial.")
    linked = {r["from"] for r in relations} | {r["to"] for r in relations} | {s["from"] for s in sug} | {s["to"] for s in sug}
    if len(order) > 2:
        for t in order:
            if t["name"] not in linked:
                add("mejora", t["name"], "", f"«{t['name']}» no tiene ninguna relación con el resto: ¿falta una clave foránea o es una tabla independiente?")
    # ciclos entre tablas (sin contar auto-referencias)
    graph = defaultdict(set)
    for r in relations:
        if not r["suggested"] and r["from"] != r["to"]:
            graph[r["from"]].add(r["to"])
    seen, stack, cyc = set(), [], []

    def dfs(n):
        if cyc:
            return
        seen.add(n)
        stack.append(n)
        for m in sorted(graph.get(n, ())):
            if m in stack:
                cyc.extend(stack[stack.index(m):] + [m])
                return
            if m not in seen:
                dfs(m)
        stack.pop()

    for n in sorted(graph):
        if n not in seen:
            dfs(n)
    if cyc:
        add("aviso", cyc[0], "", "dependencia circular entre tablas: " + " → ".join(cyc) + ". Complica las cargas, los borrados y el orden de creación.")
    order_lv = {"error": 0, "aviso": 1, "mejora": 2}
    recs.sort(key=lambda r: (order_lv[r["level"]], r["table"].lower()))
    return recs[:500]
