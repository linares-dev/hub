"""Eventos tech: CTFs (online y presenciales en Barcelona), hackathons presenciales en Cataluña y actividades tech de la agenda de Catalunya.

Fuentes abiertas con robots.txt respetado, caché y ritmo limitado: CTFtime (API pública, Crawl-delay 10 s), Devpost (API pública de hackathons) y la
agenda cultural de Catalunya (datos abiertos, solo con términos tech estrictos). Avisa de lo nuevo con la inscripción abierta y, si sigues un evento,
24 h antes de que empiece. Lo que ninguna fuente abierta cubre (Meetup, Eventbrite, Luma, MLH…) se muestra como «no disponible» con el motivo.
"""
from __future__ import annotations

import json
import re
import unicodedata
from datetime import datetime, timedelta, timezone

from . import netfetch, push, scheduler

CTFTIME_URL = "https://ctftime.org/api/v1/events/"
DEVPOST_URL = "https://devpost.com/api/hackathons"
AGENDA_URL = "https://analisi.transparenciacatalunya.cat/resource/rhpv-yr4f.json"
NOTIFY_MIN = 3
HORIZON_DAYS = 90

SOURCES = {
    "ctftime": ("CTFtime (API pública)", ["ctf"], "CTFs online y presenciales con formato, peso (rating), restricciones y organizador"),
    "devpost": ("Devpost (API pública de hackathons)", ["hackathon"], "hackathons presenciales; solo se guardan los de España y se marcan los de Barcelona/Cataluña"),
    "agenda": ("Agenda cultural de Catalunya (datos abiertos)", ["actividad"], "actividades de la provincia de Barcelona cuyo título contiene términos tech estrictos (hackathon, ciberseguridad, CTF, Linux…)"),
}
NOT_AVAILABLE = [
    ("Meetup", "la API exige OAuth y su robots.txt prohíbe los RSS/ATOM de eventos; sin fuente abierta para meetups de sistemas o ciberseguridad"),
    ("Eventbrite", "su API pública de búsqueda de eventos está cerrada"),
    ("Luma (lu.ma)", "sin API oficial; la web va tras Cloudflare"),
    ("MLH", "la web va tras Cloudflare y no publica API"),
    ("Congresos (Barcelona Cybersecurity Congress, RootedCON…)", "sin feed: se revisan a mano en su web"),
]
MANUAL_LINKS = [("CTFtime · próximos", "https://ctftime.org/event/list/upcoming"), ("Meetup · ciberseguridad en Barcelona", "https://www.meetup.com/find/?keywords=ciberseguridad&location=es--Barcelona"),
                ("MLH · hackathons", "https://mlh.io/seasons/2027/events")]
BCN_WORDS = ("barcelona", "catalunya", "cataluna", "catalonia", "badalona", "hospitalet", "sabadell", "terrassa", "mataro", "sant cugat", "cerdanyola", "castelldefels", "vilanova i la geltru")
SPAIN_WORDS = BCN_WORDS + ("spain", "espana", "madrid", "valencia", "sevilla", "bilbao", "zaragoza", "malaga", "granada", "vigo", "a coruna", "tenerife", "las palmas", "palma", "donostia", "san sebastian")
AGENDA_TERMS = ("hackathon", "ciberseguretat", "ciberseguridad", "cybersecurity", "linux", "software lliure", "open source", "ctf")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def iso(d: datetime) -> str:
    return d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"\s+", " ", s).strip()


def _v(status, score, reasons, flags):
    return {"status": status, "score": score, "reasons": reasons, "flags": flags}


# ------------------------------------------------------------------ reglas
def evaluate(it: dict) -> dict | None:
    """None = fuera de tema (no se guarda). Si no, veredicto con motivos."""
    loc = norm(it.get("location", ""))
    reasons, flags = [], []
    if it["kind"] == "ctf":
        restr = norm(it.get("restrictions", ""))
        if restr in ("prequalified", "invite", "invite only", "invitational"):
            return _v("discarded", 0, ["solo participan equipos clasificados o invitados"], flags)
        if it.get("online"):
            score = 1; reasons.append("CTF online")
            if restr == "open" or not restr:
                score += 1; reasons.append("abierto a cualquiera")
            elif restr == "academic":
                flags.append("restricción académica: comprueba si admite tu situación")
            else:
                flags.append(f"restricción: {it.get('restrictions')}")
            if (it.get("weight") or 0) >= 25:
                score += 1; reasons.append(f"peso en CTFtime {it['weight']:.0f} (CTF reconocido)")
            if it.get("format"):
                reasons.append(f"formato {it['format']}")
            return _v("match", score, reasons, flags)
        if any(w in loc for w in BCN_WORDS):
            return _v("match", 5, ["CTF presencial en Barcelona/Cataluña", f"lugar: {it.get('location')}"], flags + ["comprueba la inscripción y las plazas en la web del evento"])
        return _v("discarded", 0, [f"CTF presencial fuera de Barcelona ({it.get('location') or 'sin lugar'})"], flags)
    if it["kind"] == "hackathon":
        if not any(w in loc for w in SPAIN_WORDS):
            return None
        if any(w in loc for w in BCN_WORDS):
            flags.append("comprueba requisitos de participación y fecha límite de inscripción en Devpost")
            if it.get("open_state") == "open":
                reasons.append("inscripción abierta")
            return _v("match", 4, ["hackathon presencial en Barcelona/Cataluña", f"lugar: {it.get('location')}"] + reasons, flags)
        return _v("discarded", 0, [f"hackathon presencial fuera de Barcelona ({it.get('location')})"], flags)
    if it["kind"] == "actividad":
        text = norm(f"{it['title']} {it.get('text', '')}")
        if not any(norm(t) in text for t in AGENDA_TERMS):
            return None
        return _v("match", 3, ["actividad tech en la provincia de Barcelona", f"lugar: {it.get('location')}"], ["es una actividad cultural: comprueba si es adecuada para tu nivel"])
    return None


# ------------------------------------------------------------------ adaptadores
def fetch_ctftime(now: datetime | None = None) -> list[dict]:
    now = now or utcnow()
    params = {"limit": 100, "start": int(now.timestamp()), "finish": int((now + timedelta(days=HORIZON_DAYS)).timestamp())}
    r = netfetch.fetch(CTFTIME_URL, params=params, ttl=3 * 3600, source="ctftime", respect_robots=True, timeout=40)
    out = []
    for e in r.json():
        org = ((e.get("organizers") or [{}])[0] or {}).get("name", "")
        out.append({"uid": f"ctftime:{e['id']}", "source": "ctftime", "kind": "ctf", "title": e.get("title", ""), "url": e.get("ctftime_url") or e.get("url"), "starts_at": _ct_date(e.get("start")),
                    "ends_at": _ct_date(e.get("finish")), "location": e.get("location") or "", "online": not e.get("onsite"), "organizer": org, "format": e.get("format", ""),
                    "weight": float(e.get("weight") or 0), "restrictions": e.get("restrictions", ""), "site": e.get("url", "")})
    return out


def _ct_date(s):
    if not s:
        return None
    try:
        return iso(datetime.fromisoformat(s))
    except ValueError:
        return None


MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}


def parse_devpost_dates(txt: str) -> tuple[str | None, str | None]:
    """«Jan 15 - 17, 2027», «Dec 22 - Jan 03, 2027» o «Dec 20, 2027» → (inicio, fin) ISO en UTC a medianoche."""
    t = (txt or "").strip()
    m = re.fullmatch(r"([A-Za-z]{3}) (\d{1,2})(?: - (?:([A-Za-z]{3}) )?(\d{1,2}))?, (\d{4})", t)
    if not m:
        return None, None
    m1, d1, m2, d2, y = m.groups()
    mo1 = MONTHS.get(m1.lower()); mo2 = MONTHS.get(m2.lower()) if m2 else mo1
    if not mo1 or not mo2:
        return None, None
    try:
        a = datetime(int(y) - (1 if mo2 < mo1 else 0), mo1, int(d1), tzinfo=timezone.utc)      # el año del texto es el del final
        b = datetime(int(y), mo2, int(d2 or d1), tzinfo=timezone.utc)
    except ValueError:
        return None, None
    return iso(a), iso(b)


def fetch_devpost() -> list[dict]:
    out, page = [], 1
    while page <= 4:
        r = netfetch.fetch(DEVPOST_URL, params={"challenge_type[]": "in-person", "status[]": "upcoming", "per_page": 40, "page": page}, headers={"Accept": "application/json"},
                           ttl=6 * 3600, source="devpost", respect_robots=True, timeout=40)
        d = r.json()
        for h in d.get("hackathons", []):
            a, b = parse_devpost_dates(h.get("submission_period_dates", ""))
            out.append({"uid": f"devpost:{h['id']}", "source": "devpost", "kind": "hackathon", "title": h.get("title", ""), "url": h.get("url"), "starts_at": a, "ends_at": b,
                        "location": (h.get("displayed_location") or {}).get("location", ""), "online": False, "organizer": h.get("organization_name") or "", "open_state": h.get("open_state", ""),
                        "prize": h.get("prize_amount") or ""})
        meta = d.get("meta") or {}
        if page * (meta.get("per_page") or 40) >= (meta.get("total_count") or 0) or not d.get("hackathons"):
            break
        page += 1
    return out


def fetch_agenda(now: datetime | None = None) -> list[dict]:
    now = now or utcnow()
    terms = " OR ".join(f"lower(denominaci) like '%{t}%'" for t in AGENDA_TERMS)
    where = f"data_inici >= '{now:%Y-%m-%d}T00:00:00' AND data_inici < '{(now + timedelta(days=365)):%Y-%m-%d}' AND comarca_i_municipi like '%ubicacions/barcelona/%' AND ({terms})"
    r = netfetch.fetch(AGENDA_URL, params={"$select": "codi,denominaci,data_inici,data_fi,localitat,espai,enlla_os,descripcio", "$where": where, "$order": "data_inici", "$limit": 200}, ttl=6 * 3600, source="agenda", respect_robots=True, timeout=60)
    out = []
    for e in r.json():
        link = str(e.get("enlla_os") or "").split(",")[0].strip()
        out.append({"uid": f"agenda:{e['codi']}", "source": "agenda", "kind": "actividad", "title": e.get("denominaci", ""), "url": link if link.startswith("http") else None,
                    "starts_at": _ct_date((e.get("data_inici") or "") + "+00:00") if e.get("data_inici") else None, "ends_at": None,
                    "location": ", ".join(x for x in (e.get("espai"), e.get("localitat")) if x), "online": False, "organizer": "", "text": (e.get("descripcio") or "")[:400]})
    return out


# ------------------------------------------------------------------ ejecución
def store(conn, it: dict, v: dict) -> tuple[bool, dict]:
    now = iso(utcnow())
    extra = {k: it[k] for k in ("format", "weight", "restrictions", "site", "open_state", "prize") if it.get(k) not in (None, "")}
    row = conn.execute("SELECT * FROM eventos_items WHERE uid=?", (it["uid"],)).fetchone()
    args = (v["status"], v["score"], json.dumps(v["reasons"], ensure_ascii=False), json.dumps(v["flags"], ensure_ascii=False), json.dumps(extra, ensure_ascii=False), it.get("starts_at"), it.get("ends_at"), now)
    if row:
        conn.execute("UPDATE eventos_items SET status=?, score=?, reasons=?, flags=?, extra=?, starts_at=?, ends_at=?, last_seen=? WHERE id=?", args + (row["id"],))
        return False, dict(conn.execute("SELECT * FROM eventos_items WHERE id=?", (row["id"],)).fetchone())
    cur = conn.execute("INSERT INTO eventos_items(uid, source, kind, title, url, location, online, organizer, status, score, reasons, flags, extra, starts_at, ends_at, last_seen, first_seen) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       (it["uid"], it["source"], it["kind"], it["title"][:300], it.get("url"), (it.get("location") or "")[:200], 1 if it.get("online") else 0, (it.get("organizer") or "")[:120]) + args + (now,))
    return True, dict(conn.execute("SELECT * FROM eventos_items WHERE id=?", (cur.lastrowid,)).fetchone())


KIND_LABEL = {"ctf": "CTF", "hackathon": "Hackathon", "actividad": "Actividad tech"}


def when_text(iso_s: str | None) -> str:
    if not iso_s:
        return "fecha por confirmar"
    d = datetime.strptime(iso_s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).astimezone(scheduler.tz())
    return f"{d:%d/%m %H:%M}"


def notify_new(conn, rows: list[dict]) -> int:
    sent = 0
    rows = sorted(rows, key=lambda r: (-r["score"], r["starts_at"] or ""))
    for r in rows[:3]:
        place = "online" if r["online"] else (r["location"] or "")
        res = push.send(conn, "hub-eventos", f"{KIND_LABEL[r['kind']]}: {r['title'][:80]}", f"{when_text(r['starts_at'])} · {place}\nInscripción abierta: revisa la web del evento.".strip(), priority=3, click="/eventos", tags=["triangular_flag_on_post"], key=f"eventos:{r['uid']}")
        if res["status"] in ("sent", "dry-run", "held"):
            conn.execute("UPDATE eventos_items SET notified_at=? WHERE id=?", (iso(utcnow()), r["id"])); sent += 1
    if len(rows) > 3:
        push.send(conn, "hub-eventos", f"Eventos: {len(rows) - 3} más", "Abre Eventos para verlos.", priority=3, click="/eventos", key=f"eventos-more:{iso(utcnow())[:13]}:{rows[0]['source']}")
    return sent


def remind(conn, now: datetime | None = None) -> int:
    """Aviso 24 h antes de los eventos que sigues (una sola vez)."""
    now = now or utcnow(); n = 0
    for r in conn.execute("SELECT * FROM eventos_items WHERE follow=1 AND reminded_at IS NULL AND state!='dismissed' AND starts_at IS NOT NULL").fetchall():
        start = datetime.strptime(r["starts_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        if timedelta(0) < start - now <= timedelta(hours=24):
            res = push.send(conn, "hub-eventos", f"Mañana: {r['title'][:80]}", f"{when_text(r['starts_at'])} · {'online' if r['online'] else r['location']}", priority=4, click="/eventos", tags=["alarm_clock"], key=f"eventos-rec:{r['uid']}")
            if res["status"] in ("sent", "dry-run", "held"):
                conn.execute("UPDATE eventos_items SET reminded_at=? WHERE id=?", (iso(now), r["id"])); n += 1
    return n


def fetch_source(source: str) -> list[dict]:
    return {"ctftime": fetch_ctftime, "devpost": fetch_devpost, "agenda": fetch_agenda}[source]()


def run_source(conn, source: str, items: list[dict] | None = None) -> str:
    ran = iso(utcnow()); fetched = topic = matches = discarded = 0; new_rows = []
    try:
        items = items if items is not None else fetch_source(source)
        seen = set()
        for it in items:
            if it["uid"] in seen:
                continue
            seen.add(it["uid"]); fetched += 1
            if it.get("ends_at") and it["ends_at"] < iso(utcnow()):
                continue                                          # ya terminó
            v = evaluate(it)
            if v is None:
                continue
            topic += 1
            is_new, row = store(conn, it, v)
            matches += v["status"] == "match"; discarded += v["status"] == "discarded"
            if is_new and v["status"] == "match" and v["score"] >= NOTIFY_MIN:
                new_rows.append(row)
        sent = notify_new(conn, new_rows) if new_rows else 0
        conn.execute("INSERT INTO eventos_runs(source, ran_at, fetched, topic, matches, discarded, new_matches) VALUES (?,?,?,?,?,?,?)", (source, ran, fetched, topic, matches, discarded, len(new_rows)))
        netfetch.mark_source(f"eventos_{source}", True, f"{fetched} leídos, {matches} encajan")
        return f"{fetched} leídos · {topic} del tema · {matches} encajan · {discarded} descartados · {len(new_rows)} nuevos ({sent} avisos)"
    except netfetch.FetchError as exc:
        conn.execute("INSERT INTO eventos_runs(source, ran_at, error) VALUES (?,?,?)", (source, ran, str(exc)[:300]))
        netfetch.mark_source(f"eventos_{source}", False, error=str(exc))
        raise


def _job(source: str):
    def run() -> str:
        from .. import db
        conn = db.connect()
        try:
            return run_source(conn, source)
        finally:
            conn.close()
    return run


def _remind_job() -> str:
    from .. import db
    conn = db.connect()
    try:
        return f"{remind(conn)} recordatorios enviados"
    finally:
        conn.close()


def register_jobs() -> None:
    for src, label, every in (("ctftime", "Eventos: CTFtime", 6 * 3600), ("devpost", "Eventos: hackathons presenciales (Devpost)", 12 * 3600), ("agenda", "Eventos: agenda de Catalunya (tech)", 12 * 3600)):
        scheduler.register(f"eventos_{src}", label, _job(src), every=every, group="eventos")
    scheduler.register("eventos_recordatorios", "Eventos: recordatorios 24 h antes", _remind_job, every=3600, group="eventos")
