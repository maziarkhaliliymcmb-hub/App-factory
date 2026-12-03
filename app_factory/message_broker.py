"""Durable Message Broker contract backed by the App Factory Task Engine.

The adapter deliberately reuses the durable task queue instead of introducing
a second source of truth. All database mutations participate in the caller's
transaction. Delivery is at-least-once and must be handled idempotently.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from sqlalchemy.orm import Session

from app_factory.task_engine import (
    TaskLease,
    claim_next_task,
    enqueue_task,
    finish_task,
)


_FAILURE_CODE = re.compile(r"^[A-Z0-9_.-]{1,80}$")
_BROKER_TASK_TYPE_PREFIX = "mb:"


def _broker_task_type(message_type: str) -> str:
    if not isinstance(message_type, str) or not 1 <= len(message_type) <= 97:
        raise ValueError("message_type must contain 1..97 characters")
    return _BROKER_TASK_TYPE_PREFIX + message_type


@dataclass(frozen=True)
class MessageEnvelope:
    """Versioned, transport-neutral message envelope."""

    message_type: str
    payload: dict
    message_id: str
    project_id: str | None = None
    run_id: str | None = None
    priority: int = 50
    available_at: datetime | None = None
    schema_version: str = "1.0"

    def __post_init__(self) -> None:
        _broker_task_type(self.message_type)
        if not isinstance(self.message_id, str) or not 1 <= len(self.message_id) <= 200:
            raise ValueError("message_id must contain 1..200 characters")
        if not isinstance(self.payload, dict):
            raise ValueError("message payload must be a JSON object")
        if self.schema_version != "1.0":
            raise ValueError("unsupported message schema_version")
        if not isinstance(self.priority, int) or not -1000 <= self.priority <= 1000:
            raise ValueError("priority must be an integer between -1000 and 1000")


@dataclass(frozen=True)
class MessageDelivery:
    """A message plus the exact lease required to acknowledge its delivery."""

    task_id: str
    message_id: str
    message_type: str
    payload: dict
    worker_id: str
    lease_token: str
    lease_generation: int
    attempts: int
    max_attempts: int


class MessageBroker(Protocol):
    """Transport-neutral durable message broker interface."""

    def publish(self, db: Session, envelope: MessageEnvelope, *, actor_id: str = "system") -> str:
        ...

    def claim(
        self, db: Session, worker_id: str, *, lease_seconds: int = 60,
        message_type: str,
    ) -> MessageDelivery | None:
        ...

    def acknowledge(self, db: Session, delivery: MessageDelivery, *, result: dict | None = None) -> str:
        ...

    def retry(
        self, db: Session, delivery: MessageDelivery, *, failure_code: str,
        retry_delay_seconds: float | None = None,
    ) -> str:
        ...


class DatabaseTaskBroker:
    """Initial broker adapter using af_tasks as its durable queue and ledger.

    This is an adapter, not a second queue implementation. The Task Engine
    remains authoritative for idempotency, leases, fencing, retry and audit.
    """

    def publish(self, db: Session, envelope: MessageEnvelope, *, actor_id: str = "system") -> str:
        task = enqueue_task(
            db,
            task_type=_broker_task_type(envelope.message_type),
            payload={
                "schema_version": envelope.schema_version,
                "message_type": envelope.message_type,
                "message_id": envelope.message_id,
                "body": envelope.payload,
            },
            project_id=envelope.project_id,
            run_id=envelope.run_id,
            priority=envelope.priority,
            idempotency_key="message:" + hashlib.sha256(envelope.message_id.encode("utf-8")).hexdigest(),
            available_at=envelope.available_at,
            actor_id=actor_id,
        )
        return task.id

    def claim(
        self, db: Session, worker_id: str, *, lease_seconds: int = 60,
        message_type: str | None = None,
    ) -> MessageDelivery | None:
        broker_task_type = _broker_task_type(message_type)
        lease: TaskLease | None = claim_next_task(
            db, worker_id, lease_seconds=lease_seconds, task_type=broker_task_type,
        )
        if lease is None:
            return None
        payload = lease.payload
        # Reject malformed persisted envelopes rather than silently reinterpret them.
        if (
            not isinstance(payload, dict)
            or payload.get("schema_version") != "1.0"
            or payload.get("message_type") != message_type
            or not isinstance(payload.get("message_id"), str)
            or not isinstance(payload.get("body"), dict)
        ):
            finish_task(
                db, lease.task_id, worker_id=lease.worker_id,
                lease_token=lease.lease_token,
                lease_generation=lease.lease_generation,
                error="broker_invalid_envelope",
                retry_delay_seconds=0,
            )
            return None
        return MessageDelivery(
            task_id=lease.task_id,
            message_id=payload["message_id"],
            message_type=payload["message_type"],
            payload=payload["body"],
            worker_id=lease.worker_id,
            lease_token=lease.lease_token,
            lease_generation=lease.lease_generation,
            attempts=lease.attempts,
            max_attempts=lease.max_attempts,
        )

    def acknowledge(self, db: Session, delivery: MessageDelivery, *, result: dict | None = None) -> str:
        return finish_task(
            db,
            delivery_task_id(delivery),
            worker_id=delivery.worker_id,
            lease_token=delivery.lease_token,
            lease_generation=delivery.lease_generation,
            result=result or {},
        )

    def retry(
        self, db: Session, delivery: MessageDelivery, *, failure_code: str,
        retry_delay_seconds: float | None = None,
    ) -> str:
        if not isinstance(failure_code, str) or not _FAILURE_CODE.fullmatch(failure_code):
            raise ValueError("failure_code must be a safe uppercase code (1..80 characters)")
        return finish_task(
            db,
            delivery_task_id(delivery),
            worker_id=delivery.worker_id,
            lease_token=delivery.lease_token,
            lease_generation=delivery.lease_generation,
            error=f"broker_retry:{failure_code}",
            retry_delay_seconds=retry_delay_seconds,
        )


def delivery_task_id(delivery: MessageDelivery) -> str:
    """Return the Task Engine identifier carried separately from message_id."""
    if not isinstance(delivery.task_id, str) or not delivery.task_id:
        raise ValueError("delivery is missing its durable task_id")
    return delivery.task_id
