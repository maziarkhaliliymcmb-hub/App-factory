"""Durable task lifecycle adapted from CIE with App Factory-owned contracts.

All writes participate in the caller's transaction. No worker, scheduler, or
network client is started by importing this module.
"""
from __future__ import annotations

import hashlib
import json
import math
import random
import re
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app_factory.persistence.models import AuditEvent, DeadLetter, Task


def utc_now(value: datetime | None = None) -> datetime:
    """Return an aware UTC datetime; naive inputs are interpreted as UTC."""
    if value is None:
        return datetime.now(timezone.utc)
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def validate_json_object(value: object, *, field: str = "payload") -> dict:
    """Validate a strict JSON object without coercing Python-only values.

    Accepted values are objects with string keys, arrays, strings, finite
    numbers, booleans, and null. Tuples, sets, bytes, custom objects, non-string
    keys, non-finite floats, cycles, and invalid UTF-8 surrogate strings fail.
    """
    if type(value) is not dict:
        raise ValueError(f"{field} must be a JSON object")

    active: set[int] = set()

    def visit(item: object, path: str) -> None:
        item_type = type(item)
        if item is None or item_type is bool or item_type is int:
            return
        if item_type is float:
            if not math.isfinite(item):
                raise ValueError(f"{field} contains a non-finite number at {path}")
            return
        if item_type is str:
            try:
                item.encode("utf-8", errors="strict")
            except UnicodeEncodeError as exc:
                raise ValueError(f"{field} contains an invalid Unicode string at {path}") from exc
            # PostgreSQL jsonb rejects U+0000 even though Python's JSON encoder
            # can escape it. Reject it here for consistent SQLite/PostgreSQL behavior.
            if "\\x00" in item:
                raise ValueError(f"{field} contains a PostgreSQL-incompatible NUL character at {path}")
            return
        if item_type is list or item_type is dict:
            identity = id(item)
            if identity in active:
                raise ValueError(f"{field} contains a circular reference at {path}")
            active.add(identity)
            try:
                if item_type is list:
                    for index, child in enumerate(item):
                        visit(child, f"{path}[{index}]")
                else:
                    for key, child in item.items():
                        if type(key) is not str:
                            raise ValueError(f"{field} contains a non-string object key at {path}")
                        visit(key, f"{path}.<key>")
                        visit(child, f"{path}.{key}")
            finally:
                active.remove(identity)
            return
        raise ValueError(f"{field} contains a non-JSON value at {path}")

    try:
        visit(value, "$")
    except RecursionError as exc:
        raise ValueError(f"{field} exceeds the supported JSON nesting depth") from exc
    return value


def canonical_payload_hash(payload: dict) -> str:
    validated = validate_json_object(payload)
    try:
        encoded = json.dumps(
            validated, sort_keys=True, separators=(",", ":"),
            ensure_ascii=False, allow_nan=False,
        ).encode("utf-8", errors="strict")
    except (TypeError, ValueError, UnicodeEncodeError, RecursionError) as exc:
        raise ValueError("payload cannot be represented as canonical strict JSON") from exc
    return hashlib.sha256(encoded).hexdigest()


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def calculate_retry_delay(attempt: int, *, base_seconds: float = 2.0,
                          max_seconds: float = 300.0, jitter: float = 0.2) -> float:
    if attempt < 1:
        raise ValueError("attempt must be >= 1")
    if base_seconds < 0 or max_seconds < 0 or not 0 <= jitter <= 1:
        raise ValueError("invalid retry backoff bounds")
    raw = min(max_seconds, base_seconds * (2 ** (attempt - 1)))
    return max(0.0, raw * random.uniform(1 - jitter, 1 + jitter))


@dataclass(frozen=True)
class TaskLease:
    task_id: str
    task_type: str
    payload: dict
    payload_hash: str
    attempts: int
    max_attempts: int
    worker_id: str
    lease_token: str
    lease_generation: int
    lease_expires_at: datetime


def _dead_letter(db: Session, *, task: Task, failure_code: str, summary: str, actor_id: str, now: datetime) -> None:
    existing = db.scalar(select(DeadLetter).where(DeadLetter.task_id == task.id))
    if existing is None:
        db.add(DeadLetter(task_id=task.id, failure_code=failure_code,
                          error_summary=summary[:1000], attempts=task.attempts,
                          quarantined_at=now, status="quarantined"))
        _audit(db, actor_id=actor_id, action="task.dead_letter", task=task,
               details={"failure_code": failure_code, "attempts": task.attempts})


def _audit(db: Session, *, actor_id: str, action: str, task: Task, details: dict | None = None) -> None:
    # Audit is deliberately in the caller's transaction: failure aborts the state change.
    db.add(AuditEvent(actor_id=actor_id, action=action, resource_type="task",
                      resource_id=task.id, details=details or {}))


def enqueue_task(db: Session, *, task_type: str, payload: dict,
                 project_id: str | None = None, run_id: str | None = None,
                 priority: int = 50, max_attempts: int = 3,
                 idempotency_key: str | None = None,
                 available_at: datetime | None = None, actor_id: str = "system") -> Task:
    if not task_type or len(task_type) > 100:
        raise ValueError("task_type must contain 1..100 characters")
    validate_json_object(payload, field="payload")
    if not 1 <= max_attempts <= 20:
        raise ValueError("max_attempts must be between 1 and 20")
    if idempotency_key is not None and not 1 <= len(idempotency_key) <= 200:
        raise ValueError("idempotency_key must contain 1..200 characters")
    digest = canonical_payload_hash(payload)
    task = Task(task_type=task_type, payload=payload, payload_hash=digest,
                project_id=project_id, run_id=run_id, priority=priority,
                max_attempts=max_attempts, idempotency_key=idempotency_key,
                available_at=utc_now(available_at))
    if idempotency_key is None:
        db.add(task)
        db.flush()
        _audit(db, actor_id=actor_id, action="task.enqueue", task=task,
               details={"task_type": task_type, "payload_hash": digest})
        db.flush()
        return task
    try:
        with db.begin_nested():
            db.add(task)
            db.flush()
        _audit(db, actor_id=actor_id, action="task.enqueue", task=task,
               details={"task_type": task_type, "payload_hash": digest})
        db.flush()
        return task
    except IntegrityError:
        existing = db.scalar(select(Task).where(Task.idempotency_key == idempotency_key))
        if existing is None:
            raise
        if (existing.task_type != task_type or existing.payload_hash != digest
                or existing.project_id != project_id or existing.run_id != run_id):
            raise ValueError("idempotency_key is already bound to a different task")
        return existing


def recover_expired_tasks(db: Session, *, now: datetime | None = None, limit: int = 100,
                          actor_id: str = "recovery") -> int:
    if not 1 <= limit <= 1000:
        raise ValueError("limit must be between 1 and 1000")
    current = utc_now(now)
    expired = db.scalars(
        select(Task).where(Task.status == "running", Task.lease_expires_at <= current)
        .order_by(Task.lease_expires_at.asc(), Task.created_at.asc())
        .with_for_update(skip_locked=True).limit(limit)
    ).all()
    for task in expired:
        old_generation = task.lease_generation
        task.status = "cancelled" if task.cancel_requested_at else ("queued" if task.attempts < task.max_attempts else "failed")
        if task.status == "cancelled":
            task.cancelled_at = current
        task.available_at = (current + timedelta(seconds=calculate_retry_delay(task.attempts))
                             if task.status == "queued" else current)
        task.error = task.error or "worker lease expired"
        task.failure_code = None if task.status == "cancelled" else "LEASE_EXPIRED"
        if task.status == "failed":
            _dead_letter(db, task=task, failure_code="LEASE_EXPIRED",
                         summary="worker lease expired after maximum attempts",
                         actor_id=actor_id, now=current)
        task.claimed_by = None
        task.lease_token_hash = None
        task.lease_expires_at = None
        task.heartbeat_at = None
        task.lease_generation += 1
        task.updated_at = current
        _audit(db, actor_id=actor_id, action="task.lease.expired", task=task,
               details={"previous_generation": old_generation, "new_status": task.status})
    db.flush()
    return len(expired)


def claim_next_task(db: Session, worker_id: str, *, lease_seconds: int = 60,
                    task_type: str | None = None, now: datetime | None = None) -> TaskLease | None:
    if not worker_id or len(worker_id) > 160:
        raise ValueError("worker_id must contain 1..160 characters")
    if not 5 <= lease_seconds <= 3600:
        raise ValueError("lease_seconds must be between 5 and 3600")
    current = utc_now(now)
    recover_expired_tasks(db, now=current)
    query = select(Task).where(Task.status == "queued", Task.available_at <= current,
                               Task.attempts < Task.max_attempts)
    if task_type is not None:
        if not task_type or len(task_type) > 100:
            raise ValueError("task_type must contain 1..100 characters")
        query = query.where(Task.task_type == task_type)
    task = db.scalar(query.order_by(Task.priority.desc(), Task.available_at.asc(), Task.created_at.asc())
                     .with_for_update(skip_locked=True).limit(1))
    if task is None:
        return None
    token = secrets.token_urlsafe(32)
    task.status = "running"
    task.claimed_by = worker_id
    task.attempts += 1
    task.lease_generation += 1
    task.lease_token_hash = _token_hash(token)
    task.lease_expires_at = current + timedelta(seconds=lease_seconds)
    task.heartbeat_at = current
    task.updated_at = current
    _audit(db, actor_id=worker_id, action="task.lease.claim", task=task,
           details={"lease_generation": task.lease_generation, "attempt": task.attempts})
    db.flush()
    return TaskLease(task_id=task.id, task_type=task.task_type, payload=task.payload,
                     payload_hash=task.payload_hash, attempts=task.attempts,
                     max_attempts=task.max_attempts, worker_id=worker_id,
                     lease_token=token, lease_generation=task.lease_generation,
                     lease_expires_at=task.lease_expires_at)


def heartbeat_task(db: Session, task_id: str, worker_id: str, lease_token: str,
                   lease_generation: int, *, lease_seconds: int = 60,
                   now: datetime | None = None) -> bool:
    if not 5 <= lease_seconds <= 3600:
        raise ValueError("lease_seconds must be between 5 and 3600")
    current = utc_now(now)
    row = db.scalar(select(Task).where(Task.id == task_id, Task.status == "running",
        Task.claimed_by == worker_id, Task.lease_token_hash == _token_hash(lease_token),
        Task.lease_generation == lease_generation, Task.lease_expires_at > current).with_for_update())
    if row is None:
        return False
    row.heartbeat_at = current
    row.lease_expires_at = current + timedelta(seconds=lease_seconds)
    row.updated_at = current
    _audit(db, actor_id=worker_id, action="task.lease.heartbeat", task=row,
           details={"lease_generation": lease_generation})
    db.flush()
    return True


def finish_task(db: Session, task_id: str, *, worker_id: str, lease_token: str,
                lease_generation: int, result: dict | None = None, error: str | None = None,
                retry_delay_seconds: float | None = None, retryable: bool = True,
                failure_code: str = "HANDLER_ERROR", now: datetime | None = None) -> str:
    if not worker_id or not lease_token or lease_generation < 1:
        raise ValueError("valid worker_id, lease_token and lease_generation are required")
    if result is not None:
        validate_json_object(result, field="result")
    if not isinstance(retryable, bool):
        raise ValueError("retryable must be a boolean")
    if not isinstance(failure_code, str) or not re.fullmatch(r"[A-Z0-9_.-]{1,80}", failure_code):
        raise ValueError("failure_code must be a safe uppercase code (1..80 characters)")
    if error is not None and not isinstance(error, str):
        raise ValueError("error must be a string or None")
    current = utc_now(now)
    values: dict = {"claimed_by": None, "lease_token_hash": None,
                    "lease_expires_at": None, "heartbeat_at": None, "updated_at": current}
    task = db.scalar(select(Task).where(Task.id == task_id).with_for_update())
    if task is None:
        raise ValueError("task not found")
    if task.cancel_requested_at is not None:
        values.update(status="cancelled", cancelled_at=current, error=None, failure_code=None)
        outcome = "cancelled"
    elif error is not None:
        delay = calculate_retry_delay(task.attempts) if retry_delay_seconds is None else max(0.0, min(float(retry_delay_seconds), 86400.0))
        can_retry = retryable and task.attempts < task.max_attempts
        values.update(status="queued" if can_retry else "failed",
                      error=error[:4000], failure_code=failure_code,
                      available_at=current + timedelta(seconds=delay) if can_retry else current)
        outcome = values["status"]
    else:
        values.update(status="completed", result=result or {}, error=None, failure_code=None)
        outcome = "completed"
    changed = db.execute(update(Task).where(
        Task.id == task_id, Task.status == "running", Task.claimed_by == worker_id,
        Task.lease_token_hash == _token_hash(lease_token),
        Task.lease_generation == lease_generation, Task.lease_expires_at > current
    ).values(**values).execution_options(synchronize_session=False))
    if changed.rowcount != 1:
        raise ValueError("task lease is lost, expired, or fenced by a newer worker")
    task = db.get(Task, task_id)
    assert task is not None
    if outcome == "failed":
        _dead_letter(db, task=task, failure_code=failure_code,
                     summary=error or failure_code, actor_id=worker_id, now=current)
    _audit(db, actor_id=worker_id, action="task.lease.finish", task=task,
           details={"lease_generation": lease_generation, "outcome": outcome,
                    "failure_code": failure_code if error is not None else None})
    db.flush()
    return outcome



def cancel_task(db: Session, task_id: str, *, actor_id: str, now: datetime | None = None) -> str:
    """Request durable cancellation; queued tasks cancel immediately, running tasks cooperatively."""
    if not actor_id or len(actor_id) > 160:
        raise ValueError("actor_id must contain 1..160 characters")
    current = utc_now(now)
    task = db.scalar(select(Task).where(Task.id == task_id).with_for_update())
    if task is None:
        raise ValueError("task not found")
    if task.status in {"completed", "failed", "cancelled"}:
        return task.status
    if task.status == "queued":
        task.status = "cancelled"
        task.cancelled_at = current
        task.error = None
    elif task.status == "running":
        task.cancel_requested_at = task.cancel_requested_at or current
    task.updated_at = current
    _audit(db, actor_id=actor_id, action="task.cancel.request", task=task,
           details={"status": task.status, "cooperative": task.status == "running"})
    db.flush()
    return "cancel_requested" if task.status == "running" else task.status


def task_cancellation_requested(db: Session, task_id: str) -> bool:
    """Read the durable cancellation flag for a currently leased task."""
    task = db.get(Task, task_id)
    return bool(task and task.status == "running" and task.cancel_requested_at is not None)
