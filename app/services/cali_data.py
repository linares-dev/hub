"""Catálogo de progresiones de calistenia. Cada nivel es un movimiento con un objetivo para darlo por conseguido:
reps (repeticiones limpias) o hold (segundos), y opcionalmente un lastre mínimo en kg."""
from __future__ import annotations

# (id, nombre, métrica, objetivo, lastre_mínimo_kg)
_L = lambda *rows: [dict(id=r[0], name=r[1], metric=r[2], target=r[3], min_kg=r[4] if len(r) > 4 else 0) for r in rows]

TRACKS = [
    dict(id="push", name="Empuje", focus="push", levels=_L(
        ("wall_pushup", "Flexiones en pared", "reps", 20), ("incline_pushup", "Flexiones inclinadas", "reps", 15),
        ("pushup", "Flexiones", "reps", 15), ("diamond_pushup", "Flexiones diamante", "reps", 12),
        ("archer_pushup", "Flexiones arquero", "reps", 8), ("one_arm_pushup", "Flexión a una mano", "reps", 5),
        ("dip_bench", "Fondos en banco", "reps", 15), ("dip", "Fondos en paralelas", "reps", 12),
        ("dip_weighted", "Fondos lastrados", "reps", 8, 10))),
    dict(id="pull", name="Tracción", focus="pull", levels=_L(
        ("inverted_row", "Remo invertido", "reps", 15), ("negative_pullup", "Dominadas negativas", "reps", 5),
        ("pullup", "Dominadas", "reps", 8), ("pullup_weighted", "Dominadas lastradas", "reps", 5, 10),
        ("archer_pullup", "Dominadas arquero", "reps", 5), ("muscle_up", "Muscle-up", "reps", 3))),
    dict(id="legs", name="Piernas", focus="legs", levels=_L(
        ("squat", "Sentadilla", "reps", 25), ("split_squat", "Sentadilla búlgara", "reps", 12),
        ("assisted_pistol", "Pistol asistida", "reps", 8), ("pistol", "Pistol squat", "reps", 5),
        ("pistol_weighted", "Pistol lastrada", "reps", 5, 10))),
    dict(id="core", name="Core", focus="core", levels=_L(
        ("plank", "Plancha", "hold", 60), ("hanging_knee_raise", "Elevación de rodillas colgado", "reps", 12),
        ("hanging_leg_raise", "Elevación de piernas colgado", "reps", 10), ("l_sit", "L-sit", "hold", 20),
        ("dragon_flag", "Dragon flag", "reps", 5))),
    dict(id="handstand", name="Pino", focus="skills", levels=_L(
        ("wall_handstand", "Pino en pared (de cara)", "hold", 45), ("wall_handstand_back", "Pino en pared (de espaldas)", "hold", 30),
        ("freestanding_handstand", "Pino libre", "hold", 20), ("handstand_pushup", "Flexión en pino", "reps", 5))),
    dict(id="lever", name="Front lever", focus="skills", levels=_L(
        ("tuck_fl", "Front lever tuck", "hold", 15), ("adv_tuck_fl", "Front lever tuck avanzado", "hold", 12),
        ("straddle_fl", "Front lever abierto", "hold", 8), ("full_fl", "Front lever completo", "hold", 5))),
    dict(id="planche", name="Planche", focus="skills", levels=_L(
        ("planche_lean", "Planche lean", "hold", 20), ("tuck_planche", "Planche tuck", "hold", 15),
        ("adv_tuck_planche", "Planche tuck avanzada", "hold", 10), ("straddle_planche", "Planche abierta", "hold", 5))),
]

TRACK_BY_ID = {t["id"]: t for t in TRACKS}
MOVEMENTS = {lv["id"]: dict(lv, track=t["id"], index=i) for t in TRACKS for i, lv in enumerate(t["levels"])}

FOCI = ("push", "pull", "legs", "core", "skills", "full")
# día de la semana (1 = lunes) → foco; el 6 y el 7 son descanso activo
WEEK_PLAN = {1: "push", 2: "pull", 3: "legs", 4: "skills", 5: "full", 6: None, 7: None}
DAY_NAMES = {1: "lunes", 2: "martes", 3: "miércoles", 4: "jueves", 5: "viernes", 6: "sábado", 7: "domingo"}

WARMUP = [
    dict(name="Círculos de muñeca y apoyo en palmas", detail="1 min", for_=("push", "skills", "full", "pull", "core", "legs")),
    dict(name="Movilidad de escápulas (colgado pasivo → activo)", detail="2 × 8", for_=("pull", "skills", "full")),
    dict(name="Cat-cow y rotaciones de torácica", detail="1 min", for_=("push", "pull", "core", "full", "skills", "legs")),
    dict(name="Sentadilla profunda con pausa y balanceos de cadera", detail="2 × 10", for_=("legs", "full")),
    dict(name="Activación de hombros con banda o escápulas en el suelo", detail="2 × 12", for_=("push", "skills", "full")),
]
COOLDOWN = [
    dict(name="Estiramiento de pecho en el marco de una puerta", detail="2 × 30 s"),
    dict(name="Estiramiento de dorsales colgado o en postura del niño", detail="2 × 30 s"),
    dict(name="Estiramiento de flexores de cadera y cuádriceps", detail="2 × 30 s por lado"),
    dict(name="Respiración lenta, hombros sueltos", detail="1 min"),
]
