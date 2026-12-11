from core.errors import DomainError

RELATED = (
    "SELECT f.*, r.shift_id, r.captured_at, r.temp_c, r.relative_humidity, r.pressure_kpa, r.model_margin, "
    "w.starts_at AS wash_starts_at, w.ends_at AS wash_ends_at, w.reason AS wash_reason "
    "FROM spray_followups f JOIN patrol_readings r ON r.id=f.reading_id "
    "LEFT JOIN wash_windows w ON w.id=f.wash_id "
)


def get(conn, followup_id):
    row = conn.execute(RELATED + "WHERE f.id=%s", (followup_id,)).fetchone()
    if row is None:
        raise DomainError(404, "Spray follow-up not found")
    return row


def for_shift(conn, shift_id, *, include_withdrawn=True):
    query = RELATED + "WHERE r.shift_id=%s"
    if not include_withdrawn:
        query += " AND f.state<>'withdrawn'"
    return conn.execute(query + " ORDER BY f.id", (shift_id,)).fetchall()


def claim(conn, followup_id, actor_id):
    conn.execute(
        "UPDATE spray_followups SET state='claimed', claimed_by=%s WHERE id=%s",
        (actor_id, followup_id),
    )


def resolve(conn, followup_id, request):
    conn.execute(
        "UPDATE spray_followups SET state='resolved', outcome=%s, resolution_note=%s, "
        "meter_rh=%s, probe_rh=%s, resolved_at=now() WHERE id=%s",
        (request.outcome, request.note, request.meter_rh, request.probe_rh, followup_id),
    )
