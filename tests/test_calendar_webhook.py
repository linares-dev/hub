import json
import smtplib

import pytest

from app.config import get_settings
from conftest import GRAFANA, TOKEN

HOOK = "/api/webhooks/grafana"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def alert(fp="fp-1", status="firing", name="usb-backup-down", **extra):
    a = {"status": status, "labels": {"alertname": name, "severity": "critical", "instance": "pvt"},
         "annotations": {"summary": "El USB de backup no está montado", "description": "lleva 5 min caído"},
         "startsAt": "2026-12-12T21:00:00Z", "endsAt": "0001-01-01T00:00:00Z", "fingerprint": fp,
         "generatorURL": "http://grafana.lab/alerting/grafana/x/view"}
    a.update(extra)
    return a


def payload(*alerts, status="firing"):
    return {"receiver": "hub", "status": status, "alerts": list(alerts), "version": "1", "orgId": 1}


# ------------------------------------------------------------------ token
def test_webhook_without_token_is_401(client):
    r = client.post(HOOK, json=payload(alert()))
    assert r.status_code == 401 and r.headers["www-authenticate"] == "Bearer"
    assert client.get("/api/calendar/alerts").json()["alerts"] == []          # no se registró nada


@pytest.mark.parametrize("hdr", [{"Authorization": "Bearer mal"}, {"X-Webhook-Token": "mal"}, {"Authorization": "Basic " + TOKEN},
                                 {"Authorization": "Bearer "}, {"X-Webhook-Token": TOKEN + "x"}, {"X-Webhook-Token": TOKEN[:-1]}])
def test_webhook_wrong_token_is_401(client, hdr):
    assert client.post(HOOK, json=payload(alert()), headers=hdr).status_code == 401


def test_webhook_fails_closed_without_configured_token(client, monkeypatch):
    monkeypatch.setenv("WEBHOOK_TOKEN", "")
    get_settings.cache_clear()
    assert client.post(HOOK, json=payload(alert()), headers={"X-Webhook-Token": ""}).status_code == 401
    assert client.post(HOOK, json=payload(alert()), headers=AUTH).status_code == 401


@pytest.mark.parametrize("hdr", [AUTH, {"X-Webhook-Token": TOKEN}, {"authorization": f"bearer {TOKEN}"}])
def test_webhook_accepts_both_header_styles(client, hdr):
    r = client.post(HOOK, json=payload(alert()), headers=hdr)
    assert r.status_code == 200 and r.json()["new"] == 1


def test_webhook_from_grafana_ip_with_token(make_client):
    r = make_client(GRAFANA).post(HOOK, json=payload(alert()), headers=AUTH)
    assert r.status_code == 200 and r.json()["received"] == 1


# ------------------------------------------------------------------ dry-run y registro
def test_dry_run_when_no_smtp(client):
    r = client.post(HOOK, json=payload(alert()), headers=AUTH).json()
    assert r == {"received": 1, "new": 1, "changed": 0, "duplicates": 0, "mail": "dry-run"}
    mails = client.get("/api/calendar/mail-log").json()["mails"]
    assert len(mails) == 1 and mails[0]["status"] == "dry-run" and mails[0]["subject"] == "[Grafana] FIRING: usb-backup-down"


def test_dedupe_by_fingerprint_and_resolved_transition(client):
    assert client.post(HOOK, json=payload(alert()), headers=AUTH).json()["new"] == 1
    again = client.post(HOOK, json=payload(alert()), headers=AUTH).json()                  # repetición idéntica
    assert again["duplicates"] == 1 and again["new"] == 0 and again["mail"] == "none"
    res = client.post(HOOK, json=payload(alert(status="resolved", endsAt="2026-12-12T21:10:00Z"), status="resolved"), headers=AUTH).json()
    assert res["changed"] == 1 and res["mail"] == "dry-run"
    alerts = client.get("/api/calendar/alerts").json()["alerts"]
    assert len(alerts) == 1 and alerts[0]["status"] == "resolved" and alerts[0]["count"] == 3 and alerts[0]["changes"] == 2
    again = client.post(HOOK, json=payload(alert(status="resolved", endsAt="2026-12-12T21:10:00Z")), headers=AUTH).json()
    assert again["duplicates"] == 1
    refire = client.post(HOOK, json=payload(alert()), headers=AUTH).json()                 # vuelve a saltar
    assert refire["changed"] == 1
    assert client.get("/api/calendar/alerts?status=firing").json()["alerts"][0]["fingerprint"] == "fp-1"
    subjects = [m["subject"] for m in client.get("/api/calendar/mail-log").json()["mails"]]
    assert subjects == ["[Grafana] FIRING: usb-backup-down", "[Grafana] RESUELTA: usb-backup-down", "[Grafana] FIRING: usb-backup-down"][::-1]


def test_resolved_without_previous_firing_is_recorded(client):
    r = client.post(HOOK, json=payload(alert(fp="solo-resuelta", status="resolved", endsAt="2026-12-12T22:00:00Z")), headers=AUTH).json()
    assert r["new"] == 1
    assert client.get("/api/calendar/alerts").json()["alerts"][0]["status"] == "resolved"


def test_multiple_alerts_one_mail(client):
    r = client.post(HOOK, json=payload(alert("a"), alert("b", name="otra"), alert("c", status="resolved")), headers=AUTH).json()
    assert r["new"] == 3 and r["mail"] == "dry-run"
    mails = client.get("/api/calendar/mail-log").json()["mails"]
    assert len(mails) == 1 and mails[0]["subject"].endswith("(+2)")


def test_fingerprint_derived_when_missing(client):
    a = alert(); a.pop("fingerprint")
    assert client.post(HOOK, json=payload(a), headers=AUTH).json()["new"] == 1
    assert client.post(HOOK, json=payload(a), headers=AUTH).json()["duplicates"] == 1
    assert client.get("/api/calendar/alerts").json()["alerts"][0]["fingerprint"].startswith("derived-")


def test_alert_creates_calendar_event_in_madrid_time(client):
    client.post(HOOK, json=payload(alert()), headers=AUTH)
    ev = client.get("/api/calendar/events?from=2026-12-12&to=2026-12-12").json()["events"]
    assert len(ev) == 1 and ev[0]["kind"] == "alert" and ev[0]["start"] == "2026-12-12T22:00" and not ev[0]["editable"]
    assert ev[0]["title"].startswith("ALERTA")
    client.post(HOOK, json=payload(alert(status="resolved", endsAt="2026-12-12T21:10:00Z")), headers=AUTH)
    ev = client.get("/api/calendar/events?from=2026-12-12&to=2026-12-12").json()["events"]
    assert len(ev) == 1 and ev[0]["title"].startswith("RESUELTA") and ev[0]["end"] == "2026-12-12T22:10"


@pytest.mark.parametrize("body,code", [(b"no es json", 400), (b"", 422), (b"[]", 422), (b'{"alerts": "x"}', 422), (b'{"alerts": [1]}', 422),
                                       (b'{"alerts": [{"status": "raro"}]}', 422), (b'{"foo": 1}', 422)])
def test_malformed_payloads(client, body, code):
    r = client.post(HOOK, content=body, headers={**AUTH, "Content-Type": "application/json"})
    assert r.status_code == code
    assert client.get("/api/calendar/alerts").json()["alerts"] == []


def test_too_many_alerts(client):
    assert client.post(HOOK, json=payload(*[alert(f"f{i}") for i in range(201)]), headers=AUTH).status_code == 413


def test_header_injection_in_alert_name(client):
    client.post(HOOK, json=payload(alert(name="mala\r\nBcc: x@y.z")), headers=AUTH)
    subject = client.get("/api/calendar/mail-log").json()["mails"][0]["subject"]
    assert "\n" not in subject and "\r" not in subject


# ------------------------------------------------------------------ SMTP real (simulado)
class FakeSMTP:
    sent, fail = [], False

    def __init__(self, host, port, timeout=0):
        if FakeSMTP.fail:
            raise ConnectionRefusedError("sin servidor")
        self.log = []

    def __enter__(self): return self
    def __exit__(self, *a): return False
    def starttls(self, context=None): self.log.append("starttls")
    def login(self, u, p): self.log.append(("login", u))
    def send_message(self, msg): FakeSMTP.sent.append(msg)


def smtp_env(monkeypatch):
    for k, v in {"SMTP_HOST": "smtp.test", "SMTP_USER": "u", "SMTP_PASSWORD": "p", "SMTP_FROM": "hub@lab", "SMTP_TO": "yo@lab, otro@lab"}.items():
        monkeypatch.setenv(k, v)
    get_settings.cache_clear()
    FakeSMTP.sent, FakeSMTP.fail = [], False
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)


def test_real_smtp_send(client, monkeypatch):
    smtp_env(monkeypatch)
    r = client.post(HOOK, json=payload(alert()), headers=AUTH).json()
    assert r["mail"] == "sent" and len(FakeSMTP.sent) == 1
    m = FakeSMTP.sent[0]
    assert m["To"] == "yo@lab, otro@lab" and m["From"] == "hub@lab" and "FIRING" in m["Subject"] and "usb-backup-down" in m.get_content()
    assert client.get("/api/calendar/mail-log").json()["mails"][0]["status"] == "sent"
    assert client.post(HOOK, json=payload(alert()), headers=AUTH).json()["mail"] == "none"  # el duplicado no manda correo
    assert len(FakeSMTP.sent) == 1


def test_smtp_failure_does_not_break_webhook(client, monkeypatch):
    smtp_env(monkeypatch)
    FakeSMTP.fail = True
    r = client.post(HOOK, json=payload(alert()), headers=AUTH)
    assert r.status_code == 200 and r.json()["mail"] == "error"
    log = client.get("/api/calendar/mail-log").json()["mails"][0]
    assert log["status"] == "error" and "ConnectionRefusedError" in log["error"]
    assert client.get("/api/calendar/alerts").json()["alerts"][0]["status"] == "firing"   # la alerta sí quedó guardada


def test_smtp_host_without_recipients_stays_dry_run(client, monkeypatch):
    monkeypatch.setenv("SMTP_HOST", "smtp.test")
    get_settings.cache_clear()
    assert client.post(HOOK, json=payload(alert()), headers=AUTH).json()["mail"] == "dry-run"


# ------------------------------------------------------------------ calendario CRUD
EV = {"title": "Ventana de mantenimiento", "kind": "maintenance", "start": "2026-12-14T02:00", "end": "2026-12-14T04:00", "notes": "Actualizar el host"}


def test_event_crud(client):
    r = client.post("/api/calendar/events", json=EV)
    assert r.status_code == 201
    ev = r.json()
    assert ev["id"] and ev["editable"] and ev["all_day"] is False
    assert client.get(f"/api/calendar/events/{ev['id']}").json()["title"] == EV["title"]
    upd = client.put(f"/api/calendar/events/{ev['id']}", json={**EV, "title": "Cambiado", "kind": "event"})
    assert upd.status_code == 200 and upd.json()["title"] == "Cambiado" and upd.json()["kind"] == "event"
    assert client.delete(f"/api/calendar/events/{ev['id']}").status_code == 204
    assert client.get(f"/api/calendar/events/{ev['id']}").status_code == 404
    assert client.delete(f"/api/calendar/events/{ev['id']}").status_code == 404
    assert client.put(f"/api/calendar/events/{ev['id']}", json=EV).status_code == 404


def test_all_day_and_range_query(client):
    client.post("/api/calendar/events", json={"title": "Viaje", "start": "2026-12-20", "end": "2026-12-23", "all_day": True})
    client.post("/api/calendar/events", json={"title": "Cumple", "start": "2026-12-25", "all_day": True})
    client.post("/api/calendar/events", json={"title": "Otro mes", "start": "2027-02-01T10:00"})
    q = lambda a, b: [e["title"] for e in client.get(f"/api/calendar/events?from={a}&to={b}").json()["events"]]
    assert q("2026-12-01", "2026-12-31") == ["Viaje", "Cumple"]
    assert q("2026-12-22", "2026-12-22") == ["Viaje"]                           # evento de varios días que solapa
    assert q("2026-12-24", "2026-12-24") == []
    assert q("2027-02-01", "2027-02-01") == ["Otro mes"]


@pytest.mark.parametrize("bad", [
    {"title": ""}, {"title": "   "}, {"title": "x" * 121}, {"kind": "alert"}, {"kind": "subscription"}, {"kind": "otro"},
    {"start": "ayer"}, {"start": "2026-13-01T10:00"}, {"start": "2026-02-30T10:00"}, {"start": "2026-12-14"},       # sin hora y no es de día completo
    {"end": "2026-12-14T01:00"}, {"end": "mañana"}, {"notes": "n" * 2001}, {"all_day": True},
])
def test_event_validation(client, bad):
    assert client.post("/api/calendar/events", json={**EV, **bad}).status_code == 422


def test_range_query_validation(client):
    for q in ("", "?from=2026-12-01", "?from=x&to=y", "?from=2026-12-05&to=2026-12-01", "?from=2026-12-01&to=2026-12-0"):
        assert client.get(f"/api/calendar/events{q}").status_code == 422


def test_system_events_cannot_be_edited(client):
    client.post(HOOK, json=payload(alert()), headers=AUTH)
    ev = client.get("/api/calendar/events?from=2026-12-12&to=2026-12-12").json()["events"][0]
    assert client.put(f"/api/calendar/events/{ev['id']}", json=EV).status_code == 409


def test_xss_in_title_is_stored_verbatim_and_returned_as_json(client):
    r = client.post("/api/calendar/events", json={**EV, "title": "<img src=x onerror=alert(1)>"})
    assert r.status_code == 201 and r.headers["content-type"].startswith("application/json")


def test_alert_list_filters(client):
    assert client.get("/api/calendar/alerts?status=raro").status_code == 422
    client.post(HOOK, json=payload(alert("x"), alert("y", status="resolved")), headers=AUTH)
    assert len(client.get("/api/calendar/alerts").json()["alerts"]) == 2
    assert [a["fingerprint"] for a in client.get("/api/calendar/alerts?status=resolved").json()["alerts"]] == ["y"]


def test_delete_alert_removes_calendar_entries(client):
    client.post(HOOK, json=payload(alert("borra_me%"), alert("queda")), headers=AUTH)
    alerts = {a["fingerprint"]: a for a in client.get("/api/calendar/alerts").json()["alerts"]}
    assert len(client.get("/api/calendar/events?from=2026-12-12&to=2026-12-12").json()["events"]) == 2
    assert client.delete(f"/api/calendar/alerts/{alerts['borra_me%']['id']}").status_code == 204
    assert [a["fingerprint"] for a in client.get("/api/calendar/alerts").json()["alerts"]] == ["queda"]
    assert len(client.get("/api/calendar/events?from=2026-12-12&to=2026-12-12").json()["events"]) == 1
    assert client.delete("/api/calendar/alerts/9999").status_code == 404
