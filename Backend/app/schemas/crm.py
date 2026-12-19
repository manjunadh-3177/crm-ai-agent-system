"""Schemas for CRM APIs."""

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Annotated, Any, ClassVar, Literal, Self
from uuid import UUID
from zoneinfo import available_timezones

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    StringConstraints,
    model_validator,
)

from app.models.user import UserRole
from app.services.phone import normalize_phone


class ORMBaseSchema(BaseModel):
    """Base schema configured for SQLAlchemy ORM objects."""

    model_config = ConfigDict(from_attributes=True)


class PatchSchema(BaseModel):
    """Base for PATCH bodies: omitted means unchanged, and null only clears optional columns."""

    not_null: ClassVar[frozenset[str]] = frozenset()

    @model_validator(mode="after")
    def reject_null_for_required_columns(self) -> Self:
        nulls = [name for name in sorted(self.not_null & self.model_fields_set) if getattr(self, name) is None]
        if nulls:
            raise ValueError(f"These fields cannot be empty: {', '.join(nulls)}.")
        return self


def _check_timezone(value: str) -> str:
    if value not in available_timezones():
        raise ValueError("Unknown timezone. Use a name such as Europe/London.")
    return value


def _check_clock(value: str) -> str:
    try:
        return datetime.strptime(value.strip(), "%H:%M").strftime("%H:%M")
    except ValueError:
        raise ValueError("Use 24-hour time such as 09:00.") from None


Trimmed = StringConstraints(strip_whitespace=True, min_length=1)
Timezone = Annotated[str, AfterValidator(_check_timezone)]
ClockTime = Annotated[str, AfterValidator(_check_clock)]
# PostgreSQL accepts dates that Python cannot read back, which would break every list they appear in.
Moment = Annotated[AwareDatetime, Field(ge=datetime(2000, 1, 1, tzinfo=UTC), lt=datetime(2100, 1, 1, tzinfo=UTC))]
CalendarDate = Annotated[date, Field(ge=date(2000, 1, 1), lt=date(2100, 1, 1))]
PhoneNumber = Annotated[str, AfterValidator(normalize_phone)]
Currency = Annotated[str, StringConstraints(strip_whitespace=True, to_upper=True, pattern=r"^[A-Za-z]{3}$")]
Money = Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=2)]
StakeholderRole = Literal["decision_maker", "champion", "influencer", "blocker", "end_user"]
MeetingType = Literal["call", "demo", "followup", "internal"]
TaskPriority = Literal["low", "med", "high"]
TaskStatus = Literal["open", "done", "cancelled"]


class TeamRead(ORMBaseSchema):
    id: UUID
    name: str
    timezone: str
    postal_address: str | None
    email_signature: str | None
    created_at: datetime
    updated_at: datetime


class TeamUpdate(PatchSchema):
    not_null = frozenset({"name", "timezone"})

    name: Annotated[str, Trimmed] | None = Field(default=None, max_length=255)
    timezone: Timezone | None = None
    postal_address: str | None = Field(default=None, max_length=500)
    email_signature: str | None = Field(default=None, max_length=1000)


class EmailMessageRead(ORMBaseSchema):
    id: UUID
    team_id: UUID
    contact_id: UUID | None
    deal_id: UUID | None
    approval_id: UUID | None
    direction: str
    recipient_email: str
    subject: str
    body: str
    provider_message_id: str | None
    status: str
    error_detail: str | None
    created_at: datetime


class SMSMessageRead(ORMBaseSchema):
    id: UUID
    team_id: UUID
    contact_id: UUID | None
    direction: str
    thread_id: str
    from_number: str
    to_number: str
    body: str
    status: str
    provider_sid: str | None
    error_detail: str | None
    sent_at: datetime | None
    received_at: datetime | None
    is_read: bool
    read_at: datetime | None
    agent_suggestion: str | None
    created_at: datetime
    contact: "ContactRead | None" = None


class ContactRead(ORMBaseSchema):
    id: UUID
    team_id: UUID
    first_name: str
    last_name: str
    email: str
    phone: str | None
    consent_sms: bool
    consent_email: bool
    job_title: str | None
    description: str | None
    account_id: UUID | None
    lead_score: int
    lead_tier: str | None
    lead_reason: str | None
    preferred_timezone: str | None
    working_days: str | None
    working_hours_start: str | None
    working_hours_end: str | None
    preferred_meeting_windows: str | None
    blocked_days: str | None
    created_at: datetime
    updated_at: datetime


class ContactCreate(BaseModel):
    first_name: Annotated[str, Trimmed] = Field(max_length=100)
    last_name: Annotated[str, Trimmed] = Field(max_length=100)
    email: EmailStr
    phone: PhoneNumber | None = None
    consent_sms: bool = False
    consent_email: bool = False
    job_title: str | None = Field(default=None, max_length=100)
    description: str | None = Field(default=None, max_length=1000)
    account_id: UUID | None = None
    preferred_timezone: Timezone | None = None
    working_days: str | None = Field(default="Mon-Fri", max_length=100)
    working_hours_start: ClockTime | None = "09:00"
    working_hours_end: ClockTime | None = "17:00"
    preferred_meeting_windows: str | None = Field(default=None, max_length=255)
    blocked_days: str | None = Field(default=None, max_length=255)


class ContactUpdate(PatchSchema):
    not_null = frozenset({"first_name", "last_name", "email", "consent_sms", "consent_email"})

    first_name: Annotated[str, Trimmed] | None = Field(default=None, max_length=100)
    last_name: Annotated[str, Trimmed] | None = Field(default=None, max_length=100)
    email: EmailStr | None = None
    phone: PhoneNumber | None = None
    consent_sms: bool | None = None
    consent_email: bool | None = None
    job_title: str | None = Field(default=None, max_length=100)
    description: str | None = Field(default=None, max_length=1000)
    account_id: UUID | None = None
    preferred_timezone: Timezone | None = None
    working_days: str | None = Field(default=None, max_length=100)
    working_hours_start: ClockTime | None = None
    working_hours_end: ClockTime | None = None
    preferred_meeting_windows: str | None = Field(default=None, max_length=255)
    blocked_days: str | None = Field(default=None, max_length=255)


class AccountRead(ORMBaseSchema):
    id: UUID
    team_id: UUID
    name: str
    domain: str | None
    industry: str | None
    created_at: datetime
    updated_at: datetime


class AccountDetailContactRead(BaseModel):
    id: UUID
    first_name: str
    last_name: str
    email: str
    phone: str | None


class AccountDetailOpenDealRead(BaseModel):
    id: UUID
    name: str
    amount: Decimal | None
    stage: str
    probability: int | None
    expected_close_date: date | None


class AccountDetailClosedDealRead(BaseModel):
    id: UUID
    name: str
    amount: Decimal | None
    stage: str
    closed_at: datetime | None


class AccountDetailStakeholderRead(BaseModel):
    deal_name: str
    contact_name: str
    role: str


class AccountActivitySummaryRead(BaseModel):
    total_contacts: int
    total_open_deals: int
    pipeline_value: Decimal
    won_value: Decimal
    last_activity_at: datetime | None


class AccountDetailRead(BaseModel):
    id: UUID
    name: str
    website: str | None
    industry: str | None
    created_at: datetime
    contacts: list[AccountDetailContactRead]
    open_deals: list[AccountDetailOpenDealRead]
    closed_deals: list[AccountDetailClosedDealRead]
    stakeholders: list[AccountDetailStakeholderRead]
    activity_summary: AccountActivitySummaryRead


class ProductRead(ORMBaseSchema):
    id: UUID
    team_id: UUID
    name: str
    sku: str
    description: str | None
    price: Decimal
    currency: str
    custom_fields: dict[str, Any]
    created_at: datetime
    updated_at: datetime


class ProductCreate(BaseModel):
    name: Annotated[str, Trimmed] = Field(max_length=255)
    sku: Annotated[str, Trimmed] = Field(max_length=100)
    description: str | None = Field(default=None, max_length=2000)
    price: Money
    currency: Currency = "USD"
    custom_fields: dict[str, Any] = Field(default_factory=dict)


class ProductUpdate(PatchSchema):
    not_null = frozenset({"name", "sku", "price", "currency", "custom_fields"})

    name: Annotated[str, Trimmed] | None = Field(default=None, max_length=255)
    sku: Annotated[str, Trimmed] | None = Field(default=None, max_length=100)
    description: str | None = Field(default=None, max_length=2000)
    price: Money | None = None
    currency: Currency | None = None
    custom_fields: dict[str, Any] | None = None


class AccountCreate(BaseModel):
    name: Annotated[str, Trimmed] = Field(max_length=255)
    domain: str | None = Field(default=None, max_length=255)
    industry: str | None = Field(default=None, max_length=255)


class AccountUpdate(PatchSchema):
    not_null = frozenset({"name"})

    name: Annotated[str, Trimmed] | None = Field(default=None, max_length=255)
    domain: str | None = Field(default=None, max_length=255)
    industry: str | None = Field(default=None, max_length=255)


class DealStageRead(ORMBaseSchema):
    id: UUID
    team_id: UUID
    name: str
    position: int
    is_closed: bool
    created_at: datetime
    updated_at: datetime


class UserRead(ORMBaseSchema):
    id: UUID
    email: str
    full_name: str
    role: UserRole


class UserCreate(BaseModel):
    email: EmailStr = Field(max_length=320)
    full_name: Annotated[str, Trimmed] = Field(max_length=255)
    role: UserRole = UserRole.REP


class UserRoleUpdate(BaseModel):
    role: UserRole


class DealCreate(BaseModel):
    name: Annotated[str, Trimmed] = Field(max_length=255)
    amount: Money | None = None
    currency: Currency = "USD"
    probability: int | None = Field(default=None, ge=0, le=100)
    expected_close_date: CalendarDate | None = None
    owner_user_id: UUID | None = None
    stage_id: UUID
    contact_id: UUID | None = None
    account_id: UUID | None = None

    @model_validator(mode="after")
    def validate_shape(self) -> Self:
        if self.contact_id is None and self.account_id is None:
            raise ValueError("Link the deal to a contact, an account, or both.")
        return self


class DealUpdate(PatchSchema):
    not_null = frozenset({"name", "currency", "stage_id"})

    name: Annotated[str, Trimmed] | None = Field(default=None, max_length=255)
    amount: Money | None = None
    currency: Currency | None = None
    probability: int | None = Field(default=None, ge=0, le=100)
    expected_close_date: CalendarDate | None = None
    owner_user_id: UUID | None = None
    stage_id: UUID | None = None
    contact_id: UUID | None = None
    account_id: UUID | None = None


class DealRefRead(ORMBaseSchema):
    """A deal as shown on a related record."""

    id: UUID
    name: str
    amount: Decimal | None
    currency: str
    stage_id: UUID


class DealStageUpdate(BaseModel):
    stage_id: UUID


class DealSummaryRead(ORMBaseSchema):
    id: UUID
    team_id: UUID
    name: str
    amount: Decimal | None
    currency: str
    probability: int | None
    expected_close_date: date | None
    owner_user_id: UUID | None
    stage_id: UUID
    contact_id: UUID | None
    account_id: UUID | None
    deal_health: str
    deal_reason: str | None
    last_activity_at: datetime
    closed_at: datetime | None
    created_at: datetime
    updated_at: datetime
    stage: DealStageRead
    owner: UserRead | None
    contact: ContactRead | None = None
    account: AccountRead | None = None
    line_items: list["DealLineItemRead"] = Field(default_factory=list)
    stakeholders: list["DealContactRoleRead"] = Field(default_factory=list)


class DealLineItemRead(ORMBaseSchema):
    id: UUID
    team_id: UUID
    deal_id: UUID
    product_id: UUID
    quantity: Decimal
    unit_price: Decimal
    subtotal: Decimal
    currency: str
    created_at: datetime
    updated_at: datetime
    product: ProductRead


class DealLineItemCreate(BaseModel):
    product_id: UUID
    quantity: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    unit_price: Money | None = None


class DealLineItemUpdate(PatchSchema):
    not_null = frozenset({"quantity", "unit_price"})

    quantity: Decimal | None = Field(default=None, gt=0, max_digits=12, decimal_places=2)
    unit_price: Money | None = None


class DealContactRoleRead(ORMBaseSchema):
    id: UUID
    team_id: UUID
    deal_id: UUID
    contact_id: UUID
    role: str
    created_at: datetime
    updated_at: datetime
    contact: ContactRead


class DealContactRoleCreate(BaseModel):
    contact_id: UUID
    role: StakeholderRole


class DealContactRoleUpdate(BaseModel):
    role: StakeholderRole


class MeetingRead(ORMBaseSchema):
    id: UUID
    team_id: UUID
    title: str
    description: str | None
    starts_at: datetime
    ends_at: datetime
    timezone: str
    status: str
    location: str | None
    meeting_type: str
    reminder_minutes: int | None
    contact_id: UUID | None
    deal_id: UUID | None
    account_id: UUID | None
    created_at: datetime
    updated_at: datetime
    contact: ContactRead | None = None
    deal: DealRefRead | None = None
    account: AccountRead | None = None


class MeetingCreate(BaseModel):
    title: Annotated[str, Trimmed] = Field(max_length=255)
    description: str | None = Field(default=None, max_length=2000)
    starts_at: Moment
    ends_at: Moment
    timezone: Timezone = "UTC"
    location: str | None = Field(default=None, max_length=500)
    meeting_type: MeetingType = "internal"
    reminder_minutes: int | None = Field(default=None, ge=0, le=10080)
    contact_id: UUID | None = None
    deal_id: UUID | None = None
    account_id: UUID | None = None


class MeetingUpdate(PatchSchema):
    not_null = frozenset({"title", "starts_at", "ends_at", "timezone", "meeting_type"})

    title: Annotated[str, Trimmed] | None = Field(default=None, max_length=255)
    description: str | None = Field(default=None, max_length=2000)
    starts_at: Moment | None = None
    ends_at: Moment | None = None
    timezone: Timezone | None = None
    location: str | None = Field(default=None, max_length=500)
    meeting_type: MeetingType | None = None
    reminder_minutes: int | None = Field(default=None, ge=0, le=10080)
    contact_id: UUID | None = None
    deal_id: UUID | None = None
    account_id: UUID | None = None


class SMSMessageSend(BaseModel):
    to_number: PhoneNumber
    body: Annotated[str, Trimmed] = Field(max_length=1600)
    contact_id: UUID | None = None


class SMSAssignContactRequest(BaseModel):
    contact_id: UUID


class SMSCreateTaskRequest(BaseModel):
    title: str | None = Field(default=None, max_length=255)


class TaskRead(ORMBaseSchema):
    id: UUID
    team_id: UUID
    title: str
    description: str | None
    due_at: datetime | None
    priority: str
    status: str
    contact_id: UUID | None
    deal_id: UUID | None
    account_id: UUID | None
    assigned_user_id: str | None
    created_at: datetime
    updated_at: datetime
    contact: ContactRead | None = None
    deal: DealRefRead | None = None
    account: AccountRead | None = None


class TaskCreate(BaseModel):
    title: Annotated[str, Trimmed] = Field(max_length=255)
    description: str | None = Field(default=None, max_length=2000)
    due_at: Moment | None = None
    priority: TaskPriority = "med"
    status: TaskStatus = "open"
    contact_id: UUID | None = None
    deal_id: UUID | None = None
    account_id: UUID | None = None
    assigned_user_id: UUID | None = None


class TaskUpdate(PatchSchema):
    not_null = frozenset({"title", "priority", "status"})

    title: Annotated[str, Trimmed] | None = Field(default=None, max_length=255)
    description: str | None = Field(default=None, max_length=2000)
    due_at: Moment | None = None
    priority: TaskPriority | None = None
    status: TaskStatus | None = None
    contact_id: UUID | None = None
    deal_id: UUID | None = None
    account_id: UUID | None = None
    assigned_user_id: UUID | None = None


class DocumentRead(ORMBaseSchema):
    id: UUID
    team_id: UUID
    deal_id: UUID | None
    contact_id: UUID | None
    account_id: UUID | None
    title: str
    document_type: str
    content: str
    content_format: str
    status: str
    created_at: datetime
    updated_at: datetime


class BulkDeleteRequest(BaseModel):
    ids: list[UUID] = Field(min_length=1, max_length=500)


class BulkDealStageUpdateRequest(BaseModel):
    ids: list[UUID] = Field(min_length=1, max_length=500)
    stage_id: UUID


class BulkOperationResponse(BaseModel):
    processed: int
    skipped: int


class ImportRowError(BaseModel):
    row_number: int
    message: str
    row: dict[str, str]


class ImportResultResponse(BaseModel):
    entity: str
    created: int
    skipped: int
    failed: int
    errors: list[ImportRowError]
    # Set when the file is large enough to be imported in the background.
    queued: bool = False


class ImportPreviewResponse(BaseModel):
    headers: list[str]
    rows: list[dict[str, str]]
    row_count: int
    suggested_map: dict[str, str]


class DealTimelineItem(BaseModel):
    id: UUID
    type: str
    time: datetime
    description: str


class ReportsSummaryRead(BaseModel):
    new_contacts: int
    open_deals: int
    won_deals: int
    lost_deals: int
    tasks_pending: int
    meetings_upcoming: int
    pipeline_value: Decimal


class ReportsPipelineStageRead(BaseModel):
    stage: str
    count: int
    total_value: Decimal


class ReportsPipelineRead(BaseModel):
    stages: list[ReportsPipelineStageRead]


class ReportsPerformanceRead(BaseModel):
    period: str
    closed_deals: int
    won_revenue: Decimal
    meetings_completed: int
    tasks_completed: int


DealSummaryRead.model_rebuild()
SMSMessageRead.model_rebuild()


class NoteCreate(BaseModel):
    body: Annotated[str, Trimmed] = Field(max_length=5000)
    entity_type: Literal["contact", "account", "deal"]
    entity_id: UUID


class NoteUpdate(BaseModel):
    body: Annotated[str, Trimmed] = Field(max_length=5000)


class NoteOut(ORMBaseSchema):
    id: UUID
    team_id: UUID
    body: str
    entity_type: str
    entity_id: UUID
    created_by_user_id: str | None
    created_at: datetime
    updated_at: datetime


class ActivityFeedItem(BaseModel):
    id: UUID
    type: str
    time: datetime
    title: str
    description: str
    actor_id: str | None = None
    entity_type: str | None = None
    entity_id: str | None = None
    metadata_json: dict[str, Any] | None = None


AutomationTrigger = Literal[
    "contact.created",
    "lead.qualified_hot",
    "deal.created",
    "deal.stage_changed",
    "meeting.completed",
    "task.completed",
    "task.overdue",
    "approval.approved",
]
AutomationAction = Literal[
    "create_task",
    "create_note",
    "create_meeting",
    "notify_user",
    "assign_owner",
    "change_status",
    "draft_email",
]


class AutomationCondition(BaseModel):
    type: Literal[
        "always",
        "stage_equals",
        "deal_value_gt",
        "priority_equals",
        "lead_tier_equals",
        "deal_health_equals",
    ] = "always"
    value: str | float | None = None


class AutomationRuleCreate(BaseModel):
    name: Annotated[str, Trimmed] = Field(max_length=255)
    description: str | None = Field(default=None, max_length=500)
    trigger_type: AutomationTrigger
    conditions_json: AutomationCondition = Field(default_factory=AutomationCondition)
    action_type: AutomationAction
    action_payload_json: dict[str, Any] = Field(default_factory=dict)
    is_enabled: bool = True


class AutomationRuleUpdate(PatchSchema):
    not_null = frozenset(
        {"name", "trigger_type", "conditions_json", "action_type", "action_payload_json", "is_enabled"}
    )

    name: Annotated[str, Trimmed] | None = Field(default=None, max_length=255)
    description: str | None = Field(default=None, max_length=500)
    trigger_type: AutomationTrigger | None = None
    conditions_json: AutomationCondition | None = None
    action_type: AutomationAction | None = None
    action_payload_json: dict[str, Any] | None = None
    is_enabled: bool | None = None


class AutomationRuleOut(ORMBaseSchema):
    id: UUID
    team_id: UUID
    name: str
    description: str | None
    trigger_type: str
    conditions_json: dict[str, Any]
    action_type: str
    action_payload_json: dict[str, Any]
    is_enabled: bool
    run_count: int
    last_run_at: datetime | None
    created_at: datetime
    updated_at: datetime


class NotificationRead(ORMBaseSchema):
    id: UUID
    team_id: UUID
    user_id: str | None
    type: str
    title: str
    message: str
    entity_type: str | None
    entity_id: str | None
    is_read: bool
    created_at: datetime
