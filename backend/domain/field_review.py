from core.errors import DomainError

from domain import followup_store, shifts


def in_review(conn, followup_id):
    first = followup_store.get(conn, followup_id)
    shift = shifts.get(conn, first["shift_id"], lock=True)
    shifts.require(shift, "review")
    if first["state"] == "withdrawn":
        raise DomainError(409, "This follow-up was withdrawn after a late wash record")
    return followup_store.get(conn, followup_id)


def claim(conn, followup_id, actor_id):
    row = in_review(conn, followup_id)
    if row["state"] == "claimed" and row["claimed_by"] == actor_id:
        return row
    if row["state"] != "open":
        raise DomainError(409, "This follow-up has already been claimed or resolved")
    followup_store.claim(conn, followup_id, actor_id)
    return followup_store.get(conn, followup_id)


def resolve(conn, followup_id, actor_id, request):
    row = in_review(conn, followup_id)
    if row["state"] != "claimed" or row["claimed_by"] != actor_id:
        raise DomainError(409, "The assigned inspector must claim and resolve this follow-up")
    if request.outcome == "probe_drift":
        if request.meter_rh is None or request.probe_rh is None:
            raise DomainError(422, "A field meter and corrected probe humidity are required for probe drift")
        if abs(request.meter_rh - request.probe_rh) > 3:
            raise DomainError(409, "The corrected spray probe still differs from the field meter by more than 3 points")
    elif request.meter_rh is not None or request.probe_rh is not None:
        raise DomainError(422, "Only probe drift reviews should include calibration readings")
    followup_store.resolve(conn, followup_id, request)
    return followup_store.get(conn, followup_id)
