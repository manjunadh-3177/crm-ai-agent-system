"""Initial schema, tenant role and row-level security.

Revision ID: 0001
Revises:
Create Date: 2026-12-18
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Tables with a team_id column, in an order that satisfies their foreign keys.
TENANT_TABLES = (
    "users",
    "deal_stages",
    "accounts",
    "products",
    "contacts",
    "deals",
    "deal_contact_roles",
    "deal_line_items",
    "email_drafts",
    "agent_approvals",
    "agent_runs",
    "documents",
    "email_messages",
    "sms_messages",
    "meetings",
    "tasks",
    "notes",
    "notifications",
    "automation_rules",
    "consent_records",
    "compliance_checks",
    "audit_logs",
)
# Evidence: the application can add rows but never change or remove them.
APPEND_ONLY_TABLES = ("consent_records", "compliance_checks", "audit_logs")


def _id() -> sa.Column:
    return sa.Column("id", sa.Uuid(), primary_key=True)


def _team() -> sa.Column:
    return sa.Column("team_id", sa.Uuid(), sa.ForeignKey("teams.id", ondelete="CASCADE"), nullable=False)


def _ref(name: str, table: str, *, ondelete: str = "SET NULL", nullable: bool = True) -> sa.Column:
    return sa.Column(name, sa.Uuid(), sa.ForeignKey(f"{table}.id", ondelete=ondelete), nullable=nullable)


def _time(name: str, *, nullable: bool = True, default_now: bool = False) -> sa.Column:
    return sa.Column(
        name,
        sa.DateTime(timezone=True),
        server_default=sa.func.now() if default_now else None,
        nullable=nullable,
    )


def _created() -> sa.Column:
    return _time("created_at", nullable=False, default_now=True)


def _updated() -> sa.Column:
    return _time("updated_at", nullable=False, default_now=True)


def _index(table: str, *columns: str) -> None:
    op.create_index(f"ix_{table}_{'_'.join(columns)}", table, list(columns))


def upgrade() -> None:
    op.create_table(
        "teams",
        _id(),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("timezone", sa.String(100), nullable=False),
        sa.Column("postal_address", sa.String(500)),
        sa.Column("email_signature", sa.String(1000)),
        _created(),
        _updated(),
    )
    op.create_table(
        "users",
        _id(),
        _team(),
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("full_name", sa.String(255), nullable=False),
        sa.Column("role", sa.Enum("admin", "manager", "rep", name="user_role"), nullable=False),
        _created(),
        _updated(),
    )
    op.create_index("uq_users_email", "users", [sa.text("lower(email)")], unique=True)
    _index("users", "team_id")

    op.create_table(
        "deal_stages",
        _id(),
        _team(),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("is_closed", sa.Boolean(), nullable=False),
        _created(),
        _updated(),
        sa.UniqueConstraint("team_id", "name", name="uq_deal_stages_team_name"),
    )
    op.create_table(
        "accounts",
        _id(),
        _team(),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("domain", sa.String(255)),
        sa.Column("industry", sa.String(255)),
        _created(),
        _updated(),
    )
    _index("accounts", "team_id")

    op.create_table(
        "products",
        _id(),
        _team(),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("sku", sa.String(100), nullable=False),
        sa.Column("description", sa.String(2000)),
        sa.Column("price", sa.Numeric(12, 2), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("custom_fields", postgresql.JSONB(), nullable=False),
        _created(),
        _updated(),
        sa.UniqueConstraint("team_id", "sku", name="uq_products_team_sku"),
    )
    _index("products", "team_id")

    op.create_table(
        "contacts",
        _id(),
        _team(),
        sa.Column("first_name", sa.String(100), nullable=False),
        sa.Column("last_name", sa.String(100), nullable=False),
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("phone", sa.String(50)),
        sa.Column("consent_sms", sa.Boolean(), nullable=False),
        sa.Column("consent_email", sa.Boolean(), nullable=False),
        sa.Column("job_title", sa.String(100)),
        sa.Column("description", sa.String(1000)),
        _ref("account_id", "accounts"),
        sa.Column("lead_score", sa.Integer(), nullable=False),
        sa.Column("lead_tier", sa.String(20)),
        sa.Column("lead_reason", sa.String(500)),
        sa.Column("preferred_timezone", sa.String(100)),
        sa.Column("working_days", sa.String(100)),
        sa.Column("working_hours_start", sa.String(20)),
        sa.Column("working_hours_end", sa.String(20)),
        sa.Column("preferred_meeting_windows", sa.String(255)),
        sa.Column("blocked_days", sa.String(255)),
        _created(),
        _updated(),
    )
    op.create_index("uq_contacts_team_email", "contacts", ["team_id", sa.text("lower(email)")], unique=True)
    op.create_index("ix_contacts_team_phone", "contacts", ["team_id", "phone"])
    _index("contacts", "account_id")

    op.create_table(
        "deals",
        _id(),
        _team(),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("amount", sa.Numeric(12, 2)),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("probability", sa.Integer()),
        sa.Column("expected_close_date", sa.Date()),
        _ref("owner_user_id", "users"),
        _ref("stage_id", "deal_stages", ondelete="RESTRICT", nullable=False),
        _ref("contact_id", "contacts"),
        _ref("account_id", "accounts"),
        _time("last_activity_at", nullable=False, default_now=True),
        _time("closed_at"),
        sa.Column("deal_health", sa.String(20), nullable=False),
        sa.Column("deal_reason", sa.String(500)),
        _created(),
        _updated(),
        sa.CheckConstraint(
            "contact_id IS NOT NULL OR account_id IS NOT NULL", name="ck_deals_contact_or_account_required"
        ),
        sa.CheckConstraint(
            "probability IS NULL OR (probability >= 0 AND probability <= 100)", name="ck_deals_probability_range"
        ),
    )
    for column in ("team_id", "stage_id", "contact_id", "account_id"):
        _index("deals", column)

    op.create_table(
        "deal_contact_roles",
        _id(),
        _team(),
        _ref("deal_id", "deals", ondelete="CASCADE", nullable=False),
        _ref("contact_id", "contacts", ondelete="CASCADE", nullable=False),
        sa.Column("role", sa.String(50), nullable=False),
        _created(),
        _updated(),
        sa.UniqueConstraint("deal_id", "contact_id", name="uq_deal_contact"),
    )
    _index("deal_contact_roles", "team_id")

    op.create_table(
        "deal_line_items",
        _id(),
        _team(),
        _ref("deal_id", "deals", ondelete="CASCADE", nullable=False),
        _ref("product_id", "products", ondelete="RESTRICT", nullable=False),
        sa.Column("quantity", sa.Numeric(12, 2), nullable=False),
        sa.Column("unit_price", sa.Numeric(12, 2), nullable=False),
        sa.Column("subtotal", sa.Numeric(12, 2), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        _created(),
        _updated(),
        sa.CheckConstraint("quantity > 0", name="ck_deal_line_items_quantity_positive"),
    )
    _index("deal_line_items", "team_id")

    op.create_table(
        "email_drafts",
        _id(),
        _team(),
        _ref("contact_id", "contacts", ondelete="CASCADE", nullable=False),
        _ref("deal_id", "deals"),
        sa.Column("subject", sa.String(255), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        _created(),
        _updated(),
    )
    _index("email_drafts", "team_id")
    _index("email_drafts", "contact_id")

    op.create_table(
        "agent_approvals",
        _id(),
        _team(),
        sa.Column("type", sa.String(50), nullable=False),
        sa.Column("source", sa.String(50), nullable=False),
        _ref("contact_id", "contacts", ondelete="CASCADE", nullable=False),
        _ref("deal_id", "deals"),
        _ref("draft_id", "email_drafts", ondelete="CASCADE", nullable=False),
        sa.Column("status", sa.String(50), nullable=False),
        _time("decided_at"),
        sa.Column("decision_notes", sa.String(1000)),
        sa.Column("execution_status", sa.String(50)),
        _time("executed_at"),
        sa.Column("provider_message_id", sa.String(255)),
        sa.Column("execution_detail", sa.String(1000)),
        _created(),
        _updated(),
    )
    op.create_index("ix_agent_approvals_team_status", "agent_approvals", ["team_id", "status"])
    _index("agent_approvals", "contact_id")

    op.create_table(
        "agent_runs",
        _id(),
        _team(),
        sa.Column("graph_name", sa.String(100), nullable=False),
        sa.Column("event_name", sa.String(100), nullable=False),
        _ref("contact_id", "contacts"),
        _ref("deal_id", "deals"),
        _ref("approval_id", "agent_approvals"),
        sa.Column("status", sa.String(50), nullable=False),
        sa.Column("result", sa.String(255), nullable=False),
        sa.Column("error", sa.Text()),
        sa.Column("records_affected", sa.Integer(), nullable=False),
        sa.Column("steps", sa.JSON(), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        _created(),
        _updated(),
    )
    _index("agent_runs", "team_id")
    _index("agent_runs", "approval_id")

    op.create_table(
        "documents",
        _id(),
        _team(),
        _ref("deal_id", "deals"),
        _ref("contact_id", "contacts"),
        _ref("account_id", "accounts"),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("document_type", sa.String(50), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("content_format", sa.String(20), nullable=False),
        sa.Column("status", sa.String(50), nullable=False),
        _created(),
        _updated(),
    )
    _index("documents", "team_id")
    _index("documents", "deal_id")

    op.create_table(
        "email_messages",
        _id(),
        _team(),
        _ref("contact_id", "contacts"),
        _ref("deal_id", "deals"),
        _ref("approval_id", "agent_approvals"),
        sa.Column("direction", sa.String(32), nullable=False),
        sa.Column("recipient_email", sa.String(255), nullable=False),
        sa.Column("subject", sa.String(255), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("provider_message_id", sa.String(255)),
        sa.Column("status", sa.String(64), nullable=False),
        sa.Column("error_detail", sa.Text()),
        _created(),
    )
    for column in ("team_id", "contact_id", "deal_id"):
        _index("email_messages", column)

    op.create_table(
        "sms_messages",
        _id(),
        _team(),
        _ref("contact_id", "contacts"),
        sa.Column("direction", sa.String(16), nullable=False),
        sa.Column("thread_id", sa.String(255), nullable=False),
        sa.Column("from_number", sa.String(40), nullable=False),
        sa.Column("to_number", sa.String(40), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("provider_sid", sa.String(255)),
        sa.Column("error_detail", sa.Text()),
        _time("sent_at"),
        _time("received_at"),
        sa.Column("is_read", sa.Boolean(), nullable=False),
        _time("read_at"),
        sa.Column("agent_suggestion", sa.Text()),
        _created(),
    )
    for column in ("team_id", "contact_id", "thread_id", "from_number", "to_number", "provider_sid"):
        _index("sms_messages", column)

    op.create_table(
        "meetings",
        _id(),
        _team(),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("description", sa.String(2000)),
        _time("starts_at", nullable=False),
        _time("ends_at", nullable=False),
        sa.Column("timezone", sa.String(100), nullable=False),
        sa.Column("status", sa.String(50), nullable=False),
        sa.Column("location", sa.String(500)),
        sa.Column("meeting_type", sa.String(50), nullable=False),
        sa.Column("reminder_minutes", sa.Integer()),
        _ref("contact_id", "contacts"),
        _ref("deal_id", "deals"),
        _ref("account_id", "accounts"),
        _created(),
        _updated(),
        sa.CheckConstraint("ends_at > starts_at", name="ck_meetings_ends_after_starts"),
    )
    _index("meetings", "team_id")

    op.create_table(
        "tasks",
        _id(),
        _team(),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("description", sa.String(2000)),
        _time("due_at"),
        sa.Column("priority", sa.String(10), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("assigned_user_id", sa.String(255)),
        sa.Column("agent_key", sa.String(100)),
        _ref("contact_id", "contacts"),
        _ref("deal_id", "deals"),
        _ref("account_id", "accounts"),
        _created(),
        _updated(),
    )
    _index("tasks", "team_id")

    op.create_table(
        "notes",
        _id(),
        _team(),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("entity_type", sa.String(50), nullable=False),
        sa.Column("entity_id", sa.Uuid(), nullable=False),
        sa.Column("created_by_user_id", sa.String(255)),
        _created(),
        _updated(),
    )
    _index("notes", "team_id")
    op.create_index("ix_notes_entity", "notes", ["entity_type", "entity_id"])

    op.create_table(
        "notifications",
        _id(),
        _team(),
        sa.Column("user_id", sa.String(255)),
        sa.Column("type", sa.String(64), nullable=False),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("entity_type", sa.String(64)),
        sa.Column("entity_id", sa.String(255)),
        sa.Column("is_read", sa.Boolean(), nullable=False),
        _created(),
    )
    _index("notifications", "team_id")
    _index("notifications", "user_id")

    op.create_table(
        "automation_rules",
        _id(),
        _team(),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("description", sa.String(500)),
        sa.Column("trigger_type", sa.String(100), nullable=False),
        sa.Column("conditions_json", sa.JSON(), nullable=False),
        sa.Column("action_type", sa.String(100), nullable=False),
        sa.Column("action_payload_json", sa.JSON(), nullable=False),
        sa.Column("is_enabled", sa.Boolean(), nullable=False),
        sa.Column("run_count", sa.Integer(), nullable=False),
        _time("last_run_at"),
        _created(),
        _updated(),
    )
    _index("automation_rules", "team_id")
    _index("automation_rules", "trigger_type")

    op.create_table(
        "consent_records",
        _id(),
        _team(),
        _ref("contact_id", "contacts", ondelete="CASCADE", nullable=False),
        sa.Column("channel", sa.String(20), nullable=False),
        sa.Column("granted", sa.Boolean(), nullable=False),
        sa.Column("source", sa.String(50), nullable=False),
        sa.Column("actor_id", sa.String(255)),
        _created(),
    )
    _index("consent_records", "team_id")
    _index("consent_records", "contact_id")

    op.create_table(
        "compliance_checks",
        _id(),
        _team(),
        _ref("contact_id", "contacts"),
        _ref("approval_id", "agent_approvals"),
        sa.Column("channel", sa.String(20), nullable=False),
        sa.Column("stage", sa.String(20), nullable=False),
        sa.Column("passed", sa.Boolean(), nullable=False),
        sa.Column("findings", sa.JSON(), nullable=False),
        _created(),
    )
    _index("compliance_checks", "team_id")
    _index("compliance_checks", "approval_id")

    op.create_table(
        "audit_logs",
        _id(),
        _ref("team_id", "teams"),
        sa.Column("actor_type", sa.String(50), nullable=False),
        sa.Column("actor_id", sa.String(255)),
        sa.Column("action", sa.String(100), nullable=False),
        sa.Column("entity_type", sa.String(100), nullable=False),
        sa.Column("entity_id", sa.String(255)),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        _created(),
    )
    op.create_index("ix_audit_logs_team_created", "audit_logs", ["team_id", "created_at"])
    op.create_index("ix_audit_logs_entity", "audit_logs", ["entity_type", "entity_id"])

    _enable_row_level_security()


def _enable_row_level_security() -> None:
    """Create the role that tenant sessions switch to, and limit it to one team's rows.

    The login role owns the tables and is not restricted. Only code without a tenant uses it:
    sign-in, the Twilio webhook, scheduled jobs and these migrations.
    """
    op.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'acufy_app') THEN
                CREATE ROLE acufy_app NOLOGIN;
            END IF;
        EXCEPTION
            -- Roles are shared by all databases, so another migration may create it first.
            WHEN duplicate_object OR unique_violation THEN NULL;
        END
        $$
        """
    )
    op.execute("GRANT acufy_app TO CURRENT_USER")
    op.execute("GRANT USAGE ON SCHEMA public TO acufy_app")
    op.execute("GRANT SELECT, UPDATE ON teams TO acufy_app")
    op.execute("ALTER TABLE teams ENABLE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY tenant_isolation ON teams TO acufy_app "
        "USING (id = NULLIF(current_setting('app.current_team_id', true), '')::uuid)"
    )
    for table in TENANT_TABLES:
        privileges = "SELECT, INSERT" if table in APPEND_ONLY_TABLES else "SELECT, INSERT, UPDATE, DELETE"
        op.execute(f"GRANT {privileges} ON {table} TO acufy_app")
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        # Without WITH CHECK, the USING condition also applies to new and changed rows.
        op.execute(
            f"CREATE POLICY tenant_isolation ON {table} TO acufy_app "
            "USING (team_id = NULLIF(current_setting('app.current_team_id', true), '')::uuid)"
        )


def downgrade() -> None:
    # The role is shared by every database in the cluster, so it stays.
    for table in reversed(TENANT_TABLES):
        op.drop_table(table)
    op.drop_table("teams")
    op.execute("DROP TYPE user_role")
    op.execute("REVOKE USAGE ON SCHEMA public FROM acufy_app")
