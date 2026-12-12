from datetime import date

import pytest

from app.services import expenses_svc as svc

E = "/api/expenses"


def cats(client):
    return {c["name"]: c["id"] for c in client.get(f"{E}/categories").json()["categories"]}


def tx(client, kind, name, cents, d="2026-12-05", desc=None):
    r = client.post(f"{E}/transactions", json={"date": d, "amount_cents": cents, "kind": kind, "category_id": cats(client)[name], "description": desc})
    assert r.status_code == 201, r.text
    return r.json()


def sub(client, **kw):
    body = {"name": "Netflix", "amount_cents": 1299, "category_id": cats(client)["Suscripciones"], "period": "month", "next_due": "2026-12-20"}
    r = client.post(f"{E}/subscriptions", json={**body, **kw})
    assert r.status_code == 201, r.text
    return r.json()


# ------------------------------------------------------------------ categorías
def test_default_categories_are_seeded(client):
    c = client.get(f"{E}/categories").json()["categories"]
    names = {x["name"]: x for x in c}
    assert names["Nómina"]["kind"] == "income" and names["Vivienda"]["fixed"] and not names["Ocio"]["fixed"]


def test_category_crud_and_rules(client):
    r = client.post(f"{E}/categories", json={"name": "Mascotas", "kind": "expense", "fixed": False})
    assert r.status_code == 201
    cid = r.json()["id"]
    assert client.post(f"{E}/categories", json={"name": "mascotas", "kind": "expense"}).status_code == 409              # único sin distinguir mayúsculas
    assert client.put(f"{E}/categories/{cid}", json={"name": "Animales", "kind": "expense", "fixed": True}).json()["fixed"] is True
    tx(client, "expense", "Animales", 1000)
    assert client.delete(f"{E}/categories/{cid}").status_code == 409                                                  # en uso
    assert client.put(f"{E}/categories/{cid}", json={"name": "Animales", "kind": "income"}).status_code == 409
    free = client.post(f"{E}/categories", json={"name": "Temporal", "kind": "income"}).json()["id"]
    assert client.delete(f"{E}/categories/{free}").status_code == 204 and client.delete(f"{E}/categories/{free}").status_code == 404


@pytest.mark.parametrize("body", [{"name": "", "kind": "expense"}, {"name": "  ", "kind": "expense"}, {"name": "x" * 41, "kind": "expense"}, {"name": "A", "kind": "otro"},
                                  {"name": "A", "kind": "income", "fixed": True}, {"name": "A", "kind": "expense", "fixed": "si"}, {"kind": "expense"}])
def test_category_validation(client, body):
    assert client.post(f"{E}/categories", json=body).status_code == 422


# ------------------------------------------------------------------ movimientos (céntimos)
def test_transaction_crud_in_integer_cents(client):
    t = tx(client, "expense", "Alimentación", 1234, desc="  compra  ")
    assert t["amount_cents"] == 1234 and isinstance(t["amount_cents"], int) and t["description"] == "compra" and t["category"] == "Alimentación"
    upd = client.put(f"{E}/transactions/{t['id']}", json={"date": "2026-12-06", "amount_cents": 99, "kind": "expense", "category_id": t["category_id"], "description": None})
    assert upd.status_code == 200 and upd.json()["amount_cents"] == 99 and upd.json()["description"] is None
    assert client.delete(f"{E}/transactions/{t['id']}").status_code == 204
    assert client.delete(f"{E}/transactions/{t['id']}").status_code == 404 and client.put(f"{E}/transactions/{t['id']}", json={"date": "2026-12-06", "amount_cents": 1, "kind": "expense", "category_id": 1}).status_code == 404


@pytest.mark.parametrize("bad", [
    {"amount_cents": 12.5}, {"amount_cents": "12"}, {"amount_cents": 0}, {"amount_cents": -5}, {"amount_cents": 1_000_000_001}, {"amount_cents": True}, {"amount_cents": None},
    {"date": "05/12/2026"}, {"date": "2026-02-30"}, {"date": "2026-12-5"}, {"kind": "otro"}, {"kind": "income"}, {"category_id": 9999}, {"category_id": "1"}, {"description": "d" * 201},
])
def test_transaction_validation(client, bad):
    body = {"date": "2026-12-05", "amount_cents": 500, "kind": "expense", "category_id": cats(client)["Ocio"], **bad}
    assert client.post(f"{E}/transactions", json=body).status_code in (404, 422)
    assert client.get(f"{E}/transactions").json()["transactions"] == []


def test_category_kind_must_match(client):
    body = {"date": "2026-12-05", "amount_cents": 500, "kind": "income", "category_id": cats(client)["Ocio"]}
    assert client.post(f"{E}/transactions", json=body).status_code == 422


def test_transaction_filters(client):
    tx(client, "expense", "Ocio", 1000, "2026-12-03"); tx(client, "expense", "Salud", 2000, "2026-12-10"); tx(client, "income", "Nómina", 150000, "2026-12-01"); tx(client, "expense", "Ocio", 500, "2026-11-30")
    assert len(client.get(f"{E}/transactions?month=2026-12").json()["transactions"]) == 3
    assert [t["amount_cents"] for t in client.get(f"{E}/transactions?month=2026-12&kind=expense").json()["transactions"]] == [2000, 1000]      # más reciente primero
    assert len(client.get(f"{E}/transactions?category_id={cats(client)['Ocio']}").json()["transactions"]) == 2
    for q in ("?month=2026-13", "?month=26-1", "?kind=otro", "?limit=0", "?limit=5000"):
        assert client.get(f"{E}/transactions{q}").status_code == 422


# ------------------------------------------------------------------ resumen
def test_monthly_summary_fixed_vs_variable_and_comparison(client):
    tx(client, "income", "Nómina", 200000, "2026-12-01")
    tx(client, "expense", "Vivienda", 80000, "2026-12-02"); tx(client, "expense", "Alimentación", 30000, "2026-12-10"); tx(client, "expense", "Ocio", 10000, "2026-12-12")
    tx(client, "income", "Nómina", 190000, "2026-11-01"); tx(client, "expense", "Vivienda", 80000, "2026-11-02"); tx(client, "expense", "Alimentación", 20000, "2026-11-15"); tx(client, "expense", "Salud", 5000, "2026-11-20")
    s = client.get(f"{E}/summary?month=2026-12").json()
    assert (s["income_cents"], s["expense_cents"], s["balance_cents"]) == (200000, 120000, 80000)
    assert (s["fixed_cents"], s["variable_cents"]) == (80000, 40000) and s["transactions"] == 4
    assert s["previous"]["month"] == "2026-11" and s["previous"]["expense_cents"] == 105000 and s["previous"]["fixed_cents"] == 80000
    by = {c["category"]: c for c in s["by_category"]}
    assert by["Alimentación"]["total_cents"] == 30000 and by["Alimentación"]["previous_cents"] == 20000 and by["Vivienda"]["share"] == 66.7
    assert by["Salud"]["total_cents"] == 0 and by["Salud"]["previous_cents"] == 5000                  # aparece lo que gastaste el mes anterior
    assert [c["category"] for c in s["by_category"]][:2] == ["Vivienda", "Alimentación"]                # orden por importe
    assert [h["month"] for h in s["history"]] == ["2026-07", "2026-08", "2026-09", "2026-10", "2026-11", "2026-12"]
    assert s["history"][-1] == {"month": "2026-12", "income_cents": 200000, "expense_cents": 120000}


def test_summary_empty_month_and_validation(client):
    s = client.get(f"{E}/summary?month=2026-01").json()
    assert s["income_cents"] == 0 and s["expense_cents"] == 0 and s["by_category"] == [] and len(s["history"]) == 6
    assert client.get(f"{E}/summary").status_code == 200                                                # mes actual por defecto
    assert client.get(f"{E}/summary?month=2026-1").status_code == 422 and client.get(f"{E}/summary?month=abc").status_code == 422


def test_summary_has_no_float_drift(client):
    for _ in range(10):
        tx(client, "expense", "Ocio", 10)                                                               # 10 × 0,10 € debe ser exactamente 1,00 €
    assert client.get(f"{E}/summary?month=2026-12").json()["expense_cents"] == 100


# ------------------------------------------------------------------ periodicidad
@pytest.mark.parametrize("start,period,anchor,expected", [
    ("2026-01-31", "month", 31, "2026-02-28"), ("2026-02-28", "month", 31, "2026-03-31"), ("2028-01-31", "month", 31, "2028-02-29"),
    ("2026-12-15", "month", 15, "2027-01-15"), ("2026-11-30", "quarter", 30, "2027-02-28"), ("2024-02-29", "year", 29, "2025-02-28"),
    ("2027-02-28", "year", 29, "2028-02-29"), ("2026-12-28", "week", 28, "2027-01-04"), ("2026-12-31", "year", 31, "2027-12-31"),
])
def test_add_period(start, period, anchor, expected):
    assert svc.add_period(date.fromisoformat(start), period, anchor).isoformat() == expected


def test_monthly_equivalent_cost():
    assert svc.monthly_cost(1200, "month") == 1200 and svc.monthly_cost(12000, "year") == 1000 and svc.monthly_cost(3000, "quarter") == 1000
    assert svc.monthly_cost(1000, "week") == 4333


# ------------------------------------------------------------------ suscripciones
def test_subscription_crud(client):
    s = sub(client, in_calendar=True)
    assert s["amount_cents"] == 1299 and s["monthly_cents"] == 1299 and s["period_label"] == "mensual" and s["category"] == "Suscripciones"
    sub(client, name="Seguro coche", amount_cents=48000, category_id=cats(client)["Seguros"], period="year", next_due="2027-03-01")
    lst = client.get(f"{E}/subscriptions").json()
    assert len(lst["subscriptions"]) == 2 and lst["monthly_total_cents"] == 1299 + 4000
    upd = client.put(f"{E}/subscriptions/{s['id']}", json={"name": "Netflix 4K", "amount_cents": 1799, "category_id": s["category_id"], "period": "month", "next_due": "2026-12-22", "active": False})
    assert upd.json()["name"] == "Netflix 4K" and upd.json()["active"] is False
    assert client.get(f"{E}/subscriptions").json()["monthly_total_cents"] == 4000                         # las inactivas no suman
    assert client.delete(f"{E}/subscriptions/{s['id']}").status_code == 204 and client.delete(f"{E}/subscriptions/{s['id']}").status_code == 404


@pytest.mark.parametrize("bad", [{"period": "daily"}, {"next_due": "2026-02-31"}, {"next_due": "pronto"}, {"amount_cents": 0}, {"amount_cents": 9.99}, {"name": " "}, {"category_id": 9999}, {"notes": "n" * 501}])
def test_subscription_validation(client, bad):
    body = {"name": "X", "amount_cents": 500, "category_id": cats(client)["Suscripciones"], "period": "month", "next_due": "2026-12-20", **bad}
    assert client.post(f"{E}/subscriptions", json=body).status_code in (404, 422)


def test_subscription_requires_expense_category(client):
    r = client.post(f"{E}/subscriptions", json={"name": "X", "amount_cents": 500, "category_id": cats(client)["Nómina"], "period": "month", "next_due": "2026-12-20"})
    assert r.status_code == 422


def test_renewal_alerts(client):
    today = svc.today()
    near = sub(client, name="Cercana", next_due=today.replace(day=1).isoformat() if False else (date.fromordinal(today.toordinal() + 3)).isoformat())
    sub(client, name="Lejana", next_due=date.fromordinal(today.toordinal() + 90).isoformat())
    sub(client, name="Pausada", next_due=date.fromordinal(today.toordinal() + 2).isoformat(), active=False)
    r = client.get(f"{E}/renewals?days=30").json()
    assert [x["name"] for x in r["renewals"]] == ["Cercana"] and r["renewals"][0]["days_left"] == 3 and r["total_cents"] == 1299 and not r["renewals"][0]["overdue"]
    assert [x["name"] for x in client.get(f"{E}/renewals?days=120").json()["renewals"]] == ["Cercana", "Lejana"]
    for q in ("?days=0", "?days=400", "?days=x"):
        assert client.get(f"{E}/renewals{q}").status_code == 422
    assert near["id"]


# ------------------------------------------------------------------ calendario
def test_subscription_syncs_calendar_events(client):
    s = sub(client, in_calendar=True, next_due="2026-12-20")
    ev = client.get("/api/calendar/events?from=2026-12-01&to=2027-03-31").json()["events"]
    subs = [e for e in ev if e["kind"] == "subscription"]
    assert [e["start"] for e in subs] == ["2026-12-20", "2027-01-20", "2027-02-20"] and all(e["all_day"] and not e["editable"] for e in subs)
    assert subs[0]["title"] == "Renovación: Netflix" and "12,99" in subs[0]["notes"]
    client.put(f"{E}/subscriptions/{s['id']}", json={"name": "Netflix", "amount_cents": 1299, "category_id": s["category_id"], "period": "month", "next_due": "2026-12-25", "in_calendar": True})
    assert [e["start"] for e in client.get("/api/calendar/events?from=2026-12-01&to=2027-03-31").json()["events"] if e["kind"] == "subscription"] == ["2026-12-25", "2027-01-25", "2027-02-25"]
    client.put(f"{E}/subscriptions/{s['id']}", json={"name": "Netflix", "amount_cents": 1299, "category_id": s["category_id"], "period": "month", "next_due": "2026-12-25", "in_calendar": False})
    assert not [e for e in client.get("/api/calendar/events?from=2026-12-01&to=2027-03-31").json()["events"] if e["kind"] == "subscription"]
    s2 = sub(client, in_calendar=True)
    client.delete(f"{E}/subscriptions/{s2['id']}")
    assert not [e for e in client.get("/api/calendar/events?from=2026-12-01&to=2027-03-31").json()["events"] if e["kind"] == "subscription"]


# ------------------------------------------------------------------ cargo automático
def test_due_subscriptions_are_posted_and_advanced(client):
    s = sub(client, next_due="2026-10-15", amount_cents=999)
    n = svc.apply_due_subscriptions(date(2026, 12, 20))
    assert n == 3
    txs = client.get(f"{E}/transactions?kind=expense").json()["transactions"]
    assert sorted(t["date"] for t in txs) == ["2026-10-15", "2026-11-15", "2026-12-15"] and all(t["amount_cents"] == 999 and t["subscription_id"] == s["id"] for t in txs)
    assert client.get(f"{E}/subscriptions").json()["subscriptions"][0]["next_due"] == "2027-01-15"
    assert svc.apply_due_subscriptions(date(2026, 12, 20)) == 0                                            # idempotente


def test_manual_subscriptions_are_not_posted(client):
    sub(client, next_due="2026-10-15", auto_post=False)
    sub(client, name="Pausada", next_due="2026-10-15", active=False)
    assert svc.apply_due_subscriptions(date(2026, 12, 20)) == 0
    assert client.get(f"{E}/transactions").json()["transactions"] == []


def test_not_due_yet_is_untouched(client):
    sub(client, next_due="2026-12-21")
    assert svc.apply_due_subscriptions(date(2026, 12, 20)) == 0


def test_posted_charge_survives_subscription_deletion(client):
    s = sub(client, next_due="2026-12-01")
    svc.apply_due_subscriptions(date(2026, 12, 2))
    client.delete(f"{E}/subscriptions/{s['id']}")
    t = client.get(f"{E}/transactions").json()["transactions"]
    assert len(t) == 1 and t[0]["subscription_id"] is None


def test_housekeeping_runs_expenses(client):
    sub(client, next_due="2020-01-01", amount_cents=100)
    from app.services import housekeeping
    housekeeping.run_once()
    assert client.get(f"{E}/transactions").json()["transactions"]
