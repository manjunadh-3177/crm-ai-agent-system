"""Automation rules: when something happens, and a condition holds, do one thing."""

from __future__ import annotations

import logging
from contextvars import ContextVar
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from fastapi import HTTPException, status
from pydantic import ValidationError
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import tenant_session
from app.models import AutomationRule, Contact, Deal, DealStage, Team
from app.schemas.ai import DraftContent
from app.schemas.crm import (
    AutomationRuleCreate,
    AutomationRuleUpdate,
    DealStageUpdate,
    DealUpdate,
    MeetingCreate,
    NoteCreate,
    TaskCreate,
    TaskUpdate,
)
from app.services.audit import log_audit

logger = logging.getLogger("acufy.automations")

# An action can cause another trigger. Ignoring nested triggers keeps two rules from
# setting each other off forever.
_is_running: ContextVar[bool] = ContextVar("acufy_automation_running", default=False)

# What each action needs to know, beyond what the trigger provides.
_REQUIRED_SETTINGS: dict[str, tuple[str, ...]] = {
    "create_task": (),
    "create_note": ("body",),
    "create_meeting": (),
    "notify_user": ("message",),
    "assign_owner": ("assigned_user_id",),
    "change_status": ("status",),
    "draft_email": ("subject", "body"),
}


class ActionSkippedError(Exception):
    """The action does not apply to this record."""


# --- Rules --------------------------------------------------------------------


async def list_rules(db: AsyncSession, team_id: UUID) -> list[AutomationRule]:
    """Return the team's rules, newest first."""
    result = await db.execute(
        select(AutomationRule).where(AutomationRule.team_id == team_id).order_by(AutomationRule.created_at.desc())
    )
    return list(result.scalars())


async def get_rule_or_404(db: AsyncSession, rule_id: UUID, team_id: UUID) -> AutomationRule:
    rule = await db.get(AutomationRule, rule_id)
    if rule is None or rule.team_id != team_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Automation rule not found.")
    return rule


async def create_rule(
    db: AsyncSession,
    payload: AutomationRuleCreate,
    *,
    team_id: UUID,
    actor_id: str | None = None,
) -> AutomationRule:
    """Create a rule."""
    _check_settings(payload.action_type, payload.action_payload_json)
    rule = AutomationRule(team_id=team_id, **payload.model_dump())
    db.add(rule)
    await db.flush()
    await _audit(db, rule, "automation.created", actor_id=actor_id)
    await db.commit()
    return rule


async def update_rule(
    db: AsyncSession,
    rule_id: UUID,
    payload: AutomationRuleUpdate,
    *,
    team_id: UUID,
    actor_id: str | None = None,
) -> AutomationRule:
    """Change a rule."""
    rule = await get_rule_or_404(db, rule_id, team_id)
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(rule, field, value)
    _check_settings(rule.action_type, rule.action_payload_json)
    await _audit(db, rule, "automation.updated", actor_id=actor_id)
    await db.commit()
    return rule


async def delete_rule(db: AsyncSession, rule_id: UUID, *, team_id: UUID, actor_id: str | None = None) -> None:
    """Delete a rule."""
    rule = await get_rule_or_404(db, rule_id, team_id)
    await _audit(db, rule, "automation.deleted", actor_id=actor_id)
    await db.delete(rule)
    await db.commit()


def _check_settings(action_type: str, settings: dict[str, Any]) -> None:
    missing = [name for name in _REQUIRED_SETTINGS[action_type] if not str(settings.get(name) or "").strip()]
    if missing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"This action needs: {', '.join(name.replace('_', ' ') for name in missing)}.",
        )


# --- Running ------------------------------------------------------------------


def evaluate_condition(condition: str, expected: Any, payload: dict[str, Any]) -> bool:
    """Check one condition against the trigger's data. Unknown or missing data never matches."""
    if condition == "always":
        return True
    if condition == "deal_value_gt":
        try:
            return float(payload["amount"]) > float(expected)
        except (KeyError, TypeError, ValueError):
            return False
    field = {
        "stage_equals": "stage",
        "priority_equals": "priority",
        "lead_tier_equals": "lead_tier",
        "deal_health_equals": "deal_health",
    }.get(condition)
    actual = payload.get(field) if field else None
    return actual is not None and str(actual).strip().lower() == str(expected or "").strip().lower()


async def run_trigger(team_id: UUID, trigger_type: str, payload: dict[str, Any]) -> None:
    """Run the matching rules. Call this after committing the change that caused the trigger.

    Every rule runs in its own session, so a failing rule cannot undo the user's change
    or stop the other rules.
    """
    if _is_running.get():
        return
    token = _is_running.set(True)
    try:
        async with tenant_session(team_id, "automation") as db:
            result = await db.execute(
                select(AutomationRule)
                .where(
                    AutomationRule.team_id == team_id,
                    AutomationRule.trigger_type == trigger_type,
                    AutomationRule.is_enabled.is_(True),
                )
                .order_by(AutomationRule.created_at)
            )
            rules = list(result.scalars())
        for rule in rules:
            condition = rule.conditions_json or {}
            if evaluate_condition(condition.get("type", "always"), condition.get("value"), payload):
                await _run_rule(rule, trigger_type, payload)
    except Exception:
        logger.exception("Could not run automations for %s", trigger_type)
    finally:
        _is_running.reset(token)


async def _run_rule(rule: AutomationRule, trigger_type: str, payload: dict[str, Any]) -> None:
    try:
        async with tenant_session(rule.team_id, "automation") as db:
            await _ACTIONS[rule.action_type](db, rule, trigger_type, payload)
            await db.execute(
                update(AutomationRule)
                .where(AutomationRule.id == rule.id)
                .values(run_count=AutomationRule.run_count + 1, last_run_at=datetime.now(UTC))
                .execution_options(synchronize_session=False)
            )
            await _audit(db, rule, "automation.executed", actor_type="system", record_id=payload.get("id"))
            await db.commit()
    except (ActionSkippedError, HTTPException, ValidationError) as exc:
        reason = exc.detail if isinstance(exc, HTTPException) else str(exc)
        logger.warning("Automation %s skipped: %s", rule.id, reason)
    except Exception:
        logger.exception("Automation %s failed", rule.id)


# --- Actions ------------------------------------------------------------------


def _links(trigger_type: str, payload: dict[str, Any]) -> dict[str, UUID | None]:
    """Find the contact, deal and account that a trigger is about."""

    def read(name: str) -> UUID | None:
        value = payload.get(f"{name}_id") or (payload.get("id") if trigger_type.startswith(f"{name}.") else None)
        return UUID(str(value)) if value else None

    return {"contact_id": read("contact"), "deal_id": read("deal"), "account_id": read("account")}


async def _create_task(db: AsyncSession, rule: AutomationRule, trigger: str, payload: dict[str, Any]) -> None:
    from app.services.tasks import create_task

    settings = rule.action_payload_json
    task = TaskCreate(
        title=settings.get("title") or rule.name,
        description=settings.get("description") or f'Created by the automation "{rule.name}".',
        priority=settings.get("priority") or "med",
        due_at=datetime.now(UTC) + timedelta(days=int(settings.get("days_from_now") or 1)),
        assigned_user_id=settings.get("assigned_user_id") or None,
        **_links(trigger, payload),
    )
    await create_task(db, task, team_id=rule.team_id, actor_type="system", actor_id="automation")


async def _create_note(db: AsyncSession, rule: AutomationRule, trigger: str, payload: dict[str, Any]) -> None:
    from app.services.notes import create_note

    links = _links(trigger, payload)
    for entity_type in ("deal", "contact", "account"):
        entity_id = links[f"{entity_type}_id"]
        if entity_id is not None:
            note = NoteCreate(body=rule.action_payload_json["body"], entity_type=entity_type, entity_id=entity_id)
            await create_note(db, note, team_id=rule.team_id, actor_type="system", actor_id="automation")
            return
    raise ActionSkippedError("There is no record to add the note to.")


async def _create_meeting(db: AsyncSession, rule: AutomationRule, trigger: str, payload: dict[str, Any]) -> None:
    from app.services.meetings import create_meeting

    settings = rule.action_payload_json
    links = _links(trigger, payload)
    if not any(links.values()):
        raise ActionSkippedError("There is no record to meet about.")
    day = datetime.now(UTC) + timedelta(days=int(settings.get("days_from_now") or 1))
    starts_at = day.replace(hour=10, minute=0, second=0, microsecond=0)
    meeting = MeetingCreate(
        title=settings.get("title") or rule.name,
        description=settings.get("description") or f'Scheduled by the automation "{rule.name}".',
        starts_at=starts_at,
        ends_at=starts_at + timedelta(minutes=int(settings.get("duration_minutes") or 30)),
        meeting_type=settings.get("meeting_type") or "call",
        **links,
    )
    await create_meeting(db, meeting, team_id=rule.team_id, actor_type="system", actor_id="automation")


async def _notify_user(db: AsyncSession, rule: AutomationRule, trigger: str, payload: dict[str, Any]) -> None:
    from app.services.notifications import create_notification

    settings = rule.action_payload_json
    await create_notification(
        db,
        team_id=rule.team_id,
        user_id=str(settings["assigned_user_id"]) if settings.get("assigned_user_id") else None,
        type="automation.notification",
        title=str(settings.get("title") or rule.name)[:255],
        message=str(settings["message"]),
        entity_type=trigger.partition(".")[0],
        entity_id=payload.get("id"),
    )


async def _assign_owner(db: AsyncSession, rule: AutomationRule, trigger: str, payload: dict[str, Any]) -> None:
    from app.services.deals import update_deal
    from app.services.tasks import update_task

    owner_id = UUID(str(rule.action_payload_json["assigned_user_id"]))
    if trigger.startswith("task."):
        change = TaskUpdate(assigned_user_id=owner_id)
        await update_task(db, UUID(payload["id"]), change, team_id=rule.team_id, actor_id="automation")
        return
    deal_id = _links(trigger, payload)["deal_id"]
    if deal_id is None:
        raise ActionSkippedError("There is no deal or task to assign.")
    await update_deal(db, deal_id, DealUpdate(owner_user_id=owner_id), team_id=rule.team_id, actor_id="automation")


async def _change_status(db: AsyncSession, rule: AutomationRule, trigger: str, payload: dict[str, Any]) -> None:
    """Set a task's status, or move a deal to the stage with the given name."""
    from app.services.deals import update_deal_stage
    from app.services.tasks import update_task

    new_status = str(rule.action_payload_json["status"]).strip()
    if trigger.startswith("task."):
        change = TaskUpdate.model_validate({"status": new_status.lower()})
        await update_task(db, UUID(payload["id"]), change, team_id=rule.team_id, actor_id="automation")
        return
    deal_id = _links(trigger, payload)["deal_id"]
    if deal_id is None:
        raise ActionSkippedError("There is no deal or task to change.")
    stages = await db.scalars(select(DealStage).where(DealStage.team_id == rule.team_id))
    stage = next((item for item in stages if item.name.lower() == new_status.lower()), None)
    if stage is None:
        raise ActionSkippedError(f'There is no stage named "{new_status}".')
    await update_deal_stage(
        db, deal_id, DealStageUpdate(stage_id=stage.id), team_id=rule.team_id, actor_id="automation"
    )


async def _draft_email(db: AsyncSession, rule: AutomationRule, trigger: str, payload: dict[str, Any]) -> None:
    """Queue a templated email for approval. Automations never send directly."""
    from app.services.approvals import announce_approval, request_approval

    links = _links(trigger, payload)
    contact_id = links["contact_id"]
    if contact_id is None and links["deal_id"] is not None:
        contact_id = await db.scalar(select(Deal.contact_id).where(Deal.id == links["deal_id"]))
    contact = await db.get(Contact, contact_id) if contact_id else None
    if contact is None or contact.team_id != rule.team_id:
        raise ActionSkippedError("There is no contact to write to.")

    def fill(text: str) -> str:
        return text.replace("{{first_name}}", contact.first_name).replace("{{last_name}}", contact.last_name)

    settings = rule.action_payload_json
    approval, compliance = await request_approval(
        db,
        contact=contact,
        team=await db.get_one(Team, rule.team_id),
        draft=DraftContent(subject=fill(str(settings["subject"]))[:255], body=fill(str(settings["body"]))),
        source="automation",
        deal_id=links["deal_id"],
    )
    await db.commit()
    if approval is None:
        raise ActionSkippedError(compliance.block_reason or "Blocked by a compliance rule.")
    await announce_approval(approval)


_ACTIONS = {
    "create_task": _create_task,
    "create_note": _create_note,
    "create_meeting": _create_meeting,
    "notify_user": _notify_user,
    "assign_owner": _assign_owner,
    "change_status": _change_status,
    "draft_email": _draft_email,
}


async def _audit(
    db: AsyncSession,
    rule: AutomationRule,
    action: str,
    *,
    actor_type: str = "user",
    actor_id: str | None = None,
    **metadata: Any,
) -> None:
    await log_audit(
        db,
        action=action,
        entity_type="automation_rule",
        entity_id=str(rule.id),
        actor_type=actor_type,
        actor_id=actor_id,
        team_id=rule.team_id,
        metadata={"name": rule.name, "trigger": rule.trigger_type, "action": rule.action_type, **metadata},
    )
