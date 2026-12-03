"""App Factory-owned durable task and audit records."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, JSON, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app_factory.persistence.base import Base


def new_id() -> str:
    return str(uuid.uuid4())


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Task(Base):
    __tablename__ = "af_tasks"
    __table_args__ = (
        Index("ix_af_tasks_queue", "status", "available_at", "priority", "created_at"),
        Index("ix_af_tasks_expiry", "status", "lease_expires_at"),
        CheckConstraint("status IN ('queued','running','completed','failed','cancelled')", name="ck_af_tasks_status"),
        CheckConstraint("attempts >= 0 AND max_attempts BETWEEN 1 AND 20 AND attempts <= max_attempts", name="ck_af_tasks_attempt_bounds"),
        CheckConstraint("lease_generation >= 0", name="ck_af_tasks_lease_generation"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    project_id: Mapped[str | None] = mapped_column(String(120), index=True)
    run_id: Mapped[str | None] = mapped_column(String(120), index=True)
    task_type: Mapped[str] = mapped_column(String(100), nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="queued", index=True)
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=50)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    idempotency_key: Mapped[str | None] = mapped_column(String(200), nullable=True)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    claimed_by: Mapped[str | None] = mapped_column(String(160))
    lease_token_hash: Mapped[str | None] = mapped_column(String(64))
    lease_generation: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    result: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    error: Mapped[str | None] = mapped_column(Text)
    failure_code: Mapped[str | None] = mapped_column(String(80))
    cancel_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now)


class AuditEvent(Base):
    """Append-only-by-contract audit event; writes share the task transaction."""
    __tablename__ = "af_audit_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    actor_id: Mapped[str] = mapped_column(String(160), nullable=False, index=True)
    action: Mapped[str] = mapped_column(String(120), nullable=False)
    resource_type: Mapped[str] = mapped_column(String(80), nullable=False)
    resource_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    outcome: Mapped[str] = mapped_column(String(20), nullable=False, default="success")
    details: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


Index("uq_af_tasks_idempotency_nonnull", Task.idempotency_key, unique=True,
      postgresql_where=text("idempotency_key IS NOT NULL"),
      sqlite_where=text("idempotency_key IS NOT NULL"))


class DeadLetter(Base):
    """Quarantined terminal task failure; replay requires a separate controlled action."""
    __tablename__ = "af_dead_letters"
    __table_args__ = (
        Index("uq_af_dead_letters_task", "task_id", unique=True),
        CheckConstraint("status IN ('quarantined','resolved')", name="ck_af_dead_letters_status"),
        CheckConstraint("attempts >= 0", name="ck_af_dead_letters_attempts"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    task_id: Mapped[str] = mapped_column(ForeignKey("af_tasks.id", ondelete="RESTRICT"), nullable=False)
    failure_code: Mapped[str] = mapped_column(String(80), nullable=False)
    error_summary: Mapped[str] = mapped_column(Text, nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="quarantined")
    quarantined_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class InboxMessage(Base):
    """Deduplicated inbound message committed atomically with its Task."""
    __tablename__ = "af_inbox_messages"
    __table_args__ = (
        Index("uq_af_inbox_source_external", "source", "external_message_id", unique=True),
        Index("ix_af_inbox_task_id", "task_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    source: Mapped[str] = mapped_column(String(120), nullable=False)
    external_message_id: Mapped[str] = mapped_column(String(200), nullable=False)
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    task_id: Mapped[str] = mapped_column(ForeignKey("af_tasks.id", ondelete="RESTRICT"), nullable=False)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class OutboxMessage(Base):
    """Durable outbound delivery record with lease and fencing semantics."""
    __tablename__ = "af_outbox_messages"
    __table_args__ = (
        Index("uq_af_outbox_idempotency", "idempotency_key", unique=True),
        Index("ix_af_outbox_ready", "status", "available_at", "created_at"),
        Index("ix_af_outbox_expiry", "status", "lease_expires_at"),
        CheckConstraint("status IN ('pending','leased','delivered','failed')", name="ck_af_outbox_status"),
        CheckConstraint("attempts >= 0 AND max_attempts BETWEEN 1 AND 20 AND attempts <= max_attempts", name="ck_af_outbox_attempt_bounds"),
        CheckConstraint("lease_generation >= 0", name="ck_af_outbox_lease_generation"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    destination: Mapped[str] = mapped_column(String(200), nullable=False)
    event_type: Mapped[str] = mapped_column(String(120), nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=8)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    claimed_by: Mapped[str | None] = mapped_column(String(160))
    lease_token_hash: Mapped[str | None] = mapped_column(String(64))
    lease_generation: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error_code: Mapped[str | None] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now)


class WorkflowDefinition(Base):
    """Immutable-by-contract, versioned DAG definition."""
    __tablename__ = "af_workflow_definitions"
    __table_args__ = (
        UniqueConstraint("workflow_type", "definition_version", name="uq_af_workflow_definition_version"),
        CheckConstraint("definition_version >= 1", name="ck_af_workflow_definition_version"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    workflow_type: Mapped[str] = mapped_column(String(100), nullable=False)
    definition_version: Mapped[int] = mapped_column(Integer, nullable=False)
    schema_version: Mapped[str] = mapped_column(String(20), nullable=False)
    definition: Mapped[dict] = mapped_column(JSON, nullable=False)
    definition_digest: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    created_by: Mapped[str] = mapped_column(String(160), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class WorkflowRun(Base):
    """Durable execution instance pinned to one immutable definition digest."""
    __tablename__ = "af_workflow_runs"
    __table_args__ = (
        UniqueConstraint("definition_id", "idempotency_key", name="uq_af_workflow_run_idempotency"),
        CheckConstraint("status IN ('created','running','succeeded','failed','cancel_requested','cancelled')",
                        name="ck_af_workflow_run_status"),
        CheckConstraint("max_concurrency BETWEEN 1 AND 32", name="ck_af_workflow_run_concurrency"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    definition_id: Mapped[str] = mapped_column(
        ForeignKey("af_workflow_definitions.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    definition_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="created", index=True)
    max_concurrency: Mapped[int] = mapped_column(Integer, nullable=False, default=4)
    cancel_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str] = mapped_column(String(160), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now)


class WorkflowNodeRun(Base):
    """Durable projection for one logical node in a WorkflowRun."""
    __tablename__ = "af_workflow_node_runs"
    __table_args__ = (
        UniqueConstraint("workflow_run_id", "node_id", name="uq_af_workflow_node_run"),
        UniqueConstraint("task_id", name="uq_af_workflow_node_task"),
        CheckConstraint("status IN ('pending','queued','running','succeeded','failed','skipped','cancelled')",
                        name="ck_af_workflow_node_status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    workflow_run_id: Mapped[str] = mapped_column(
        ForeignKey("af_workflow_runs.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    node_id: Mapped[str] = mapped_column(String(128), nullable=False)
    task_type: Mapped[str] = mapped_column(String(100), nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    dependencies: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending", index=True)
    task_id: Mapped[str | None] = mapped_column(
        ForeignKey("af_tasks.id", ondelete="RESTRICT"), nullable=True
    )
    failure_ancestor_node_id: Mapped[str | None] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now)
