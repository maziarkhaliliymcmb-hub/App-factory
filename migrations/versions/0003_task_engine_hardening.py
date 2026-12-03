"""Harden task constraints and add durable dead-letter quarantine.

Revision ID: 0003_task_engine_hardening
Revises: 0002_inbox_outbox_cancel
"""
from alembic import op
import sqlalchemy as sa

revision = "0003_task_engine_hardening"
down_revision = "0002_inbox_outbox_cancel"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("af_tasks") as batch:
        batch.add_column(sa.Column("failure_code", sa.String(length=80), nullable=True))
        batch.create_check_constraint(
            "ck_af_tasks_status",
            "status IN ('queued','running','completed','failed','cancelled')",
        )
        batch.create_check_constraint(
            "ck_af_tasks_attempt_bounds",
            "attempts >= 0 AND max_attempts BETWEEN 1 AND 20 AND attempts <= max_attempts",
        )
        batch.create_check_constraint("ck_af_tasks_lease_generation", "lease_generation >= 0")

    with op.batch_alter_table("af_outbox_messages") as batch:
        batch.create_check_constraint(
            "ck_af_outbox_status",
            "status IN ('pending','leased','delivered','failed')",
        )
        batch.create_check_constraint(
            "ck_af_outbox_attempt_bounds",
            "attempts >= 0 AND max_attempts BETWEEN 1 AND 20 AND attempts <= max_attempts",
        )
        batch.create_check_constraint("ck_af_outbox_lease_generation", "lease_generation >= 0")

    with op.batch_alter_table("af_inbox_messages") as batch:
        batch.create_foreign_key(
            "fk_af_inbox_task_id_af_tasks", "af_tasks", ["task_id"], ["id"], ondelete="RESTRICT"
        )

    op.create_table(
        "af_dead_letters",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("task_id", sa.String(length=36), nullable=False),
        sa.Column("failure_code", sa.String(length=80), nullable=False),
        sa.Column("error_summary", sa.Text(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="quarantined"),
        sa.Column("quarantined_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["task_id"], ["af_tasks.id"], name="fk_af_dead_letters_task_id_af_tasks", ondelete="RESTRICT"),
        sa.UniqueConstraint("task_id", name="uq_af_dead_letters_task"),
        sa.CheckConstraint("status IN ('quarantined','resolved')", name="ck_af_dead_letters_status"),
        sa.CheckConstraint("attempts >= 0", name="ck_af_dead_letters_attempts"),
    )


def downgrade() -> None:
    op.drop_table("af_dead_letters")
    with op.batch_alter_table("af_inbox_messages") as batch:
        batch.drop_constraint("fk_af_inbox_task_id_af_tasks", type_="foreignkey")
    with op.batch_alter_table("af_outbox_messages") as batch:
        batch.drop_constraint("ck_af_outbox_lease_generation", type_="check")
        batch.drop_constraint("ck_af_outbox_attempt_bounds", type_="check")
        batch.drop_constraint("ck_af_outbox_status", type_="check")
    with op.batch_alter_table("af_tasks") as batch:
        batch.drop_constraint("ck_af_tasks_lease_generation", type_="check")
        batch.drop_constraint("ck_af_tasks_attempt_bounds", type_="check")
        batch.drop_constraint("ck_af_tasks_status", type_="check")
        batch.drop_column("failure_code")
