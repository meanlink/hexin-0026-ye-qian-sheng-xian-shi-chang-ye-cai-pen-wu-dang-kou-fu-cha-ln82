from core.errors import DomainError
from core.jobs import enqueue

from domain import readings, references, shifts, thinning_detector, zones

TASK = "screen_mist_shift"


def get(conn, shift_id):
    return conn.execute(
        "SELECT shift_id, job_id, cardinality(reference_ids) AS reference_count, "
        "scored_count, excluded_count, outlier_count FROM shift_screens WHERE shift_id=%s",
        (shift_id,),
    ).fetchone()


def schedule(conn, shift_id):
    seen = shifts.get(conn, shift_id)
    zones.get(conn, seen["zone_id"], lock=True)
    shift = shifts.get(conn, shift_id, lock=True)
    existing = get(conn, shift_id)
    if existing is not None:
        job = conn.execute("SELECT status FROM jobs WHERE id=%s", (existing["job_id"],)).fetchone()
        if job["status"] == "failed":
            shifts.require(shift, "screening")
            retry = enqueue(conn, TASK, {"shift_id": shift_id})
            conn.execute("UPDATE shift_screens SET job_id=%s WHERE shift_id=%s", (retry["id"], shift_id))
            return get(conn, shift_id)
        return existing

    shifts.require(shift, "collecting")
    reference = references.candidates(conn, shift["zone_id"], shift["starts_at"])
    reference_data = {(r["temp_c"], r["relative_humidity"], r["pressure_kpa"]) for r in reference}
    if len(reference) < 24 or len(reference_data) < 8:
        raise DomainError(409, "The zone needs 24 wash-free reference readings with at least eight distinct snapshots")
    eligible = sum(row["cleaning_window"] is None for row in readings.with_window(conn, shift))
    if eligible < 3:
        raise DomainError(409, "The shift needs at least three readings outside cleaning windows")

    job = enqueue(conn, TASK, {"shift_id": shift_id})
    conn.execute(
        "INSERT INTO shift_screens(shift_id, job_id, reference_ids) VALUES (%s, %s, %s)",
        (shift_id, job["id"], [r["id"] for r in reference]),
    )
    conn.execute("UPDATE patrol_shifts SET state='screening' WHERE id=%s", (shift_id,))
    return get(conn, shift_id)


def execute(conn, shift_id):
    shift = shifts.get(conn, shift_id, lock=True)
    shifts.require(shift, "screening")
    zone = zones.get(conn, shift["zone_id"])
    scan = conn.execute("SELECT reference_ids FROM shift_screens WHERE shift_id=%s", (shift_id,)).fetchone()
    baseline = references.frozen(conn, scan["reference_ids"])
    observed = readings.with_window(conn, shift)
    eligible = [row for row in observed if row["cleaning_window"] is None]
    margins = thinning_detector.margins(baseline, eligible, zone["target_pressure_kpa"])
    readings.classify(conn, observed, margins)
    conn.execute(
        "UPDATE shift_screens SET scored_count=%s, excluded_count=%s, outlier_count=%s WHERE shift_id=%s",
        (len(eligible), len(observed) - len(eligible), sum(x < 0 for x in margins.values()), shift_id),
    )
    conn.execute("UPDATE patrol_shifts SET state='review' WHERE id=%s", (shift_id,))
    return get(conn, shift_id)
