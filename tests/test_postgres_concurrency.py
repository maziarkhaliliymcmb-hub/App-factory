"""PostgreSQL-only concurrency proof. Set APP_FACTORY_DATABASE_URL in CI."""
from datetime import datetime, timedelta, timezone
import os
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app_factory.persistence.base import Base
from app_factory.persistence.models import (
    AuditEvent, OutboxMessage, Task, WorkflowDefinition, WorkflowNodeRun, WorkflowRun,
)
from app_factory.inbox_outbox import claim_outbound, enqueue_outbound
from app_factory.task_engine import claim_next_task, enqueue_task, finish_task
from app_factory.workflows.dag import validate_workflow_definition
from app_factory.workflows.dispatcher import (
    cancel_workflow_run, create_workflow_run, dispatch_ready,
    register_workflow_definition,
)


URL = os.getenv("APP_FACTORY_DATABASE_URL")
pytestmark = pytest.mark.skipif(
    not URL or not URL.startswith("postgresql"),
    reason="PostgreSQL integration URL not configured",
)


def _database():
    engine = create_engine(URL, pool_pre_ping=True)
    Base.metadata.create_all(engine)
    return engine, sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def _make_run(sessions, workflow_type, *, node_count=3, max_concurrency=2):
    nodes = [
        {"id": f"node-{index}", "task_type": "dag-concurrency-proof",
         "payload": {"node": index}}
        for index in range(node_count)
    ]
    validated = validate_workflow_definition(
        {
            "schema_version": "1.0",
            "workflow_type": workflow_type,
            "definition_version": 1,
            "nodes": nodes,
            "edges": [],
            "max_concurrency": max_concurrency,
            "failure_policy": "fail_fast_per_branch",
        },
        registered_task_types={"dag-concurrency-proof"},
    )
    with sessions.begin() as db:
        register_workflow_definition(db, validated, created_by="postgres-test", registered_task_types={"dag-concurrency-proof"})
        run = create_workflow_run(
            db, workflow_type=workflow_type, definition_version=1,
            idempotency_key=f"run:{workflow_type}", created_by="postgres-test",
        )
        return run.id


def _cleanup_workflow(sessions, workflow_type):
    with sessions.begin() as db:
        definition_ids = [
            row.id for row in db.scalars(select(WorkflowDefinition).where(
                WorkflowDefinition.workflow_type == workflow_type
            )).all()
        ]
        run_ids = [
            row.id for row in db.scalars(select(WorkflowRun).where(
                WorkflowRun.definition_id.in_(definition_ids)
            )).all()
        ] if definition_ids else []
        if run_ids:
            db.query(WorkflowNodeRun).filter(
                WorkflowNodeRun.workflow_run_id.in_(run_ids)
            ).delete(synchronize_session=False)
            db.query(Task).filter(Task.run_id.in_(run_ids)).delete(synchronize_session=False)
            db.query(WorkflowRun).filter(WorkflowRun.id.in_(run_ids)).delete(
                synchronize_session=False
            )
        if definition_ids:
            db.query(WorkflowDefinition).filter(
                WorkflowDefinition.id.in_(definition_ids)
            ).delete(synchronize_session=False)


def test_two_workers_never_hold_the_same_task_lease():
    engine, sessions = _database()
    try:
        with sessions.begin() as db:
            task = enqueue_task(
                db, task_type="concurrency-proof",
                payload={"case": "skip-locked"},
                idempotency_key="postgres-concurrency-proof",
            )
            task_id = task.id

        def claim(worker):
            with sessions.begin() as db:
                lease = claim_next_task(
                    db, worker, lease_seconds=60, task_type="concurrency-proof"
                )
                return lease.task_id if lease else None

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(claim, ["worker-1", "worker-2"]))
        assert results.count(task_id) == 1
        assert results.count(None) == 1
        with sessions() as db:
            row = db.scalar(select(Task).where(Task.id == task_id))
            assert row.status == "running"
            assert row.claimed_by in {"worker-1", "worker-2"}
    finally:
        with sessions.begin() as db:
            db.query(Task).filter(
                Task.task_type == "concurrency-proof"
            ).delete(synchronize_session=False)
        engine.dispose()


def test_concurrent_dag_dispatchers_materialize_each_node_once():
    workflow_type = "postgres.concurrent.dispatch"
    engine, sessions = _database()
    try:
        run_id = _make_run(sessions, workflow_type, node_count=3, max_concurrency=2)
        barrier = Barrier(2)

        def dispatch(actor):
            barrier.wait()
            with sessions.begin() as db:
                return dispatch_ready(db, run_id, registered_task_types={"dag-concurrency-proof"}, actor_id=actor, limit=10)

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(dispatch, ["dispatcher-a", "dispatcher-b"]))

        assert sorted(results) == [0, 2]
        with sessions() as db:
            nodes = db.scalars(select(WorkflowNodeRun).where(
                WorkflowNodeRun.workflow_run_id == run_id
            )).all()
            tasks = db.scalars(select(Task).where(Task.run_id == run_id)).all()
            assert len(nodes) == 3
            assert len(tasks) == 2
            assert len({node.task_id for node in nodes if node.task_id}) == 2
            assert sum(node.status == "queued" for node in nodes) == 2
            assert sum(node.status == "pending" for node in nodes) == 1
            assert db.get(WorkflowRun, run_id).status == "running"
    finally:
        _cleanup_workflow(sessions, workflow_type)
        engine.dispose()


def test_workflow_cancel_racing_dispatch_never_leaves_new_queued_tasks():
    workflow_type = "postgres.cancel.dispatch.race"
    engine, sessions = _database()
    try:
        run_id = _make_run(sessions, workflow_type, node_count=3, max_concurrency=2)
        barrier = Barrier(2)

        def dispatch():
            barrier.wait()
            with sessions.begin() as db:
                return dispatch_ready(db, run_id, registered_task_types={"dag-concurrency-proof"}, actor_id="dispatcher", limit=10)

        def cancel():
            barrier.wait()
            with sessions.begin() as db:
                return cancel_workflow_run(db, run_id, actor_id="owner")

        with ThreadPoolExecutor(max_workers=2) as pool:
            dispatch_future = pool.submit(dispatch)
            cancel_future = pool.submit(cancel)
            dispatch_future.result()
            cancel_future.result()

        with sessions() as db:
            run = db.get(WorkflowRun, run_id)
            nodes = db.scalars(select(WorkflowNodeRun).where(
                WorkflowNodeRun.workflow_run_id == run_id
            )).all()
            tasks = db.scalars(select(Task).where(Task.run_id == run_id)).all()
            assert run.status == "cancelled"
            assert all(node.status == "cancelled" for node in nodes)
            assert all(task.status == "cancelled" for task in tasks)
    finally:
        _cleanup_workflow(sessions, workflow_type)
        engine.dispose()


def test_workflow_cancel_racing_task_completion_reconciles_to_one_terminal_state():
    workflow_type = "postgres.cancel.finish.race"
    engine, sessions = _database()
    try:
        run_id = _make_run(sessions, workflow_type, node_count=1, max_concurrency=1)
        with sessions.begin() as db:
            assert dispatch_ready(db, run_id, registered_task_types={"dag-concurrency-proof"}, actor_id="dispatcher") == 1
        with sessions.begin() as db:
            lease = claim_next_task(
                db, "worker-race", lease_seconds=60, task_type="dag-concurrency-proof"
            )
            assert lease is not None

        barrier = Barrier(2)

        def finish():
            barrier.wait()
            with sessions.begin() as db:
                return finish_task(
                    db, lease.task_id, worker_id="worker-race",
                    lease_token=lease.lease_token,
                    lease_generation=lease.lease_generation,
                    result={"finished": True},
                )

        def cancel():
            barrier.wait()
            with sessions.begin() as db:
                return cancel_workflow_run(db, run_id, actor_id="owner")

        with ThreadPoolExecutor(max_workers=2) as pool:
            finish_future = pool.submit(finish)
            cancel_future = pool.submit(cancel)
            finish_outcome = finish_future.result()
            cancel_future.result()

        with sessions.begin() as db:
            dispatch_ready(db, run_id, registered_task_types={"dag-concurrency-proof"}, actor_id="reconciler")
        with sessions() as db:
            run = db.get(WorkflowRun, run_id)
            node = db.scalar(select(WorkflowNodeRun).where(
                WorkflowNodeRun.workflow_run_id == run_id
            ))
            task = db.get(Task, lease.task_id)
            assert task.status in {"completed", "cancelled"}
            assert run.status in {"succeeded", "cancelled"}
            if task.status == "completed":
                assert finish_outcome == "completed"
                assert node.status == "succeeded"
                assert run.status == "succeeded"
            else:
                assert finish_outcome == "cancelled"
                assert node.status == "cancelled"
                assert run.status == "cancelled"
    finally:
        _cleanup_workflow(sessions, workflow_type)
        engine.dispose()


def test_two_workers_never_claim_the_same_outbox_message():
    engine, sessions = _database()
    outbox_ids = []
    try:
        with sessions.begin() as db:
            outbox_ids = [
                enqueue_outbound(db, destination="postgres:claim", event_type="event",
                                 payload={"n": index}, idempotency_key=f"pg-outbox-claim:{index}")
                for index in range(2)
            ]
        barrier = Barrier(2)

        def claim(worker):
            barrier.wait()
            with sessions.begin() as db:
                lease = claim_outbound(db, worker, lease_seconds=30)
                return lease.outbox_id if lease else None

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(claim, ["outbox-worker-a", "outbox-worker-b"]))
        assert all(results)
        assert len(set(results)) == 2
        assert set(results) == set(outbox_ids)
        with sessions() as db:
            rows = db.scalars(select(OutboxMessage).where(
                OutboxMessage.id.in_(outbox_ids)
            )).all()
            assert all(row.status == "leased" for row in rows)
            assert all(row.attempts == 1 for row in rows)
    finally:
        with sessions.begin() as db:
            db.query(OutboxMessage).filter(OutboxMessage.id.in_(outbox_ids)).delete(
                synchronize_session=False
            )
        engine.dispose()


def test_concurrent_expired_outbox_recovery_applies_one_backoff_and_fences_lease():
    engine, sessions = _database()
    outbox_id = None
    start = datetime(2026, 12, 3, tzinfo=timezone.utc)
    recovery_time = start + timedelta(seconds=6)
    try:
        with sessions.begin() as db:
            outbox_id = enqueue_outbound(
                db, destination="postgres:expiry", event_type="event", payload={},
                idempotency_key="pg-outbox-expired-recovery", max_attempts=3,
                available_at=start,
            )
        with sessions.begin() as db:
            original = claim_outbound(db, "outbox-original", lease_seconds=5, now=start)
        assert original is not None
        barrier = Barrier(2)

        def recover(worker):
            barrier.wait()
            with sessions.begin() as db:
                return claim_outbound(db, worker, lease_seconds=5, now=recovery_time)

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(recover, ["outbox-recover-a", "outbox-recover-b"]))
        assert results == [None, None]
        with sessions() as db:
            row = db.get(OutboxMessage, outbox_id)
            assert row.status == "pending"
            assert row.attempts == 1
            assert row.lease_generation == original.lease_generation + 1
            assert row.available_at > recovery_time
            assert row.last_error_code == "LEASE_EXPIRED"
            assert row.claimed_by is None
            assert row.lease_token_hash is None
            assert row.lease_expires_at is None
            recovery_events = db.scalars(select(AuditEvent).where(
                AuditEvent.resource_type == "outbox",
                AuditEvent.resource_id == outbox_id,
                AuditEvent.action == "outbox.lease.expired",
            )).all()
            assert len(recovery_events) == 1
            assert recovery_events[0].details["backoff_seconds"] > 0
    finally:
        with sessions.begin() as db:
            if outbox_id:
                db.query(OutboxMessage).filter(OutboxMessage.id == outbox_id).delete(
                    synchronize_session=False
                )
        engine.dispose()


def test_expired_outbox_at_attempt_limit_is_failed_without_requeue():
    engine, sessions = _database()
    outbox_id = None
    start = datetime(2026, 12, 3, tzinfo=timezone.utc)
    try:
        with sessions.begin() as db:
            outbox_id = enqueue_outbound(
                db, destination="postgres:exhausted", event_type="event", payload={},
                idempotency_key="pg-outbox-expired-exhausted", max_attempts=1,
                available_at=start,
            )
        with sessions.begin() as db:
            original = claim_outbound(db, "outbox-original", lease_seconds=5, now=start)
        assert original is not None
        with sessions.begin() as db:
            assert claim_outbound(db, "outbox-recovery", lease_seconds=5,
                                  now=start + timedelta(seconds=6)) is None
        with sessions() as db:
            row = db.get(OutboxMessage, outbox_id)
            assert row.status == "failed"
            assert row.attempts == 1
            assert row.lease_generation == original.lease_generation + 1
            assert row.last_error_code == "LEASE_EXPIRED"
            assert row.claimed_by is None
            assert row.lease_token_hash is None
            assert row.lease_expires_at is None
    finally:
        with sessions.begin() as db:
            if outbox_id:
                db.query(OutboxMessage).filter(OutboxMessage.id == outbox_id).delete(
                    synchronize_session=False
                )
        engine.dispose()
