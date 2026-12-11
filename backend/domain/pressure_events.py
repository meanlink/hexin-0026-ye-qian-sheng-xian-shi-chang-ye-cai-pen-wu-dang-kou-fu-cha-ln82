"""Deterministic pressure-drop detection.

The isolation forest scores every snapshot, but follow-up tickets are issued
from rule-based pressure events so that a denser logging regime on one
reference season cannot inflate the ticket count of a normal season.

Two event kinds matter for the duty roster:

* ``cutoff`` — a maximal run of zero-pressure readings (a hard loss of spray).
  The three-second cutoff is one event anchored at its first zero reading, not
  three tickets.  Cutoffs always qualify for the review list.
* ``dip`` — a maximal run of readings below 90% of the zone target pressure.
  Every dip is recorded; when the roster cannot visit them all, the deepest
  and longest dip wins the remaining ticket.

An event's duration is measured at the device's fastest sampling scale: a run
of ``n`` readings spans its observed interval plus one intra-run step, while a
single isolated reading (an instant bounce) counts as one fast sample.  Thus a
three-reading zero-pressure run lasts three seconds, and a six-reading
low-pressure run held for six seconds outranks a one-reading blip even when
the surrounding shift only samples every 25 s.  Severity is depth (kPa) times
duration (s): the cumulative water shortage the vegetables suffer.

A shift publishes at most ``FOLLOWUP_QUOTA`` tickets: every cutoff first, then
the highest-severity dips.  One reading anchors at most one ticket.
"""

DIP_RATIO = 0.9
FOLLOWUP_QUOTA = 2


def _gaps(ordered):
    return [
        max(0.0, (ordered[i]["captured_at"] - ordered[i - 1]["captured_at"]).total_seconds())
        for i in range(1, len(ordered))
    ]


def _median(values):
    if not values:
        return 0.0
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return float(ordered[mid])
    return (ordered[mid - 1] + ordered[mid]) / 2


def detect(readings, target_pressure_kpa):
    """Return pressure events found in time-ordered, wash-free readings."""
    ordered = sorted(readings, key=lambda row: row["captured_at"])
    gaps = _gaps(ordered)
    fast_step = min(gaps) if gaps else 0.0
    dip_floor = DIP_RATIO * target_pressure_kpa
    events = []
    kind = None
    start = 0

    def close(last):
        members = ordered[start:last + 1]
        if last == start:
            step = fast_step
        else:
            step = _median(gaps[start:last])
        span = (members[-1]["captured_at"] - members[0]["captured_at"]).total_seconds()
        duration = span + step
        if kind == "cutoff":
            events.append({
                "reading_id": members[0]["id"],
                "members": [row["id"] for row in members],
                "kind": "cutoff",
                "duration_seconds": duration,
                "depth_kpa": target_pressure_kpa,
                "severity": float("inf"),
            })
        else:
            depth = max(target_pressure_kpa - row["pressure_kpa"] for row in members)
            events.append({
                "reading_id": members[0]["id"],
                "members": [row["id"] for row in members],
                "kind": "dip",
                "duration_seconds": duration,
                "depth_kpa": depth,
                "severity": depth * duration,
            })

    for index, row in enumerate(ordered):
        pressure = row["pressure_kpa"]
        current = "cutoff" if pressure <= 0 else ("dip" if pressure < dip_floor else "normal")
        if kind is None and current != "normal":
            kind, start = current, index
        elif current != kind:
            if kind is not None:
                close(index - 1)
            kind, start = (current, index) if current != "normal" else (None, index)
    if kind is not None:
        close(len(ordered) - 1)
    return events


def select_tickets(events, quota=FOLLOWUP_QUOTA):
    """Pick the readings that receive one of the shift's review tickets."""
    cutoffs = sorted(
        (event for event in events if event["kind"] == "cutoff"),
        key=lambda event: event["reading_id"],
    )
    dips = sorted(
        (event for event in events if event["kind"] == "dip"),
        key=lambda event: (-event["severity"], -event["depth_kpa"], event["reading_id"]),
    )
    chosen = cutoffs[:quota]
    for event in dips:
        if len(chosen) >= quota:
            break
        chosen.append(event)
    return {event["reading_id"]: event for event in chosen}
