from fastapi import APIRouter, Depends, Query

from core.access import allow
from core.db import transaction
from domain import field_review, followup_store, shifts
from domain.inputs import ResolutionInput

router = APIRouter(tags=["Stall follow-up"])
inspector = allow("admin", "operator")


@router.get("/shifts/{shift_id}/followups")
def list_followups(shift_id: int, include_withdrawn: bool = Query(True), _user=Depends(allow())):
    with transaction() as conn:
        shifts.get(conn, shift_id)
        return followup_store.for_shift(conn, shift_id, include_withdrawn=include_withdrawn)


@router.get("/followups/{followup_id}")
def detail(followup_id: int, _user=Depends(allow())):
    with transaction() as conn:
        return followup_store.get(conn, followup_id)


@router.post("/followups/{followup_id}/claim")
def claim(followup_id: int, user=Depends(inspector)):
    with transaction() as conn:
        return field_review.claim(conn, followup_id, user["id"])


@router.post("/followups/{followup_id}/resolve")
def resolve(followup_id: int, body: ResolutionInput, user=Depends(inspector)):
    with transaction() as conn:
        return field_review.resolve(conn, followup_id, user["id"], body)
