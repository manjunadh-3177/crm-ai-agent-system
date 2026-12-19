"""Agent workflows: the only place where agents are combined.

Each event-driven workflow is a small LangGraph:

    lead_intake      score_lead -> research_lead -> write_draft -> review_draft
    deal_progress    assess_deal -> prepare_proposal -> write_draft -> review_draft
    outreach         write_draft -> review_draft

``review_draft`` runs the compliance rules and stores the draft for approval. The graph ends
there. The pause is a database row, so it survives restarts, and a person's decision continues
in ``app.services.approvals``. No node can send a message.

Every run is stored as an ``AgentRun`` with a step-by-step trace.
"""

from __future__ import annotations

import logging
import operator
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from time import perf_counter
from typing import Annotated, Any, TypedDict
from uuid import UUID

from fastapi import HTTPException
from langgraph.graph import END, START, StateGraph
from sqlalchemy import ColumnElement, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.ai.agents import COMPLIANCE, DEAL_COACH, LEAD_INTELLIGENCE, OUTREACH, PROPOSAL
from app.ai.agents.compliance import check_message
from app.ai.agents.deal_coach import AT_RISK_DAYS, assess_deal
from app.ai.agents.outreach import Intent, write_draft
from app.ai.llm import LLMError, trace
from app.core.db import lock_key
from app.events import emit_event
from app.models import Account, AgentApproval, AgentRun, Contact, Deal, DealStage, Document, Note, Team
from app.schemas.ai import DraftContent
from app.services.approvals import announce_approval, request_approval
from app.services.deals import get_deal_or_404
from app.services.lead_scoring import announce_hot_lead, apply_lead_score
from app.services.lookups import require_in_team
from app.services.notifications import create_notification
from app.services.proposals import generate_proposal
from app.services.research import get_outreach_angle, research_account, research_contact
from app.services.tasks import ensure_agent_task

logger = logging.getLogger("acufy.ai.workflows")

LEAD_INTAKE = "lead_intake"
DEAL_PROGRESS = "deal_progress"
OUTREACH_DRAFT = "outreach"
PIPELINE_REVIEW = "pipeline_review"

# Do not write to the same person again within this time unless someone asks for it.
CONTACT_COOLDOWN = timedelta(days=7)
# Bounds the AI cost of one team-wide run.
MAX_DRAFTS_PER_REVIEW = 5
MAX_RESEARCH_PER_RUN = 3

Step = dict[str, str]


class WorkflowState(TypedDict, total=False):
    """Data passed between nodes."""

    steps: Annotated[list[Step], operator.add]
    intent: Intent | None
    angle: str | None
    content: DraftContent | None
    result: str
    done: bool


@dataclass(slots=True)
class Outcome:
    """What a workflow did, for the run record and the UI."""

    result: str
    steps: list[Step]
    records_affected: int = 0


def _step(agent: str, message: str) -> Step:
    return {"time": datetime.now(UTC).isoformat(), "agent": agent, "message": message}


# --- Entry point --------------------------------------------------------------


async def run_workflow(
    db: AsyncSession,
    workflow: str,
    *,
    team_id: UUID,
    trigger: str,
    entity_id: UUID | None = None,
    actor_id: str | None = None,
    intent: Intent | None = None,
) -> dict[str, Any]:
    """Run a workflow and record it. Failures are recorded and returned, not raised."""
    run = AgentRun(
        team_id=team_id,
        graph_name=workflow,
        event_name=trigger,
        status="running",
        result="Running.",
        steps=[],
        records_affected=0,
        duration_ms=0,
    )
    db.add(run)
    await db.commit()

    run_id = run.id
    started = perf_counter()
    error: str | None = None
    try:
        with trace(workflow, team_id=team_id, metadata={"trigger": trigger, "run_id": str(run_id)}):
            outcome = await _RUNNERS[workflow](_Context(db, run, team_id, trigger, actor_id, intent), entity_id)
    except HTTPException as exc:
        # Usually the record was deleted before its workflow started.
        logger.info("Workflow %s stopped: %s", workflow, exc.detail)
        await db.rollback()
        error = str(exc.detail)
        outcome = Outcome(result=f"Stopped: {error}", steps=[])
    except Exception as exc:
        logger.exception("Workflow %s failed", workflow)
        await db.rollback()
        error = type(exc).__name__
        outcome = Outcome(result="The workflow failed. Details are in the server logs.", steps=[])

    run = await db.get_one(AgentRun, run_id, populate_existing=True, with_for_update=True)
    run.duration_ms = int((perf_counter() - started) * 1000)
    if error is not None:
        run.status = "failed"
        run.error = error
        run.result = outcome.result[:255]
    else:
        run.steps = outcome.steps
        run.records_affected = outcome.records_affected
        # A person may already have decided on the draft; their result must not be overwritten.
        if run.approval_id is None:
            run.status = "completed"
            run.result = outcome.result[:255]
    await db.commit()

    await emit_event(
        "agent_run.completed",
        {"team_id": str(team_id), "run_id": str(run.id), "workflow": workflow, "status": run.status},
    )
    return {
        "run_id": str(run.id),
        "status": run.status,
        "result": run.result,
        "approval_id": str(run.approval_id) if run.approval_id else None,
        "records_affected": run.records_affected,
    }


@dataclass(slots=True)
class _Context:
    """Everything a runner needs."""

    db: AsyncSession
    run: AgentRun
    team_id: UUID
    trigger: str
    actor_id: str | None
    intent: Intent | None


# --- Graph nodes --------------------------------------------------------------


class _Nodes:
    """Nodes for one contact, and optionally one deal."""

    def __init__(self, context: _Context, *, team: Team, contact: Contact | None, deal: Deal | None) -> None:
        self.context = context
        self.db = context.db
        self.team = team
        self.contact = contact
        self.deal = deal

    async def run(self, *names: str, intent: Intent | None = None) -> Outcome:
        """Compile the named nodes into a graph and run it. Any node can end the run early."""
        graph = StateGraph(WorkflowState)
        for name in names:
            graph.add_node(name, getattr(self, name))
        graph.add_edge(START, names[0])
        for current, following in pairwise(names):
            graph.add_conditional_edges(current, _next_or_end(following), {following: following, END: END})
        graph.add_edge(names[-1], END)

        state = await graph.compile().ainvoke({"steps": [], "intent": intent, "done": False})
        return Outcome(result=state["result"], steps=state["steps"], records_affected=1)

    async def score_lead(self, _state: WorkflowState) -> dict[str, Any]:
        """Score the contact, and raise one task when the lead becomes hot."""
        contact = self._contact
        is_new_hot_lead = await apply_lead_score(self.db, contact, actor_id=self.context.actor_id)
        await self.db.commit()
        if is_new_hot_lead:
            await announce_hot_lead(contact)
        message = f"Scored {contact.full_name} {contact.lead_score}/100 ({contact.lead_tier})."
        return {"steps": [_step(LEAD_INTELLIGENCE, message)], "result": message}

    async def research_lead(self, _state: WorkflowState) -> dict[str, Any]:
        """Add research. The workflow continues without it when AI is unavailable."""
        try:
            insights = await research_contact(
                self.db, self._contact.id, team_id=self.team.id, actor_id=self.context.actor_id
            )
        except LLMError as exc:
            return {"steps": [_step(LEAD_INTELLIGENCE, f"Skipped research. {exc}")]}
        return {
            "angle": insights.outreach_angle,
            "steps": [_step(LEAD_INTELLIGENCE, f"Added research insights ({insights.confidence_score}% confidence).")],
        }

    async def assess_deal(self, _state: WorkflowState) -> dict[str, Any]:
        """Update deal health, raise the next best action, and decide whether to write to the customer."""
        deal = self._deal
        message = await _assess(self.db, deal)
        await self.db.commit()
        intent = self._choose_intent(deal)
        return {
            "intent": intent,
            "steps": [_step(DEAL_COACH, message)],
            "result": message,
            "done": intent is None,
        }

    async def prepare_proposal(self, state: WorkflowState) -> dict[str, Any]:
        """Create a proposal document when the deal reaches the Proposal stage and has none."""
        if state.get("intent") != "proposal":
            return {"done": False}
        deal = self._deal
        if await _has_proposal(self.db, deal):
            return {"steps": [_step(PROPOSAL, "Kept the existing proposal.")]}
        document = await generate_proposal(
            self.db, deal_id=deal.id, team_id=self.team.id, actor_id=self.context.actor_id
        )
        return {"steps": [_step(PROPOSAL, f'Created "{document.title}".')]}

    async def write_draft(self, state: WorkflowState) -> dict[str, Any]:
        """Write the message, unless it could not be sent or would be one message too many."""
        contact = self.contact
        if contact is None:
            return self._stop(OUTREACH, "No message: the deal has no contact.")
        if not contact.consent_email:
            return self._stop(OUTREACH, f"No message: {contact.full_name} has not agreed to receive email.")
        if reason := await self._reason_to_wait():
            return self._stop(OUTREACH, reason)

        intent = state.get("intent") or "intro"
        account = await self.db.get(Account, contact.account_id) if contact.account_id else None
        angle = state.get("angle") or await get_outreach_angle(
            self.db, team_id=self.team.id, contact_id=contact.id
        )
        # Release the connection while waiting for the model.
        await self.db.commit()
        content, written_by_ai = await write_draft(
            intent=intent,
            contact=contact,
            team=self.team,
            deal=self.deal,
            account=self.deal.account if self.deal and self.deal.account else account,
            angle=angle,
        )
        how = "Wrote" if written_by_ai else "Used the template for"
        return {
            "content": content,
            "intent": intent,
            "steps": [_step(OUTREACH, f'{how} the {intent.replace("_", " ")} email "{content.subject}".')],
        }

    async def review_draft(self, state: WorkflowState) -> dict[str, Any]:
        """Check compliance and hand the draft to a person."""
        await lock_key(self.db, "outreach", self.team.id, self._contact.id)
        if reason := await self._reason_to_wait():
            await self.db.commit()
            return self._stop(OUTREACH, reason)
        content = state["content"]
        assert content is not None
        approval, compliance = await request_approval(
            self.db,
            contact=self._contact,
            team=self.team,
            draft=content,
            source=state.get("intent") or "manual",
            deal_id=self.deal.id if self.deal else None,
            actor_id=self.context.actor_id,
        )
        if approval is None:
            await self.db.commit()
            return self._stop(COMPLIANCE, f"Blocked the draft. {compliance.block_reason}")

        result = f"Waiting for approval: {content.subject}"
        self.context.run.approval_id = approval.id
        self.context.run.status = "awaiting_approval"
        self.context.run.result = result[:255]
        await self.db.commit()
        await announce_approval(approval)
        checked = " ".join(["Passed all blocking rules.", *compliance.warnings])
        steps = [_step(COMPLIANCE, checked), _step(OUTREACH, "Sent the draft for approval.")]
        return {"steps": steps, "result": result}

    # Helpers

    @property
    def _contact(self) -> Contact:
        assert self.contact is not None
        return self.contact

    @property
    def _deal(self) -> Deal:
        assert self.deal is not None
        return self.deal

    @staticmethod
    def _stop(agent: str, message: str) -> dict[str, Any]:
        return {"steps": [_step(agent, message)], "result": message, "done": True}

    def _choose_intent(self, deal: Deal) -> Intent | None:
        if self.context.trigger == "deal.stage_changed":
            stage_intents: dict[str, Intent] = {"proposal": "proposal", "negotiation": "follow_up"}
            return stage_intents.get(deal.stage.name.lower())
        if self.context.trigger == "deal.created":
            return None
        return "nurture" if _is_idle(deal) else None

    async def _reason_to_wait(self) -> str | None:
        """Explain why this contact should not get another draft now."""
        if self.context.run.graph_name == OUTREACH_DRAFT:
            return None  # A person asked for this draft.
        contact = self._contact
        same_deal = AgentApproval.deal_id == self.deal.id if self.deal else AgentApproval.deal_id.is_(None)
        conditions: list[ColumnElement[bool]] = [(AgentApproval.status == "pending") & same_deal]
        if self.context.trigger != "deal.stage_changed":
            conditions.append(AgentApproval.created_at > datetime.now(UTC) - CONTACT_COOLDOWN)
        existing = await self.db.scalar(
            select(AgentApproval.id)
            .where(AgentApproval.team_id == self.team.id, AgentApproval.contact_id == contact.id, or_(*conditions))
            .limit(1)
        )
        return f"No message: {contact.full_name} already has a recent or pending draft." if existing else None


def _next_or_end(following: str) -> Callable[[WorkflowState], str]:
    def route(state: WorkflowState) -> str:
        return END if state.get("done") else following

    return route


# --- Event-driven workflows ---------------------------------------------------


async def _run_lead_intake(context: _Context, entity_id: UUID | None) -> Outcome:
    contact = await require_in_team(context.db, Contact, _required(entity_id), team_id=context.team_id)
    context.run.contact_id = contact.id
    nodes = _Nodes(context, team=await _team(context), contact=contact, deal=None)
    return await nodes.run("score_lead", "research_lead", "write_draft", "review_draft", intent="intro")


async def _run_deal_progress(context: _Context, entity_id: UUID | None) -> Outcome:
    deal = await get_deal_or_404(context.db, _required(entity_id), team_id=context.team_id)
    context.run.deal_id = deal.id
    context.run.contact_id = deal.contact_id
    if deal.stage.is_closed:
        message = f"Nothing to do: the deal is closed ({deal.stage.name})."
        return Outcome(message, [_step(DEAL_COACH, message)])
    nodes = _Nodes(context, team=await _team(context), contact=deal.contact, deal=deal)
    return await nodes.run("assess_deal", "prepare_proposal", "write_draft", "review_draft")


async def _run_outreach(context: _Context, entity_id: UUID | None) -> Outcome:
    """Draft an email on request. The entity is a deal when one exists with this id, else a contact."""
    record_id = _required(entity_id)
    deal = None
    if await context.db.scalar(select(Deal.id).where(Deal.id == record_id, Deal.team_id == context.team_id)):
        deal = await get_deal_or_404(context.db, record_id, team_id=context.team_id)
        contact = deal.contact
    else:
        contact = await require_in_team(context.db, Contact, record_id, team_id=context.team_id)
    context.run.deal_id = deal.id if deal else None
    context.run.contact_id = contact.id if contact else None
    nodes = _Nodes(context, team=await _team(context), contact=contact, deal=deal)
    intent = context.intent or ("follow_up" if deal else "intro")
    return await nodes.run("write_draft", "review_draft", intent=intent)


# --- Team-wide runs -----------------------------------------------------------


async def _run_pipeline_review(context: _Context, _entity_id: UUID | None) -> Outcome:
    """Assess every open deal, then draft follow-ups for the quiet ones."""
    coaching = await _run_deal_coach(context, None)
    outreach = await _run_outreach_sweep(context, None)
    return Outcome(
        f"{coaching.result} {outreach.result}",
        [*coaching.steps, *outreach.steps],
        coaching.records_affected,
    )


async def _run_deal_coach(context: _Context, _entity_id: UUID | None) -> Outcome:
    deals = await _open_deals(context)
    for deal in deals:
        await _assess(context.db, deal)
    await context.db.commit()
    attention = [deal for deal in deals if deal.deal_health != "healthy"]
    steps = [_step(DEAL_COACH, f"{deal.name}: {deal.deal_reason}") for deal in attention[:10]]
    result = f"Reviewed {len(deals)} open deals; {len(attention)} need attention."
    return Outcome(result, [*steps, _step(DEAL_COACH, result)], len(deals))


async def _run_outreach_sweep(context: _Context, _entity_id: UUID | None) -> Outcome:
    idle = [deal for deal in await _open_deals(context) if _is_idle(deal) and deal.contact_id]
    idle.sort(key=lambda deal: deal.amount or 0, reverse=True)
    drafted = 0
    steps: list[Step] = []
    for deal_id, name in [(deal.id, deal.name) for deal in idle]:
        if drafted == MAX_DRAFTS_PER_REVIEW:
            steps.append(_step(OUTREACH, "Reached the limit of drafts for one run."))
            break
        # Each deal gets its own run, so its trace and approval stay together.
        child = await run_workflow(
            context.db,
            DEAL_PROGRESS,
            team_id=context.team_id,
            trigger=context.trigger,
            entity_id=deal_id,
            actor_id=context.actor_id,
        )
        drafted += child["approval_id"] is not None
        steps.append(_step(OUTREACH, f"{name}: {child['result']}"))
    result = f"Drafted {drafted} follow-ups for {len(idle)} quiet deals."
    return Outcome(result, [*steps, _step(OUTREACH, result)], drafted)


async def _run_lead_intelligence(context: _Context, _entity_id: UUID | None) -> Outcome:
    contacts = list(
        await context.db.scalars(
            select(Contact).where(Contact.team_id == context.team_id).order_by(Contact.created_at.desc())
        )
    )
    tiers = {"Hot": 0, "Warm": 0, "Cold": 0}
    new_hot_leads = [
        contact for contact in contacts if await apply_lead_score(context.db, contact, actor_id=context.actor_id)
    ]
    for contact in contacts:
        tiers[contact.lead_tier or "Cold"] += 1
    await context.db.commit()
    for contact in new_hot_leads:
        await announce_hot_lead(contact)
    result = f"Scored {len(contacts)} leads: {tiers['Hot']} hot, {tiers['Warm']} warm, {tiers['Cold']} cold."
    steps = [_step(LEAD_INTELLIGENCE, result)]

    for model, research, label in (
        (Contact, research_contact, "contact"),
        (Account, research_account, "account"),
    ):
        researched = select(Note.entity_id).where(
            Note.team_id == context.team_id,
            Note.entity_type == label,
            Note.created_by_user_id == LEAD_INTELLIGENCE,
        )
        ids = list(
            await context.db.scalars(
                select(model.id)
                .where(model.team_id == context.team_id, model.id.not_in(researched))
                .order_by(model.created_at.desc())
                .limit(MAX_RESEARCH_PER_RUN)
            )
        )
        try:
            for record_id in ids:
                await research(context.db, record_id, team_id=context.team_id, actor_id=context.actor_id)
        except LLMError as exc:
            steps.append(_step(LEAD_INTELLIGENCE, f"Skipped research. {exc}"))
            break
        if ids:
            steps.append(_step(LEAD_INTELLIGENCE, f"Researched {len(ids)} {label}{'s' if len(ids) > 1 else ''}."))
    return Outcome(result, steps, len(contacts))


async def _run_proposal(context: _Context, _entity_id: UUID | None) -> Outcome:
    deals = [deal for deal in await _open_deals(context) if deal.stage.name.lower() == "proposal"]
    titles: list[str] = []
    for deal in deals:
        if len(titles) < MAX_RESEARCH_PER_RUN and not await _has_proposal(context.db, deal):
            document = await generate_proposal(
                context.db, deal_id=deal.id, team_id=context.team_id, actor_id=context.actor_id
            )
            titles.append(document.title)
    result = f"Created {len(titles)} proposals for {len(deals)} deals in the Proposal stage."
    steps = [_step(PROPOSAL, f'Created "{title}".') for title in titles]
    return Outcome(result, [*steps, _step(PROPOSAL, result)], len(titles))


async def _run_compliance(context: _Context, _entity_id: UUID | None) -> Outcome:
    team = await _team(context)
    approvals = list(
        await context.db.scalars(
            select(AgentApproval)
            .options(selectinload(AgentApproval.contact), selectinload(AgentApproval.draft))
            .where(AgentApproval.team_id == context.team_id, AgentApproval.status == "pending")
            .order_by(AgentApproval.created_at.desc())
        )
    )
    steps: list[Step] = []
    blocked = 0
    for approval in approvals:
        check = check_message(
            contact=approval.contact,
            team=team,
            subject=approval.draft.subject,
            body=approval.draft.body,
            stage="send",
        )
        if not check.passed:
            blocked += 1
            steps.append(_step(COMPLIANCE, f"{approval.contact.full_name}: {check.block_reason}"))
    result = f"Checked {len(approvals)} pending drafts; {blocked} cannot be sent yet."
    return Outcome(result, [*steps[:20], _step(COMPLIANCE, result)], len(approvals))


# --- Shared steps -------------------------------------------------------------


async def _assess(db: AsyncSession, deal: Deal) -> str:
    """Update a deal's health and raise its next best action once. The caller commits."""
    assessment = assess_deal(deal)
    deal.deal_health = assessment.health
    deal.deal_reason = assessment.reason
    action = assessment.next_action
    if action is None:
        return f"{deal.name} is {assessment.health.replace('_', ' ')}. {assessment.reason}"

    task = await ensure_agent_task(
        db,
        team_id=deal.team_id,
        agent_key=f"{action.key}:{deal.id}",
        title=action.title,
        description=action.reason,
        priority=action.priority,
        contact_id=deal.contact_id,
        deal_id=deal.id,
        account_id=deal.account_id,
        assigned_user_id=deal.owner_user_id,
    )
    if task is not None:
        await create_notification(
            db,
            team_id=deal.team_id,
            user_id=str(deal.owner_user_id) if deal.owner_user_id else None,
            type=f"deal.{action.key}",
            title=action.title[:255],
            message=action.reason,
            entity_type="deal",
            entity_id=str(deal.id),
        )
    return f"{assessment.reason} Next: {action.title}."


def _is_idle(deal: Deal) -> bool:
    return deal.last_activity_at < datetime.now(UTC) - timedelta(days=AT_RISK_DAYS)


async def _has_proposal(db: AsyncSession, deal: Deal) -> bool:
    query = select(func.count()).where(Document.deal_id == deal.id, Document.document_type == "proposal")
    return bool(await db.scalar(query))


async def _open_deals(context: _Context) -> list[Deal]:
    result = await context.db.scalars(
        select(Deal)
        .join(DealStage, Deal.stage_id == DealStage.id)
        .options(selectinload(Deal.stage))
        .where(Deal.team_id == context.team_id, DealStage.is_closed.is_(False))
        .order_by(Deal.created_at)
    )
    return list(result)


async def _team(context: _Context) -> Team:
    return await context.db.get_one(Team, context.team_id)


def _required(entity_id: UUID | None) -> UUID:
    if entity_id is None:
        raise ValueError("This workflow needs a record id.")
    return entity_id


_RUNNERS: dict[str, Callable[[_Context, UUID | None], Awaitable[Outcome]]] = {
    LEAD_INTAKE: _run_lead_intake,
    DEAL_PROGRESS: _run_deal_progress,
    OUTREACH_DRAFT: _run_outreach,
    PIPELINE_REVIEW: _run_pipeline_review,
    LEAD_INTELLIGENCE: _run_lead_intelligence,
    OUTREACH: _run_outreach_sweep,
    DEAL_COACH: _run_deal_coach,
    PROPOSAL: _run_proposal,
    COMPLIANCE: _run_compliance,
}
