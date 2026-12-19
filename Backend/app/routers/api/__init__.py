"""Version 1 of the API."""

from fastapi import APIRouter

from app.routers.api import (
    accounts,
    activity,
    agents,
    ai,
    approvals,
    automations,
    contacts,
    deals,
    import_export,
    meetings,
    messages,
    notes,
    notifications,
    products,
    reports,
    tasks,
    workspace,
)

router = APIRouter(prefix="/api/v1")
for module in (
    workspace,
    contacts,
    accounts,
    deals,
    products,
    tasks,
    meetings,
    notes,
    messages,
    approvals,
    ai,
    agents,
    automations,
    notifications,
    activity,
    reports,
    import_export,
):
    router.include_router(module.router)
