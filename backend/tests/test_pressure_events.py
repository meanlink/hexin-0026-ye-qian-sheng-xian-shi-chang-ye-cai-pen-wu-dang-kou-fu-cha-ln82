from datetime import datetime, timedelta, timezone

from domain import pressure_events

TARGET = 180.0
T0 = datetime(2026, 12, 11, 8, 0, tzinfo=timezone.utc)


def row(rid, second, pressure):
    return {
        "id": rid,
        "captured_at": T0 + timedelta(seconds=second),
        "pressure_kpa": pressure,
        "temp_c": 20.0,
        "relative_humidity": 70.0,
    }


def test_three_second_cutoff_is_one_event():
    readings = [row(1, 0, 180), row(2, 1, 0), row(3, 2, 0), row(4, 3, 0), row(5, 4, 180)]
    cutoffs = [event for event in pressure_events.detect(readings, TARGET) if event["kind"] == "cutoff"]
    assert len(cutoffs) == 1
    assert cutoffs[0]["reading_id"] == 2
    assert cutoffs[0]["members"] == [2, 3, 4]
    assert cutoffs[0]["duration_seconds"] == 3.0


def test_short_and_long_dips_rank_long_first():
    # Twenty normal readings at a 25 s cadence anchor the median interval;
    # anomalies are squeezed into one-second gaps around them.
    readings = []
    next_id = 1
    clock = 0
    anomalies = {2: ("short", 70), 6: ("long", 145)}
    for slot in range(20):
        if slot in anomalies:
            kind, pressure = anomalies[slot]
            count = 1 if kind == "short" else 6
            for _ in range(count):
                readings.append(row(next_id, clock, pressure))
                next_id += 1
                clock += 1
            continue
        readings.append(row(next_id, clock, 180))
        next_id += 1
        clock += 25
    events = {event["reading_id"]: event for event in pressure_events.detect(readings, TARGET)}
    short = next(event for event in events.values() if event["kind"] == "dip" and event["depth_kpa"] == 110)
    long = next(event for event in events.values() if event["kind"] == "dip" and event["depth_kpa"] == 35)
    assert short["duration_seconds"] == 1.0
    assert long["duration_seconds"] == 6.0
    assert long["severity"] > short["severity"]
    all_tickets = pressure_events.select_tickets(pressure_events.detect(readings, TARGET))
    assert set(all_tickets) == {short["reading_id"], long["reading_id"]}
    one_slot = pressure_events.select_tickets(pressure_events.detect(readings, TARGET), quota=1)
    assert set(one_slot) == {long["reading_id"]}


def test_cutoff_plus_worst_dip_fill_two_slots():
    readings = []
    next_id = 1
    clock = 0
    plan = {2: ("cutoff", 0, 3), 6: ("short", 70, 1), 10: ("long", 145, 6)}
    for slot in range(20):
        if slot in plan:
            _kind, pressure, count = plan[slot]
            for _ in range(count):
                readings.append(row(next_id, clock, pressure))
                next_id += 1
                clock += 1
            continue
        readings.append(row(next_id, clock, 180))
        next_id += 1
        clock += 25
    tickets = pressure_events.select_tickets(pressure_events.detect(readings, TARGET))
    assert len(tickets) == 2
    cutoff = next(iter(event for event in tickets.values() if event["kind"] == "cutoff"))
    dip = next(iter(event for event in tickets.values() if event["kind"] == "dip"))
    assert cutoff["members"] == [row_id for row_id in range(3, 6)]
    assert dip["depth_kpa"] == 35 and dip["duration_seconds"] == 6.0


def test_normal_pressure_produces_no_events():
    readings = [row(i, 25 * i, 180 + (i % 3)) for i in range(20)]
    assert pressure_events.detect(readings, TARGET) == []


def test_uniform_dense_sampling_measures_real_duration():
    readings = [row(1, 0, 180)] + [row(2 + i, 1 + i, 145) for i in range(6)] + [row(8, 7, 180)]
    dip = next(iter(pressure_events.detect(readings, TARGET)))
    assert dip["kind"] == "dip"
    assert dip["duration_seconds"] == 6.0
    assert dip["severity"] == 35.0 * 6.0
