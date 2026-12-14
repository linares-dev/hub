"""FC Barcelona (primer equipo masculino): sincronización de fuentes, avisos de partido, modo sin spoilers y calendario .ics."""
from __future__ import annotations

import json
import secrets
import textwrap
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from .. import db
from ..config import get_settings
from . import appsettings, fcb_sources as src, netfetch, push, scheduler
from .inbox_svc import hash_secret

PRIO = {"sim": 9, "af": 3, "fd": 2, "ts": 1}
PRE_MIN = 60                      # aviso previo a falta de 60 min
LIVE_AHEAD = 75                   # se empieza a sondear 75 min antes
LIVE_AFTER = 4 * 60               # y se deja de sondear 4 h después del inicio
TOKEN_PREFIX = "hbc_"


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def iso(d: datetime) -> str:
    return d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse(s: str) -> datetime:
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def madrid(s: str) -> datetime:
    return parse(s).astimezone(ZoneInfo(get_settings().tz))


def season_year(at: datetime | None = None) -> int:
    d = at or utcnow()
    return d.year if d.month >= 7 else d.year - 1


# ------------------------------------------------------------------ cobertura y estado de fuentes
def coverage(conn, uid: str | None, what: str, source: str, ok: bool, note: str = "") -> None:
    conn.execute("INSERT INTO fcb_coverage(ts, match_uid, what, source, ok, note) VALUES (?,?,?,?,?,?)", (iso(utcnow()), uid, what, source, int(ok), note[:300]))


# ------------------------------------------------------------------ fusión de partidos
def _find(conn, rec: dict):
    col = {"ts": "ext_ts", "fd": "ext_fd", "af": "ext_af"}.get(rec["src"])
    if col and rec.get("ext"):
        r = conn.execute(f"SELECT * FROM fcb_matches WHERE {col}=?", (rec["ext"],)).fetchone()
        if r:
            return r
    ko = parse(rec["kickoff"])
    lo, hi = iso(ko - timedelta(hours=30)), iso(ko + timedelta(hours=30))
    return conn.execute("SELECT * FROM fcb_matches WHERE competition=? AND kickoff BETWEEN ? AND ? AND source!='sim' ORDER BY ABS(strftime('%s',kickoff)-strftime('%s',?)) LIMIT 1",
                        (rec["comp"], lo, hi, rec["kickoff"])).fetchone()


def upsert_match(conn, rec: dict) -> tuple[dict, str]:
    """Inserta o actualiza. Devuelve (fila, evento) con evento 'created' | 'rescheduled' | 'updated' | 'same'."""
    now = iso(utcnow())
    cur = _find(conn, rec)
    ext_col = {"ts": "ext_ts", "fd": "ext_fd", "af": "ext_af"}[rec["src"]]
    if cur is None:
        uid = "fcb-" + secrets.token_hex(6)
        conn.execute(f"INSERT INTO fcb_matches(uid, {ext_col}, competition, competition_name, season, round, home, away, fcb_home, kickoff, status, home_score, away_score, venue, "
                     "sequence, last_modified, source, updated_at, goals_seen) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,0,?,?,?,?)",
                     (uid, rec["ext"], rec["comp"], rec["comp_name"], rec.get("season"), rec.get("round"), rec["home"], rec["away"], int(rec["fcb_home"]), rec["kickoff"],
                      rec["status"], rec.get("hs"), rec.get("as"), rec.get("venue"), now, rec["src"], now, (rec.get("hs") or 0) + (rec.get("as") or 0)))
        return conn.execute("SELECT * FROM fcb_matches WHERE uid=?", (uid,)).fetchone(), "created"
    if cur[ext_col] != rec["ext"] and rec.get("ext"):
        conn.execute(f"UPDATE fcb_matches SET {ext_col}=? WHERE id=?", (rec["ext"], cur["id"]))
    if rec.get("extra", {}).get("af") and not cur["ext_af"]:
        conn.execute("UPDATE fcb_matches SET ext_af=? WHERE id=?", (rec["extra"]["af"], cur["id"]))
    ev = "same"
    if PRIO.get(rec["src"], 0) >= PRIO.get(cur["source"], 0):
        moved = rec["kickoff"] != cur["kickoff"] or (rec["status"] in ("postponed", "cancelled") and cur["status"] != rec["status"])
        conn.execute("UPDATE fcb_matches SET competition_name=?, season=COALESCE(?,season), round=COALESCE(?,round), home=?, away=?, fcb_home=?, kickoff=?, status=?, "
                     "home_score=COALESCE(?,home_score), away_score=COALESCE(?,away_score), venue=COALESCE(?,venue), source=?, updated_at=?, "
                     "sequence=sequence+?, last_modified=CASE WHEN ?=1 THEN ? ELSE last_modified END WHERE id=?",
                     (rec["comp_name"], rec.get("season"), rec.get("round"), rec["home"], rec["away"], int(rec["fcb_home"]), rec["kickoff"], rec["status"], rec.get("hs"), rec.get("as"),
                      rec.get("venue"), rec["src"], now, int(moved), int(moved), now, cur["id"]))
        ev = "rescheduled" if moved else "updated"
    else:
        conn.execute("UPDATE fcb_matches SET home_score=COALESCE(home_score,?), away_score=COALESCE(away_score,?), venue=COALESCE(venue,?) WHERE id=?",
                     (rec.get("hs"), rec.get("as"), rec.get("venue"), cur["id"]))
    return conn.execute("SELECT * FROM fcb_matches WHERE id=?", (cur["id"],)).fetchone(), ev


def _providers_matches():
    """(nombre, función) en orden de prioridad; las que necesitan clave se saltan con su estado."""
    seas = season_year()
    return (("fd", src.fd_matches), ("af", lambda: src.af_matches(seas)), ("ts", src.ts_matches))


def sync_calendar() -> str:
    conn = db.connect()
    parts = []
    try:
        for name, fn in _providers_matches():
            try:
                recs = fn()
            except src.NeedsKey as exc:
                netfetch.mark_source(name, False, "pendiente de clave", str(exc)); parts.append(f"{name}: sin clave"); continue
            except Exception as exc:
                netfetch.mark_source(name, False, "calendario", str(exc)); parts.append(f"{name}: error"); continue
            n = moved = 0
            for r in recs:
                row, ev = upsert_match(conn, r); n += 1
                if ev == "rescheduled":
                    moved += 1
                    k = madrid(row["kickoff"]).strftime("%d/%m %H:%M")
                    push.send(conn, "hub-fcb", "Cambio de horario", f"{row['home']} - {row['away']} ({row['competition_name']}): {k}" + (" · aplazado" if row["status"] == "postponed" else ""),
                              key=f"fcb-time-{row['uid']}-{row['kickoff']}-{row['status']}")
            netfetch.mark_source(name, True, f"{n} partidos")
            parts.append(f"{name}: {n}" + (f" ({moved} con cambio)" if moved else ""))
    finally:
        conn.close()
    return "; ".join(parts)


# ------------------------------------------------------------------ clasificación, plantilla y noticias
def _save_standings(conn, comp: str, season: str, rows: list[dict], source: str, partial: bool) -> None:
    conn.execute("DELETE FROM fcb_standings WHERE competition=? AND season=?", (comp, season))
    for r in rows:
        conn.execute("INSERT OR REPLACE INTO fcb_standings(competition, season, team, rank, played, won, draw, lost, gf, ga, points, source, partial, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     (comp, season, r["team"], r["rank"], r.get("played"), r.get("won"), r.get("draw"), r.get("lost"), r.get("gf"), r.get("ga"), r.get("points"), source, int(partial), iso(utcnow())))


def sync_standings() -> str:
    conn = db.connect()
    parts, yr = [], season_year()
    try:
        for comp, fd_code, ts_id in (("LL", "PD", "4335"), ("UCL", "CL", "4480")):
            done = False
            try:
                rows = src.fd_standings(fd_code)
                if rows:
                    _save_standings(conn, comp, str(yr), rows, "fd", False); parts.append(f"{comp}: {len(rows)} (fd)"); done = True; netfetch.mark_source("fd", True, "clasificación")
            except src.NeedsKey:
                pass
            except Exception as exc:
                netfetch.mark_source("fd", False, "clasificación", str(exc))
            if not done:
                try:
                    rows = src.ts_standings(ts_id, f"{yr}-{yr + 1}")
                    if rows:
                        _save_standings(conn, comp, str(yr), rows, "ts", True); parts.append(f"{comp}: {len(rows)} (ts, parcial)"); netfetch.mark_source("ts", True, "clasificación")
                    else:
                        parts.append(f"{comp}: sin datos")
                except Exception as exc:
                    netfetch.mark_source("ts", False, "clasificación", str(exc)); parts.append(f"{comp}: error")
    finally:
        conn.close()
    return "; ".join(parts)


def sync_squad() -> str:
    conn = db.connect()
    try:
        players, source = [], None
        try:
            players, source = src.fd_squad(), "fd"
        except src.NeedsKey:
            pass
        except Exception as exc:
            netfetch.mark_source("fd", False, "plantilla", str(exc))
        if not players:
            try:
                players, source = src.ts_squad(), "ts"
            except Exception as exc:
                netfetch.mark_source("ts", False, "plantilla", str(exc)); return "error en la plantilla"
        now = iso(utcnow())
        conn.execute("DELETE FROM fcb_squad WHERE source!=?", (source,))
        for p in players:
            conn.execute("INSERT INTO fcb_squad(key, name, position, number, nationality, birth, source, updated_at) VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(key) DO UPDATE SET "
                         "name=excluded.name, position=excluded.position, number=COALESCE(excluded.number, number), nationality=excluded.nationality, birth=excluded.birth, updated_at=excluded.updated_at",
                         (p["key"], p["name"], p.get("position"), p.get("number"), p.get("nationality"), p.get("birth"), source, now))
        extra = ""
        try:                                                     # lesionados y estadísticas solo con API-Football; goleadores con football-data
            inj = src.af_injuries(season_year())
            for i in inj:
                conn.execute("UPDATE fcb_squad SET availability='injured', availability_note=? WHERE lower(name)=lower(?)", ((i.get("reason") or "")[:120], i.get("name") or ""))
            extra += f"; {len(inj)} lesiones (af)"
        except (src.NeedsKey, netfetch.FetchError):
            pass
        try:
            for p in (src.af_players(season_year()) if _has_af() else []):
                conn.execute("UPDATE fcb_squad SET stats=? WHERE lower(name)=lower(?)", (json.dumps(p), p.get("name") or ""))
        except (src.NeedsKey, netfetch.FetchError):
            pass
        return f"{len(players)} jugadores ({source}){extra}"
    finally:
        conn.close()


def _has_af() -> bool:
    return bool(get_settings().api_football_key) and netfetch.usage_today("af") < 90


def sync_news() -> str:
    conn = db.connect()
    try:
        items, errors = src.news()
        now = iso(utcnow()); n = 0
        for it in items:
            cur = conn.execute("INSERT OR IGNORE INTO fcb_news(url, title, published, source, fetched_at) VALUES (?,?,?,?,?)", (it["url"], it["title"], it["published"], it["source"], now))
            n += cur.rowcount
        conn.execute("DELETE FROM fcb_news WHERE id NOT IN (SELECT id FROM fcb_news ORDER BY COALESCE(published, fetched_at) DESC LIMIT 400)")
        for e in errors:
            netfetch.mark_source("rss", False, "noticias", e)
        if items:
            netfetch.mark_source("rss", True, f"{len(items)} titulares")
        if errors and not items:
            raise netfetch.FetchError("; ".join(errors)[:200])
        return f"{n} nuevos de {len(items)}" + (f"; fallos: {len(errors)}" if errors else "")
    finally:
        conn.close()


def sync_all() -> str:
    return " | ".join((sync_calendar(), sync_standings(), sync_squad()))


# ------------------------------------------------------------------ modo sin spoilers
def spoiler_hidden(conn, m) -> bool:
    if m["spoiler"] is not None:
        return bool(m["spoiler"])
    return appsettings.get_bool(conn, "spoiler_free")


def events_of(conn, match_id: int) -> list[dict]:
    rows = conn.execute("SELECT minute, kind, team, player, detail FROM fcb_events WHERE match_id=? ORDER BY CAST(minute AS INTEGER), id", (match_id,)).fetchall()
    return [dict(r) for r in rows]


def public_match(conn, m, detail: bool = False) -> dict:
    hidden = spoiler_hidden(conn, m) and m["status"] in ("live", "finished")
    d = {"id": m["id"], "uid": m["uid"], "competition": m["competition"], "competition_name": m["competition_name"], "round": m["round"], "home": m["home"], "away": m["away"],
         "fcb_home": bool(m["fcb_home"]), "kickoff": m["kickoff"], "status": m["status"], "venue": m["venue"], "source": m["source"], "simulated": m["source"] == "sim",
         "spoiler_override": m["spoiler"], "masked": hidden,
         "home_score": None if hidden else m["home_score"], "away_score": None if hidden else m["away_score"]}
    if detail:
        d["events"] = [] if hidden else events_of(conn, m["id"])
        d["lineup"] = json.loads(m["lineup"]) if m["lineup"] else None
    return d


# ------------------------------------------------------------------ directo, alineación y avisos
def _lineup_text(lu: dict | None) -> str:
    if not lu or not lu.get("start"):
        return ""
    names = ", ".join(str(p.get("name")) for p in lu["start"] if p.get("name"))
    return (f"({lu['formation']}) " if lu.get("formation") else "") + names


def _store_events(conn, m, events: list[dict]) -> None:
    for e in events:
        conn.execute("INSERT OR IGNORE INTO fcb_events(match_id, minute, kind, team, player, detail) VALUES (?,?,?,?,?,?)", (m["id"], e["minute"], e["kind"], e["team"], e["player"], e["detail"]))


def refresh_live(conn, m) -> None:
    """Actualiza estado, marcador, goles y alineación desde la mejor fuente disponible (API-Football si hay cupo; si no, TheSportsDB)."""
    if m["source"] == "sim":
        return
    uid = m["uid"]
    if m["ext_af"] and _has_af():
        try:
            f = [r for r in src.af_matches(season_year()) if r["ext"] == m["ext_af"]]
            if f:
                conn.execute("UPDATE fcb_matches SET status=?, home_score=?, away_score=?, updated_at=? WHERE id=?", (f[0]["status"], f[0]["hs"], f[0]["as"], iso(utcnow()), m["id"]))
            lu = src.af_lineup(m["ext_af"])
            if lu:
                conn.execute("UPDATE fcb_matches SET lineup=? WHERE id=?", (json.dumps(lu), m["id"]))
            _store_events(conn, m, src.af_events(m["ext_af"], m["home"], m["away"]))
            netfetch.mark_source("af", True, "directo"); return
        except (src.NeedsKey, netfetch.FetchError) as exc:
            netfetch.mark_source("af", False, "directo", str(exc))
    if m["ext_ts"]:
        try:
            snap = src.ts_event(m["ext_ts"], 40)
            conn.execute("UPDATE fcb_matches SET status=?, home_score=COALESCE(?,home_score), away_score=COALESCE(?,away_score), updated_at=? WHERE id=?",
                         (snap["status"], snap["hs"], snap["as"], iso(utcnow()), m["id"]))
            _store_events(conn, m, src.ts_timeline(m["ext_ts"], m["home"], m["away"], 40))
            if not m["lineup"]:
                lu = src.ts_lineup(m["ext_ts"], 90)
                if lu:
                    conn.execute("UPDATE fcb_matches SET lineup=? WHERE id=?", (json.dumps(lu), m["id"]))
            netfetch.mark_source("ts", True, "directo")
        except Exception as exc:
            netfetch.mark_source("ts", False, "directo", str(exc))
            coverage(conn, uid, "directo", "ts", False, str(exc))


def _send(conn, m, title: str, message: str, key: str, priority: int = 4) -> dict:
    return push.send(conn, "hub-fcb", title, message, kind="match", priority=priority, key=key, tags=["soccer"], click=None)


def process_notifications(conn, m_id: int, now: datetime | None = None) -> list[str]:
    """Aplica las reglas de aviso sobre el estado actual del partido. Devuelve lo enviado/retenido (para pruebas y trazas)."""
    now = now or utcnow()
    m = conn.execute("SELECT * FROM fcb_matches WHERE id=?", (m_id,)).fetchone()
    out = []
    ko = parse(m["kickoff"])
    mins = (ko - now).total_seconds() / 60
    hidden = spoiler_hidden(conn, m)
    vs = f"{m['home']} - {m['away']}"
    lu = json.loads(m["lineup"]) if m["lineup"] else None
    uid = m["uid"]
    # 1) previo: a falta de 60 min (no si ya empezó o el Hub estuvo parado)
    if not m["n_pre"] and m["status"] == "scheduled" and 0 < mins <= PRE_MIN:
        hhmm = madrid(m["kickoff"]).strftime("%H:%M")
        txt = f"{m['competition_name']} · {hhmm} (Madrid)\n" + (f"Alineación: {_lineup_text(lu)}" if lu else "Alineación aún no disponible.")
        r = _send(conn, m, f"En 1 h: {vs}", txt, f"fcb-pre-{uid}-{m['kickoff']}")
        conn.execute("UPDATE fcb_matches SET n_pre=1, n_lineup=? WHERE id=?", (1 if lu else 0, m["id"]))
        coverage(conn, uid, "alineación a T-60", m["source"], bool(lu), f"faltaban {int(mins)} min")
        out.append(f"pre:{r['status']}")
    # 2) alineación que llega después del aviso previo
    elif m["n_pre"] and not m["n_lineup"] and lu and m["status"] in ("scheduled", "live"):
        r = _send(conn, m, "Alineación confirmada", f"{vs}\n{_lineup_text(lu)}", f"fcb-lineup-{uid}")
        conn.execute("UPDATE fcb_matches SET n_lineup=1 WHERE id=?", (m["id"],))
        coverage(conn, uid, "alineación tardía", m["source"], True, f"a {int(mins)} min del inicio" if mins > 0 else f"{int(-mins)} min después del inicio")
        out.append(f"lineup:{r['status']}")
    # 3) empieza (también con sin spoilers: no revela nada)
    if not m["n_start"] and m["status"] == "live":
        r = _send(conn, m, "Empieza el partido", vs, f"fcb-start-{uid}")
        conn.execute("UPDATE fcb_matches SET n_start=1 WHERE id=?", (m["id"],))
        out.append(f"start:{r['status']}")
    # 4) goles
    total = (m["home_score"] or 0) + (m["away_score"] or 0)
    if m["status"] in ("live", "finished") and m["home_score"] is not None and total != m["goals_seen"]:
        if total > m["goals_seen"]:
            goals = [e for e in events_of(conn, m["id"]) if e["kind"] == "goal"]
            complete = len(goals) >= total          # con la cronología incompleta (frecuente en la fuente gratuita) no se atribuye el gol a nadie
            for n in range(m["goals_seen"], total):
                if hidden:
                    out.append("goal:oculto"); continue
                ev = goals[n] if complete else None
                who = ("Gol del Barça" if src.is_fcb(ev["team"]) else f"Gol del {ev['team']}") if ev else "Gol"
                extra = f"\n{ev['minute']}' {ev['player']}".rstrip() if ev and (ev["minute"] or ev["player"]) else ""
                r = _send(conn, m, who, f"{m['home']} {m['home_score']}-{m['away_score']} {m['away']}{extra}", f"fcb-goal-{uid}-{n}", priority=5)
                out.append(f"goal:{r['status']}")
                coverage(conn, uid, "gol detectado", m["source"], True, "con autor" if ev else ("solo marcador (cronología incompleta)" if goals else "solo marcador"))
        elif not hidden:
            r = _send(conn, m, "Marcador corregido", f"{m['home']} {m['home_score']}-{m['away_score']} {m['away']} (gol anulado)", f"fcb-fix-{uid}-{total}")
            out.append(f"fix:{r['status']}")
        conn.execute("UPDATE fcb_matches SET goals_seen=? WHERE id=?", (total, m["id"]))
    # 5) final
    if not m["n_final"] and m["status"] == "finished":
        if not hidden and m["home_score"] is not None:
            r = _send(conn, m, "Final del partido", f"{m['home']} {m['home_score']}-{m['away_score']} {m['away']}", f"fcb-final-{uid}")
            out.append(f"final:{r['status']}")
        else:
            out.append("final:oculto" if hidden else "final:sin-marcador")
        conn.execute("UPDATE fcb_matches SET n_final=1 WHERE id=?", (m["id"],))
        coverage(conn, uid, "final detectado", m["source"], True, f"{int((now - ko).total_seconds() / 60)} min tras el inicio")
    return out


def live_tick(now: datetime | None = None) -> str:
    now = now or utcnow()
    conn = db.connect()
    try:
        lo, hi = iso(now - timedelta(minutes=LIVE_AFTER)), iso(now + timedelta(minutes=LIVE_AHEAD))
        rows = conn.execute("SELECT id FROM fcb_matches WHERE kickoff BETWEEN ? AND ? AND (status IN ('scheduled','live') OR n_final=0) AND status NOT IN ('postponed','cancelled')", (lo, hi)).fetchall()
        sent = []
        for r in rows:
            m = conn.execute("SELECT * FROM fcb_matches WHERE id=?", (r["id"],)).fetchone()
            refresh_live(conn, m)
            sent += process_notifications(conn, r["id"], now)
        return f"{len(rows)} partidos en ventana" + (f"; avisos: {', '.join(sent)}" if sent else "")
    finally:
        conn.close()


# ------------------------------------------------------------------ partido simulado (pruebas de punta a punta)
def sim_action(conn, action: str) -> dict:
    now = utcnow()
    m = conn.execute("SELECT * FROM fcb_matches WHERE source='sim'").fetchone()
    if action == "clear":
        if m:
            conn.execute("DELETE FROM fcb_matches WHERE id=?", (m["id"],))
        return {"cleared": bool(m)}
    if action == "start":
        if m:
            conn.execute("DELETE FROM fcb_matches WHERE id=?", (m["id"],))
        lineup = {"formation": "4-3-3", "start": [{"name": n, "number": i + 1, "pos": "XI"} for i, n in enumerate(["Portero Sim", "Lateral Sim", "Central Sim", "Central Sim 2", "Lateral Sim 2", "Medio Sim", "Medio Sim 2", "Medio Sim 3", "Extremo Sim", "Delantero Sim", "Extremo Sim 2"])], "subs": []}
        conn.execute("INSERT INTO fcb_matches(uid, competition, competition_name, season, round, home, away, fcb_home, kickoff, status, venue, last_modified, source, updated_at, lineup) "
                     "VALUES (?,'OTHER','Partido simulado','sim','—','FC Barcelona','Rival Simulado',1,?,'scheduled','Estadio de pruebas',?,'sim',?,?)",
                     ("fcb-sim-" + secrets.token_hex(3), iso(now + timedelta(minutes=55)), iso(now), iso(now), json.dumps(lineup)))   # uid nuevo por simulación: los avisos no se deduplican con los de otra prueba
        return {"started": True}
    if not m:
        raise ValueError("no hay partido simulado: usa «start»")
    if action == "live":
        conn.execute("UPDATE fcb_matches SET status='live', kickoff=?, home_score=0, away_score=0 WHERE id=?", (iso(now - timedelta(minutes=1)), m["id"]))
    elif action in ("goal_home", "goal_away"):
        home = action == "goal_home"
        col = "home_score" if home else "away_score"
        conn.execute("UPDATE fcb_matches SET status='live', home_score=COALESCE(home_score,0), away_score=COALESCE(away_score,0) WHERE id=?", (m["id"],))
        conn.execute(f"UPDATE fcb_matches SET {col}={col}+1 WHERE id=?", (m["id"],))
        cur = conn.execute("SELECT home_score, away_score FROM fcb_matches WHERE id=?", (m["id"],)).fetchone()
        n = cur["home_score"] + cur["away_score"]
        conn.execute("INSERT OR IGNORE INTO fcb_events(match_id, minute, kind, team, player, detail) VALUES (?,?,?,?,?,?)",
                     (m["id"], str(10 + 7 * n), "goal", "FC Barcelona" if home else "Rival Simulado", "Delantero Sim" if home else "Rival Sim", "Normal Goal"))
    elif action == "final":
        conn.execute("UPDATE fcb_matches SET status='finished' WHERE id=?", (m["id"],))
    else:
        raise ValueError("acción desconocida")
    return {"ok": True}


# ------------------------------------------------------------------ calendario .ics
def _esc(s: str) -> str:
    return (s or "").replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\r", "").replace("\n", "\\n")


def _fold(line: str) -> list[str]:
    raw = line.encode("utf-8")
    if len(raw) <= 75:
        return [line]
    out, cur = [], ""
    for ch in line:
        if len((cur + ch).encode("utf-8")) > (75 if not out else 74):
            out.append(cur); cur = ch
        else:
            cur += ch
    out.append(cur)
    return [out[0]] + [" " + p for p in out[1:]]


VTIMEZONE = ["BEGIN:VTIMEZONE", "TZID:Europe/Madrid", "BEGIN:DAYLIGHT", "TZOFFSETFROM:+0100", "TZOFFSETTO:+0200", "TZNAME:CEST", "DTSTART:19700329T020000",
             "RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=-1SU", "END:DAYLIGHT", "BEGIN:STANDARD", "TZOFFSETFROM:+0200", "TZOFFSETTO:+0100", "TZNAME:CET", "DTSTART:19701025T030000",
             "RRULE:FREQ=YEARLY;BYMONTH=10;BYDAY=-1SU", "END:STANDARD", "END:VTIMEZONE"]


def build_ics(conn) -> str:
    """Calendario suscribible. Nunca lleva resultados (compatible con el modo sin spoilers). UID estable; SEQUENCE y LAST-MODIFIED suben si cambia el horario."""
    L = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Homelab Hub//FC Barcelona//ES", "CALSCALE:GREGORIAN", "X-WR-CALNAME:FC Barcelona", "X-WR-TIMEZONE:Europe/Madrid",
         "REFRESH-INTERVAL;VALUE=DURATION:PT1H", "X-PUBLISHED-TTL:PT1H", *VTIMEZONE]
    lo = iso(utcnow() - timedelta(days=45))
    for m in conn.execute("SELECT * FROM fcb_matches WHERE source!='sim' AND kickoff>=? ORDER BY kickoff", (lo,)):
        local = madrid(m["kickoff"])
        status = {"cancelled": "CANCELLED", "postponed": "TENTATIVE"}.get(m["status"], "CONFIRMED")
        summ = f"{m['home']} - {m['away']} ({m['competition_name']})" + (" · aplazado" if m["status"] == "postponed" else "")
        desc = m["competition_name"] + (f", jornada {m['round']}" if m["round"] else "")
        L += ["BEGIN:VEVENT", f"UID:{m['uid']}@homelab-hub", f"DTSTAMP:{parse(m['last_modified']).strftime('%Y%m%dT%H%M%SZ')}",
              f"LAST-MODIFIED:{parse(m['last_modified']).strftime('%Y%m%dT%H%M%SZ')}", f"SEQUENCE:{m['sequence']}", f"DTSTART;TZID=Europe/Madrid:{local.strftime('%Y%m%dT%H%M%S')}",
              "DURATION:PT2H", f"SUMMARY:{_esc(summ)}", f"DESCRIPTION:{_esc(desc)}", f"STATUS:{status}", "TRANSP:TRANSPARENT", "CATEGORIES:FC Barcelona"]
        if m["venue"]:
            L.append(f"LOCATION:{_esc(m['venue'])}")
        L.append("END:VEVENT")
    L.append("END:VCALENDAR")
    return "\r\n".join(part for line in L for part in _fold(line)) + "\r\n"


# ------------------------------------------------------------------ tokens del calendario (uno por dispositivo, revocables)
def create_cal_token(conn, name: str) -> dict:
    n = conn.execute("SELECT COUNT(*) FROM fcb_cal_tokens WHERE revoked_at IS NULL").fetchone()[0]
    if n >= 5:
        raise ValueError("ya hay 5 suscripciones activas: revoca alguna")
    token = TOKEN_PREFIX + secrets.token_urlsafe(32)
    name = " ".join((name or "Calendario").split())[:40] or "Calendario"
    cid = conn.execute("INSERT INTO fcb_cal_tokens(name, token_hash, created_at) VALUES (?,?,?)", (name, hash_secret(token), iso(utcnow()))).lastrowid
    return {"id": cid, "name": name, "token": token}


def auth_cal_token(conn, token: str, ip: str):
    if not token or not token.startswith(TOKEN_PREFIX) or len(token) > 100:
        return None
    r = conn.execute("SELECT * FROM fcb_cal_tokens WHERE token_hash=? AND revoked_at IS NULL", (hash_secret(token),)).fetchone()
    if r:
        conn.execute("UPDATE fcb_cal_tokens SET last_used_at=?, last_ip=? WHERE id=?", (iso(utcnow()), ip[:45], r["id"]))
    return r


# ------------------------------------------------------------------ tareas programadas
def _job_sync() -> str:
    return sync_all()


def _job_news() -> str:
    return sync_news()


def _job_live() -> str:
    return live_tick()


def register_jobs() -> None:
    scheduler.register("fcb_sync", "Barça: calendario, clasificación y plantilla", _job_sync, every=6 * 3600, group="barça")
    scheduler.register("fcb_noticias", "Barça: titulares de fichajes (RSS)", _job_news, every=3600, group="barça")
    scheduler.register("fcb_directo", "Barça: modo partido (alineación, goles y final)", _job_live, every=60, group="barça")
    scheduler.register("cache_limpieza", "Limpieza de la caché de fuentes externas", lambda: f"{netfetch.prune_cache()} entradas borradas", at="04:20", grace=600, group="sistema")
