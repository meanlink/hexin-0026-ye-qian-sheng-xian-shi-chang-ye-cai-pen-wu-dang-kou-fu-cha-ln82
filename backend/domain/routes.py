from fastapi import APIRouter

from domain import followup_routes, shift_routes, zone_routes

router = APIRouter()
for module in (zone_routes, shift_routes, followup_routes):
    router.include_router(module.router)
