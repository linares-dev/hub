import pytest

S = "/api/ops/snippets"


def mk(client, title="Reiniciar nginx", body="```bash\nsystemctl restart nginx\n```", tags=("nginx", "web"), kind="snippet"):
    r = client.post(S, json={"title": title, "body": body, "tags": list(tags), "kind": kind})
    assert r.status_code == 201, r.text
    return r.json()


def test_snippet_crud(client):
    s = mk(client)
    assert s["id"] and s["tags"] == ["nginx", "web"] and s["kind"] == "snippet" and s["body"].startswith("```bash")
    assert client.get(f"{S}/{s['id']}").json()["title"] == "Reiniciar nginx"
    upd = client.put(f"{S}/{s['id']}", json={"title": "Reiniciar nginx (102)", "body": "nuevo", "tags": ["lxc", "nginx"], "kind": "runbook"})
    assert upd.status_code == 200 and upd.json()["tags"] == ["lxc", "nginx"] and upd.json()["kind"] == "runbook" and upd.json()["body"] == "nuevo"
    assert client.delete(f"{S}/{s['id']}").status_code == 204
    assert client.get(f"{S}/{s['id']}").status_code == 404 and client.delete(f"{S}/{s['id']}").status_code == 404
    assert client.put(f"{S}/{s['id']}", json={"title": "x", "body": "y"}).status_code == 404


def test_tags_are_normalized_and_deduplicated(client):
    s = mk(client, tags=["  Docker ", "#docker", "DOCKER", "Compose", "a.b-c_d"])
    assert s["tags"] == ["a.b-c_d", "compose", "docker"]


@pytest.mark.parametrize("bad", [
    {"title": ""}, {"title": "   "}, {"title": "t" * 121}, {"body": ""}, {"body": "  \n "}, {"body": "x" * 50_001}, {"kind": "otro"},
    {"tags": ["con espacio"]}, {"tags": ["x" * 31]}, {"tags": ["<script>"]}, {"tags": [""]}, {"tags": [f"t{i}" for i in range(11)]}, {"tags": ["a/b"]},
])
def test_snippet_validation(client, bad):
    body = {"title": "T", "body": "contenido", "tags": ["ok"], "kind": "snippet", **bad}
    assert client.post(S, json=body).status_code == 422
    assert client.get(S).json()["snippets"] == []


def test_search_by_text_tag_and_kind(client):
    mk(client, "Reiniciar nginx", "systemctl restart nginx", ["nginx", "web"])
    mk(client, "Backup de la BD", "sqlite3 hub.db '.backup'", ["sqlite", "backup"], kind="runbook")
    mk(client, "Limpiar Docker", "docker system prune", ["docker"])
    titles = lambda q: sorted(s["title"] for s in client.get(f"{S}{q}").json()["snippets"])
    assert len(titles("")) == 3
    assert titles("?q=nginx") == ["Reiniciar nginx"]
    assert titles("?q=PRUNE") == ["Limpiar Docker"]                         # sin distinguir mayúsculas, busca en el cuerpo
    assert titles("?q=sqlite") == ["Backup de la BD"]                       # también en etiquetas
    assert titles("?tag=docker") == ["Limpiar Docker"] and titles("?tag=%23Docker") == ["Limpiar Docker"]
    assert titles("?tag=nginx,web") == ["Reiniciar nginx"] and titles("?tag=nginx,docker") == []                   # AND entre etiquetas
    assert titles("?kind=runbook") == ["Backup de la BD"]
    assert titles("?q=restart&tag=web&kind=snippet") == ["Reiniciar nginx"]
    assert titles("?q=zzz") == []
    assert client.get(f"{S}?kind=raro").status_code == 422 and client.get(f"{S}?limit=0").status_code == 422 and client.get(f"{S}?q=" + "x" * 101).status_code == 422


def test_search_treats_wildcards_literally(client):
    mk(client, "Uno", "100% seguro", ["a"]); mk(client, "Dos", "cien por cien", ["b"]); mk(client, "Tres", "a_b", ["c"]); mk(client, "Cuatro", "axb", ["d"])
    assert [s["title"] for s in client.get(f"{S}?q=%25").json()["snippets"]] == ["Uno"]
    assert [s["title"] for s in client.get(f"{S}?q=a_b").json()["snippets"]] == ["Tres"]


def test_sql_injection_in_search_is_inert(client):
    mk(client)
    for q in ("'; DROP TABLE ops_snippets;--", "\" OR 1=1 --", "%' OR '1'='1"):
        assert client.get(S, params={"q": q}).json()["snippets"] == []
    assert len(client.get(S).json()["snippets"]) == 1


def test_list_returns_preview_not_full_body(client):
    mk(client, body="x" * 5000)
    item = client.get(S).json()["snippets"][0]
    assert len(item["preview"]) == 200 and "body" not in item
    assert len(client.get(f"{S}/{item['id']}").json()["body"]) == 5000


def test_tag_counts_and_cascade_on_delete(client, raw_db):
    a = mk(client, "A", "a", ["x", "y"]); mk(client, "B", "b", ["x"])
    assert client.get("/api/ops/tags").json()["tags"] == [{"tag": "x", "count": 2}, {"tag": "y", "count": 1}]
    client.delete(f"{S}/{a['id']}")
    assert client.get("/api/ops/tags").json()["tags"] == [{"tag": "x", "count": 1}]
    assert raw_db.execute("SELECT COUNT(*) FROM ops_snippet_tags").fetchone()[0] == 1


def test_markdown_is_stored_raw_and_served_as_json(client):
    """El saneado es del cliente (DOM, sin innerHTML): el servidor guarda el texto tal cual y lo sirve como JSON, nunca como HTML."""
    payload = "<script>alert(1)</script>\n<img src=x onerror=alert(1)>\n[x](javascript:alert(1))"
    s = mk(client, "<b>t</b>", payload)
    r = client.get(f"{S}/{s['id']}")
    assert r.headers["content-type"].startswith("application/json") and r.json()["body"] == payload and r.headers["x-content-type-options"] == "nosniff"
