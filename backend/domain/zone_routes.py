from fastapi import APIRouter, Depends

from core.access import allow
from core.db import transaction
from domain import references, wash, zones
from domain.inputs import SampleBatch, WashInput, ZoneInput

router = APIRouter(prefix="/zones", tags=["Spray zones and reference seasons"])
operator = allow("admin", "operator")


@router.get("")
def list_zones(_user=Depends(allow())):
    with transaction() as conn:
        return zones.listing(conn)


@router.post("", status_code=201)
def register(body: ZoneInput, _user=Depends(allow("admin"))):
    with transaction() as conn:
        return zones.create(conn, body)


@router.get("/{zone_id}/wash-windows")
def list_wash(zone_id: int, _user=Depends(allow())):
    with transaction() as conn:
        zones.get(conn, zone_id)
        return wash.listing(conn, zone_id)


@router.post("/{zone_id}/wash-windows", status_code=201)
def record_wash(zone_id: int, body: WashInput, _user=Depends(operator)):
    with transaction() as conn:
        return wash.add(conn, zone_id, body)


@router.get("/{zone_id}/reference")
def list_references(zone_id: int, _user=Depends(allow())):
    with transaction() as conn:
        zones.get(conn, zone_id)
        return references.recent(conn, zone_id)


@router.post("/{zone_id}/reference", status_code=201)
def collect_references(zone_id: int, body: SampleBatch, _user=Depends(operator)):
    with transaction() as conn:
        return references.collect(conn, zone_id, body.samples)
