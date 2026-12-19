"""Automation rule routes."""

from uuid import UUID

from fastapi import APIRouter, status

from app.models import AutomationRule
from app.routers.deps import CurrentUser, Db, Manager
from app.schemas.crm import AutomationRuleCreate, AutomationRuleOut, AutomationRuleUpdate
from app.services import automations

router = APIRouter(prefix="/automations", tags=["automations"])


@router.get("", response_model=list[AutomationRuleOut])
async def get_rules(db: Db, auth: CurrentUser) -> list[AutomationRule]:
    """Return the team's rules."""
    return await automations.list_rules(db, team_id=auth.team_id)


@router.post("", response_model=AutomationRuleOut, status_code=status.HTTP_201_CREATED)
async def post_rule(payload: AutomationRuleCreate, db: Db, auth: Manager) -> AutomationRule:
    """Create a rule."""
    return await automations.create_rule(db, payload, team_id=auth.team_id, actor_id=auth.user_id)


@router.patch("/{rule_id}", response_model=AutomationRuleOut)
async def patch_rule(rule_id: UUID, payload: AutomationRuleUpdate, db: Db, auth: Manager) -> AutomationRule:
    """Change a rule, or turn it on or off."""
    return await automations.update_rule(db, rule_id, payload, team_id=auth.team_id, actor_id=auth.user_id)


@router.delete("/{rule_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_rule(rule_id: UUID, db: Db, auth: Manager) -> None:
    """Delete a rule."""
    await automations.delete_rule(db, rule_id, team_id=auth.team_id, actor_id=auth.user_id)
