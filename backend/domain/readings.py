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


def classify(conn, items, calculations, tickets):
    """Persist dispositions and create one follow-up per selected pressure event.

    ``tickets`` maps reading id -> pressure event descriptor.  Readings inside
    cleaning windows keep the wash exclusion; everything else receives a model
    margin, but only deterministic pressure events occupy review slots.
    """
    updates = []
    followups = []
    for reading in items:
        wash_id = reading["cleaning_window"]
        event = tickets.get(reading["id"])
        if wash_id is not None:
            margin = None
            disposition = "wash_excluded"
        elif event is None:
            margin = calculations[reading["id"]]
            disposition = "normal" if margin >= 0 else "outlier"
        else:
            margin = calculations[reading["id"]]
            disposition = "pressure_cutoff" if event["kind"] == "cutoff" else "pressure_dip"
            followups.append((
                reading["id"], event["kind"],
                None if event["severity"] == float("inf") else event["severity"],
            ))
        updates.append((reading["id"], disposition, wash_id, margin))

    # One array-driven round trip instead of one statement per reading.
    reading_ids, dispositions, wash_ids, margins = map(list, zip(*updates)) if updates else ([], [], [], [])
    conn.execute(
        "UPDATE patrol_readings r SET disposition=c.disposition, wash_id=c.wash_id, "
        "model_margin=c.model_margin FROM unnest(%s::bigint[], %s::text[], "
        "%s::bigint[], %s::double precision[]) AS c(reading_id, disposition, wash_id, model_margin) "
        "WHERE r.id=c.reading_id",
        (reading_ids, dispositions, wash_ids, margins),
    )
    if followups:
        f_reading, f_kind, f_severity = map(list, zip(*followups))
        conn.execute(
            "INSERT INTO spray_followups(reading_id, event_kind, severity, state_reason) "
            "SELECT reading_id, kind, severity, 'screen' FROM unnest(%s::bigint[], %s::text[], "
            "%s::double precision[]) AS t(reading_id, kind, severity)",
            (f_reading, f_kind, f_severity),
        )
