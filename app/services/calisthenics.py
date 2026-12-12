"""Lógica de calistenia: mejores marcas, nivel actual por línea de progresión y generador de rutinas (determinista)."""
from __future__ import annotations

from .cali_data import COOLDOWN, DAY_NAMES, FOCI, MOVEMENTS, TRACKS, WARMUP, WEEK_PLAN

MIN_MINUTES, MAX_MINUTES = 20, 120


def best_records(conn) -> dict[str, dict]:
    """Mejor marca por movimiento: máximo de reps (con lastre mínimo si procede) o de segundos."""
    out: dict[str, dict] = {}
    for r in conn.execute("SELECT movement, reps, seconds, added_g FROM cali_sets"):
        m = MOVEMENTS.get(r["movement"])
        if not m:
            continue
        value = r["reps"] if m["metric"] == "reps" else r["seconds"]
        if value is None:
            continue
        if m["min_kg"] and r["added_g"] < m["min_kg"] * 1000:
            continue                                        # con menos lastre del exigido no cuenta para este nivel
        cur = out.get(r["movement"])
        if cur is None or value > cur["best"]:
            out[r["movement"]] = {"best": value, "added_kg": r["added_g"] / 1000}
    return out


def progression_map(conn) -> list[dict]:
    rec = best_records(conn)
    result = []
    for t in TRACKS:
        achieved = [i for i, lv in enumerate(t["levels"]) if rec.get(lv["id"], {}).get("best", 0) >= lv["target"]]
        cur = max(achieved) if achieved else None
        nxt = (cur + 1 if cur is not None else 0)
        levels = []
        for i, lv in enumerate(t["levels"]):
            r = rec.get(lv["id"])
            state = "current" if i == cur else "next" if i == nxt else "done" if i in achieved else "locked"
            levels.append({**lv, "state": state, "best": r["best"] if r else None})
        result.append({"id": t["id"], "name": t["name"], "focus": t["focus"], "levels": levels,
                       "current": t["levels"][cur]["id"] if cur is not None else None,
                       "next": t["levels"][nxt]["id"] if nxt < len(t["levels"]) else None,
                       "complete": nxt >= len(t["levels"])})
    return result


def _round5(n: float) -> int:
    return max(5, int(round(n / 5.0)) * 5)


def _block(level: dict, best: int | None, role: str) -> dict:
    """Prescripción para un movimiento. role: 'work' (nivel actual) o 'goal' (siguiente objetivo)."""
    hold = level["metric"] == "hold"
    unit = "s" if hold else "reps"
    weight = f" con +{level['min_kg']} kg" if level["min_kg"] else ""
    if role == "goal":
        sets, rest = (4 if hold else 3), 150
        target = f"intentos al máximo (objetivo {level['target']} {unit})"
        return dict(movement=level["id"], name=level["name"], role=role, sets=sets, rest_s=rest,
                    prescription=f"{sets} × {target}{weight}", reps=None, seconds=None, metric=level["metric"])
    base = best if best else max(1, int(level["target"] * 0.6))
    if hold:
        amount = max(5, _round5(base * 0.7)); sets, rest = 5, 90
    else:
        amount = max(3, round(base * 0.75)); sets, rest = 4, 90
    return dict(movement=level["id"], name=level["name"], role=role, sets=sets, rest_s=rest,
                prescription=f"{sets} × {amount} {unit}{weight}", reps=None if hold else amount, seconds=amount if hold else None,
                metric=level["metric"])


def _track_blocks(track: dict, pmap: dict, rec: dict, want_goal: bool) -> list[dict]:
    cur = pmap["current"]
    by_id = {lv["id"]: lv for lv in track["levels"]}
    work = by_id[cur] if cur else track["levels"][0]
    blocks = [_block(work, rec.get(work["id"], {}).get("best"), "work")] if cur else []
    nxt = by_id.get(pmap["next"]) if pmap["next"] else None
    if nxt and (want_goal or not cur):
        blocks.append(_block(nxt, rec.get(nxt["id"], {}).get("best"), "goal" if cur else "work"))
    return blocks


def make_routine(conn, focus: str | None = None, day: int | None = None, minutes: int = 45) -> dict:
    if focus is None and day is None:
        raise ValueError("indica un foco o un día")
    if day is not None:
        if day not in WEEK_PLAN:
            raise ValueError("el día debe estar entre 1 (lunes) y 7 (domingo)")
        focus = WEEK_PLAN[day]
        title_day = DAY_NAMES[day]
    else:
        title_day = None
    if not MIN_MINUTES <= minutes <= MAX_MINUTES:
        raise ValueError(f"la duración debe estar entre {MIN_MINUTES} y {MAX_MINUTES} minutos")
    if focus is None:   # descanso activo
        return dict(focus=None, day=day, day_name=title_day, minutes=minutes, rest_day=True, warmup=[], blocks=[], cooldown=COOLDOWN[:3],
                    notes="Descanso activo: paseo de 20-30 min y movilidad suave. Sin trabajo de fuerza.")
    if focus not in FOCI:
        raise ValueError(f"foco no válido (usa {', '.join(FOCI)})")
    rec = best_records(conn)
    maps = {m["id"]: m for m in progression_map(conn)}
    track_by_id = {t["id"]: t for t in TRACKS}
    if focus == "full":
        ids = ["push", "pull", "legs", "core"]
    elif focus == "skills":
        ids = ["handstand", "lever", "planche"]
    else:
        ids = [t["id"] for t in TRACKS if t["focus"] == focus]
        if focus == "push":
            ids = ["push"]
    capacity = max(2, (minutes - 15) // 8)            # ~8 min por bloque, 15 min de calentamiento y vuelta a la calma
    blocks: list[dict] = []
    for want_goal in (False, True):
        for tid in ids:
            for b in _track_blocks(track_by_id[tid], maps[tid], rec, want_goal):
                if b["role"] == "goal" and not want_goal:
                    continue
                if any(x["movement"] == b["movement"] for x in blocks):
                    continue
                if len(blocks) < capacity:
                    blocks.append(b)
    if focus in ("push", "pull", "legs") and len(blocks) < capacity:           # relleno con core si sobra tiempo
        blocks += [b for b in _track_blocks(track_by_id["core"], maps["core"], rec, False) if len(blocks) < capacity]
    work_mins = len(blocks) * 8
    return dict(focus=focus, day=day, day_name=title_day, minutes=minutes, rest_day=False,
                warmup=[dict(name=w["name"], detail=w["detail"]) for w in WARMUP if focus in w["for_"]], blocks=blocks, cooldown=COOLDOWN,
                estimated_minutes=15 + work_mins,
                notes="Entrena a 1-2 repeticiones de reserva en el trabajo del nivel actual; los intentos al máximo van frescos, con descanso largo.")
