"""POST /api/webhooks/grafana — Grafana Unified Alerting (contact point «webhook»)."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Request

from ..config import get_settings
from ..db import get_db
from ..security import require_token
from ..services import notify

router = APIRouter(prefix="/api/webhooks", tags=["webhooks"])

MAX_BODY = 1024 * 1024
MAX_ALERTS = 200
ZERO_DATES = ("0001-01-01T00:00:00Z", "0001-01-01T00:00:00")


def _parse_ts(value) -> datetime | None:
    if not isinstance(value, str) or not value or value.startswith("0001-01-01"):
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _local(dt: datetime) -> str:
    return dt.astimezone(ZoneInfo(get_settings().tz)).strftime("%Y-%m-%dT%H:%M")


def _text(v, limit=500) -> str:
    return str(v)[:limit] if v is not None else ""


def _normalize(raw: dict) -> dict:
    labels = raw.get("labels") if isinstance(raw.get("labels"), dict) else {}
    ann = raw.get("annotations") if isinstance(raw.get("annotations"), dict) else {}
    labels = {_text(k, 100): _text(v, 300) for k, v in list(labels.items())[:40]}
    ann = {_text(k, 100): _text(v, 1000) for k, v in list(ann.items())[:40]}
    status = str(raw.get("status", "")).lower()
    if status not in ("firing", "resolved"):
        raise HTTPException(422, f"estado de alerta no válido: {status!r}")
    fp = _text(raw.get("fingerprint"), 100).strip()
    if not fp:   # sin fingerprint: se deriva de las etiquetas (estable entre envíos)
        fp = "derived-" + hashlib.sha256(json.dumps(labels, sort_keys=True).encode()).hexdigest()[:24]
    return {
        "fingerprint": fp, "status": status, "name": labels.get("alertname") or ann.get("summary") or "alerta sin nombre",
        "severity": labels.get("severity", ""), "summary": ann.get("summary", ""), "description": ann.get("description", ""),
        "labels": labels, "annotations": ann, "generator_url": _text(raw.get("generatorURL"), 500),
        "starts_at": _parse_ts(raw.get("startsAt")), "ends_at": _parse_ts(raw.get("endsAt")),
    }


def _calendar_entry(conn, a: dict) -> None:
    start = a["starts_at"] or datetime.now(timezone.utc)
    if a["status"] == "resolved" and a["ends_at"]:
        end = a["ends_at"]
    else:
        end = start + timedelta(minutes=30)
    key = f"alert:{a['fingerprint']}:{start.strftime('%Y%m%dT%H%M%S')}"
    title = f"{'RESUELTA' if a['status'] == 'resolved' else 'ALERTA'}: {a['name']}"[:120]
    notes = "\n".join(x for x in (a["summary"], a["description"]) if x)[:2000]
    conn.execute(
        """INSERT INTO calendar_events(title, kind, start, "end", all_day, notes, ext_key) VALUES (?, 'alert', ?, ?, 0, ?, ?)
           ON CONFLICT(ext_key) DO UPDATE SET title=excluded.title, "end"=excluded."end", notes=excluded.notes,
           updated_at=strftime('%Y-%m-%dT%H:%M:%SZ','now')""",
        (title, _local(start), _local(end), notes, key))


def _upsert(conn, a: dict, now: str) -> str:
    """Devuelve 'new' | 'changed' | 'duplicate'. Dedupe por fingerprint; solo un cambio de estado cuenta como novedad."""
    row = conn.execute("SELECT * FROM alerts WHERE fingerprint=?", (a["fingerprint"],)).fetchone()
    iso = lambda d: d.strftime("%Y-%m-%dT%H:%M:%SZ") if d else None
    fields = (a["name"], a["severity"], a["summary"], a["description"], json.dumps(a["labels"], ensure_ascii=False),
              json.dumps(a["annotations"], ensure_ascii=False), a["generator_url"], iso(a["starts_at"]), iso(a["ends_at"]))
    if row is None:
        conn.execute("""INSERT INTO alerts(fingerprint, status, name, severity, summary, description, labels, annotations, generator_url,
                        starts_at, ends_at, first_seen, last_seen) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                     (a["fingerprint"], a["status"], *fields, now, now))
        outcome = "new"
    elif row["status"] != a["status"]:
        conn.execute("""UPDATE alerts SET status=?, name=?, severity=?, summary=?, description=?, labels=?, annotations=?, generator_url=?,
                        starts_at=?, ends_at=?, last_seen=?, count=count+1, changes=changes+1 WHERE fingerprint=?""",
                     (a["status"], *fields, now, a["fingerprint"]))
        outcome = "changed"
    else:
        conn.execute("UPDATE alerts SET last_seen=?, count=count+1 WHERE fingerprint=?", (now, a["fingerprint"]))
        outcome = "duplicate"
    conn.execute("INSERT INTO alert_log(fingerprint, status, outcome, received_at) VALUES (?,?,?,?)", (a["fingerprint"], a["status"], outcome, now))
    if outcome != "duplicate":
        _calendar_entry(conn, a)
    return outcome


def _mail_text(items: list[dict]) -> tuple[str, str]:
    firing = [a for a in items if a["status"] == "firing"]
    head = firing[0] if firing else items[0]
    state = "FIRING" if firing else "RESUELTA"
    extra = f" (+{len(items) - 1})" if len(items) > 1 else ""
    subject = f"[Grafana] {state}: {head['name']}{extra}"
    lines = []
    for a in items:
        lines += [f"{'FIRING' if a['status'] == 'firing' else 'RESUELTA'}  {a['name']}  [{a['severity'] or 'sin severidad'}]",
                  f"  Resumen: {a['summary'] or '-'}", f"  Detalle: {a['description'] or '-'}",
                  f"  Inicio: {a['starts_at'].isoformat() if a['starts_at'] else '-'}",
                  "  Etiquetas: " + ", ".join(f"{k}={v}" for k, v in sorted(a["labels"].items())),
                  f"  Origen: {a['generator_url'] or '-'}", ""]
    return subject, "\n".join(lines)


@router.post("/grafana")
async def grafana(request: Request, conn=Depends(get_db, scope="function")):
    require_token(request, get_settings().webhook_token)
    raw = await request.body()
    if len(raw) > MAX_BODY:
        raise HTTPException(413, "cuerpo demasiado grande")
    try:
        payload = json.loads(raw or b"null")
    except ValueError:
        raise HTTPException(400, "JSON no válido")
    if not isinstance(payload, dict) or not isinstance(payload.get("alerts"), list):
        raise HTTPException(422, "se esperaba un objeto con la lista «alerts» (formato de Grafana Unified Alerting)")
    if len(payload["alerts"]) > MAX_ALERTS:
        raise HTTPException(413, f"demasiadas alertas (máx. {MAX_ALERTS})")
    items = []
    for a in payload["alerts"]:
        if not isinstance(a, dict):
            raise HTTPException(422, "cada alerta debe ser un objeto")
        items.append(_normalize(a))
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    result = {"received": len(items), "new": 0, "changed": 0, "duplicates": 0, "mail": "none"}
    to_mail = []
    for a in items:
        outcome = _upsert(conn, a, now)
        result[{"new": "new", "changed": "changed", "duplicate": "duplicates"}[outcome]] += 1
        if outcome != "duplicate":
            to_mail.append(a)
    if to_mail:
        subject, body = _mail_text(to_mail)
        result["mail"] = notify.send_mail(conn, subject, body)
    return result
