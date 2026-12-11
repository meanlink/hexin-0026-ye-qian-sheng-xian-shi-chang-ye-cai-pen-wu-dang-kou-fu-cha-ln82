from core.errors import DomainError

from domain import shifts


def listing(conn, shift_id):
    return conn.execute(
        "SELECT * FROM patrol_readings WHERE shift_id=%s ORDER BY captured_at",
        (shift_id,),
    ).fetchall()


def collect(conn, shift_id, samples):
    shift = shifts.get(conn, shift_id, lock=True)
    shifts.require(shift, "collecting")
    if any(not shift["starts_at"] <= s.captured_at < shift["ends_at"] for s in samples):
        raise DomainError(422, "Each reading timestamp must belong to this shift")
    recorded = conn.execute(
        "SELECT count(*) AS count FROM patrol_readings WHERE shift_id=%s",
        (shift_id,),
    ).fetchone()["count"]
    if recorded + len(samples) > 2000:
        raise DomainError(409, "A patrol shift can contain at most 2000 readings")
    with conn.cursor() as batch:
        batch.executemany(
            "INSERT INTO patrol_readings(shift_id, captured_at, temp_c, relative_humidity, pressure_kpa) "
            "VALUES (%s, %s, %s, %s, %s)",
            [(shift_id, s.captured_at, s.temp_c, s.relative_humidity, s.pressure_kpa) for s in samples],
        )
    return {"shift_id": shift_id, "recorded": len(samples)}


def with_window(conn, shift):
    return conn.execute(
        "SELECT r.*, w.id AS cleaning_window FROM patrol_readings r LEFT JOIN LATERAL "
        "(SELECT id FROM wash_windows WHERE zone_id=%s AND starts_at<=r.captured_at "
        "AND ends_at>r.captured_at ORDER BY starts_at LIMIT 1) w ON true "
        "WHERE r.shift_id=%s ORDER BY r.captured_at",
        (shift["zone_id"], shift["id"]),
    ).fetchall()


def classify(conn, items, calculations):
    for reading in items:
        wash_id = reading["cleaning_window"]
        if wash_id is not None:
            state, margin = "wash_excluded", None
        else:
            margin = calculations[reading["id"]]
            state = "outlier" if margin < 0 else "normal"
        conn.execute(
            "UPDATE patrol_readings SET disposition=%s, wash_id=%s, model_margin=%s WHERE id=%s",
            (state, wash_id, margin, reading["id"]),
        )
        if state == "outlier":
            conn.execute("INSERT INTO spray_followups(reading_id) VALUES (%s)", (reading["id"],))
