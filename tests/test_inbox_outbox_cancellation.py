from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app_factory.inbox_outbox import (
    accept_inbound, acknowledge_outbound, claim_outbound, enqueue_outbound,
    retry_outbound,
)
from app_factory.persistence.base import Base
from app_factory.persistence.models import InboxMessage, OutboxMessage, Task
from app_factory.task_engine import cancel_task, claim_next_task, finish_task


@pytest.fixture
def factory():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    yield sessions
    engine.dispose()


def test_inbound_acceptance_is_atomic_idempotent_and_rejects_key_reuse(factory):
    with factory.begin() as db:
        task_id, created = accept_inbound(
            db, source="telegram", external_message_id="update-7",
            task_type="telegram.inbound", payload={"text": "hello"},
        )
        assert created is True
    with factory.begin() as db:
        duplicate_id, created = accept_inbound(
            db, source="telegram", external_message_id="update-7",
            task_type="telegram.inbound", payload={"text": "hello"},
        )
        assert duplicate_id == task_id
        assert created is False
    with factory.begin() as db:
        with pytest.raises(ValueError, match="different content"):
            accept_inbound(
                db, source="telegram", external_message_id="update-7",
                task_type="telegram.inbound", payload={"text": "changed"},
            )
    with factory() as db:
        assert len(db.scalars(select(InboxMessage)).all()) == 1
        assert len(db.scalars(select(Task)).all()) == 1


def test_outbox_idempotency_claim_ack_and_fencing(factory):
    with factory.begin() as db:
        first = enqueue_outbound(db, destination="telegram:owner", event_type="reply",
                                 payload={"text": "done"}, idempotency_key="reply:1")
        duplicate = enqueue_outbound(db, destination="telegram:owner", event_type="reply",
                                     payload={"text": "done"}, idempotency_key="reply:1")
        assert first == duplicate
    with factory.begin() as db:
        lease = claim_outbound(db, "delivery-worker", lease_seconds=30)
    assert lease is not None
    with factory.begin() as db:
        assert acknowledge_outbound(db, lease) == "delivered"
    with factory() as db:
        row = db.get(OutboxMessage, first)
        assert row.status == "delivered"
        assert row.lease_token_hash is None


def test_outbox_rejects_idempotency_conflict_and_untrusted_error_code(factory):
    with factory.begin() as db:
        enqueue_outbound(db, destination="webhook:a", event_type="event",
                         payload={"v": 1}, idempotency_key="event:1")
    with factory.begin() as db:
        with pytest.raises(ValueError, match="different content"):
            enqueue_outbound(db, destination="webhook:a", event_type="event",
                             payload={"v": 2}, idempotency_key="event:1")
        lease = claim_outbound(db, "worker", lease_seconds=30)
    with factory.begin() as db:
        with pytest.raises(ValueError, match="safe uppercase"):
            retry_outbound(db, lease, error_code="token=secret")


def test_outbox_retry_is_bounded_and_stale_lease_is_rejected(factory):
    start = datetime(2026, 12, 3, tzinfo=timezone.utc)
    with factory.begin() as db:
        outbox_id = enqueue_outbound(db, destination="webhook:a", event_type="event",
                                     payload={}, idempotency_key="event:2", max_attempts=1,
                                     available_at=start)
    with factory.begin() as db:
        lease = claim_outbound(db, "worker", lease_seconds=5, now=start)
    with factory.begin() as db:
        assert retry_outbound(db, lease, error_code="REMOTE_BUSY",
                              retry_delay_seconds=0, now=start) == "failed"
    with factory() as db:
        assert db.get(OutboxMessage, outbox_id).status == "failed"
    with factory.begin() as db:
        with pytest.raises(ValueError, match="lost, expired, or fenced"):
            acknowledge_outbound(db, lease, now=start + timedelta(seconds=1))


def test_queued_task_cancels_immediately(factory):
    with factory.begin() as db:
        from app_factory.task_engine import enqueue_task
        task = enqueue_task(db, task_type="build", payload={})
        task_id = task.id
    with factory.begin() as db:
        assert cancel_task(db, task_id, actor_id="owner") == "cancelled"
    with factory() as db:
        assert db.get(Task, task_id).status == "cancelled"


def test_running_task_cancellation_is_durable_and_fences_completion_as_cancelled(factory):
    with factory.begin() as db:
        from app_factory.task_engine import enqueue_task
        task = enqueue_task(db, task_type="build", payload={})
        task_id = task.id
    with factory.begin() as db:
        lease = claim_next_task(db, "worker", lease_seconds=30)
    with factory.begin() as db:
        assert cancel_task(db, task_id, actor_id="owner") == "cancel_requested"
    with factory.begin() as db:
        outcome = finish_task(db, task_id, worker_id=lease.worker_id,
                              lease_token=lease.lease_token,
                              lease_generation=lease.lease_generation,
                              result={"must_not_commit": True})
        assert outcome == "cancelled"
    with factory() as db:
        task = db.get(Task, task_id)
        assert task.status == "cancelled"
        assert task.result == {}
        assert task.cancelled_at is not None


def test_outbox_expired_lease_uses_backoff_before_reclaim(factory, monkeypatch):
    start = datetime(2026, 12, 3, tzinfo=timezone.utc)
    expiry_recovery = start + timedelta(seconds=6)
    monkeypatch.setattr("app_factory.inbox_outbox.calculate_retry_delay", lambda attempt: 17.5)
    with factory.begin() as db:
        outbox_id = enqueue_outbound(
            db, destination="webhook:backoff", event_type="event", payload={},
            idempotency_key="outbox-expiry-backoff", max_attempts=3, available_at=start,
        )
    with factory.begin() as db:
        first = claim_outbound(db, "worker-a", lease_seconds=5, now=start)
    assert first is not None
    with factory.begin() as db:
        assert claim_outbound(db, "worker-b", lease_seconds=5, now=expiry_recovery) is None
    with factory() as db:
        row = db.get(OutboxMessage, outbox_id)
        assert row.status == "pending"
        assert row.attempts == 1
        assert row.lease_generation == first.lease_generation + 1
        assert row.available_at.replace(tzinfo=timezone.utc) == expiry_recovery + timedelta(seconds=17.5)
        assert row.claimed_by is None
        assert row.lease_token_hash is None
        assert row.lease_expires_at is None
        assert row.last_error_code == "LEASE_EXPIRED"
    with factory.begin() as db:
        assert claim_outbound(db, "worker-c", lease_seconds=5,
                              now=expiry_recovery + timedelta(seconds=17)) is None
    with factory.begin() as db:
        second = claim_outbound(db, "worker-c", lease_seconds=5,
                                now=expiry_recovery + timedelta(seconds=18))
    assert second is not None
    assert second.outbox_id == outbox_id
    assert second.attempts == 2


def test_outbox_expired_lease_at_attempt_limit_becomes_terminal(factory):
    start = datetime(2026, 12, 3, tzinfo=timezone.utc)
    with factory.begin() as db:
        outbox_id = enqueue_outbound(
            db, destination="webhook:exhausted", event_type="event", payload={},
            idempotency_key="outbox-expiry-exhausted", max_attempts=1, available_at=start,
        )
    with factory.begin() as db:
        lease = claim_outbound(db, "worker-a", lease_seconds=5, now=start)
    assert lease is not None
    with factory.begin() as db:
        assert claim_outbound(db, "worker-b", lease_seconds=5,
                              now=start + timedelta(seconds=6)) is None
    with factory() as db:
        row = db.get(OutboxMessage, outbox_id)
        assert row.status == "failed"
        assert row.attempts == 1
        assert row.lease_generation == lease.lease_generation + 1
        assert row.last_error_code == "LEASE_EXPIRED"
        assert row.claimed_by is None
        assert row.lease_token_hash is None
        assert row.lease_expires_at is None


@pytest.mark.parametrize("bad_payload", [
    {"nested": float("nan")},
    {"nested": float("inf")},
    {"nested": {7: "non-string key"}},
    {"nested": (1, 2)},
    {"nested": {1, 2}},
    {"nested": "\\x00"},
])
def test_inbox_and_outbox_reject_non_strict_json_before_persisting(factory, bad_payload):
    with factory.begin() as db:
        with pytest.raises(ValueError):
            accept_inbound(db, source="strict", external_message_id="bad-1",
                           task_type="strict.inbound", payload=bad_payload)
    with factory.begin() as db:
        with pytest.raises(ValueError):
            enqueue_outbound(db, destination="strict", event_type="strict.event",
                             payload=bad_payload, idempotency_key="strict:bad-1")
    with factory() as db:
        assert db.scalar(select(InboxMessage)) is None
        assert db.scalar(select(OutboxMessage)) is None
        assert db.scalar(select(Task)) is None
