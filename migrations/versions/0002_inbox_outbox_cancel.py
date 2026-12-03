"""Add durable inbox/outbox and task cancellation state."""
from alembic import op
import sqlalchemy as sa

revision = "0002_inbox_outbox_cancel"
down_revision = "0001_task_runtime"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("af_tasks", sa.Column("cancel_requested_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("af_tasks", sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True))

    op.create_table(
        "af_inbox_messages",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("source", sa.String(length=120), nullable=False),
        sa.Column("external_message_id", sa.String(length=200), nullable=False),
        sa.Column("payload_hash", sa.String(length=64), nullable=False),
        sa.Column("task_id", sa.String(length=36), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("uq_af_inbox_source_external", "af_inbox_messages",
                    ["source", "external_message_id"], unique=True)
    op.create_index("ix_af_inbox_task_id", "af_inbox_messages", ["task_id"])

    op.create_table(
        "af_outbox_messages",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("destination", sa.String(length=200), nullable=False),
        sa.Column("event_type", sa.String(length=120), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("payload_hash", sa.String(length=64), nullable=False),
        sa.Column("idempotency_key", sa.String(length=200), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="pending"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="8"),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("claimed_by", sa.String(length=160), nullable=True),
        sa.Column("lease_token_hash", sa.String(length=64), nullable=True),
        sa.Column("lease_generation", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error_code", sa.String(length=80), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("uq_af_outbox_idempotency", "af_outbox_messages",
                    ["idempotency_key"], unique=True)
    op.create_index("ix_af_outbox_ready", "af_outbox_messages",
                    ["status", "available_at", "created_at"])
    op.create_index("ix_af_outbox_expiry", "af_outbox_messages",
                    ["status", "lease_expires_at"])


def downgrade() -> None:
    op.drop_index("ix_af_outbox_expiry", table_name="af_outbox_messages")
    op.drop_index("ix_af_outbox_ready", table_name="af_outbox_messages")
    op.drop_index("uq_af_outbox_idempotency", table_name="af_outbox_messages")
    op.drop_table("af_outbox_messages")
    op.drop_index("ix_af_inbox_task_id", table_name="af_inbox_messages")
    op.drop_index("uq_af_inbox_source_external", table_name="af_inbox_messages")
    op.drop_table("af_inbox_messages")
    op.drop_column("af_tasks", "cancelled_at")
    op.drop_column("af_tasks", "cancel_requested_at")
