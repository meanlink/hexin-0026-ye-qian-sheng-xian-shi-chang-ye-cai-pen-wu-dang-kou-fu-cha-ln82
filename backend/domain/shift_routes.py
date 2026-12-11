from fastapi import APIRouter, Depends

from core.access import allow
from core.db import transaction
from domain import backfill, readings, screens, shifts, zones
from domain.inputs import BackfillInput, SampleBatch, ShiftInput

router = APIRouter(tags=["Patrol shift and screening"])
operator = allow("admin", "operator")


@router.get("/zones/{zone_id}/shifts")
def list_shifts(zone_id: int, _user=Depends(allow())):
    with transaction() as conn:
        zones.get(conn, zone_id)
        return shifts.listing(conn, zone_id)


@router.post("/zones/{zone_id}/shifts", status_code=201)
def start(zone_id: int, body: ShiftInput, _user=Depends(operator)):
    with transaction() as conn:
        return shifts.start(conn, zone_id, body)


@router.get("/shifts/{shift_id}")
def detail(shift_id: int, _user=Depends(allow())):
    with transaction() as conn:
        shift = shifts.get(conn, shift_id)
        return {"shift": shift, "screen": screens.get(conn, shift_id)}


@router.get("/shifts/{shift_id}/readings")
def list_readings(shift_id: int, _user=Depends(allow())):
    with transaction() as conn:
        shifts.get(conn, shift_id)
        return readings.listing(conn, shift_id)


@router.post("/shifts/{shift_id}/readings", status_code=201)
def submit_readings(shift_id: int, body: SampleBatch, _user=Depends(operator)):
    with transaction() as conn:
        return readings.collect(conn, shift_id, body.samples)


@router.post("/shifts/{shift_id}/screen", status_code=202)
def screen(shift_id: int, _user=Depends(operator)):
    with transaction() as conn:
        return screens.schedule(conn, shift_id)


@router.post("/shifts/{shift_id}/wash-backfills", status_code=201)
def backfill_wash(shift_id: int, body: BackfillInput, _user=Depends(operator)):
    with transaction() as conn:
        return backfill.backfill(conn, shift_id, body)


@router.post("/shifts/{shift_id}/close")
def close(shift_id: int, user=Depends(allow("admin"))):
    with transaction() as conn:
        return shifts.close(conn, shift_id, user["id"])
