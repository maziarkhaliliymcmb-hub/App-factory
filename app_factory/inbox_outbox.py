"""Durable inbox/outbox primitives with idempotency and lease fencing.

Callers own SQLAlchemy transactions. Inbound acceptance and Task enqueue are
atomic; outbound delivery is at-least-once and consumers must be idempotent.
"""
from __future__ import annotations

import hashlib
import re
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app_factory.persistence.models import AuditEvent, InboxMessage, OutboxMessage
from app_factory.task_engine import calculate_retry_delay, enqueue_task, utc_now

_SAFE_CODE = re.compile(r"^[A-Z0-9_.-]{1,80}$")


def _hash(value: dict) -> str:
    from app_factory.task_engine import canonical_payload_hash
    return canonical_payload_hash(value)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _audit(db: Session, *, actor: str, action: str, resource_type: str,
           resource_id: str, details: dict) -> None:
    db.add(AuditEvent(actor_id=actor, action=action, resource_type=resource_type,
                      resource_id=resource_id, details=details))


def accept_inbound(
    db: Session, *, source: str, external_message_id: str, task_type: str,
    payload: dict, project_id: str | None = None, run_id: str | None = None,
    actor_id: str = "inbox",
) -> tuple[str, bool]:
    """Atomically persist an inbound dedupe record and its Task.

    Returns (task_id, created). Reuse of a source/message key with different
    content or routing is rejected rather than silently treated as a duplicate.
    """
    if not isinstance(source, str) or not 1 <= len(source) <= 120:
        raise ValueError("source must contain 1..120 characters")
    if not isinstance(external_message_id, str) or not 1 <= len(external_message_id) <= 200:
        raise ValueError("external_message_id must contain 1..200 characters")
    if not isinstance(payload, dict):
        raise ValueError("payload must be a JSON object")
    digest = _hash({"task_type": task_type, "payload": payload,
                    "project_id": project_id, "run_id": run_id})
    existing = db.scalar(select(InboxMessage).where(
        InboxMessage.source == source,
        InboxMessage.external_message_id == external_message_id,
    ))
    if existing is not None:
        if existing.payload_hash != digest:
            raise ValueError("inbound message key is already bound to different content or routing")
        return existing.task_id, False
    key = "inbox:" + hashlib.sha256(f"{source}:{external_message_id}".encode()).hexdigest()
    task = enqueue_task(db, task_type=task_type, payload=payload, project_id=project_id,
                        run_id=run_id, idempotency_key=key, actor_id=actor_id)
    row = InboxMessage(source=source, external_message_id=external_message_id,
                       payload_hash=digest, task_id=task.id)
    try:
        with db.begin_nested():
            db.add(row)
            db.flush()
        _audit(db, actor=actor_id, action="inbox.accept", resource_type="inbox",
               resource_id=row.id, details={"source": source, "task_id": task.id,
                                            "payload_hash": digest})
        db.flush()
        return task.id, True
    except IntegrityError:
        existing = db.scalar(select(InboxMessage).where(
            InboxMessage.source == source,
            InboxMessage.external_message_id == external_message_id,
        ))
        if existing is None:
            raise
        if existing.payload_hash != digest:
            raise ValueError("inbound message key is already bound to different content or routing")
        return existing.task_id, False


@dataclass(frozen=True)
class OutboxLease:
    outbox_id: str
    destination: str
    event_type: str
    payload: dict
    idempotency_key: str
    worker_id: str
    lease_token: str
    lease_generation: int
    attempts: int
    max_attempts: int


def enqueue_outbound(
    db: Session, *, destination: str, event_type: str, payload: dict,
    idempotency_key: str, max_attempts: int = 8,
    available_at: datetime | None = None, actor_id: str = "outbox",
) -> str:
    if not destination or len(destination) > 200:
        raise ValueError("destination must contain 1..200 characters")
    if not event_type or len(event_type) > 120:
        raise ValueError("event_type must contain 1..120 characters")
    if not isinstance(payload, dict):
        raise ValueError("payload must be a JSON object")
    if not idempotency_key or len(idempotency_key) > 200:
        raise ValueError("idempotency_key must contain 1..200 characters")
    if not 1 <= max_attempts <= 20:
        raise ValueError("max_attempts must be between 1 and 20")
    digest = _hash({"destination": destination, "event_type": event_type, "payload": payload})
    row = OutboxMessage(destination=destination, event_type=event_type, payload=payload,
                        payload_hash=digest, idempotency_key=idempotency_key,
                        max_attempts=max_attempts, available_at=utc_now(available_at))
    try:
        with db.begin_nested():
            db.add(row)
            db.flush()
        _audit(db, actor=actor_id, action="outbox.enqueue", resource_type="outbox",
               resource_id=row.id, details={"destination": destination, "payload_hash": digest})
        db.flush()
        return row.id
    except IntegrityError:
        existing = db.scalar(select(OutboxMessage).where(
            OutboxMessage.idempotency_key == idempotency_key))
        if existing is None:
            raise
        if existing.payload_hash != digest:
            raise ValueError("outbox idempotency key is already bound to different content")
        return existing.id


def claim_outbound(db: Session, worker_id: str, *, lease_seconds: int = 60,
                   now: datetime | None = None) -> OutboxLease | None:
    if not worker_id or len(worker_id) > 160:
        raise ValueError("worker_id must contain 1..160 characters")
    if not 5 <= lease_seconds <= 3600:
        raise ValueError("lease_seconds must be between 5 and 3600")
    current = utc_now(now)
    expired = db.scalars(select(OutboxMessage).where(
        OutboxMessage.status == "leased", OutboxMessage.lease_expires_at <= current
    ).with_for_update(skip_locked=True).limit(100)).all()
    for row in expired:
        old_generation = row.lease_generation
        can_retry = row.attempts < row.max_attempts
        backoff_seconds = calculate_retry_delay(row.attempts) if can_retry else 0.0
        row.status = "pending" if can_retry else "failed"
        row.available_at = current + timedelta(seconds=backoff_seconds) if can_retry else current
        row.claimed_by = None
        row.lease_token_hash = None
        row.lease_expires_at = None
        row.lease_generation += 1
        row.updated_at = current
        row.last_error_code = "LEASE_EXPIRED"
        _audit(db, actor="outbox-recovery", action="outbox.lease.expired",
               resource_type="outbox", resource_id=row.id,
               details={"new_status": row.status, "lease_generation": row.lease_generation,
                        "previous_generation": old_generation, "attempts": row.attempts,
                        "backoff_seconds": backoff_seconds})
    row = db.scalar(select(OutboxMessage).where(
        OutboxMessage.status == "pending", OutboxMessage.available_at <= current
    ).order_by(OutboxMessage.available_at.asc(), OutboxMessage.created_at.asc())
     .with_for_update(skip_locked=True).limit(1))
    if row is None:
        db.flush()
        return None
    token = secrets.token_urlsafe(32)
    row.status = "leased"
    row.claimed_by = worker_id
    row.attempts += 1
    row.lease_generation += 1
    row.lease_token_hash = _token_hash(token)
    row.lease_expires_at = current + timedelta(seconds=lease_seconds)
    row.updated_at = current
    _audit(db, actor=worker_id, action="outbox.lease.claim", resource_type="outbox",
           resource_id=row.id, details={"lease_generation": row.lease_generation,
                                        "attempt": row.attempts})
    db.flush()
    return OutboxLease(row.id, row.destination, row.event_type, row.payload,
                       row.idempotency_key, worker_id, token, row.lease_generation,
                       row.attempts, row.max_attempts)


def _leased_row(db: Session, lease: OutboxLease, now: datetime | None = None) -> OutboxMessage:
    current = utc_now(now)
    row = db.scalar(select(OutboxMessage).where(
        OutboxMessage.id == lease.outbox_id,
        OutboxMessage.status == "leased",
        OutboxMessage.claimed_by == lease.worker_id,
        OutboxMessage.lease_token_hash == _token_hash(lease.lease_token),
        OutboxMessage.lease_generation == lease.lease_generation,
        OutboxMessage.lease_expires_at > current,
    ).with_for_update())
    if row is None:
        raise ValueError("outbox lease is lost, expired, or fenced")
    return row


def acknowledge_outbound(db: Session, lease: OutboxLease, *, now: datetime | None = None) -> str:
    row = _leased_row(db, lease, now)
    current = utc_now(now)
    row.status = "delivered"
    row.delivered_at = current
    row.claimed_by = None
    row.lease_token_hash = None
    row.lease_expires_at = None
    row.updated_at = current
    _audit(db, actor=lease.worker_id, action="outbox.delivered", resource_type="outbox",
           resource_id=row.id, details={"lease_generation": lease.lease_generation})
    db.flush()
    return row.status


def retry_outbound(db: Session, lease: OutboxLease, *, error_code: str,
                   retry_delay_seconds: float = 5.0, now: datetime | None = None) -> str:
    if not isinstance(error_code, str) or not _SAFE_CODE.fullmatch(error_code):
        raise ValueError("error_code must be a safe uppercase code (1..80 characters)")
    if retry_delay_seconds < 0:
        raise ValueError("retry_delay_seconds must be >= 0")
    row = _leased_row(db, lease, now)
    current = utc_now(now)
    row.status = "pending" if row.attempts < row.max_attempts else "failed"
    row.available_at = current + timedelta(seconds=min(float(retry_delay_seconds), 86400.0))
    row.last_error_code = error_code
    row.claimed_by = None
    row.lease_token_hash = None
    row.lease_expires_at = None
    row.updated_at = current
    _audit(db, actor=lease.worker_id, action="outbox.retry", resource_type="outbox",
           resource_id=row.id, details={"error_code": error_code, "new_status": row.status})
    db.flush()
    return row.status
