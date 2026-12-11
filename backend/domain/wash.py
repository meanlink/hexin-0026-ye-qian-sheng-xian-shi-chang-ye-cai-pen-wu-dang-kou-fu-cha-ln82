from core.errors import DomainError

from domain import zones


def listing(conn, zone_id):
    return conn.execute(
        "SELECT id, starts_at, ends_at, reason FROM wash_windows WHERE zone_id=%s ORDER BY starts_at",
        (zone_id,),
    ).fetchall()


def add(conn, zone_id, window):
    zones.get(conn, zone_id, lock=True)
    return _insert(conn, zone_id, window, reject_frozen=True)


def add_locked(conn, zone_id, window):
    """Insert a wash window while the caller already holds zone/shift locks.

    Late backfill is allowed to overlap a shift under review; the backfill
    module decides which open tickets the window withdraws.  Overlapping wash
    windows themselves remain forbidden.
    """
    return _insert(conn, zone_id, window, reject_frozen=False)


def _insert(conn, zone_id, window, *, reject_frozen):
    both_ends = (zone_id, window.ends_at, window.starts_at)
    if reject_frozen:
        frozen = conn.execute(
            "SELECT id FROM patrol_shifts WHERE zone_id=%s AND starts_at<%s AND ends_at>%s "
            "AND state<>'collecting' LIMIT 1",
            both_ends,
        ).fetchone()
        if frozen is not None:
            raise DomainError(409, "The cleaning window overlaps a shift whose screening has started")
    collision = conn.execute(
        "SELECT id FROM wash_windows WHERE zone_id=%s AND starts_at<%s AND ends_at>%s LIMIT 1",
        both_ends,
    ).fetchone()
    if collision is not None:
        raise DomainError(409, "Cleaning windows in one zone cannot overlap")
    return conn.execute(
        "INSERT INTO wash_windows(zone_id, starts_at, ends_at, reason) VALUES (%s, %s, %s, %s) RETURNING *",
        (zone_id, window.starts_at, window.ends_at, window.reason),
    ).fetchone()
