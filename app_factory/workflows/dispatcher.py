"""Explicit, bounded DAG dispatch over the durable Task Engine.

All functions participate in the caller's SQLAlchemy transaction. They do not
start workers, schedulers, agents, providers, or external effects.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app_factory.persistence.models import (
    AuditEvent, Task, WorkflowDefinition, WorkflowNodeRun, WorkflowRun,
)
from app_factory.task_engine import cancel_task, enqueue_task, utc_now
from app_factory.workflows.dag import ValidatedDAG


_TERMINAL_RUN_STATES = {"succeeded", "failed", "cancelled"}
_ACTIVE_NODE_STATES = {"queued", "running"}
_TERMINAL_TASK_TO_NODE = {
    "completed": "succeeded", "failed": "failed", "cancelled": "cancelled",
}


def _audit(db: Session, *, actor_id: str, action: str,
           resource_type: str, resource_id: str, details: dict | None = None) -> None:
    db.add(AuditEvent(actor_id=actor_id, action=action, resource_type=resource_type,
                      resource_id=resource_id, details=details or {}))


def _validate_actor(actor_id: str) -> None:
    if not isinstance(actor_id, str) or not 1 <= len(actor_id) <= 160:
        raise ValueError("actor_id must contain 1..160 characters")


def register_workflow_definition(
    db: Session, validated: ValidatedDAG, *, created_by: str,
) -> WorkflowDefinition:
    """Persist a validated definition; an existing version cannot be mutated."""
    _validate_actor(created_by)
    spec = validated.definition
    try:
        encoded = json.dumps(
            spec, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise ValueError("workflow definition is not canonical JSON") from exc
    if hashlib.sha256(encoded).hexdigest() != validated.definition_digest:
        raise ValueError("validated workflow definition digest does not match its content")
    existing = db.scalar(select(WorkflowDefinition).where(
        WorkflowDefinition.workflow_type == spec["workflow_type"],
        WorkflowDefinition.definition_version == spec["definition_version"],
    ))
    if existing is not None:
        if existing.definition_digest != validated.definition_digest:
            raise ValueError("workflow definition version already exists with a different digest")
        return existing

    record = WorkflowDefinition(
        workflow_type=spec["workflow_type"],
        definition_version=spec["definition_version"],
        schema_version=spec["schema_version"],
        definition=spec,
        definition_digest=validated.definition_digest,
        created_by=created_by,
    )
    try:
        with db.begin_nested():
            db.add(record)
            db.flush()
    except IntegrityError:
        existing = db.scalar(select(WorkflowDefinition).where(
            WorkflowDefinition.workflow_type == spec["workflow_type"],
            WorkflowDefinition.definition_version == spec["definition_version"],
        ))
        if existing is None or existing.definition_digest != validated.definition_digest:
            raise ValueError("workflow definition version was concurrently registered with a different digest")
        return existing

    _audit(db, actor_id=created_by, action="workflow.definition.register",
           resource_type="workflow_definition", resource_id=record.id,
           details={"workflow_type": record.workflow_type,
                    "definition_version": record.definition_version,
                    "definition_digest": record.definition_digest})
    db.flush()
    return record


def create_workflow_run(
    db: Session, *, workflow_type: str, definition_version: int,
    idempotency_key: str, created_by: str, max_concurrency: int | None = None,
) -> WorkflowRun:
    """Create one durable run and its node projections idempotently."""
    _validate_actor(created_by)
    if not isinstance(idempotency_key, str) or not 1 <= len(idempotency_key) <= 200:
        raise ValueError("idempotency_key must contain 1..200 characters")
    if not isinstance(workflow_type, str) or not workflow_type:
        raise ValueError("workflow_type is required")
    if (not isinstance(definition_version, int) or isinstance(definition_version, bool)
            or definition_version < 1):
        raise ValueError("definition_version must be an integer >= 1")

    definition = db.scalar(select(WorkflowDefinition).where(
        WorkflowDefinition.workflow_type == workflow_type,
        WorkflowDefinition.definition_version == definition_version,
    ))
    if definition is None:
        raise ValueError("workflow definition version is not registered")

    concurrency = definition.definition["max_concurrency"] if max_concurrency is None else max_concurrency
    if (not isinstance(concurrency, int) or isinstance(concurrency, bool)
            or not 1 <= concurrency <= definition.definition["max_concurrency"]):
        raise ValueError("run max_concurrency must be within the definition's configured limit")

    existing = db.scalar(select(WorkflowRun).where(
        WorkflowRun.definition_id == definition.id,
        WorkflowRun.idempotency_key == idempotency_key,
    ))
    if existing is not None:
        if existing.definition_digest != definition.definition_digest:
            raise ValueError("workflow run idempotency key is bound to a different definition digest")
        if existing.max_concurrency != concurrency:
            raise ValueError("workflow run idempotency key is bound to a different concurrency limit")
        return existing

    run = WorkflowRun(
        definition_id=definition.id, definition_digest=definition.definition_digest,
        idempotency_key=idempotency_key, status="created",
        max_concurrency=concurrency, created_by=created_by,
    )
    try:
        with db.begin_nested():
            db.add(run)
            db.flush()
            incoming: dict[str, list[str]] = {
                node["id"]: [] for node in definition.definition["nodes"]
            }
            for edge in definition.definition["edges"]:
                incoming[edge["to"]].append(edge["from"])
            for node in definition.definition["nodes"]:
                db.add(WorkflowNodeRun(
                    workflow_run_id=run.id, node_id=node["id"],
                    task_type=node["task_type"], payload=node["payload"],
                    dependencies=sorted(incoming[node["id"]]), status="pending",
                ))
            db.flush()
    except IntegrityError:
        existing = db.scalar(select(WorkflowRun).where(
            WorkflowRun.definition_id == definition.id,
            WorkflowRun.idempotency_key == idempotency_key,
        ))
        if existing is None or existing.definition_digest != definition.definition_digest:
            raise ValueError("workflow run idempotency key conflicts with another run")
        return existing

    _audit(db, actor_id=created_by, action="workflow.run.create",
           resource_type="workflow_run", resource_id=run.id,
           details={"workflow_type": workflow_type,
                    "definition_version": definition_version,
                    "definition_digest": definition.definition_digest,
                    "node_count": len(definition.definition["nodes"]),
                    "max_concurrency": concurrency})
    db.flush()
    return run


def _reconcile_nodes(db: Session, *, nodes: list[WorkflowNodeRun],
                     actor_id: str, now: datetime) -> None:
    task_ids = [node.task_id for node in nodes if node.task_id]
    if not task_ids:
        return
    tasks = {task.id: task for task in db.scalars(
        select(Task).where(Task.id.in_(task_ids))
    ).all()}
    for node in nodes:
        if not node.task_id:
            continue
        task = tasks.get(node.task_id)
        if task is None:
            raise RuntimeError(f"workflow node {node.node_id} references a missing Task")
        projected = (task.status if task.status in _ACTIVE_NODE_STATES
                     else _TERMINAL_TASK_TO_NODE.get(task.status))
        if projected is None:
            raise RuntimeError(f"unsupported Task status {task.status!r} for workflow reconciliation")
        if node.status != projected:
            previous = node.status
            node.status = projected
            node.updated_at = now
            _audit(db, actor_id=actor_id, action="workflow.node.reconcile",
                   resource_type="workflow_node_run", resource_id=node.id,
                   details={"node_id": node.node_id, "task_id": task.id,
                            "previous_status": previous, "new_status": projected})


def _propagate_failed_branches(db: Session, *, nodes: list[WorkflowNodeRun],
                               actor_id: str, now: datetime) -> None:
    by_id = {node.node_id: node for node in nodes}
    changed = True
    while changed:
        changed = False
        for node in nodes:
            if node.status != "pending":
                continue
            failed_dependencies = [
                by_id[dependency] for dependency in node.dependencies
                if by_id[dependency].status in {"failed", "skipped", "cancelled"}
            ]
            if not failed_dependencies:
                continue
            source = sorted(failed_dependencies, key=lambda item: item.node_id)[0]
            causal = source.failure_ancestor_node_id or source.node_id
            node.status = "skipped"
            node.failure_ancestor_node_id = causal
            node.updated_at = now
            _audit(db, actor_id=actor_id, action="workflow.node.skip",
                   resource_type="workflow_node_run", resource_id=node.id,
                   details={"node_id": node.node_id, "failure_ancestor_node_id": causal})
            changed = True


def _refresh_run_state(db: Session, *, run: WorkflowRun,
                       nodes: list[WorkflowNodeRun], actor_id: str, now: datetime) -> None:
    previous = run.status
    statuses = [node.status for node in nodes]
    if run.status == "cancel_requested":
        if statuses and all(status == "succeeded" for status in statuses):
            run.status = "succeeded"
            run.completed_at = now
        elif not any(status in _ACTIVE_NODE_STATES for status in statuses):
            run.status = "cancelled"
            run.completed_at = now
    elif any(status in {"pending", "queued", "running"} for status in statuses):
        run.status = "running"
    elif statuses and all(status == "succeeded" for status in statuses):
        run.status = "succeeded"
        run.completed_at = now
    else:
        run.status = "failed"
        run.completed_at = now

    if run.status != previous:
        run.updated_at = now
        _audit(db, actor_id=actor_id, action="workflow.run.transition",
               resource_type="workflow_run", resource_id=run.id,
               details={"previous_status": previous, "new_status": run.status})


def _node_task_key(run: WorkflowRun, node_id: str) -> str:
    material = f"{run.id}:{run.definition_digest}:{node_id}".encode("utf-8")
    return "wfnode:" + hashlib.sha256(material).hexdigest()


def dispatch_ready(
    db: Session, run_id: str, *, actor_id: str, limit: int = 32,
    now: datetime | None = None,
) -> int:
    """Enqueue up to limit dependency-ready nodes; never execute them."""
    _validate_actor(actor_id)
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 256:
        raise ValueError("dispatch limit must be between 1 and 256")
    current = utc_now(now)
    run = db.scalar(select(WorkflowRun).where(
        WorkflowRun.id == run_id
    ).with_for_update())
    if run is None:
        raise ValueError("workflow run not found")
    if run.status in _TERMINAL_RUN_STATES:
        return 0

    definition = db.get(WorkflowDefinition, run.definition_id)
    if definition is None or definition.definition_digest != run.definition_digest:
        raise RuntimeError("workflow run definition digest no longer matches its pinned definition")

    nodes = db.scalars(
        select(WorkflowNodeRun)
        .where(WorkflowNodeRun.workflow_run_id == run.id)
        .order_by(WorkflowNodeRun.node_id.asc())
        .with_for_update()
    ).all()
    _reconcile_nodes(db, nodes=nodes, actor_id=actor_id, now=current)
    _propagate_failed_branches(db, nodes=nodes, actor_id=actor_id, now=current)

    dispatched = 0
    if run.status != "cancel_requested":
        active_count = sum(node.status in _ACTIVE_NODE_STATES for node in nodes)
        available_slots = max(0, run.max_concurrency - active_count)
        budget = min(limit, available_slots)
        definition_nodes = {node["id"]: node for node in definition.definition["nodes"]}
        by_id = {node.node_id: node for node in nodes}
        eligible = [
            node for node in nodes
            if node.status == "pending"
            and all(by_id[dependency].status == "succeeded" for dependency in node.dependencies)
        ]
        for node in eligible[:budget]:
            node_spec = definition_nodes[node.node_id]
            task = enqueue_task(
                db, task_type=node.task_type, payload=node.payload, run_id=run.id,
                max_attempts=node_spec["max_attempts"],
                idempotency_key=_node_task_key(run, node.node_id), actor_id=actor_id,
            )
            node.task_id = task.id
            node.status = (task.status if task.status in _ACTIVE_NODE_STATES
                           else _TERMINAL_TASK_TO_NODE[task.status])
            node.updated_at = current
            _audit(db, actor_id=actor_id, action="workflow.node.dispatch",
                   resource_type="workflow_node_run", resource_id=node.id,
                   details={"node_id": node.node_id, "task_id": task.id,
                            "task_type": node.task_type, "payload_hash": task.payload_hash})
            dispatched += 1

    _propagate_failed_branches(db, nodes=nodes, actor_id=actor_id, now=current)
    _refresh_run_state(db, run=run, nodes=nodes, actor_id=actor_id, now=current)
    run.updated_at = current
    db.flush()
    return dispatched


def cancel_workflow_run(
    db: Session, run_id: str, *, actor_id: str, now: datetime | None = None,
) -> str:
    """Durably request workflow cancellation and map it to linked Tasks."""
    _validate_actor(actor_id)
    current = utc_now(now)
    run = db.scalar(select(WorkflowRun).where(
        WorkflowRun.id == run_id
    ).with_for_update())
    if run is None:
        raise ValueError("workflow run not found")
    if run.status in _TERMINAL_RUN_STATES:
        return run.status

    previous = run.status
    run.status = "cancel_requested"
    run.cancel_requested_at = run.cancel_requested_at or current
    nodes = db.scalars(
        select(WorkflowNodeRun)
        .where(WorkflowNodeRun.workflow_run_id == run.id)
        .order_by(WorkflowNodeRun.node_id.asc())
        .with_for_update()
    ).all()
    for node in nodes:
        if node.status == "pending":
            node.status = "cancelled"
            node.updated_at = current
        elif node.task_id:
            outcome = cancel_task(db, node.task_id, actor_id=actor_id, now=current)
            if outcome in {"cancelled"}:
                node.status = "cancelled"
            elif outcome in {"cancel_requested", "running", "queued"}:
                node.status = "running"
            elif outcome in _TERMINAL_TASK_TO_NODE:
                node.status = _TERMINAL_TASK_TO_NODE[outcome]
            else:
                raise RuntimeError(f"unsupported cancellation outcome {outcome!r}")
            node.updated_at = current

    _refresh_run_state(db, run=run, nodes=nodes, actor_id=actor_id, now=current)
    run.updated_at = current
    if run.status != previous:
        _audit(db, actor_id=actor_id, action="workflow.run.cancel",
               resource_type="workflow_run", resource_id=run.id,
               details={"previous_status": previous, "new_status": run.status})
    db.flush()
    return run.status
