"""Fuentes de datos del FC Barcelona (primer equipo masculino). Cada función devuelve datos ya normalizados.

- TheSportsDB (clave pública gratuita): calendario parcial, resultados, plantilla parcial, clasificación parcial, cronología y alineación.
- football-data.org (token gratuito): calendario y clasificación completos de las competiciones que cubra el plan. Sin token → NeedsKey.
- API-Football (clave gratuita, 100 peticiones/día): alineación, eventos en directo, lesionados y estadísticas. Sin clave → NeedsKey.
  El analizador de API-Football y el de football-data.org están escritos contra su documentación y SIN probar con datos reales (no hay claves aún).
- RSS de prensa (solo título, enlace y fecha), con robots.txt respetado."""
from __future__ import annotations

import re
import unicodedata
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

from ..config import get_settings
from . import netfetch

TS = "https://www.thesportsdb.com/api/v1/json/123"          # 123 = clave pública documentada por TheSportsDB
TS_TEAM = "133739"
FD = "https://api.football-data.org/v4"
FD_TEAM = 81
AF = "https://v3.football.api-sports.io"
AF_TEAM = 529
FCB = "FC Barcelona"
TS_LEAGUES = {"4335": "LL", "4480": "UCL"}                    # Liga y Champions; Copa y Supercopa salen de los eventos del propio equipo
NEWS_FEEDS = (("Mundo Deportivo", "https://www.mundodeportivo.com/rss/futbol/fc-barcelona.xml"),
              ("Marca", "https://e00-marca.uecdn.es/rss/futbol/barcelona.xml"))
TRANSFER_WORDS = re.compile(r"fichaje|ficha\b|fichar|traspaso|cesi[oó]n|renovaci[oó]n|renueva|contrato|oferta|cl[aá]usula|operaci[oó]n salida|llegada|incorporaci[oó]n|mercado", re.I)


class NeedsKey(Exception):
    """La fuente necesita una clave que el usuario aún no ha puesto en el .env."""


def strip(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s or "") if not unicodedata.combining(c)).lower().strip()


def is_fcb(name: str) -> bool:
    return strip(name) in ("barcelona", "fc barcelona", "barca", "fc barcelona.")


def team_name(name: str) -> str:
    return FCB if is_fcb(name) else (name or "").strip()


def comp_code(name: str, code: str = "") -> str:
    n, c = strip(name), (code or "").upper()
    if c == "PD" or "la liga" in n or n in ("laliga", "primera division", "spanish la liga"):
        return "LL"
    if c == "CL" or "champions" in n:
        return "UCL"
    if c == "CDR" or "copa del rey" in n:
        return "CDR"
    if "supercopa" in n or "super cup" in n:
        return "SUP"
    return "OTHER"


COMP_NAMES = {"LL": "La Liga", "UCL": "Champions League", "CDR": "Copa del Rey", "SUP": "Supercopa de España"}


def _status_ts(st: str, postponed: str = "") -> str:
    s = (st or "").upper()
    if (postponed or "").lower() == "yes" or s in ("PST", "POSTPONED"):
        return "postponed"
    if s in ("CANC", "CANCELLED", "ABD"):
        return "cancelled"
    if s in ("FT", "AET", "PEN", "AOT", "MATCH FINISHED", "FINISHED"):
        return "finished"
    if s in ("1H", "HT", "2H", "ET", "BT", "P", "LIVE", "INT", "IN PLAY"):
        return "live"
    return "scheduled"


def _ts_kickoff(e: dict) -> str | None:
    t = e.get("strTimestamp")
    if t:
        return t[:19] + "Z"
    d, hh = e.get("dateEvent"), e.get("strTime") or "00:00:00"
    return f"{d}T{hh[:8]}Z" if d else None


def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


# ------------------------------------------------------------------ TheSportsDB
def ts_json(path: str, ttl: int) -> dict:
    r = netfetch.fetch(f"{TS}/{path}", ttl=ttl, source="ts")
    if r.status != 200:
        raise netfetch.FetchError(f"TheSportsDB respondió {r.status}")
    if not r.body.strip():
        return {}                                              # cuerpo vacío = sin datos para esa consulta (p. ej. una liga sin tabla)
    try:
        return r.json() or {}
    except ValueError:
        raise netfetch.FetchError("TheSportsDB devolvió algo que no es JSON")


def _ts_event_to_rec(e: dict) -> dict | None:
    home, away = e.get("strHomeTeam") or "", e.get("strAwayTeam") or ""
    home_fcb, away_fcb = e.get("idHomeTeam") == TS_TEAM, e.get("idAwayTeam") == TS_TEAM
    if not (home_fcb or away_fcb):
        return None
    ko = _ts_kickoff(e)
    if not ko:
        return None
    lg = e.get("strLeague") or ""
    code = comp_code(lg)
    return {"src": "ts", "ext": e.get("idEvent"), "comp": code, "comp_name": COMP_NAMES.get(code, lg or "Otra competición"), "season": e.get("strSeason"),
            "round": e.get("intRound"), "home": team_name(home), "away": team_name(away), "fcb_home": home_fcb, "kickoff": ko,
            "status": _status_ts(e.get("strStatus"), e.get("strPostponed")), "hs": _int(e.get("intHomeScore")), "as": _int(e.get("intAwayScore")),
            "venue": e.get("strVenue") or None, "extra": {"af": e.get("idAPIfootball")}}


def ts_matches() -> list[dict]:
    seen, out = set(), []
    def add(events):
        for e in events or []:
            rec = _ts_event_to_rec(e)
            if rec and rec["ext"] not in seen:
                seen.add(rec["ext"]); out.append(rec)
    add(ts_json(f"eventsnext.php?id={TS_TEAM}", 3600).get("events"))
    add(ts_json(f"eventslast.php?id={TS_TEAM}", 3600).get("results"))
    for lid in TS_LEAGUES:
        for path, key in ((f"eventsnextleague.php?id={lid}", "events"), (f"eventspastleague.php?id={lid}", "events")):
            try:
                add(ts_json(path, 3600).get(key))
            except netfetch.FetchError:
                continue                                         # una liga que falla no tumba el resto
    return out


def ts_standings(league: str, season: str) -> list[dict]:
    rows = ts_json(f"lookuptable.php?l={league}&s={season}", 3600).get("table") or []
    return [{"team": team_name(r.get("strTeam")), "rank": _int(r.get("intRank")), "played": _int(r.get("intPlayed")), "won": _int(r.get("intWin")),
             "draw": _int(r.get("intDraw")), "lost": _int(r.get("intLoss")), "gf": _int(r.get("intGoalsFor")), "ga": _int(r.get("intGoalsAgainst")),
             "points": _int(r.get("intPoints"))} for r in rows if r.get("intRank")]


def ts_squad() -> list[dict]:
    out = []
    for p in ts_json(f"lookup_all_players.php?id={TS_TEAM}", 6 * 3600).get("player") or []:
        out.append({"key": f"ts:{p.get('idPlayer')}", "name": p.get("strPlayer") or "", "position": p.get("strPosition"), "number": p.get("strNumber"),
                    "nationality": p.get("strNationality"), "birth": p.get("dateBorn")})
    return out


def ts_event(ext: str, ttl: int = 30) -> dict:
    e = (ts_json(f"lookupevent.php?id={ext}", ttl).get("events") or [{}])[0]
    return {"status": _status_ts(e.get("strStatus"), e.get("strPostponed")), "hs": _int(e.get("intHomeScore")), "as": _int(e.get("intAwayScore")),
            "progress": e.get("strProgress")}


def ts_timeline(ext: str, home: str, away: str, ttl: int = 30) -> list[dict]:
    out = []
    for t in ts_json(f"lookuptimeline.php?id={ext}", ttl).get("timeline") or []:
        kind = (t.get("strTimeline") or "").lower()
        detail = t.get("strTimelineDetail") or ""
        if kind not in ("goal", "card", "subst"):
            continue
        k = "goal" if kind == "goal" else ("card" if kind == "card" else "sub")
        if k == "goal" and "missed" in detail.lower():
            continue                                             # penalti fallado no es gol
        out.append({"minute": str(t.get("intTime") or ""), "kind": k, "team": home if (t.get("strHome") or "").lower() == "yes" else away,
                    "player": t.get("strPlayer") or "", "detail": detail})
    return out


def ts_lineup(ext: str, ttl: int = 60) -> dict | None:
    rows = ts_json(f"lookuplineup.php?id={ext}", ttl).get("lineup") or []
    mine = [r for r in rows if is_fcb(r.get("strTeam") or "")]
    if not mine:
        return None
    pick = lambda sub: [{"name": r.get("strPlayer"), "number": r.get("intSquadNumber"), "pos": r.get("strPosition")} for r in mine if (r.get("strSubstitute") or "").lower() == sub]
    start = pick("no")
    return {"start": start, "subs": pick("yes"), "formation": None} if start else None


# ------------------------------------------------------------------ football-data.org
def _fd(path: str, ttl: int, params: dict | None = None) -> dict:
    tok = get_settings().football_data_token
    if not tok:
        raise NeedsKey("pendiente de clave (FOOTBALL_DATA_TOKEN)")
    r = netfetch.fetch(f"{FD}/{path}", params=params, headers={"X-Auth-Token": tok}, ttl=ttl, source="fd")
    if r.status != 200:
        raise netfetch.FetchError(f"football-data.org respondió {r.status}")
    return r.json()


def _status_fd(s: str) -> str:
    return {"SCHEDULED": "scheduled", "TIMED": "scheduled", "IN_PLAY": "live", "PAUSED": "live", "EXTRA_TIME": "live", "PENALTY_SHOOTOUT": "live",
            "FINISHED": "finished", "AWARDED": "finished", "POSTPONED": "postponed", "SUSPENDED": "postponed", "CANCELLED": "cancelled"}.get((s or "").upper(), "scheduled")


def fd_matches() -> list[dict]:
    out = []
    for m in _fd(f"teams/{FD_TEAM}/matches", 3600).get("matches") or []:
        comp = m.get("competition") or {}
        code = comp_code(comp.get("name", ""), comp.get("code", ""))
        ft = (m.get("score") or {}).get("fullTime") or {}
        home, away = (m.get("homeTeam") or {}).get("name", ""), (m.get("awayTeam") or {}).get("name", "")
        out.append({"src": "fd", "ext": str(m.get("id")), "comp": code, "comp_name": COMP_NAMES.get(code, comp.get("name") or "Otra competición"),
                    "season": str((m.get("season") or {}).get("startDate", "")[:4]) or None, "round": str(m.get("matchday") or "") or None,
                    "home": team_name(home), "away": team_name(away), "fcb_home": (m.get("homeTeam") or {}).get("id") == FD_TEAM,
                    "kickoff": (m.get("utcDate") or "")[:19] + "Z", "status": _status_fd(m.get("status")), "hs": ft.get("home"), "as": ft.get("away"),
                    "venue": m.get("venue"), "extra": {}})
    return [r for r in out if len(r["kickoff"]) == 20]


def fd_standings(code: str) -> list[dict]:
    d = _fd(f"competitions/{code}/standings", 3600)
    tbl = ((d.get("standings") or [{}])[0]).get("table") or []
    return [{"team": team_name((r.get("team") or {}).get("name", "")), "rank": r.get("position"), "played": r.get("playedGames"), "won": r.get("won"),
             "draw": r.get("draw"), "lost": r.get("lost"), "gf": r.get("goalsFor"), "ga": r.get("goalsAgainst"), "points": r.get("points")} for r in tbl]


def fd_squad() -> list[dict]:
    return [{"key": f"fd:{p.get('id')}", "name": p.get("name") or "", "position": p.get("position"), "number": None, "nationality": p.get("nationality"),
             "birth": p.get("dateOfBirth")} for p in _fd(f"teams/{FD_TEAM}", 6 * 3600).get("squad") or []]


def fd_scorers(code: str) -> list[dict]:
    return [{"name": (s.get("player") or {}).get("name"), "goals": s.get("goals"), "assists": s.get("assists"), "penalties": s.get("penalties"), "played": s.get("playedMatches")}
            for s in _fd(f"competitions/{code}/scorers", 3600, {"limit": 50}).get("scorers") or [] if (s.get("team") or {}).get("id") == FD_TEAM]


# ------------------------------------------------------------------ API-Football
def _af(path: str, ttl: int, params: dict | None = None) -> dict:
    key = get_settings().api_football_key
    if not key:
        raise NeedsKey("pendiente de clave (API_FOOTBALL_KEY)")
    if netfetch.usage_today("af") >= 95:                     # el plan gratuito da 100 al día: se deja margen
        raise netfetch.FetchError("cupo diario de API-Football casi agotado")
    r = netfetch.fetch(f"{AF}/{path}", params=params, headers={"x-apisports-key": key}, ttl=ttl, source="af")
    if r.status != 200:
        raise netfetch.FetchError(f"API-Football respondió {r.status}")
    d = r.json()
    if d.get("errors"):
        raise netfetch.FetchError("API-Football: " + str(d["errors"])[:200])
    return d


def af_status() -> dict:
    return _af("status", 300).get("response") or {}


def af_matches(season: int) -> list[dict]:
    out = []
    for f in _af("fixtures", 3600, {"team": AF_TEAM, "season": season}).get("response") or []:
        fx, lg, tm, gl = f.get("fixture") or {}, f.get("league") or {}, f.get("teams") or {}, f.get("goals") or {}
        code = comp_code(lg.get("name", ""))
        short = ((fx.get("status") or {}).get("short") or "").upper()
        out.append({"src": "af", "ext": str(fx.get("id")), "comp": code, "comp_name": COMP_NAMES.get(code, lg.get("name") or "Otra competición"), "season": str(lg.get("season") or ""),
                    "round": (lg.get("round") or "").replace("Regular Season - ", "") or None, "home": team_name((tm.get("home") or {}).get("name", "")),
                    "away": team_name((tm.get("away") or {}).get("name", "")), "fcb_home": (tm.get("home") or {}).get("id") == AF_TEAM,
                    "kickoff": datetime.fromisoformat((fx.get("date") or "1970-01-01T00:00:00+00:00").replace("Z", "+00:00")).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "status": _status_ts(short), "hs": gl.get("home"), "as": gl.get("away"), "venue": (fx.get("venue") or {}).get("name"), "extra": {}})
    return out


def af_lineup(fixture: str) -> dict | None:
    for t in _af("fixtures/lineups", 30, {"fixture": fixture}).get("response") or []:
        if (t.get("team") or {}).get("id") == AF_TEAM and t.get("startXI"):
            pl = lambda xs: [{"name": (x.get("player") or {}).get("name"), "number": (x.get("player") or {}).get("number"), "pos": (x.get("player") or {}).get("pos")} for x in xs or []]
            return {"start": pl(t["startXI"]), "subs": pl(t.get("substitutes")), "formation": t.get("formation")}
    return None


def af_events(fixture: str, home: str, away: str) -> list[dict]:
    out = []
    for e in _af("fixtures/events", 30, {"fixture": fixture}).get("response") or []:
        typ = (e.get("type") or "").lower()
        k = {"goal": "goal", "card": "card", "subst": "sub"}.get(typ)
        if not k or "missed" in (e.get("detail") or "").lower():
            continue
        t = e.get("time") or {}
        minute = f"{t.get('elapsed')}" + (f"+{t.get('extra')}" if t.get("extra") else "")
        out.append({"minute": minute, "kind": k, "team": team_name((e.get("team") or {}).get("name", "")), "player": (e.get("player") or {}).get("name") or "", "detail": e.get("detail") or ""})
    return out


def af_injuries(season: int) -> list[dict]:
    return [{"name": (i.get("player") or {}).get("name"), "reason": (i.get("player") or {}).get("reason"), "type": (i.get("player") or {}).get("type")}
            for i in _af("injuries", 6 * 3600, {"team": AF_TEAM, "season": season}).get("response") or []]


def af_players(season: int) -> list[dict]:
    out = []
    for pg in (1, 2):
        d = _af("players", 6 * 3600, {"team": AF_TEAM, "season": season, "page": pg})
        for x in d.get("response") or []:
            st = (x.get("statistics") or [{}])[0]
            out.append({"name": (x.get("player") or {}).get("name"), "played": (st.get("games") or {}).get("appearences"), "minutes": (st.get("games") or {}).get("minutes"),
                        "goals": (st.get("goals") or {}).get("total"), "assists": (st.get("goals") or {}).get("assists"),
                        "yellow": (st.get("cards") or {}).get("yellow"), "red": (st.get("cards") or {}).get("red"), "position": (st.get("games") or {}).get("position")})
        if (d.get("paging") or {}).get("current", 1) >= (d.get("paging") or {}).get("total", 1):
            break
    return out


# ------------------------------------------------------------------ RSS de prensa (título, enlace y fecha)
def parse_rss(xml: str, source: str) -> list[dict]:
    if "<!DOCTYPE" in xml[:2000].upper() or "<!ENTITY" in xml.upper():
        raise netfetch.FetchError("RSS con DTD/entidades: rechazado")
    root = ET.fromstring(xml)
    out = []
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        link = (it.findtext("link") or "").strip()
        if not title or not link.startswith(("http://", "https://")):
            continue
        pub = None
        try:
            pub = parsedate_to_datetime(it.findtext("pubDate") or "").astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        except (TypeError, ValueError):
            pass
        out.append({"title": title[:300], "url": link[:600], "published": pub, "source": source})
    return out


def news() -> tuple[list[dict], list[str]]:
    items, errors = [], []
    for name, url in NEWS_FEEDS:
        try:
            r = netfetch.fetch(url, ttl=1800, source="rss", respect_robots=True)
            if r.status != 200:
                raise netfetch.FetchError(f"{name} respondió {r.status}")
            items += parse_rss(r.text(), name)
        except (netfetch.FetchError, ET.ParseError) as exc:
            errors.append(f"{name}: {exc}")
    return items, errors
