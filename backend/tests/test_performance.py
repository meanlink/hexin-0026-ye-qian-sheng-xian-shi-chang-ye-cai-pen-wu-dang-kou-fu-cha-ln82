import statistics
import time
from datetime import timedelta

from domain import inputs as schemas, readings, references, screens, shifts, zones

from tests.test_story import T0, TARGET, build_patrol, make_ref

SHIFT_COUNT = 5
BUDGET_MS = 180.0
WARMUP_RUNS = 2


def _build_shift(conn, zone, index, origin):
    shift = shifts.start(conn, zone["id"], schemas.ShiftInput(
        shift_code=f"W3-PERF-{index:02d}",
        starts_at=origin, ends_at=origin + timedelta(hours=4),
    ))
    build_patrol(conn, shift["id"], origin=origin)
    return shift


def _screen_to_review(conn, shift_id):
    # From issuing the screening until the shift's own review list is queryable.
    screens.schedule(conn, shift_id)
    job = conn.execute("SELECT job_id FROM shift_screens WHERE shift_id=%s", (shift_id,)).fetchone()
    payload = conn.execute("SELECT payload FROM jobs WHERE id=%s", (job["job_id"],)).fetchone()
    screens.execute(conn, payload["payload"]["shift_id"])
    return conn.execute(
        "SELECT f.id FROM spray_followups f JOIN patrol_readings r ON r.id=f.reading_id "
        "WHERE r.shift_id=%s AND f.state<>'withdrawn'", (shift_id,)
    ).fetchall()


def test_screen_to_review_latency_median_under_budget(conn):
    zone = zones.create(conn, schemas.ZoneInput(
        code="W3-PERF", stall_group="性能测试摊", target_pressure_kpa=TARGET,
    ))
    make_ref(conn, zone["id"], T0 - timedelta(hours=8), 40, pressure=178.0, dense=True, base_temp=16.0)
    make_ref(conn, zone["id"], T0 - timedelta(hours=4), 40, pressure=182.0, dense=False, base_temp=27.0)

    # Warm up connection plans and sklearn thread pools before measuring.
    for index in range(WARMUP_RUNS):
        origin = T0 + timedelta(days=1, hours=4 * index)
        shift = _build_shift(conn, zone, 100 + index, origin)
        _screen_to_review(conn, shift["id"])

    durations = []
    for index in range(SHIFT_COUNT):
        origin = T0 + timedelta(hours=4 * index)
        shift = _build_shift(conn, zone, index, origin)
        start = time.perf_counter()
        followups = _screen_to_review(conn, shift["id"])
        durations.append((time.perf_counter() - start) * 1000)
        assert len(followups) == 2

    median_ms = statistics.median(durations)
    print(f"\nscreen->review latencies (ms): {[round(d, 1) for d in durations]}")
    print(f"median: {median_ms:.1f} ms (budget {BUDGET_MS})")
    assert median_ms <= BUDGET_MS
