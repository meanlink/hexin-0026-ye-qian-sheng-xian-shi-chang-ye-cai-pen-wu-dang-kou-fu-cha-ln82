"""Late wash-window backfill after a shift has entered review.

A wash record that arrives late may cover a reading whose follow-up has not
been claimed yet.  Such a ticket is withdrawn and, if another pressure event
inside the same shift is still without a ticket, a replacement ticket is
issued so the crew can still use the remaining inspection run.  Claimed and
resolved tickets are never touched: the inspector keeps ownership.

Every backfill carries a client receipt key.  Retrying a lost receipt returns
the original result without creating a second wash window or duplicate
tickets.
"""

from core.errors import DomainError

from domain import pressure_events, shifts, wash, zones


def _receipt(conn, shift_id, receipt_key):
    return conn.execute(
        "SELECT b.*, w.starts_at, w.ends_at, w.reason FROM wash_backfill_receipts b "
        "JOIN wash_windows w ON w.id=b.wash_id "
        "WHERE b.shift_id=%s AND b.receipt_key=%s",
        (shift_id, receipt_key),
    ).fetchone()


def _active_followups(conn, shift_id):
    return conn.execute(
        "SELECT f.*, r.captured_at, r.pressure_kpa FROM spray_followups f "
        "JOIN patrol_readings r ON r.id=f.reading_id "
        "WHERE r.shift_id=%s AND f.state<>'withdrawn' ORDER BY f.id",
        (shift_id,),
    ).fetchall()


def backfill(conn, shift_id, request):
    shift = shifts.get(conn, shift_id, lock=True)
    if shift["state"] != "review":
        raise DomainError(409, "Late wash windows can only be backfilled while the shift is in review")
    zone = zones.get(conn, shift["zone_id"], lock=True)

    prior = _receipt(conn, shift_id, request.receipt_key)
    if prior is not None:
        return _summary(conn, shift_id, prior, replayed=True)

    window = wash.add_locked(conn, shift["zone_id"], request)
    conn.execute(
        "INSERT INTO wash_backfill_receipts(shift_id, wash_id, receipt_key) VALUES (%s, %s, %s)",
        (shift_id, window["id"], request.receipt_key),
    )

    covered = conn.execute(
        "SELECT r.id FROM patrol_readings r WHERE r.shift_id=%s "
        "AND %s <= r.captured_at AND r.captured_at < %s",
        (shift_id, window["starts_at"], window["ends_at"]),
    ).fetchall()
    covered_ids = {row["id"] for row in covered}

    withdrawn = []
    for ticket in _active_followups(conn, shift_id):
        if ticket["reading_id"] not in covered_ids or ticket["state"] != "open":
            continue
        conn.execute(
            "UPDATE spray_followups SET state='withdrawn', state_reason='wash_backfill', wash_id=%s "
            "WHERE id=%s",
            (window["id"], ticket["id"]),
        )
        withdrawn.append(ticket["id"])

    replacement = _issue_replacement(conn, shift, zone, window, withdrawn)
    return _summary(conn, shift_id, {"wash_id": window["id"], "receipt_key": request.receipt_key,
                                     "starts_at": window["starts_at"], "ends_at": window["ends_at"],
                                     "reason": window["reason"]}, replayed=False,
                    withdrawn=withdrawn, replacement=replacement)


def _issue_replacement(conn, shift, zone, window, withdrawn_ids):
    """Re-score wash-free pressure events and fill one now-free ticket slot."""
    observed = conn.execute(
        "SELECT r.* FROM patrol_readings r WHERE r.shift_id=%s "
        "AND NOT EXISTS (SELECT 1 FROM wash_windows w WHERE w.zone_id=%s "
        "AND w.starts_at<=r.captured_at AND w.ends_at>r.captured_at) "
        "ORDER BY r.captured_at",
        (shift["id"], shift["zone_id"]),
    ).fetchall()
    if not observed or not withdrawn_ids:
        return None
    events = pressure_events.detect(observed, zone["target_pressure_kpa"])
    chosen = pressure_events.select_tickets(events)
    occupied = {ticket["reading_id"] for ticket in _active_followups(conn, shift["id"])}
    for reading_id in sorted(chosen):
        if reading_id in occupied:
            continue
        event = chosen[reading_id]
        row = conn.execute(
            "INSERT INTO spray_followups(reading_id, event_kind, severity, state_reason, wash_id) "
            "VALUES (%s, %s, %s, 'wash_backfill', %s) RETURNING *",
            (reading_id, event["kind"],
             None if event["severity"] == float("inf") else event["severity"], window["id"]),
        ).fetchone()
        conn.execute(
            "UPDATE patrol_readings SET disposition=%s WHERE id=%s",
            ("pressure_cutoff" if event["kind"] == "cutoff" else "pressure_dip", reading_id),
        )
        conn.execute(
            "UPDATE spray_followups SET superseded_by=%s WHERE id=ANY(%s)",
            (row["id"], withdrawn_ids),
        )
        return row
    return None


def _summary(conn, shift_id, receipt, *, replayed, withdrawn=None, replacement=None):
    followups = _active_followups(conn, shift_id)
    return {
        "shift_id": shift_id,
        "wash_id": receipt["wash_id"],
        "receipt_key": receipt["receipt_key"],
        "replayed": replayed,
        "withdrawn_followup_ids": withdrawn or [],
        "replacement_followup_id": None if replacement is None else replacement["id"],
        "starts_at": receipt["starts_at"],
        "ends_at": receipt["ends_at"],
        "reason": receipt["reason"],
        "open_followup_ids": [f["id"] for f in followups if f["state"] == "open"],
    }
