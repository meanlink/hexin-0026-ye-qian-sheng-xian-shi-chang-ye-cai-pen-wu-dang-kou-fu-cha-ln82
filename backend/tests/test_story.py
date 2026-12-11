from datetime import datetime, timedelta, timezone

import pytest

from core.errors import DomainError
from domain import backfill, field_review, inputs as schemas, readings, references, screens, shifts, wash, zones

T0 = datetime(2026, 12, 11, 8, 0, tzinfo=timezone.utc)
TARGET = 180.0
OPERATOR = 2
ADMIN = 1


def make_zone(conn):
    return zones.create(conn, schemas.ZoneInput(
        code="W3-TEST", stall_group="西三巷测试摊", target_pressure_kpa=TARGET,
    ))


def make_ref(conn, zone_id, start, minutes, pressure=180.0, dense=False, base_temp=20.0):
    step = timedelta(seconds=3) if dense else timedelta(minutes=1)
    samples = []
    for i in range(minutes * (20 if dense else 1)):
        ts = start + step * i
        samples.append(schemas.SensorInput(
            captured_at=ts,
            temp_c=base_temp + (i % 5) * 0.2,
            relative_humidity=70 + (i % 7),
            pressure_kpa=pressure + (i % 4) - 1.5,
        ))
    references.collect(conn, zone_id, samples)


def make_shift(conn, zone_id):
    return shifts.start(conn, zone_id, schemas.ShiftInput(
        shift_code="W3-TEST-SHIFT", starts_at=T0, ends_at=T0 + timedelta(hours=4),
    ))


def patrol_burst(conn, shift_id, second, pressures, base_temp=22.0):
    samples = [
        schemas.SensorInput(
            captured_at=T0 + timedelta(seconds=second + i),
            temp_c=base_temp,
            relative_humidity=65.0,
            pressure_kpa=pressure,
        )
        for i, pressure in enumerate(pressures)
    ]
    readings.collect(conn, shift_id, samples)


def build_patrol(conn, shift_id, origin=T0):
    # 1990 normal readings on a 3 s grid + ten anomalous readings = 2000.
    anomalies = {
        60: [0, 0, 0],                          # three-second pressure cutoff
        300: [70],                              # instant shallow dip, recovers at once
        600: [145, 145, 145, 145, 145, 145],    # six-second sustained shortage
    }
    used_seconds = set()
    for second, values in anomalies.items():
        for i in range(len(values)):
            used_seconds.add(second + i)
    normal_seconds = [second for second in range(0, 1990 * 3, 3) if second not in used_seconds]
    # The anomalies replace grid slots, so top up with later grid seconds.
    extra = 0
    while len(normal_seconds) < 1990:
        candidate = 1990 * 3 + extra * 3
        if candidate not in used_seconds:
            normal_seconds.append(candidate)
        extra += 1
    normal = [
        schemas.SensorInput(
            captured_at=origin + timedelta(seconds=second),
            temp_c=22.0, relative_humidity=65.0, pressure_kpa=180.0,
        )
        for second in normal_seconds
    ]
    readings.collect(conn, shift_id, normal)
    for second, values in anomalies.items():
        samples = [
            schemas.SensorInput(
                captured_at=origin + timedelta(seconds=second + i),
                temp_c=22.0, relative_humidity=65.0, pressure_kpa=pressure,
            )
            for i, pressure in enumerate(values)
        ]
        readings.collect(conn, shift_id, samples)


def run_screen(conn, shift_id):
    screens.schedule(conn, shift_id)
    job = conn.execute("SELECT job_id FROM shift_screens WHERE shift_id=%s", (shift_id,)).fetchone()
    payload = conn.execute("SELECT payload FROM jobs WHERE id=%s", (job["job_id"],)).fetchone()
    return screens.execute(conn, payload["payload"]["shift_id"])


def test_full_story(conn):
    zone = make_zone(conn)
    # Wet-cool season logged 20 readings per minute for 40 min (800 rows);
    # warm-dry season one per minute for 40 min (40 rows).
    make_ref(conn, zone["id"], T0 - timedelta(hours=8), 40, pressure=178.0, dense=True, base_temp=16.0)
    make_ref(conn, zone["id"], T0 - timedelta(hours=4), 40, pressure=182.0, dense=False, base_temp=27.0)
    selected = references.candidates(conn, zone["id"], T0)
    assert len(selected) >= 24
    # Dense season contributes at most one row per 30 s bucket; the sparse
    # season keeps every one of its forty readings.
    sparse = [row for row in selected if row["captured_at"] >= T0 - timedelta(hours=4)]
    assert len(sparse) == 40
    assert len(selected) <= 80 + 40

    shift = make_shift(conn, zone["id"])
    build_patrol(conn, shift["id"])
    count = conn.execute(
        "SELECT count(*) AS n FROM patrol_readings WHERE shift_id=%s", (shift["id"],)
    ).fetchone()["n"]
    assert count == 2000

    summary = run_screen(conn, shift["id"])
    assert summary["outlier_count"] == 2
    followups = conn.execute(
        "SELECT f.*, r.pressure_kpa FROM spray_followups f JOIN patrol_readings r ON r.id=f.reading_id "
        "WHERE r.shift_id=%s ORDER BY f.id", (shift["id"],)
    ).fetchall()
    assert len(followups) == 2
    cutoff = next(f for f in followups if f["event_kind"] == "cutoff")
    dip = next(f for f in followups if f["event_kind"] == "dip")
    assert cutoff["state"] == "open" and dip["state"] == "open"
    assert dip["severity"] == pytest.approx(35.0 * 6.0)

    dispositions = conn.execute(
        "SELECT disposition, count(*) AS n FROM patrol_readings WHERE shift_id=%s GROUP BY 1 ORDER BY 1",
        (shift["id"],)
    ).fetchall()
    mapped = {row["disposition"]: row["n"] for row in dispositions}
    assert mapped["pressure_cutoff"] == 1
    assert mapped["pressure_dip"] == 1
    # Normal 180 kPa readings and the model's own outliers never take a slot.
    assert "pressure_cutoff" not in {d for d in mapped if d == "outlier"}

    # The inspector claims the cutoff ticket; it must stay theirs forever.
    claimed = field_review.claim(conn, cutoff["id"], OPERATOR)
    assert claimed["claimed_by"] == OPERATOR

    # Late wash record covers the unclaimed dip.  A replacement is issued for
    # the remaining pressure event (the instant 70 kPa dip).
    backfill_request = schemas.BackfillInput(
        starts_at=T0 + timedelta(seconds=599),
        ends_at=T0 + timedelta(seconds=607),
        reason="晚到的地面冲洗补登",
        receipt_key="wash-rcpt-0001",
    )
    first = backfill.backfill(conn, shift["id"], backfill_request)
    assert first["replayed"] is False
    assert first["withdrawn_followup_ids"] == [dip["id"]]
    replacement_id = first["replacement_followup_id"]
    assert replacement_id is not None and replacement_id != dip["id"]

    stored = conn.execute("SELECT * FROM spray_followups WHERE id=%s", (replacement_id,)).fetchone()
    assert stored["state"] == "open" and stored["state_reason"] == "wash_backfill"
    withdrawn = conn.execute("SELECT * FROM spray_followups WHERE id=%s", (dip["id"],)).fetchone()
    assert withdrawn["state"] == "withdrawn"
    assert withdrawn["wash_id"] is not None
    assert withdrawn["superseded_by"] == replacement_id

    # The old ticket id still exposes the wash period it was withdrawn for.
    old_view = conn.execute(
        "SELECT f.id, f.state, w.starts_at, w.ends_at, w.reason FROM spray_followups f "
        "JOIN wash_windows w ON w.id=f.wash_id WHERE f.id=%s", (dip["id"],)
    ).fetchone()
    assert old_view["state"] == "withdrawn"
    assert old_view["reason"] == "晚到的地面冲洗补登"

    # The claimed cutoff ticket is untouched and still owned by the inspector.
    cutoff_after = conn.execute("SELECT * FROM spray_followups WHERE id=%s", (cutoff["id"],)).fetchone()
    assert cutoff_after["state"] == "claimed" and cutoff_after["claimed_by"] == OPERATOR

    # Retrying the lost receipt must not duplicate windows, withdrawals or tickets.
    replay = backfill.backfill(conn, shift["id"], backfill_request)
    assert replay["replayed"] is True
    assert replay["wash_id"] == first["wash_id"]
    assert conn.execute("SELECT count(*) AS n FROM wash_windows WHERE zone_id=%s", (zone["id"],)).fetchone()["n"] == 1
    assert conn.execute(
        "SELECT count(*) AS n FROM wash_backfill_receipts WHERE receipt_key=%s",
        ("wash-rcpt-0001",),
    ).fetchone()["n"] == 1
    active = conn.execute(
        "SELECT count(*) AS n FROM spray_followups f JOIN patrol_readings r ON r.id=f.reading_id "
        "WHERE r.shift_id=%s AND f.state<>'withdrawn'", (shift["id"],)
    ).fetchone()["n"]
    assert active == 2

    # A withdrawn ticket cannot be claimed anymore.
    with pytest.raises(DomainError) as exc:
        field_review.claim(conn, dip["id"], OPERATOR)
    assert exc.value.status == 409

    # Resolve both active tickets, then close the shift.
    field_review.resolve(conn, cutoff["id"], OPERATOR, schemas.ResolutionInput(
        outcome="nozzle_cleaned", note="清理断压喷头后恢复喷雾",
    ))
    field_review.claim(conn, replacement_id, OPERATOR)
    field_review.resolve(conn, replacement_id, OPERATOR, schemas.ResolutionInput(
        outcome="normal_on_site", note="冲洗导致的短时压力波动，复测正常",
    ))
    closed = shifts.close(conn, shift["id"], ADMIN)
    assert closed["state"] == "closed"


def test_backfill_requires_review_state(conn):
    zone = make_zone(conn)
    make_ref(conn, zone["id"], T0 - timedelta(hours=4), 40, dense=False)
    shift = make_shift(conn, zone["id"])
    with pytest.raises(DomainError) as exc:
        backfill.backfill(conn, shift["id"], schemas.BackfillInput(
            starts_at=T0 + timedelta(seconds=10), ends_at=T0 + timedelta(seconds=20),
            reason="冲洗补登", receipt_key="wash-rcpt-0002",
        ))
    assert exc.value.status == 409


def test_wash_window_exclusion_keeps_readings_out_of_screening(conn):
    zone = make_zone(conn)
    make_ref(conn, zone["id"], T0 - timedelta(hours=4), 40, dense=False)
    shift = make_shift(conn, zone["id"])
    wash.add(conn, zone["id"], schemas.WashInput(
        starts_at=T0 + timedelta(minutes=5), ends_at=T0 + timedelta(minutes=10),
        reason="开市前地面冲洗",
    ))
    samples = []
    for minute in range(15):
        pressure = 0.0 if 5 <= minute < 10 else 180.0
        samples.append(schemas.SensorInput(
            captured_at=T0 + timedelta(minutes=minute),
            temp_c=22.0, relative_humidity=65.0, pressure_kpa=pressure,
        ))
    readings.collect(conn, shift["id"], samples)
    summary = run_screen(conn, shift["id"])
    followups = conn.execute(
        "SELECT count(*) AS n FROM spray_followups f JOIN patrol_readings r ON r.id=f.reading_id "
        "WHERE r.shift_id=%s", (shift["id"],)
    ).fetchone()["n"]
    assert followups == 0
    excluded = conn.execute(
        "SELECT count(*) AS n FROM patrol_readings WHERE shift_id=%s AND disposition='wash_excluded'",
        (shift["id"],)
    ).fetchone()["n"]
    assert excluded == 5
    assert summary["excluded_count"] == 5


def _screened_shift(conn):
    zone = make_zone(conn)
    make_ref(conn, zone["id"], T0 - timedelta(hours=8), 40, pressure=178.0, dense=True, base_temp=16.0)
    make_ref(conn, zone["id"], T0 - timedelta(hours=4), 40, pressure=182.0, dense=False, base_temp=27.0)
    shift = make_shift(conn, zone["id"])
    build_patrol(conn, shift["id"])
    run_screen(conn, shift["id"])
    followups = conn.execute(
        "SELECT f.*, r.captured_at FROM spray_followups f JOIN patrol_readings r ON r.id=f.reading_id "
        "WHERE r.shift_id=%s ORDER BY f.id", (shift["id"],)
    ).fetchall()
    return zone, shift, followups


def test_backfill_keeps_claimed_ticket_owner(conn):
    _zone, shift, followups = _screened_shift(conn)
    cutoff = next(f for f in followups if f["event_kind"] == "cutoff")
    dip = next(f for f in followups if f["event_kind"] == "dip")
    field_review.claim(conn, cutoff["id"], OPERATOR)
    field_review.claim(conn, dip["id"], OPERATOR)

    result = backfill.backfill(conn, shift["id"], schemas.BackfillInput(
        starts_at=T0 + timedelta(seconds=599),
        ends_at=T0 + timedelta(seconds=607),
        reason="晚到的地面冲洗补登",
        receipt_key="wash-rcpt-0010",
    ))
    assert result["withdrawn_followup_ids"] == []
    assert result["replacement_followup_id"] is None
    still_claimed = conn.execute("SELECT state, claimed_by FROM spray_followups WHERE id=%s", (dip["id"],)).fetchone()
    assert still_claimed["state"] == "claimed" and still_claimed["claimed_by"] == OPERATOR


def test_backfill_without_open_ticket_issues_no_replacement(conn):
    zone, shift, followups = _screened_shift(conn)
    assert len(followups) == 2
    # The window only covers ordinary readings, neither ticket reading.
    result = backfill.backfill(conn, shift["id"], schemas.BackfillInput(
        starts_at=T0 + timedelta(seconds=900),
        ends_at=T0 + timedelta(seconds=910),
        reason="一段不覆盖告警的冲洗",
        receipt_key="wash-rcpt-0011",
    ))
    assert result["withdrawn_followup_ids"] == []
    assert result["replacement_followup_id"] is None
    assert conn.execute(
        "SELECT count(*) AS n FROM spray_followups f JOIN patrol_readings r ON r.id=f.reading_id "
        "WHERE r.shift_id=%s AND f.state<>'withdrawn'", (shift["id"],)
    ).fetchone()["n"] == 2
    # The window itself is still on record and the receipt stays idempotent.
    assert conn.execute("SELECT count(*) AS n FROM wash_windows WHERE zone_id=%s", (zone["id"],)).fetchone()["n"] == 1
    replay = backfill.backfill(conn, shift["id"], schemas.BackfillInput(
        starts_at=T0 + timedelta(seconds=900), ends_at=T0 + timedelta(seconds=910),
        reason="一段不覆盖告警的冲洗", receipt_key="wash-rcpt-0011",
    ))
    assert replay["replayed"] is True and replay["wash_id"] == result["wash_id"]


def test_chained_backfills_move_the_remaining_slot_once_then_stop(conn):
    _zone, shift, followups = _screened_shift(conn)
    cutoff = next(f for f in followups if f["event_kind"] == "cutoff")
    long_dip = next(f for f in followups if f["event_kind"] == "dip")
    field_review.claim(conn, cutoff["id"], OPERATOR)

    # First late wash withdraws the six-second dip; the instant dip takes the slot.
    first = backfill.backfill(conn, shift["id"], schemas.BackfillInput(
        starts_at=T0 + timedelta(seconds=599), ends_at=T0 + timedelta(seconds=607),
        reason="第一次冲洗补登", receipt_key="wash-rcpt-0020",
    ))
    assert first["withdrawn_followup_ids"] == [long_dip["id"]]
    replacement_id = first["replacement_followup_id"]
    replacement = conn.execute("SELECT * FROM spray_followups WHERE id=%s", (replacement_id,)).fetchone()
    assert replacement["state"] == "open" and replacement["event_kind"] == "dip"
    assert conn.execute(
        "SELECT superseded_by FROM spray_followups WHERE id=%s", (long_dip["id"],)
    ).fetchone()["superseded_by"] == replacement_id

    # A second wash covers that replacement; only the claimed cutoff remains, so
    # no further replacement can be issued.
    second = backfill.backfill(conn, shift["id"], schemas.BackfillInput(
        starts_at=T0 + timedelta(seconds=299), ends_at=T0 + timedelta(seconds=302),
        reason="第二次冲洗补登", receipt_key="wash-rcpt-0021",
    ))
    assert second["withdrawn_followup_ids"] == [replacement_id]
    assert second["replacement_followup_id"] is None
    active = conn.execute(
        "SELECT f.id, f.state FROM spray_followups f JOIN patrol_readings r ON r.id=f.reading_id "
        "WHERE r.shift_id=%s AND f.state<>'withdrawn' ORDER BY f.id", (shift["id"],)
    ).fetchall()
    assert [row["id"] for row in active] == [cutoff["id"]]
    # Both withdrawn tickets remain traceable under their own ids with wash periods.
    history = conn.execute(
        "SELECT id, state, wash_id, superseded_by FROM spray_followups "
        "WHERE id IN (%s, %s) ORDER BY id", (long_dip["id"], replacement_id)
    ).fetchall()
    assert all(row["state"] == "withdrawn" and row["wash_id"] is not None for row in history)
    assert history[1]["superseded_by"] is None  # the last withdrawn ticket has no successor
