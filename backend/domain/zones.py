from core.errors import DomainError


def listing(conn):
    return conn.execute("SELECT * FROM spray_zones ORDER BY code").fetchall()


def create(conn, request):
    return conn.execute(
        "INSERT INTO spray_zones(code, stall_group, target_pressure_kpa) VALUES (%s, %s, %s) RETURNING *",
        (request.code, request.stall_group, request.target_pressure_kpa),
    ).fetchone()


def get(conn, zone_id, *, lock=False):
    query = "SELECT * FROM spray_zones WHERE id=%s"
    if lock:
        query += " FOR UPDATE"
    row = conn.execute(query, (zone_id,)).fetchone()
    if row is None:
        raise DomainError(404, "Spray zone not found")
    return row
