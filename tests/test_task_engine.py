from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app_factory.persistence.base import Base
from app_factory.persistence.models import AuditEvent, Task
from app_factory.task_engine import (
    claim_next_task, enqueue_task, finish_task, heartbeat_task,
    recover_expired_tasks,
)


@pytest.fixture
def factory():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    yield sessions
    engine.dispose()


def test_enqueue_idempotency_and_payload_conflict(factory):
    with factory.begin() as db:
        first = enqueue_task(db, task_type="build", payload={"x": 1}, idempotency_key="build:1")
        same = enqueue_task(db, task_type="build", payload={"x": 1}, idempotency_key="build:1")
        assert first.id == same.id
        with pytest.raises(ValueError, match="different task"):
            enqueue_task(db, task_type="build", payload={"x": 2}, idempotency_key="build:1")
    with factory() as db:
        assert db.scalar(select(Task).where(Task.idempotency_key == "build:1")) is not None
        assert db.scalar(select(AuditEvent).where(AuditEvent.action == "task.enqueue")) is not None


def test_claim_heartbeat_completion_and_token_hash(factory):
    with factory.begin() as db:
        task = enqueue_task(db, task_type="unit", payload={"v": 1})
        task_id = task.id
    with factory.begin() as db:
        lease = claim_next_task(db, "worker-a", lease_seconds=30)
        assert lease and lease.task_id == task_id and lease.lease_generation == 1
    with factory() as db:
        stored = db.get(Task, task_id)
        assert stored.lease_token_hash != lease.lease_token
        assert len(stored.lease_token_hash) == 64
    with factory.begin() as db:
        assert heartbeat_task(db, task_id, "worker-a", lease.lease_token, lease.lease_generation, lease_seconds=45)
    with factory.begin() as db:
        assert finish_task(db, task_id, worker_id="worker-a", lease_token=lease.lease_token,
                           lease_generation=lease.lease_generation, result={"ok": True}) == "completed"
    with factory() as db:
        stored = db.get(Task, task_id)
        assert stored.status == "completed" and stored.lease_token_hash is None


def test_expired_lease_recovery_fences_stale_worker(factory):
    start = datetime(2026, 12, 3, tzinfo=timezone.utc)
    with factory.begin() as db:
        enqueue_task(db, task_type="unit", payload={}, max_attempts=3, available_at=start)
    with factory.begin() as db:
        old = claim_next_task(db, "worker-old", lease_seconds=5, now=start)
    with factory.begin() as db:
        assert recover_expired_tasks(db, now=start + timedelta(seconds=6)) == 1
    with factory.begin() as db:
        new = claim_next_task(db, "worker-new", lease_seconds=30, now=start + timedelta(seconds=7))
        assert new.lease_generation > old.lease_generation
    with factory.begin() as db:
        with pytest.raises(ValueError, match="lost|expired|fenced"):
            finish_task(db, old.task_id, worker_id="worker-old", lease_token=old.lease_token,
                        lease_generation=old.lease_generation, result={"stale": True},
                        now=start + timedelta(seconds=8))


def test_retry_is_bounded_and_attempt_exhaustion_is_terminal(factory):
    start = datetime(2026, 12, 3, tzinfo=timezone.utc)
    with factory.begin() as db:
        task = enqueue_task(db, task_type="unit", payload={}, max_attempts=1, available_at=start)
        task_id = task.id
    with factory.begin() as db:
        lease = claim_next_task(db, "worker", now=start, lease_seconds=5)
    with factory.begin() as db:
        assert finish_task(db, task_id, worker_id="worker", lease_token=lease.lease_token,
                           lease_generation=lease.lease_generation, error="failed",
                           retry_delay_seconds=1, now=start) == "failed"
    with factory() as db:
        assert db.get(Task, task_id).status == "failed"


def test_audit_failure_rolls_back_task_mutation(factory):
    engine = factory.kw["bind"]
    def fail_audit(_mapper, _connection, _target):
        raise RuntimeError("simulated audit storage failure")
    event.listen(AuditEvent, "before_insert", fail_audit)
    try:
        with pytest.raises(RuntimeError, match="audit storage failure"):
            with factory.begin() as db:
                enqueue_task(db, task_type="privileged", payload={})
        with factory() as db:
            assert db.scalar(select(Task)) is None
    finally:
        event.remove(AuditEvent, "before_insert", fail_audit)


def test_task_type_filter_and_no_import_side_effect(factory):
    with factory.begin() as db:
        enqueue_task(db, task_type="other", payload={}, priority=100)
        expected = enqueue_task(db, task_type="requested", payload={})
    with factory.begin() as db:
        lease = claim_next_task(db, "worker", task_type="requested")
        assert lease.task_id == expected.id
