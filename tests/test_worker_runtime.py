from __future__ import annotations

import threading
import time

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app_factory.persistence.base import Base
from app_factory.persistence.models import Task
from app_factory.task_engine import enqueue_task
from app_factory.worker_runtime import (
    TaskCancelled,
    TaskContext,
    WorkerRuntime,
    WorkerRuntimeConfig,
    NonRetryableTaskError,
    TaskTimedOut,
)


@pytest.fixture
def factory(tmp_path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'worker-runtime.db'}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    yield sessions
    engine.dispose()


def enqueue(factory, task_type="echo", payload=None, max_attempts=3):
    with factory.begin() as db:
        task = enqueue_task(
            db,
            task_type=task_type,
            payload=payload or {},
            max_attempts=max_attempts,
        )
        return task.id


def test_run_once_executes_only_registered_handler_and_completes(factory):
    task_id = enqueue(factory)
    runtime = WorkerRuntime(
        factory,
        {"echo": lambda payload, context: {"echo": payload, "task_id": context.task_id}},
        WorkerRuntimeConfig(enabled=True, heartbeat_interval_seconds=1, lease_seconds=10),
        worker_credentials={"test-worker": "test-worker-secret-001"},
    )

    assert runtime.is_running is False
    assert runtime.run_once("test-worker", credential="test-worker-secret-001") is True
    assert runtime.is_running is False
    with factory() as db:
        task = db.get(Task, task_id)
        assert task.status == "completed"
        assert task.result == {"echo": {}, "task_id": task_id}


def test_handler_failure_uses_task_engine_retry(factory):
    task_id = enqueue(factory, max_attempts=2)

    def fail(_payload, _context):
        raise RuntimeError("expected test failure")

    runtime = WorkerRuntime(
        factory,
        {"echo": fail},
        WorkerRuntimeConfig(enabled=True, heartbeat_interval_seconds=1, lease_seconds=10),
        worker_credentials={"test-worker": "test-worker-secret-001"},
    )
    assert runtime.run_once("test-worker", credential="test-worker-secret-001") is True

    with factory() as db:
        task = db.get(Task, task_id)
        assert task.status == "queued"
        assert task.attempts == 1
        assert "RuntimeError" in task.error
        assert "expected test failure" not in task.error


def test_heartbeat_renews_lease_during_long_handler(factory):
    task_id = enqueue(factory)

    observed_context = []

    def slow_handler(_payload, context):
        observed_context.append(context)
        time.sleep(6)
        return {"finished_after_initial_lease": True}

    runtime = WorkerRuntime(
        factory,
        {"echo": slow_handler},
        WorkerRuntimeConfig(
            enabled=True,
            lease_seconds=5,
            heartbeat_interval_seconds=1,
        ),
        worker_credentials={"heartbeat-test-worker": "heartbeat-secret-0001"},
    )
    assert runtime.run_once("heartbeat-test-worker", credential="heartbeat-secret-0001") is True
    assert observed_context[0].heartbeat_count >= 1

    with factory() as db:
        task = db.get(Task, task_id)
        assert task.status == "completed"
        assert task.result == {"finished_after_initial_lease": True}


def test_cooperative_cancel_requeues_task_and_stops_runtime(factory):
    task_id = enqueue(factory)
    started = threading.Event()

    def wait_for_cancel(_payload, context: TaskContext):
        started.set()
        context.wait_for_cancellation(timeout=5)
        context.raise_if_cancelled()
        return {"unexpected": True}

    runtime = WorkerRuntime(
        factory,
        {"echo": wait_for_cancel},
        WorkerRuntimeConfig(
            enabled=True,
            poll_interval_seconds=0.02,
            lease_seconds=10,
            heartbeat_interval_seconds=1,
            max_concurrency=1,
        ),
        worker_credentials={
            "app-factory-worker-1": "runtime-worker-secret-001",
            "manual-after-stop": "manual-worker-secret-001",
        },
    )
    runtime.start()
    assert started.wait(2)
    assert runtime.stop(graceful=False, timeout=2) is True
    assert runtime.is_running is False

    with factory() as db:
        task = db.get(Task, task_id)
        assert task.status == "queued"
        assert task.attempts == 1

    # After shutdown, explicit one-shot mode remains available for manual recovery.
    assert runtime.run_once("manual-after-stop", credential="manual-worker-secret-001") is True
    with factory() as db:
        task = db.get(Task, task_id)
        assert task.status == "completed"
        assert task.attempts == 2


def test_graceful_stop_drains_inflight_task(factory):
    task_id = enqueue(factory)
    started = threading.Event()
    release = threading.Event()

    def delayed(_payload, _context):
        started.set()
        assert release.wait(3)
        return {"drained": True}

    runtime = WorkerRuntime(
        factory,
        {"echo": delayed},
        WorkerRuntimeConfig(
            enabled=True,
            poll_interval_seconds=0.02,
            lease_seconds=10,
            heartbeat_interval_seconds=1,
            max_concurrency=1,
        ),
        worker_credentials={"app-factory-worker-1": "runtime-worker-secret-001"},
    )
    runtime.start()
    assert started.wait(2)

    stop_result = []
    stopper = threading.Thread(
        target=lambda: stop_result.append(runtime.stop(graceful=True, timeout=2))
    )
    stopper.start()
    time.sleep(0.05)
    release.set()
    stopper.join(3)

    assert stop_result == [True]
    with factory() as db:
        assert db.get(Task, task_id).status == "completed"


def test_runtime_requires_explicit_enable_before_start_or_run_once(factory):
    runtime = WorkerRuntime(
        factory,
        {"echo": lambda _payload, _context: {}},
        WorkerRuntimeConfig(),
    )
    with pytest.raises(RuntimeError, match="disabled by default"):
        runtime.start()
    with pytest.raises(RuntimeError, match="disabled by default"):
        runtime.run_once()

def test_runtime_requires_registered_handlers_and_valid_heartbeat(factory):
    with pytest.raises(ValueError, match="handler"):
        WorkerRuntime(factory, {})

    with pytest.raises(ValueError, match="half the lease"):
        WorkerRuntime(
            factory,
            {"echo": lambda _payload, _context: {}},
            WorkerRuntimeConfig(lease_seconds=10, heartbeat_interval_seconds=5),
        )


def test_context_surfaces_cancellation_and_lease_loss():
    context = TaskContext("task", "worker", 1)
    context._cancel_event.set()
    assert context.cancellation_requested is True
    with pytest.raises(TaskCancelled):
        context.raise_if_cancelled()

    context = TaskContext("task", "worker", 2)
    context._lease_lost_event.set()
    assert context.lease_lost is True
    with pytest.raises(TaskCancelled, match="lease was lost"):
        context.raise_if_cancelled()



def test_worker_identity_requires_valid_credential(factory):
    task_id = enqueue(factory)
    runtime = WorkerRuntime(
        factory,
        {"echo": lambda _payload, _context: {"ok": True}},
        WorkerRuntimeConfig(enabled=True),
        worker_credentials={"trusted-worker": "trusted-worker-secret-001"},
    )
    with pytest.raises(PermissionError, match="authentication failed"):
        runtime.run_once("trusted-worker", credential="wrong-secret")
    with factory() as db:
        assert db.get(Task, task_id).status == "queued"


def test_non_retryable_handler_error_is_quarantined(factory):
    task_id = enqueue(factory, max_attempts=4)

    def reject(_payload, _context):
        raise NonRetryableTaskError("policy says no")

    runtime = WorkerRuntime(
        factory,
        {"echo": reject},
        WorkerRuntimeConfig(enabled=True),
        worker_credentials={"policy-worker": "policy-worker-secret-001"},
    )
    assert runtime.run_once("policy-worker", credential="policy-worker-secret-001") is True
    with factory() as db:
        from app_factory.persistence.models import DeadLetter
        task = db.get(Task, task_id)
        letter = db.query(DeadLetter).filter_by(task_id=task_id).one()
        assert task.status == "failed"
        assert letter.failure_code == "HANDLER_NON_RETRYABLE"


def test_base_exception_is_recorded_as_terminal_failure(factory):
    task_id = enqueue(factory, max_attempts=4)

    class FatalWorkerSignal(BaseException):
        pass

    def fatal(_payload, _context):
        raise FatalWorkerSignal()

    runtime = WorkerRuntime(
        factory,
        {"echo": fatal},
        WorkerRuntimeConfig(enabled=True),
        worker_credentials={"fatal-worker": "fatal-worker-secret-001"},
    )
    assert runtime.run_once("fatal-worker", credential="fatal-worker-secret-001") is True
    with factory() as db:
        from app_factory.persistence.models import DeadLetter
        assert db.get(Task, task_id).status == "failed"
        assert db.query(DeadLetter).filter_by(task_id=task_id).count() == 1


def test_handler_timeout_is_cooperative_and_fences_result(factory):
    task_id = enqueue(factory)
    runtime = WorkerRuntime(
        factory,
        {"echo": lambda _payload, context: (context.wait_for_cancellation(timeout=3), context.raise_if_cancelled())},
        WorkerRuntimeConfig(enabled=True, lease_seconds=5, heartbeat_interval_seconds=0.1,
                            handler_timeout_seconds=0.2),
        worker_credentials={"timeout-worker": "timeout-worker-secret-001"},
    )
    assert runtime.run_once("timeout-worker", credential="timeout-worker-secret-001") is True
    with factory() as db:
        task = db.get(Task, task_id)
        assert task.status == "queued"
        assert task.result == {}



def test_process_control_exception_is_not_swallowed(factory):
    task_id = enqueue(factory)

    def interrupted(_payload, _context):
        raise KeyboardInterrupt()

    runtime = WorkerRuntime(
        factory,
        {"echo": interrupted},
        WorkerRuntimeConfig(enabled=True),
        worker_credentials={"interrupt-worker": "interrupt-worker-secret-001"},
    )
    with pytest.raises(KeyboardInterrupt):
        runtime.run_once("interrupt-worker", credential="interrupt-worker-secret-001")
    with factory() as db:
        # The lease remains durable; normal expiry recovery reconciles it.
        assert db.get(Task, task_id).status == "running"
