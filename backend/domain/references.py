from domain import zones

# One bucket per 30 s of reference history.  When a season logs 20 snapshots per
# minute while another logs one, keeping a single snapshot per bucket prevents
# the dense season from dominating the isolation forest purely by row count.
BUCKET_SECONDS = 30
REFERENCE_LIMIT = 1000


def recent(conn, zone_id):
    return conn.execute(
        "SELECT id, captured_at, temp_c, relative_humidity, pressure_kpa FROM reference_samples "
        "WHERE zone_id=%s ORDER BY captured_at DESC LIMIT 100",
        (zone_id,),
    ).fetchall()


def collect(conn, zone_id, samples):
    zones.get(conn, zone_id, lock=True)
    with conn.cursor() as batch:
        batch.executemany(
            "INSERT INTO reference_samples(zone_id, captured_at, temp_c, relative_humidity, pressure_kpa) "
            "VALUES (%s, %s, %s, %s, %s)",
            [(zone_id, s.captured_at, s.temp_c, s.relative_humidity, s.pressure_kpa) for s in samples],
        )
    return {"zone_id": zone_id, "recorded": len(samples)}


def candidates(conn, zone_id, starts_at):
    rows = conn.execute(
        "SELECT r.id, r.captured_at, r.temp_c, r.relative_humidity, r.pressure_kpa "
        "FROM reference_samples r WHERE r.zone_id=%s AND r.captured_at<%s "
        "AND NOT EXISTS (SELECT 1 FROM wash_windows w WHERE w.zone_id=r.zone_id "
        "AND w.starts_at<=r.captured_at AND w.ends_at>r.captured_at) "
        "ORDER BY r.captured_at DESC LIMIT %s",
        (zone_id, starts_at, REFERENCE_LIMIT),
    ).fetchall()
    chosen = {}
    for row in rows:
        bucket = int(row["captured_at"].timestamp() // BUCKET_SECONDS)
        chosen.setdefault(bucket, row)
    return sorted(chosen.values(), key=lambda row: row["captured_at"], reverse=True)


def frozen(conn, ids):
    return conn.execute(
        "SELECT id, temp_c, relative_humidity, pressure_kpa FROM reference_samples "
        "WHERE id=ANY(%s) ORDER BY captured_at, id",
        (ids,),
    ).fetchall()
