

# ---- biblioteca de snippets de diagnóstico (tools/seed_ops_snippets.py) ----
def _seed_module():
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("seed_ops_snippets", Path(__file__).resolve().parent.parent / "tools" / "seed_ops_snippets.py")
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    return mod


def test_seed_library_is_valid_and_loads_through_the_api(client):
    import re
    mod = _seed_module()
    titles = [t for t, *_ in mod.S]
    assert len(mod.S) >= 40 and len(set(titles)) == len(titles)
    covered = {tag for _, _, tags, _ in mod.S for tag in tags}
    assert {"nmap", "puertos", "servicios", "sistema", "red", "disco", "logs", "seguridad", "docker", "config"} <= covered
    assert sum(1 for _, k, _, _ in mod.S if k == "runbook") >= 3
    for title, kind, tags, body in mod.S:
        assert 1 <= len(title) <= 120 and kind in ("snippet", "runbook") and 1 <= len(tags) <= 10 and len(body) < 50_000
        assert all(re.match(r"^[\w.\-]{1,30}$", t) for t in tags), title
        assert body.count("```") % 2 == 0 and "```" in body, f"bloques sin cerrar en {title}"
    r = client.post("/api/ops/snippets", json={"title": titles[0], "kind": "snippet", "body": mod.S[0][3], "tags": mod.S[0][2]})
    assert r.status_code == 201
    for title, kind, tags, body in mod.S[1:]:                                  # todos los snippets pasan la validación de la API
        assert client.post("/api/ops/snippets", json={"title": title, "kind": kind, "body": body, "tags": tags}).status_code == 201, title
    assert len(client.get("/api/ops/snippets?limit=500").json()["snippets"]) == len(mod.S)


def test_seed_library_has_no_destructive_commands():
    import re
    mod = _seed_module()
    cmd = r"(?:^|[;&|(]\s*|\bsudo\s+|\bxargs\s+)"          # solo cuenta como orden si está en posición de comando («last reboot» es lectura)
    bad = re.compile(cmd + r"(?:rm|mkfs\S*|wipefs|dd|shutdown|reboot|poweroff|halt|init|kill|killall|pkill)\b|:\(\)\s*\{|>\s*/dev/sd|\bchmod\s+-R\b|\bchown\s+-R\b|\biptables\s+-[AIDFPX]\b|\bsystemctl\s+(stop|disable|mask|restart|reload)\s+(?!<)|\bapt(-get)?\s+(install|remove|purge|upgrade|dist-upgrade)\b", re.M)
    for title, _, _, body in mod.S:
        code = "\n".join(re.findall(r"```\w*\n(.*?)```", body, re.S))
        m = bad.search(code)
        assert not m, f"{title}: comando no permitido «{m.group(0)}»"


def test_seed_script_is_idempotent(client, monkeypatch):
    mod = _seed_module()
    calls = []
    def fake(base, method, path, body=None):
        calls.append(method)
        r = client.request(method, path, json=body)
        assert r.status_code < 300, (path, r.text)
        return r.json() if r.content else None
    monkeypatch.setattr(mod, "call", fake)
    monkeypatch.setattr("sys.argv", ["seed", "http://x"]); mod.main()
    n = len(client.get("/api/ops/snippets?limit=500").json()["snippets"])
    monkeypatch.setattr("sys.argv", ["seed", "http://x"]); mod.main()                     # segunda pasada: no duplica
    assert len(client.get("/api/ops/snippets?limit=500").json()["snippets"]) == n == len(mod.S)
    monkeypatch.setattr("sys.argv", ["seed", "http://x", "--update"]); mod.main()
    assert len(client.get("/api/ops/snippets?limit=500").json()["snippets"]) == n
