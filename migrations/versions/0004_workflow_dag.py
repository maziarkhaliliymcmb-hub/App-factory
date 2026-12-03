"""Add durable workflow definition and DAG run persistence.

Revision ID: 0004_workflow_dag
Revises: 0003_task_engine_hardening
"""
from alembic import op
import sqlalchemy as sa

revision = "0004_workflow_dag"
down_revision = "0003_task_engine_hardening"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "af_workflow_definitions",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("workflow_type", sa.String(length=100), nullable=False),
        sa.Column("definition_version", sa.Integer(), nullable=False),
        sa.Column("schema_version", sa.String(length=20), nullable=False),
        sa.Column("definition", sa.JSON(), nullable=False),
        sa.Column("definition_digest", sa.String(length=64), nullable=False),
        sa.Column("created_by", sa.String(length=160), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("workflow_type", "definition_version",
                            name="uq_af_workflow_definition_version"),
        sa.UniqueConstraint("definition_digest", name="uq_af_workflow_definitions_digest"),
        sa.CheckConstraint("definition_version >= 1",
                           name="ck_af_workflow_definition_version"),
    )

    op.create_table(
        "af_workflow_runs",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("definition_id", sa.String(length=36), nullable=False),
        sa.Column("definition_digest", sa.String(length=64), nullable=False),
        sa.Column("idempotency_key", sa.String(length=200), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="created"),
        sa.Column("max_concurrency", sa.Integer(), nullable=False, server_default="4"),
        sa.Column("cancel_requested_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.String(length=160), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["definition_id"], ["af_workflow_definitions.id"],
                                name="fk_af_workflow_runs_definition", ondelete="RESTRICT"),
        sa.UniqueConstraint("definition_id", "idempotency_key",
                            name="uq_af_workflow_run_idempotency"),
        sa.CheckConstraint(
            "status IN ('created','running','succeeded','failed','cancel_requested','cancelled')",
            name="ck_af_workflow_run_status"),
        sa.CheckConstraint("max_concurrency BETWEEN 1 AND 32",
                           name="ck_af_workflow_run_concurrency"),
    )
    op.create_index("ix_af_workflow_runs_definition_id", "af_workflow_runs", ["definition_id"])
    op.create_index("ix_af_workflow_runs_status", "af_workflow_runs", ["status"])

    op.create_table(
        "af_workflow_node_runs",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("workflow_run_id", sa.String(length=36), nullable=False),
        sa.Column("node_id", sa.String(length=128), nullable=False),
        sa.Column("task_type", sa.String(length=100), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("dependencies", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="pending"),
        sa.Column("task_id", sa.String(length=36), nullable=True),
        sa.Column("failure_ancestor_node_id", sa.String(length=128), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["workflow_run_id"], ["af_workflow_runs.id"],
                                name="fk_af_workflow_node_runs_run", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["task_id"], ["af_tasks.id"],
                                name="fk_af_workflow_node_runs_task", ondelete="RESTRICT"),
        sa.UniqueConstraint("workflow_run_id", "node_id", name="uq_af_workflow_node_run"),
        sa.UniqueConstraint("task_id", name="uq_af_workflow_node_task"),
        sa.CheckConstraint(
            "status IN ('pending','queued','running','succeeded','failed','skipped','cancelled')",
            name="ck_af_workflow_node_status"),
    )
    op.create_index("ix_af_workflow_node_runs_workflow_run_id",
                    "af_workflow_node_runs", ["workflow_run_id"])
    op.create_index("ix_af_workflow_node_runs_status",
                    "af_workflow_node_runs", ["status"])


def downgrade() -> None:
    op.drop_index("ix_af_workflow_node_runs_status", table_name="af_workflow_node_runs")
    op.drop_index("ix_af_workflow_node_runs_workflow_run_id", table_name="af_workflow_node_runs")
    op.drop_table("af_workflow_node_runs")
    op.drop_index("ix_af_workflow_runs_status", table_name="af_workflow_runs")
    op.drop_index("ix_af_workflow_runs_definition_id", table_name="af_workflow_runs")
    op.drop_table("af_workflow_runs")
    op.drop_table("af_workflow_definitions")
