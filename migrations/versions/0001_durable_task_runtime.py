"""Create App Factory durable task and audit tables."""
from alembic import op
import sqlalchemy as sa

revision = "0001_task_runtime"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "af_tasks",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("project_id", sa.String(length=120), nullable=True),
        sa.Column("run_id", sa.String(length=120), nullable=True),
        sa.Column("task_type", sa.String(length=100), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("payload_hash", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="queued"),
        sa.Column("priority", sa.Integer(), nullable=False, server_default="50"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="3"),
        sa.Column("idempotency_key", sa.String(length=200), nullable=True),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("claimed_by", sa.String(length=160), nullable=True),
        sa.Column("lease_token_hash", sa.String(length=64), nullable=True),
        sa.Column("lease_generation", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("result", sa.JSON(), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_af_tasks_project_id", "af_tasks", ["project_id"])
    op.create_index("ix_af_tasks_run_id", "af_tasks", ["run_id"])
    op.create_index("ix_af_tasks_status", "af_tasks", ["status"])
    op.create_index("ix_af_tasks_queue", "af_tasks", ["status", "available_at", "priority", "created_at"])
    op.create_index("ix_af_tasks_expiry", "af_tasks", ["status", "lease_expires_at"])
    op.create_index("uq_af_tasks_idempotency_nonnull", "af_tasks", ["idempotency_key"], unique=True,
                    postgresql_where=sa.text("idempotency_key IS NOT NULL"),
                    sqlite_where=sa.text("idempotency_key IS NOT NULL"))

    op.create_table(
        "af_audit_events",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("actor_id", sa.String(length=160), nullable=False),
        sa.Column("action", sa.String(length=120), nullable=False),
        sa.Column("resource_type", sa.String(length=80), nullable=False),
        sa.Column("resource_id", sa.String(length=36), nullable=False),
        sa.Column("outcome", sa.String(length=20), nullable=False, server_default="success"),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_af_audit_events_actor_id", "af_audit_events", ["actor_id"])
    op.create_index("ix_af_audit_events_resource_id", "af_audit_events", ["resource_id"])


def downgrade() -> None:
    op.drop_index("ix_af_audit_events_resource_id", table_name="af_audit_events")
    op.drop_index("ix_af_audit_events_actor_id", table_name="af_audit_events")
    op.drop_table("af_audit_events")
    op.drop_index("uq_af_tasks_idempotency_nonnull", table_name="af_tasks")
    op.drop_index("ix_af_tasks_expiry", table_name="af_tasks")
    op.drop_index("ix_af_tasks_queue", table_name="af_tasks")
    op.drop_index("ix_af_tasks_status", table_name="af_tasks")
    op.drop_index("ix_af_tasks_run_id", table_name="af_tasks")
    op.drop_index("ix_af_tasks_project_id", table_name="af_tasks")
    op.drop_table("af_tasks")
