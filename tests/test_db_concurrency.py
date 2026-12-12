import threading

from app import db


def test_read_then_write_across_requests_does_not_fail(env):
    """Regresión: dos peticiones solapadas (leer y luego escribir) no deben dar «database is locked»."""
    conn0 = db.connect(); db.migrate(conn0); conn0.close()
    g1 = db.get_db(); c1 = next(g1)
    c1.execute("SELECT COUNT(*) FROM calendar_events").fetchone()          # lectura dentro de la transacción 1
    result = {}

    def other():
        try:
            g2 = db.get_db(); c2 = next(g2)                                  # espera a que la 1 termine
            c2.execute("INSERT INTO calendar_events(title, kind, start) VALUES ('b','event','2026-01-01')")
            for _ in g2: pass
            result["ok"] = True
        except Exception as exc:
            result["err"] = repr(exc)

    t = threading.Thread(target=other); t.start()
    c1.execute("INSERT INTO calendar_events(title, kind, start) VALUES ('a','event','2026-01-01')")
    for _ in g1: pass
    t.join(20)
    assert result == {"ok": True}
    c = db.connect()
    assert c.execute("SELECT COUNT(*) FROM calendar_events").fetchone()[0] == 2
