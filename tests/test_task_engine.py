from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app_factory.persistence.base import Base
from app_factory.persistence.models import AuditEvent, DeadLetter, Task
from app_factory.task_engine import (
    claim_next_task, enqueue_task, finish_task, heartbeat_task,
    recover_expired_tasks,
    utc_now,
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


def test_expired_lease_recovery_fences_stale_worker(factory, monkeypatch):
    start = datetime(2026, 12, 3, tzinfo=timezone.utc)
    monkeypatch.setattr("app_factory.task_engine.calculate_retry_delay", lambda attempt: 1.0)
    with factory.begin() as db:
        enqueue_task(db, task_type="unit", payload={}, max_attempts=3, available_at=start)
    with factory.begin() as db:
        old = claim_next_task(db, "worker-old", lease_seconds=5, now=start)
    with factory.begin() as db:
        assert recover_expired_tasks(db, now=start + timedelta(seconds=6)) == 1
    with factory.begin() as db:
        new = claim_next_task(db, "worker-new", lease_seconds=30, now=start + timedelta(seconds=8))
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


def test_naive_datetime_inputs_are_normalized_to_utc():
    naive = datetime(2026, 12, 3, 12, 30)
    normalized = utc_now(naive)
    assert normalized.tzinfo is timezone.utc
    assert normalized.hour == 12
    aware = datetime(2026, 12, 3, 12, 30, tzinfo=timezone(timedelta(hours=2)))
    assert utc_now(aware).hour == 10


def test_empty_error_string_is_failure_and_terminal_attempt_is_quarantined(factory):
    with factory.begin() as db:
        task = enqueue_task(db, task_type="unit", payload={}, max_attempts=1)
        task_id = task.id
    with factory.begin() as db:
        lease = claim_next_task(db, "worker")
    with factory.begin() as db:
        assert finish_task(db, task_id, worker_id="worker", lease_token=lease.lease_token,
                           lease_generation=lease.lease_generation, error="",
                           failure_code="EMPTY_ERROR") == "failed"
    with factory() as db:
        task = db.get(Task, task_id)
        letter = db.scalar(select(DeadLetter).where(DeadLetter.task_id == task_id))
        assert task.status == "failed"
        assert task.failure_code == "EMPTY_ERROR"
        assert letter is not None and letter.status == "quarantined"


def test_non_retryable_failure_is_quarantined_without_retry(factory):
    with factory.begin() as db:
        task = enqueue_task(db, task_type="unit", payload={}, max_attempts=5)
        task_id = task.id
    with factory.begin() as db:
        lease = claim_next_task(db, "worker")
    with factory.begin() as db:
        assert finish_task(db, task_id, worker_id="worker", lease_token=lease.lease_token,
                           lease_generation=lease.lease_generation, error="policy denied",
                           retryable=False, failure_code="POLICY_REJECTED") == "failed"
    with factory() as db:
        task = db.get(Task, task_id)
        letter = db.scalar(select(DeadLetter).where(DeadLetter.task_id == task_id))
        assert task.attempts == 1 and task.status == "failed"
        assert letter.failure_code == "POLICY_REJECTED"


def test_expired_leases_use_backoff_and_eventually_enter_dead_letter(factory, monkeypatch):
    start = datetime(2026, 12, 3, tzinfo=timezone.utc)
    monkeypatch.setattr("app_factory.task_engine.calculate_retry_delay", lambda attempt: 7.0)
    with factory.begin() as db:
        task = enqueue_task(db, task_type="unit", payload={}, max_attempts=2, available_at=start)
        task_id = task.id
    with factory.begin() as db:
        claim_next_task(db, "worker-1", lease_seconds=5, now=start)
    with factory.begin() as db:
        assert recover_expired_tasks(db, now=start + timedelta(seconds=6)) == 1
    with factory() as db:
        task = db.get(Task, task_id)
        assert task.status == "queued"
        assert utc_now(task.available_at) == start + timedelta(seconds=13)
        assert db.scalar(select(DeadLetter).where(DeadLetter.task_id == task_id)) is None
    with factory.begin() as db:
        claim_next_task(db, "worker-2", lease_seconds=5, now=start + timedelta(seconds=14))
    with factory.begin() as db:
        assert recover_expired_tasks(db, now=start + timedelta(seconds=20)) == 1
    with factory() as db:
        task = db.get(Task, task_id)
        letter = db.scalar(select(DeadLetter).where(DeadLetter.task_id == task_id))
        assert task.status == "failed"
        assert letter is not None and letter.failure_code == "LEASE_EXPIRED"


@pytest.mark.parametrize("bad_value", [
    float("nan"), float("inf"), float("-inf"),
    {1: "non-string key"}, {"nested": {False: "non-string key"}},
    {"tuple": (1, 2)}, {"set": {1, 2}}, {"bytes": b"not-json"},
    {"object": object()}, {"nul": "\\x00"}, {"\\x00": "nul key"},
])
def test_enqueue_rejects_values_outside_strict_json(factory, bad_value):
    with factory.begin() as db:
        with pytest.raises(ValueError, match="strict JSON|non-finite|non-string|non-JSON|NUL"):
            enqueue_task(db, task_type="strict-json", payload={"value": bad_value})
    with factory() as db:
        assert db.scalar(select(Task)) is None


def test_enqueue_rejects_circular_payload(factory):
    payload = {}
    payload["self"] = payload
    with factory.begin() as db:
        with pytest.raises(ValueError, match="circular reference"):
            enqueue_task(db, task_type="strict-json", payload=payload)
    with factory() as db:
        assert db.scalar(select(Task)) is None


def test_finish_rejects_invalid_result_before_task_state_mutation(factory):
    with factory.begin() as db:
        task = enqueue_task(db, task_type="strict-json", payload={})
        task_id = task.id
    with factory.begin() as db:
        lease = claim_next_task(db, "strict-json-worker")
    with factory.begin() as db:
        with pytest.raises(ValueError, match="non-finite"):
            finish_task(db, task_id, worker_id=lease.worker_id,
                        lease_token=lease.lease_token,
                        lease_generation=lease.lease_generation,
                        result={"nested": [1, float("nan")]})
    with factory() as db:
        stored = db.get(Task, task_id)
        assert stored.status == "running"
        assert stored.lease_generation == lease.lease_generation
