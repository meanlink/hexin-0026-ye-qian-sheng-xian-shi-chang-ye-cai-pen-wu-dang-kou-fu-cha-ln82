from datetime import timedelta

from core.errors import DomainError

from domain import zones


def get(conn, shift_id, *, lock=False):
    query = "SELECT * FROM patrol_shifts WHERE id=%s"
    if lock:
        query += " FOR UPDATE"
    row = conn.execute(query, (shift_id,)).fetchone()
    if row is None:
        raise DomainError(404, "Patrol shift not found")
    return row


def require(shift, state):
    if shift["state"] != state:
        raise DomainError(409, f"This operation requires a {state} shift")


def listing(conn, zone_id):
    return conn.execute(
        "SELECT * FROM patrol_shifts WHERE zone_id=%s ORDER BY starts_at DESC",
        (zone_id,),
    ).fetchall()


def start(conn, zone_id, request):
    zones.get(conn, zone_id, lock=True)
    if request.ends_at - request.starts_at > timedelta(hours=16):
        raise DomainError(422, "Patrol shifts cannot exceed 16 hours")
    overlap = conn.execute(
        "SELECT id FROM patrol_shifts WHERE zone_id=%s AND starts_at<%s AND ends_at>%s LIMIT 1",
        (zone_id, request.ends_at, request.starts_at),
    ).fetchone()
    if overlap is not None:
        raise DomainError(409, "Another patrol shift already covers part of this zone interval")
    return conn.execute(
        "INSERT INTO patrol_shifts(zone_id, shift_code, starts_at, ends_at) VALUES (%s, %s, %s, %s) RETURNING *",
        (zone_id, request.shift_code, request.starts_at, request.ends_at),
    ).fetchone()


def close(conn, shift_id, actor_id):
    shift = get(conn, shift_id, lock=True)
    if shift["state"] == "closed":
        return shift
    require(shift, "review")
    remaining = conn.execute(
        "SELECT count(*) AS pending FROM spray_followups f JOIN patrol_readings r ON r.id=f.reading_id "
        "WHERE r.shift_id=%s AND f.state IN ('open', 'claimed')",
        (shift_id,),
    ).fetchone()
    if remaining["pending"]:
        raise DomainError(409, "Every spray follow-up must be resolved before closing the shift")
    return conn.execute(
        "UPDATE patrol_shifts SET state='closed', closed_at=now(), closed_by=%s WHERE id=%s RETURNING *",
        (actor_id, shift_id),
    ).fetchone()
