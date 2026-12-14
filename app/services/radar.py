"""Radar: un solo motor que lee fuentes oficiales abiertas, filtra por reglas y palabras clave contra un perfil por categorías, y avisa de lo que encaja.

Sin LLM de pago ni datos personales: el perfil son categorías (banda de edad, empadronamiento, etc.). NIE, renta, importes, notas y discapacidad
no se piden ni se guardan; esos requisitos se comprueban a mano en cada convocatoria (se señalan como «a comprobar»).
Fuentes (todas con robots.txt respetado, caché y ritmo limitado): BOE (API de datos abiertos), BDNS/infosubvenciones (API), CIDO de la
Diputació de Barcelona (RSS y fichas; es donde se publica el BOPB y las convocatorias de las administraciones catalanas), datos abiertos de la
Generalitat (RAISC, cursos FPCAT del SOC y cursos de Conforcat). No se leen las webs del DOGC, del SOC ni del SEPE: su robots.txt lo prohíbe.
"""
from __future__ import annotations

import html
import json
import re
import unicodedata
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

from . import netfetch, push, scheduler

BOE_URL = "https://www.boe.es/datosabiertos/api/boe/sumario/{day}"
BDNS_URL = "https://www.infosubvenciones.es/bdnstrans/api/convocatorias/busqueda"
BDNS_VIEW = "https://www.infosubvenciones.es/bdnstrans/GE/es/convocatorias/{num}"
CIDO_FEED = "https://cido.diba.cat/rss/oposicions/obertes"
SOCRATA = "https://analisi.transparenciacatalunya.cat/resource/{ds}.json"
NOTIFY_MIN = 3                      # por debajo de esta puntuación sale en la lista pero no suena en el móvil
MAX_DETAIL = 15                     # fichas de CIDO que se leen por ejecución (una cada 3 s)

SOURCES = {
    "boe": ("BOE (sumario diario)", ["plazas", "ayudas", "formacion"], "oposiciones y concursos (II.B) y otras disposiciones (III)"),
    "bdns": ("BDNS (infosubvenciones)", ["ayudas", "formacion"], "convocatorias de ayudas y becas estatales, autonómicas y locales"),
    "cido": ("CIDO · Diputació de Barcelona (incluye el BOPB)", ["plazas"], "procesos selectivos abiertos de las administraciones catalanas, con grupo y titulación"),
    "raisc": ("RAISC · Generalitat (datos abiertos)", ["ayudas", "formacion"], "convocatorias de ayudas de la Generalitat y de entes locales catalanes"),
    "fpcat": ("Cursos del SOC (FPCAT, datos abiertos)", ["formacion"], "certificados de profesionalidad subvencionados, a quién van dirigidos, modalidad y centro"),
    "conforcat": ("Cursos de Conforcat (datos abiertos)", ["formacion"], "formación continua programada (familia Informàtica); mayoritariamente para personas ocupadas"),
}
NOT_AVAILABLE = [
    ("DOGC (web)", "su robots.txt prohíbe el rastreo (Disallow: /); sus convocatorias llegan por RAISC y CIDO, y el BOE recoge lo estatal"),
    ("SOC / Servei Públic d'Ocupació (web)", "su robots.txt prohíbe el rastreo; los cursos se leen del conjunto de datos abiertos FPCAT"),
    ("SEPE (web)", "su robots.txt prohíbe el rastreo; sin API pública para cursos"),
    ("BOPB (web)", "bop.diba.cat pide 10 s entre peticiones y no tiene API; sus anuncios de personal salen por el RSS de CIDO"),
    ("Vouchers de certificación (Microsoft, AWS, Cisco…)", "no existe fuente abierta ni API: se revisan a mano en las páginas oficiales (enlaces fijos abajo)"),
    ("Convocatorias de función pública de la Generalitat (dataset szwh-xrga)", "parado: última actualización el 2025-11-14; las plazas vivas salen por CIDO"),
]
MANUAL_LINKS = [("Microsoft Learn · certificaciones", "https://learn.microsoft.com/credentials/"), ("AWS Skill Builder", "https://skillbuilder.aws/"), ("Cisco Networking Academy", "https://www.netacad.com/")]

# ------------------------------------------------------------------ perfil (solo categorías)
PROFILE_DEFAULT = {"age_band": "20-30", "resident_cat": True, "renting": False, "civil": "casado", "soc_registered": True, "garantia_juvenil": "desconocido",
                   "working": False, "studying": "gs_daw_presencial", "title": "ts_asix", "groups_ok": ["B", "C1"]}
PROFILE_ENUMS = {"age_band": ["<20", "20-30", "31-35", ">35"], "civil": ["soltero", "casado", "pareja", "otro"], "garantia_juvenil": ["si", "no", "desconocido"],
                 "studying": ["no", "gs_daw_presencial", "gs_daw_distancia", "otro"], "title": ["ninguno", "ts_asix", "ts_otro", "universitario"]}
PROFILE_BOOLS = {"resident_cat", "renting", "soc_registered", "working"}
GROUPS = ["A1", "A2", "B", "C1", "C2", "E"]
FORBIDDEN = {"nie", "dni", "renta", "ingresos", "importe", "importes", "nota", "notas", "nota_media", "discapacidad", "edad", "fecha_nacimiento", "nombre", "apellidos", "direccion", "email", "correo", "telefono", "iban"}


def validate_profile(patch: dict) -> dict:
    out = {}
    for k, v in patch.items():
        if k in FORBIDDEN:
            raise ValueError(f"«{k}» no se guarda: el perfil solo admite categorías (esos requisitos se comprueban a mano en cada convocatoria)")
        if k not in PROFILE_DEFAULT:
            raise ValueError(f"campo de perfil desconocido: {k}")
        if k in PROFILE_BOOLS:
            if not isinstance(v, bool):
                raise ValueError(f"{k} debe ser verdadero o falso")
        elif k == "groups_ok":
            if not isinstance(v, list) or not v or any(g not in GROUPS for g in v):
                raise ValueError("groups_ok debe ser una lista con valores de " + ", ".join(GROUPS))
            v = sorted(set(v))
        elif v not in PROFILE_ENUMS[k]:
            raise ValueError(f"{k} debe ser uno de: " + ", ".join(PROFILE_ENUMS[k]))
        out[k] = v
    return out


def get_profile(conn) -> dict:
    p = dict(PROFILE_DEFAULT)
    for r in conn.execute("SELECT key, value FROM radar_profile"):
        if r["key"] in p:
            p[r["key"]] = json.loads(r["value"])
    return p


def put_profile(conn, patch: dict) -> dict:
    ok = validate_profile(patch)
    for k, v in ok.items():
        conn.execute("INSERT INTO radar_profile(key, value, updated_at) VALUES (?,?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
                     (k, json.dumps(v), iso(utcnow())))
    return get_profile(conn)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def iso(d: datetime) -> str:
    return d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"\s+", " ", s).strip()


# ------------------------------------------------------------------ reglas
TIC_RX = re.compile(r"informatic|\btic\b|tecnologi\w* de la informacio|sistemes? (informatic|d'informatic)|administrador\w* de sistem|xarxes? (informatic|de comunicaci)|redes (informatic|de datos|de comunicaci)|"
                    r"ciberseguridad|ciberseguretat|telecomunicaci|programador|soporte (informatic|tecnico|a usuari)|suport (informatic|tecnic|a usuari)|microinformatica|desenvolupador|desarrollador|devops|helpdesk|ofimatica")
GROUP_RX = re.compile(r"\b(?:grup|grupo|subgrup|subgrupo)\s*(?:de (?:titulacio\w*|clasificacion))?\s*[:\-]?\s*(a1|a2|b|c1|c2|e|ap)\b")
GROUP_LEAD_RX = re.compile(r"^(a1|a2|a|b|c1|c2|c|e|ap)\b\s*(?:[-/]|$)")
OTHER_CCAA = ("galicia", "andalucia", "madrid", "pais vasco", "euskadi", "valenciana", "aragon", "castilla", "navarra", "canarias", "illes balears", "baleares", "extremadura",
              "region de murcia", "principado de asturias", "cantabria", "la rioja", "ceuta", "melilla")
CAT_WORDS = ("cataluna", "catalunya", "barcelona", "generalitat")
STUDY_RX = re.compile(r"\bbecas?\b|beques?|\bestudiants?\b|\bestudiantes\b|alumn[eo]s? de (formacion|formacio) professional|formacion profesional|ciclos? formativ|\bfp\b|formacio professional|cicles formatius|formacio per a l.ocupacio|formacion para el empleo")
TRAIN_RX = re.compile(r"formacion (continua|digital|profesional|para el empleo)|formacio (continua|digital|professional|ocupacional)|competencies digitals|competencias digitales|certificaci|capacitacion|cursos? gratuit|bono (formacion|digital)")
YOUTH_RX = re.compile(r"jovenes|joves|garantia juvenil|emancipaci")
HOUSE_RX = re.compile(r"alquiler|lloguer|vivienda|habitatge")
AID_RX = re.compile(r"\bbecas?\b|beques?|ayudas?|ajuts?|subvencion|subvencio|bono|bonus")
KIDS_RX = re.compile(r"escola municipal|escuela municipal|escola de musica|escuela de musica|instruments?\b|musica|dansa|esportiu|deportiv|comedor|libros de texto|llibres de text|infantil|primaria|secundaria obligatoria|\beso\b|guarder|escola bressol|menors|alumnado de (educacion )?(infantil|primaria)|transporte escolar|material escolar")
COMPANY_RX = re.compile(r"projectes? de recerca|proyectos? de investigacion|empresas?|autonomos|entidades|asociaciones|ayuntamientos|cooperacion al desarrollo|agricultor|ganader|pesca|investigacion|centros (educativos|docentes)|entitats|empreses|associacions|ajuntaments|cooperacio")
UNIV_RX = re.compile(r"universitari|universitat|universidad|grado universitario|\bgrados?\b|\bmaster\b|doctorad|postgrado|postgrau|tercer ciclo")
GJ_RX = re.compile(r"garantia juvenil")
PROCESS_RX = re.compile(r"relacion (provisional|definitiva)|personas admitidas|admitidos y excluidos|rectificacion|correccion de errores|designa al tribunal|lugar de celebracion|resultado|nombramiento|calendario|aprueba la lista|se publica la lista|desierto|anula")
INTERNAL_RX = re.compile(r"provision de puestos|concurso (de meritos|especifico|general) para la provision|libre designacion|comision de servicios|movilidad")
GRANTED_RX = re.compile(r"se concede|se otorga|s.atorga|es concedeix|resolucion de concesion|resolucio de concessio|adjudicacion")
LOCAL_ORG_RX = re.compile(r"ajuntament|ayuntamiento|consell comarcal|diputacio|mancomunitat|consorci|ens local")
AGE_RX = re.compile(r"(?:menores de|hasta|fins a|menors de)\s*(\d{2})\s*anos|(\d{2})\s*anys")
FAMILY_RX = re.compile(r"unidad familiar|unitat familiar|nivel de renta|nivell de renda|renta familiar|ingresos")


def extract_groups(*texts: str) -> set[str]:
    found = set()
    for t in texts:
        n = norm(t)
        for m in GROUP_RX.finditer(n):
            found.add(m.group(1).upper())
        m = GROUP_LEAD_RX.match(n)
        if m:
            found.add(m.group(1).upper())
    return found


def _norm_group(g: str) -> str:
    return {"A": "A1", "AP": "E"}.get(g, g)


def eval_plaza(it: dict, profile: dict) -> dict:
    text = norm(f"{it['title']} {it.get('org', '')} {it.get('text', '')}")
    reasons, flags, score = [], [], 2
    if not TIC_RX.search(text):
        return {"topic": False}
    reasons.append("plaza TIC (informática, sistemas, redes o soporte)")
    # territorio (CIDO es solo Cataluña; el BOE mezcla todo el Estado)
    if it["source"] == "boe":
        org = norm(it.get("org", ""))
        if any(c in org for c in OTHER_CCAA) and not any(w in text for w in CAT_WORDS):
            return _v("discarded", "plazas", 0, reasons + ["administración de otra comunidad autónoma"], flags)
        if ("administracion local" in org or "universidad" in org or "universidades" in org) and not any(w in text for w in CAT_WORDS):
            return _v("discarded", "plazas", 0, reasons + ["administración local o universidad fuera de Cataluña"], flags)
    if it["source"] == "boe":
        if PROCESS_RX.search(text) and "por la que se convoca" not in text:
            return _v("discarded", "plazas", 0, reasons + ["es un trámite de un proceso ya convocado (admitidos, rectificación, tribunal…), no una convocatoria nueva"], flags)
        if INTERNAL_RX.search(text):
            return _v("discarded", "plazas", 0, reasons + ["provisión interna de puestos entre funcionarios, no es acceso libre"], flags)
        if "convoca" not in text:
            return _v("discarded", "plazas", 0, reasons + ["no es una convocatoria"], flags)
    groups = {_norm_group(g) for g in extract_groups(it.get("group", ""), it["title"])}
    ok = {_norm_group(g) for g in profile["groups_ok"]}
    if groups:
        if groups & ok:
            reasons.append("grupo " + "/".join(sorted(groups & ok)) + " compatible con tu perfil"); score += 3
        else:
            return _v("discarded", "plazas", 0, reasons + [f"exige grupo {'/'.join(sorted(groups))}; solo aceptas {'/'.join(sorted(ok))}"], flags)
    else:
        flags.append("el grupo no aparece en el listado: compruébalo en las bases (solo B o C1)")
    tit = norm(it.get("degree", ""))
    if tit and ("grau universitari" in tit or "titulacio universitaria" in tit or "grado universitario" in tit) and not groups & ok:
        return _v("discarded", "plazas", 0, reasons + ["exige titulación universitaria"], flags)
    if it["source"] == "boe" and not any(w in text for w in CAT_WORDS):
        flags.append("plaza estatal: el BOE no indica la provincia en el titular; comprueba el destino")
    if GJ_RX.search(text):
        flags.append("menciona Garantía Juvenil (tu perfil: " + profile["garantia_juvenil"] + ")")
    if it["source"] == "cido":
        score += 1
    flags.append("plazo y requisitos concretos: léelos en la convocatoria")
    return _v("match", "plazas", score, reasons, flags)


def _v(status, kind, score, reasons, flags):
    return {"topic": True, "status": status, "kind": kind, "score": score, "reasons": reasons, "flags": flags}


def eval_ayuda(it: dict, profile: dict) -> dict:
    text = norm(f"{it['title']} {it.get('text', '')}")
    is_aid = bool(AID_RX.search(text))
    study, train, youth, house = bool(STUDY_RX.search(text)), bool(TRAIN_RX.search(text)), bool(YOUTH_RX.search(text)), bool(HOUSE_RX.search(text))
    if not is_aid or not (study or train or house):
        return {"topic": False}
    kind = "formacion" if train and not study else "ayudas"
    reasons, flags, score = [], [], 0
    if GRANTED_RX.search(text) and "convoca" not in text:
        return _v("discarded", kind, 0, ["es la resolución de una concesión ya hecha, no una convocatoria abierta"], flags)
    if study:
        reasons.append("beca o ayuda de estudios/FP"); score += 2
    if train:
        reasons.append("formación (continua, digital o para el empleo)"); score += 2
    if youth:
        reasons.append("dirigida a jóvenes"); score += 1
    if re.search(r"informatic|\basix\b|\bdaw\b|ciclos? formativ|cicles formatius|formacion profesional|formacio professional|\bfp\b", text):
        reasons.append("encaja con tu FP (ASIX/DAW)"); score += 3
    if house and not (study or train):
        kind = "ayudas"
        if not profile["renting"]:
            return _v("discarded", kind, 0, ["ayuda de alquiler o vivienda"] + ["tu perfil no alquila"], flags)
        reasons.append("ayuda de alquiler o vivienda")
    if KIDS_RX.search(text):
        return _v("discarded", kind, 0, reasons + ["dirigida a alumnado de infantil, primaria o ESO (comedor, libros…)"], flags)
    if COMPANY_RX.search(text) and not study:
        return _v("discarded", kind, 0, reasons + ["dirigida a empresas, entidades o ayuntamientos, no a personas"], flags)
    if UNIV_RX.search(text) and not re.search(r"formacion profesional|formacio professional|ciclos? formativ|cicles formatius|\bfp\b", text):
        return _v("discarded", kind, 0, reasons + ["estudios universitarios; tu perfil es FP (ASIX/DAW)"], flags)
    # territorio (BDNS informa del nivel; el resto de fuentes ya es Cataluña o Estado)
    org = norm(it.get("org", ""))
    if not it.get("level1") and LOCAL_ORG_RX.search(org) and "barcelona" not in org:
        return _v("discarded", kind, 0, reasons + [f"convocada por «{it.get('org', '')[:50]}», fuera de Barcelona"], flags)
    n1, n2, n3 = norm(it.get("level1", "")), norm(it.get("level2", "")), norm(it.get("level3", ""))
    if n1:
        if n1 == "autonomica" and "catalu" not in n2 + n3:
            return _v("discarded", kind, 0, reasons + [f"autonómica de {it.get('level2', '?').title()}, no de Cataluña"], flags)
        if n1 == "local" and "barcelona" not in n2 + n3:
            return _v("discarded", kind, 0, reasons + [f"ayuda local de {it.get('level2', '?').title()}, no de Barcelona"], flags)
        reasons.append({"estatal": "ámbito estatal", "autonomica": "de la Generalitat", "local": "del ámbito de Barcelona"}.get(n1, "ámbito " + n1))
        score += 1
    if GJ_RX.search(text):
        flags.append("menciona Garantía Juvenil (tu perfil: " + profile["garantia_juvenil"] + ")")
    am = AGE_RX.search(text)
    if am:
        flags.append(f"tiene un requisito de edad ({am.group(0)}): tu banda es {profile['age_band']}")
    if FAMILY_RX.search(text):
        flags.append("depende de la unidad familiar o de la renta: lo compruebas tú (no se guarda)")
    if it.get("deadline"):
        reasons.append(f"plazo hasta {it['deadline'][:10]}")
    elif it.get("deadline_text"):
        flags.append(f"plazo según la fuente: «{it['deadline_text']}»")
    return _v("match", kind, score, reasons, flags)


IFC_RX = re.compile(r"informatic|xarxes (informatiques|de comunicaci|i sistemes)|ciberseguretat|\bcloud\b|\blinux\b|\bpython\b|\baws\b|\bcisco\b|\bmicrosoft\b|virtualitzaci|bases? de dades|devops|ofimatica|seguretat informatica|desenvolupament (web|d.aplicacions|de programari|de software)|programacio (web|orientada|en )|administracio de sistemes|sistemes (operatius|microinformatics)")


def eval_curso(it: dict, profile: dict) -> dict:
    text = norm(f"{it['title']} {it.get('text', '')} {it.get('family', '')}")
    if not (it.get("ifc") or IFC_RX.search(text)):
        return {"topic": False}
    reasons, flags, score = ["curso de informática y comunicaciones"], [], 3
    dest = norm(it.get("target", ""))
    if "desocupa" in dest or "demandant" in dest or "no ocupad" in dest or "atur" in dest:
        if profile["soc_registered"]:
            reasons.append("dirigido a demandantes de empleo y estás inscrito en el SOC"); score += 2
        else:
            return _v("discarded", "formacion", 0, reasons + ["exige estar inscrito como demandante de empleo (SOC) y tu perfil no lo está"], flags)
    elif "ocupad" in dest:
        if profile["working"]:
            reasons.append("dirigido a personas ocupadas y tu perfil trabaja"); score += 1
        else:
            return _v("discarded", "formacion", 0, reasons + ["dirigido a personas trabajadoras ocupadas; tu perfil no trabaja"], flags)
    else:
        flags.append("a quién va dirigido: no consta, compruébalo")
    mod = norm(it.get("modality", ""))
    muni = str(it.get("municipality", "") or "")
    if "teleformaci" in mod or "online" in mod or "distancia" in mod:
        reasons.append("modalidad a distancia"); score += 1
    elif muni and not muni.startswith("08"):
        return _v("discarded", "formacion", 0, reasons + [f"presencial fuera de la provincia de Barcelona ({it.get('city', muni)})"], flags)
    elif muni:
        reasons.append(f"presencial en la provincia de Barcelona ({it.get('city', muni)})")
    price = str(it.get("price", "")).strip()
    if it.get("funded") is False or (price and price not in ("0", "0.0", "0,00")):
        flags.append(f"puede tener coste ({price or 'precio no indicado'})")
    else:
        reasons.append("gratuito/subvencionado"); score += 1
    start = it.get("start", "")
    if start[:4].isdigit() and start[:10] < f"{scheduler.now():%Y-%m-%d}":
        flags.append(f"ya empezó el {start[:10]}: pregunta si aún hay plazas")
    return _v("match", "formacion", score, reasons, flags)


def evaluate(it: dict, profile: dict) -> dict:
    return {"plaza": eval_plaza, "ayuda": eval_ayuda, "curso": eval_curso}[it["rule"]](it, profile)


# ------------------------------------------------------------------ adaptadores
def _aslist(x):
    return x if isinstance(x, list) else ([] if x is None else [x])


def fetch_boe(day: str) -> list[dict]:
    r = netfetch.fetch(BOE_URL.format(day=day), headers={"Accept": "application/json"}, ttl=3 * 3600, source="boe", respect_robots=True, timeout=45)
    if r.status == 404:
        return []                                         # sin BOE ese día (domingo o festivo)
    d = r.json()
    out = []
    for dia in _aslist(d["data"]["sumario"]["diario"]):
        for sec in _aslist(dia.get("seccion")):
            if sec.get("codigo") not in ("2B", "3"):
                continue
            for dep in _aslist(sec.get("departamento")):
                for ep in _aslist(dep.get("epigrafe")):
                    for item in _aslist(ep.get("item")):
                        ident = item.get("identificador")
                        if not ident:
                            continue
                        url = item.get("url_html") or (item.get("url_pdf") or {}).get("texto") or f"https://www.boe.es/diario_boe/txt.php?id={ident}"
                        out.append({"uid": f"boe:{ident}", "source": "boe", "rule": "plaza" if sec["codigo"] == "2B" else "ayuda", "title": item.get("titulo", ""), "url": url,
                                    "org": dep.get("nombre", ""), "published": f"{day[:4]}-{day[4:6]}-{day[6:]}", "text": ep.get("nombre", "")})
    return out


def fetch_bdns(since: datetime) -> list[dict]:
    params = {"page": 0, "pageSize": 500, "order": "fechaRecepcion", "direccion": "desc", "vpd": "GE", "fechaDesde": f"{since:%d/%m/%Y}"}
    r = netfetch.fetch(BDNS_URL, params=params, headers={"Accept": "application/json"}, ttl=2 * 3600, source="bdns", respect_robots=True, timeout=45)
    out = []
    for c in r.json().get("content", []):
        num = str(c.get("numeroConvocatoria") or c.get("id"))
        out.append({"uid": f"bdns:{num}", "source": "bdns", "rule": "ayuda", "title": c.get("descripcion") or "", "url": BDNS_VIEW.format(num=num), "org": c.get("nivel3") or c.get("nivel2") or "",
                    "published": c.get("fechaRecepcion"), "level1": c.get("nivel1") or "", "level2": c.get("nivel2") or "", "level3": c.get("nivel3") or ""})
    return out


def parse_cido_feed(xml_bytes: bytes) -> list[dict]:
    head = xml_bytes[:4096].decode("utf-8", "replace").upper()
    if "<!DOCTYPE" in head or "<!ENTITY" in head:
        raise netfetch.FetchError("RSS con DTD rechazado")
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError as exc:
        raise netfetch.FetchError(f"RSS de CIDO no válido: {exc}")
    out = []
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        link = (it.findtext("link") or "").strip()
        desc = it.findtext("description") or ""
        ref = re.search(r"Número de referència:\s*</strong>\s*([^<\s]+)", desc)
        ens = re.search(r"Ens:\s*</strong>\s*([^<]+)", desc)
        if not title or not link.startswith(("http://cido.diba.cat/", "https://cido.diba.cat/")):
            continue
        out.append({"uid": f"cido:{ref.group(1) if ref else link.rsplit('/', 2)[-2]}", "source": "cido", "rule": "plaza", "title": html.unescape(title), "url": link.replace("http://", "https://", 1),
                    "org": html.unescape(ens.group(1).strip()) if ens else "", "published": None})
    return out


def parse_cido_ficha(page: str) -> dict:
    t = re.sub(r"<(script|style)[^>]*>.*?</\1>", "", page, flags=re.S | re.I)
    t = re.sub(r"</(p|div|li|tr|h\d|dt|dd|th|td|label|span)>", "\n", t, flags=re.I)
    lines = [x.strip() for x in html.unescape(re.sub(r"<[^>]+>", "", t)).split("\n") if x.strip()]
    want = {"Grup de titulació o assimilat": "group", "Titulació requerida": "degree", "Sistema de selecció": "system", "Tipus de personal": "staff"}
    out = {}
    for i, ln in enumerate(lines[:-1]):
        if ln in want and want[ln] not in out:
            out[want[ln]] = lines[i + 1]
    return out


def fetch_cido() -> list[dict]:
    r = netfetch.fetch(CIDO_FEED, ttl=3 * 3600, source="cido", respect_robots=True, timeout=45)
    items = parse_cido_feed(r.body)
    detail = 0
    for it in items:
        if TIC_RX.search(norm(it["title"])) and detail < MAX_DETAIL:
            detail += 1
            try:
                f = parse_cido_ficha(netfetch.fetch(it["url"], ttl=7 * 86400, source="cido", respect_robots=True, timeout=30).text())
            except netfetch.FetchError:
                continue
            it["group"], it["degree"], it["text"] = f.get("group", ""), f.get("degree", ""), f"{f.get('system', '')} {f.get('staff', '')}"
    return items


def _socrata(ds: str, params: dict, source: str):
    r = netfetch.fetch(SOCRATA.format(ds=ds), params=params, ttl=3 * 3600, source=source, respect_robots=True, timeout=60)
    return r.json()


def parse_deadline(txt: str | None) -> tuple[str | None, str | None]:
    """Devuelve (fecha ISO, texto libre). El RAISC mezcla fechas (dd/mm/aaaa o aaaa-mm-dd) con frases como «Durant els 10 dies…»."""
    t = (txt or "").strip()
    if not t:
        return None, None
    m = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", t) or re.fullmatch(r"(\d{1,2})-(\d{1,2})-(\d{4})", t)
    if m:
        return f"{m.group(3)}-{int(m.group(2)):02d}-{int(m.group(1)):02d}", None
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}.*", t):
        return t[:10], None
    return None, t[:120]


def fetch_raisc() -> list[dict]:
    cols = "codi_bdns,t_tol_convocat_ria_catal,entitat_oo_aa_o_departament_1,tipus_de_beneficiaris,data_inici_presentaci_sol,data_fi_presentaci_sol,url_catala_bases_reg,finalitat_rais,subfinalitat"
    rows = _socrata("khxn-nv6a", {"$select": cols, "$where": "any_de_la_convocat_ria >= '2026' AND tipus_de_beneficiaris like '%físiques%'", "$order": ":updated_at DESC", "$limit": 1500}, "raisc")
    out = []
    for r in rows:
        num = r.get("codi_bdns")
        if not num:
            continue
        fin, fin_txt = parse_deadline(r.get("data_fi_presentaci_sol"))
        if fin and fin < f"{scheduler.now():%Y-%m-%d}":
            continue                                        # plazo ya cerrado
        out.append({"uid": f"bdns:{num}", "source": "raisc", "rule": "ayuda", "title": r.get("t_tol_convocat_ria_catal", ""), "url": BDNS_VIEW.format(num=num), "org": r.get("entitat_oo_aa_o_departament_1", ""),
                    "published": parse_deadline(r.get("data_inici_presentaci_sol"))[0], "deadline": fin, "deadline_text": fin_txt, "text": f"{r.get('finalitat_rais') or ''} {r.get('subfinalitat') or ''}"})
    return out


def fetch_fpcat() -> list[dict]:
    rows = _socrata("x2rn-i8ss", {"$limit": 2000}, "fpcat")
    out = []
    for r in rows:
        pre = (r.get("preinscripcio") or {}).get("url") if isinstance(r.get("preinscripcio"), dict) else None
        out.append({"uid": f"fpcat:{r.get('codicurs')}", "source": "fpcat", "rule": "curso", "title": r.get("nomcurs", ""), "url": pre or r.get("web") or "https://serveiocupacio.gencat.cat/",
                    "org": r.get("nomcentre", ""), "published": None, "ifc": str(r.get("codiarea", "")).upper().startswith("IFC"), "target": r.get("personesdest", ""), "modality": r.get("nommodalitat", ""),
                    "municipality": r.get("codimunicipi", ""), "city": r.get("nomcentre", ""), "price": r.get("importe", ""), "funded": r.get("financiacio") == "Sí", "start": r.get("datainici", ""),
                    "family": r.get("codiarea", ""), "text": f"{r.get('titulacio', '')} {r.get('paraulesclau', '')}", "duration": r.get("duradacurs")})
    return out


def fetch_conforcat() -> list[dict]:
    rows = _socrata("jdcj-za6r", {"$where": "fam_lia_professional like 'Inform%'", "$limit": 3000}, "conforcat")
    out = []
    for r in rows:
        pre = r.get("preinscripci_oferta_curs")
        pre = pre.get("url") if isinstance(pre, dict) else pre
        out.append({"uid": f"conforcat:{r.get('codi_oferta_curs_centre') or r.get('codicurs')}", "source": "conforcat", "rule": "curso", "title": r.get("nom_del_curs", ""),
                    "url": pre if isinstance(pre, str) and pre.startswith("http") else "https://conforcat.gencat.cat/", "org": r.get("nom_centre", ""), "published": None, "ifc": True,
                    "target": r.get("persones_destinat_ries", ""), "modality": r.get("modalitat_oferta_curs_centre", ""), "municipality": r.get("codi_municipi_centre", ""), "city": r.get("municipi_centre", ""),
                    "price": r.get("preu_oferta_curs_centre", ""), "funded": r.get("finan_p_blic_oferta_curs") == "Sí", "start": r.get("data_inici_oferta_curs_centre", ""),
                    "family": r.get("fam_lia_professional", ""), "text": r.get("acreditaci_titulaci", ""), "duration": r.get("durada")})
    return out


# ------------------------------------------------------------------ ejecución, almacenamiento y avisos
def store(conn, it: dict, v: dict) -> tuple[bool, dict]:
    """Guarda o actualiza un elemento. Devuelve (es_nuevo, fila). Un elemento ya descartado por ti no vuelve a «nuevo»."""
    now = iso(utcnow())
    row = conn.execute("SELECT * FROM radar_items WHERE uid=?", (it["uid"],)).fetchone()
    extra = {k: it[k] for k in ("group", "degree", "modality", "city", "target", "price", "start", "duration", "level1", "level2") if it.get(k) not in (None, "")}
    if row:
        conn.execute("UPDATE radar_items SET status=?, kind=?, score=?, reasons=?, flags=?, extra=?, last_seen=? WHERE id=?",
                     (v["status"], v["kind"], v["score"], json.dumps(v["reasons"], ensure_ascii=False), json.dumps(v["flags"], ensure_ascii=False), json.dumps(extra, ensure_ascii=False), now, row["id"]))
        return False, dict(conn.execute("SELECT * FROM radar_items WHERE id=?", (row["id"],)).fetchone())
    cur = conn.execute("INSERT INTO radar_items(uid, source, kind, title, url, org, published, deadline, status, score, reasons, flags, extra, first_seen, last_seen) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       (it["uid"], it["source"], v["kind"], it["title"][:400], it.get("url"), (it.get("org") or "")[:200], it.get("published"), it.get("deadline"), v["status"], v["score"],
                        json.dumps(v["reasons"], ensure_ascii=False), json.dumps(v["flags"], ensure_ascii=False), json.dumps(extra, ensure_ascii=False), now, now))
    return True, dict(conn.execute("SELECT * FROM radar_items WHERE id=?", (cur.lastrowid,)).fetchone())


KIND_LABEL = {"plazas": "Plaza", "ayudas": "Ayuda", "formacion": "Formación"}


def notify_new(conn, rows: list[dict]) -> int:
    sent = 0
    rows = sorted(rows, key=lambda r: -r["score"])
    for r in rows[:3]:
        extra = json.loads(r["extra"])
        where = " · ".join(x for x in (r["org"], extra.get("group")) if x)
        res = push.send(conn, "hub-radar", f"Radar · {KIND_LABEL[r['kind']]}: {r['title'][:80]}", f"{where}\n{(json.loads(r['reasons']) or [''])[-1]}".strip(), priority=3, click="/radar", tags=["mag"], key=f"radar:{r['uid']}")
        if res["status"] in ("sent", "dry-run", "held"):
            conn.execute("UPDATE radar_items SET notified_at=? WHERE id=?", (iso(utcnow()), r["id"]))
            sent += 1
    if len(rows) > 3:
        push.send(conn, "hub-radar", f"Radar: {len(rows) - 3} coincidencias más", "Abre el Radar para verlas.", priority=3, click="/radar", tags=["mag"], key=f"radar-more:{iso(utcnow())[:13]}:{rows[0]['source']}")
    return sent


def fetch_source(source: str, conn=None) -> list[dict]:
    today = scheduler.now().astimezone(timezone.utc)
    if source == "boe":
        out = []
        for back in (0, 1):
            out += fetch_boe(f"{today - timedelta(days=back):%Y%m%d}")
        return out
    if source == "bdns":
        return fetch_bdns(today - timedelta(days=2))
    return {"cido": fetch_cido, "raisc": fetch_raisc, "fpcat": fetch_fpcat, "conforcat": fetch_conforcat}[source]()


def run_source(conn, source: str, items: list[dict] | None = None) -> str:
    profile = get_profile(conn)
    ran = iso(utcnow())
    fetched = topic = matches = discarded = 0
    new_rows = []
    try:
        items = items if items is not None else fetch_source(source)
        seen = set()
        for it in items:
            if it["uid"] in seen:
                continue
            seen.add(it["uid"]); fetched += 1
            v = evaluate(it, profile)
            if not v["topic"]:
                continue
            topic += 1
            is_new, row = store(conn, it, v)
            matches += v["status"] == "match"; discarded += v["status"] == "discarded"
            if is_new and v["status"] == "match" and v["score"] >= NOTIFY_MIN:
                new_rows.append(row)
        sent = notify_new(conn, new_rows) if new_rows else 0
        conn.execute("INSERT INTO radar_runs(source, ran_at, fetched, topic, matches, discarded, new_matches) VALUES (?,?,?,?,?,?,?)", (source, ran, fetched, topic, matches, discarded, len(new_rows)))
        netfetch.mark_source(f"radar_{source}", True, f"{fetched} leídos, {topic} del tema, {matches} encajan")
        return f"{fetched} leídos · {topic} del tema · {matches} encajan · {discarded} descartados · {len(new_rows)} nuevos ({sent} avisos)"
    except netfetch.FetchError as exc:
        conn.execute("INSERT INTO radar_runs(source, ran_at, error) VALUES (?,?,?)", (source, ran, str(exc)[:300]))
        netfetch.mark_source(f"radar_{source}", False, error=str(exc))
        raise


def reevaluate(conn) -> int:
    """Tras cambiar el perfil, vuelve a aplicar las reglas a lo ya guardado (sin avisar de nuevo)."""
    profile = get_profile(conn)
    n = 0
    for r in conn.execute("SELECT * FROM radar_items").fetchall():
        extra = json.loads(r["extra"])
        rule = {"plazas": "plaza", "ayudas": "ayuda", "formacion": "curso"}[r["kind"]]
        it = {"uid": r["uid"], "source": r["source"], "rule": "curso" if r["source"] in ("fpcat", "conforcat") else ("plaza" if r["kind"] == "plazas" else "ayuda"), "title": r["title"], "org": r["org"] or "",
              "deadline": r["deadline"], "text": "", "ifc": True, "level1": extra.get("level1", ""), "level2": extra.get("level2", ""), "group": extra.get("group", ""), "degree": extra.get("degree", ""),
              "target": extra.get("target", ""), "modality": extra.get("modality", ""), "city": extra.get("city", ""), "price": extra.get("price", ""), "start": extra.get("start", "")}
        v = evaluate(it, profile)
        if v.get("topic") and (v["status"] != r["status"] or json.dumps(v["reasons"], ensure_ascii=False) != r["reasons"]):
            conn.execute("UPDATE radar_items SET status=?, score=?, reasons=?, flags=? WHERE id=?", (v["status"], v["score"], json.dumps(v["reasons"], ensure_ascii=False), json.dumps(v["flags"], ensure_ascii=False), r["id"]))
            n += 1
    return n


def _job(source: str):
    def run() -> str:
        from .. import db
        conn = db.connect()
        try:
            return run_source(conn, source)
        finally:
            conn.close()
    return run


def register_jobs() -> None:
    for src, label, every in (("boe", "Radar: BOE (plazas y ayudas)", 6 * 3600), ("bdns", "Radar: BDNS (ayudas y becas)", 6 * 3600), ("cido", "Radar: CIDO/BOPB (plazas TIC en Cataluña)", 6 * 3600),
                              ("raisc", "Radar: RAISC (ayudas de la Generalitat)", 12 * 3600), ("fpcat", "Radar: cursos del SOC (FPCAT)", 12 * 3600), ("conforcat", "Radar: cursos de Conforcat", 12 * 3600)):
        scheduler.register(f"radar_{src}", label, _job(src), every=every, group="radar")
