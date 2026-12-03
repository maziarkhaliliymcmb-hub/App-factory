from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app_factory.persistence.base import Base
from app_factory.persistence.models import (
    AuditEvent, Task, WorkflowDefinition, WorkflowNodeRun, WorkflowRun,
)
from app_factory.task_engine import claim_next_task, finish_task
from app_factory.workflows.dag import validate_workflow_definition
from app_factory.workflows.dispatcher import (
    cancel_workflow_run, create_workflow_run, dispatch_ready,
    register_workflow_definition,
)


@pytest.fixture
def factory():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    yield sessions
    engine.dispose()


def make_definition(nodes, edges, max_concurrency=2):
    return validate_workflow_definition(
        {
            "schema_version": "1.0",
            "workflow_type": "test.pipeline",
            "definition_version": 1,
            "nodes": nodes,
            "edges": edges,
            "max_concurrency": max_concurrency,
            "failure_policy": "fail_fast_per_branch",
        },
        registered_task_types={"build", "test", "package"},
    )


def setup_run(factory, nodes, edges, max_concurrency=2):
    validated = make_definition(nodes, edges, max_concurrency)
    with factory.begin() as db:
        definition = register_workflow_definition(db, validated, created_by="owner", registered_task_types={"build", "test", "package"})
        run = create_workflow_run(
            db, workflow_type="test.pipeline", definition_version=1,
            idempotency_key="run-001", created_by="owner",
        )
        return run.id, definition.id


def claim_and_finish(factory, task_type, *, worker_id, error=None):
    with factory.begin() as db:
        lease = claim_next_task(db, worker_id, task_type=task_type)
        assert lease is not None
    with factory.begin() as db:
        outcome = finish_task(
            db, lease.task_id, worker_id=worker_id, lease_token=lease.lease_token,
            lease_generation=lease.lease_generation,
            error=error, retryable=False if error is not None else True,
            failure_code="TEST_FAILURE",
        )
    return lease.task_id, outcome


def test_register_definition_is_idempotent_and_version_immutable(factory):
    validated = make_definition(
        [{"id": "a", "task_type": "build", "payload": {}}], []
    )
    with factory.begin() as db:
        first = register_workflow_definition(db, validated, created_by="owner", registered_task_types={"build", "test", "package"})
        same = register_workflow_definition(db, validated, created_by="owner", registered_task_types={"build", "test", "package"})
        assert first.id == same.id
    changed = make_definition(
        [{"id": "a", "task_type": "build", "payload": {"changed": True}}], []
    )
    with factory.begin() as db:
        with pytest.raises(ValueError, match="different digest"):
            register_workflow_definition(db, changed, created_by="owner", registered_task_types={"build", "test", "package"})


def test_create_run_is_idempotent_and_materializes_dependencies(factory):
    nodes = [
        {"id": "a", "task_type": "build", "payload": {}},
        {"id": "b", "task_type": "test", "payload": {}},
    ]
    edges = [{"from": "a", "to": "b"}]
    validated = make_definition(nodes, edges)
    with factory.begin() as db:
        register_workflow_definition(db, validated, created_by="owner", registered_task_types={"build", "test", "package"})
        first = create_workflow_run(
            db, workflow_type="test.pipeline", definition_version=1,
            idempotency_key="same-key", created_by="owner",
        )
        same = create_workflow_run(
            db, workflow_type="test.pipeline", definition_version=1,
            idempotency_key="same-key", created_by="owner",
        )
        assert first.id == same.id
        rows = db.scalars(select(WorkflowNodeRun).where(
            WorkflowNodeRun.workflow_run_id == first.id
        )).all()
        assert {row.node_id: row.dependencies for row in rows} == {"a": [], "b": ["a"]}
        assert db.scalar(select(WorkflowRun).where(WorkflowRun.id == first.id)) is not None


def test_dispatch_only_releases_roots_then_successors(factory):
    nodes = [
        {"id": "a", "task_type": "build", "payload": {"n": 1}},
        {"id": "b", "task_type": "test", "payload": {"n": 2}},
        {"id": "c", "task_type": "package", "payload": {"n": 3}},
    ]
    run_id, _ = setup_run(factory, nodes, [{"from": "a", "to": "b"}])
    with factory.begin() as db:
        assert dispatch_ready(db, run_id, registered_task_types={"build", "test", "package"}, actor_id="dispatcher") == 2
    with factory() as db:
        rows = db.scalars(select(WorkflowNodeRun).where(
            WorkflowNodeRun.workflow_run_id == run_id
        )).all()
        by_id = {row.node_id: row for row in rows}
        assert by_id["a"].status == "queued"
        assert by_id["b"].status == "pending"
        assert by_id["c"].status == "queued"
    claim_and_finish(factory, "build", worker_id="worker-build")
    with factory.begin() as db:
        assert dispatch_ready(db, run_id, registered_task_types={"build", "test", "package"}, actor_id="dispatcher") == 1
    with factory() as db:
        by_id = {
            row.node_id: row for row in db.scalars(select(WorkflowNodeRun).where(
                WorkflowNodeRun.workflow_run_id == run_id
            )).all()
        }
        assert by_id["b"].status == "queued"
        run = db.get(WorkflowRun, run_id)
        assert run.status == "running"


def test_dispatch_is_idempotent_and_respects_concurrency(factory):
    nodes = [
        {"id": node_id, "task_type": "build", "payload": {"id": node_id}}
        for node_id in ("a", "b", "c")
    ]
    run_id, _ = setup_run(factory, nodes, [], max_concurrency=2)
    with factory.begin() as db:
        assert dispatch_ready(db, run_id, registered_task_types={"build", "test", "package"}, actor_id="dispatcher") == 2
    with factory.begin() as db:
        assert dispatch_ready(db, run_id, registered_task_types={"build", "test", "package"}, actor_id="dispatcher") == 0
    with factory() as db:
        assert db.scalar(select(Task).where(Task.run_id == run_id)).status == "queued"
        assert db.query(Task).filter(Task.run_id == run_id).count() == 2
    claim_and_finish(factory, "build", worker_id="worker-one")
    with factory.begin() as db:
        assert dispatch_ready(db, run_id, registered_task_types={"build", "test", "package"}, actor_id="dispatcher") == 1
    with factory() as db:
        assert db.query(Task).filter(Task.run_id == run_id).count() == 3


def test_terminal_failure_skips_descendants_but_keeps_independent_branch(factory):
    nodes = [
        {"id": "a", "task_type": "build", "payload": {}, "max_attempts": 1},
        {"id": "b", "task_type": "test", "payload": {}},
        {"id": "x", "task_type": "package", "payload": {}},
    ]
    run_id, _ = setup_run(factory, nodes, [{"from": "a", "to": "b"}])
    with factory.begin() as db:
        assert dispatch_ready(db, run_id, registered_task_types={"build", "test", "package"}, actor_id="dispatcher") == 2
    claim_and_finish(factory, "build", worker_id="worker-fail", error="failed")
    with factory.begin() as db:
        assert dispatch_ready(db, run_id, registered_task_types={"build", "test", "package"}, actor_id="dispatcher") == 0
    with factory() as db:
        by_id = {
            row.node_id: row for row in db.scalars(select(WorkflowNodeRun).where(
                WorkflowNodeRun.workflow_run_id == run_id
            )).all()
        }
        assert by_id["a"].status == "failed"
        assert by_id["b"].status == "skipped"
        assert by_id["b"].failure_ancestor_node_id == "a"
        assert by_id["x"].status == "queued"
        assert db.get(WorkflowRun, run_id).status == "running"
    claim_and_finish(factory, "package", worker_id="worker-independent")
    with factory.begin() as db:
        assert dispatch_ready(db, run_id, registered_task_types={"build", "test", "package"}, actor_id="dispatcher") == 0
    with factory() as db:
        assert db.get(WorkflowRun, run_id).status == "failed"


def test_cancel_queued_workflow_cancels_pending_nodes_and_tasks(factory):
    nodes = [
        {"id": "a", "task_type": "build", "payload": {}},
        {"id": "b", "task_type": "test", "payload": {}},
    ]
    run_id, _ = setup_run(factory, nodes, [{"from": "a", "to": "b"}])
    with factory.begin() as db:
        assert dispatch_ready(db, run_id, registered_task_types={"build", "test", "package"}, actor_id="dispatcher") == 1
    with factory.begin() as db:
        assert cancel_workflow_run(db, run_id, actor_id="owner") == "cancelled"
    with factory() as db:
        assert db.get(WorkflowRun, run_id).status == "cancelled"
        assert db.query(Task).filter(Task.run_id == run_id, Task.status == "cancelled").count() == 1
        rows = db.query(WorkflowNodeRun).filter(WorkflowNodeRun.workflow_run_id == run_id).all()
        assert all(row.status == "cancelled" for row in rows)


def test_running_workflow_cancellation_waits_for_task_cooperation(factory):
    nodes = [{"id": "a", "task_type": "build", "payload": {}}]
    run_id, _ = setup_run(factory, nodes, [])
    with factory.begin() as db:
        dispatch_ready(db, run_id, registered_task_types={"build", "test", "package"}, actor_id="dispatcher")
    with factory.begin() as db:
        lease = claim_next_task(db, "worker", task_type="build")
    with factory.begin() as db:
        assert cancel_workflow_run(db, run_id, actor_id="owner") == "cancel_requested"
    with factory() as db:
        assert db.get(WorkflowRun, run_id).status == "cancel_requested"
    with factory.begin() as db:
        assert finish_task(
            db, lease.task_id, worker_id="worker", lease_token=lease.lease_token,
            lease_generation=lease.lease_generation, result={"late": True},
        ) == "cancelled"
    with factory.begin() as db:
        assert dispatch_ready(db, run_id, registered_task_types={"build", "test", "package"}, actor_id="dispatcher") == 0
    with factory() as db:
        assert db.get(WorkflowRun, run_id).status == "cancelled"


def test_dispatch_rejects_missing_run_and_invalid_limit(factory):
    with factory.begin() as db:
        with pytest.raises(ValueError, match="not found"):
            dispatch_ready(db, "missing", registered_task_types={"build"}, actor_id="dispatcher")
        with pytest.raises(ValueError, match="limit"):
            dispatch_ready(db, "missing", registered_task_types={"build"}, actor_id="dispatcher", limit=0)


def test_run_idempotency_rejects_changed_concurrency_limit(factory):
    validated = make_definition(
        [{"id": "a", "task_type": "build", "payload": {}}], [], max_concurrency=2
    )
    with factory.begin() as db:
        register_workflow_definition(db, validated, created_by="owner", registered_task_types={"build", "test", "package"})
        create_workflow_run(
            db, workflow_type="test.pipeline", definition_version=1,
            idempotency_key="fixed", created_by="owner", max_concurrency=1,
        )
    with factory.begin() as db:
        with pytest.raises(ValueError, match="different concurrency"):
            create_workflow_run(
                db, workflow_type="test.pipeline", definition_version=1,
                idempotency_key="fixed", created_by="owner", max_concurrency=2,
            )


def test_registration_rejects_forged_validated_digest(factory):
    from app_factory.workflows.dag import ValidatedDAG

    validated = make_definition(
        [{"id": "a", "task_type": "build", "payload": {}}], []
    )
    forged = ValidatedDAG(
        definition=validated.definition,
        definition_digest="0" * 64,
        topological_order=validated.topological_order,
    )
    with factory.begin() as db:
        with pytest.raises(ValueError, match="digest"):
            register_workflow_definition(db, forged, created_by="owner", registered_task_types={"build", "test", "package"})


def test_cancel_after_all_tasks_complete_does_not_overwrite_success(factory):
    nodes = [{"id": "a", "task_type": "build", "payload": {}}]
    run_id, _ = setup_run(factory, nodes, [])
    with factory.begin() as db:
        assert dispatch_ready(db, run_id, registered_task_types={"build", "test", "package"}, actor_id="dispatcher") == 1
    claim_and_finish(factory, "build", worker_id="worker-finish")
    with factory.begin() as db:
        assert cancel_workflow_run(db, run_id, actor_id="owner") == "succeeded"
    with factory() as db:
        assert db.get(WorkflowRun, run_id).status == "succeeded"


def test_dispatch_rejects_tampered_pinned_definition(factory):
    nodes = [{"id": "a", "task_type": "build", "payload": {"safe": True}}]
    run_id, definition_id = setup_run(factory, nodes, [])
    with factory.begin() as db:
        definition = db.get(WorkflowDefinition, definition_id)
        changed = dict(definition.definition)
        changed_nodes = [dict(node) for node in changed["nodes"]]
        changed_nodes[0]["payload"] = {"safe": False}
        changed["nodes"] = changed_nodes
        definition.definition = changed
    with factory.begin() as db:
        with pytest.raises(RuntimeError, match="does not match its digest"):
            dispatch_ready(db, run_id, registered_task_types={"build", "test", "package"}, actor_id="dispatcher")


def test_dispatch_rejects_tampered_node_snapshot(factory):
    nodes = [{"id": "a", "task_type": "build", "payload": {"safe": True}}]
    run_id, _ = setup_run(factory, nodes, [])
    with factory.begin() as db:
        node = db.scalar(select(WorkflowNodeRun).where(
            WorkflowNodeRun.workflow_run_id == run_id
        ))
        node.payload = {"safe": False}
    with factory.begin() as db:
        with pytest.raises(RuntimeError, match="differs from its pinned definition"):
            dispatch_ready(db, run_id, registered_task_types={"build", "test", "package"}, actor_id="dispatcher")


def test_dispatch_rejects_task_link_to_a_different_run(factory):
    nodes = [{"id": "a", "task_type": "build", "payload": {"safe": True}}]
    run_id, _ = setup_run(factory, nodes, [])
    with factory.begin() as db:
        assert dispatch_ready(db, run_id, registered_task_types={"build", "test", "package"}, actor_id="dispatcher") == 1
        node = db.scalar(select(WorkflowNodeRun).where(
            WorkflowNodeRun.workflow_run_id == run_id
        ))
        task = db.get(Task, node.task_id)
        task.run_id = "foreign-run"
    with factory.begin() as db:
        with pytest.raises(RuntimeError, match="does not match workflow run"):
            dispatch_ready(db, run_id, registered_task_types={"build", "test", "package"}, actor_id="dispatcher")


def test_cancel_rejects_foreign_task_link_without_cancelling_foreign_task(factory):
    nodes = [{"id": "a", "task_type": "build", "payload": {"safe": True}}]
    run_id, _ = setup_run(factory, nodes, [])
    with factory.begin() as db:
        assert dispatch_ready(db, run_id, registered_task_types={"build", "test", "package"}, actor_id="dispatcher") == 1
        node = db.scalar(select(WorkflowNodeRun).where(
            WorkflowNodeRun.workflow_run_id == run_id
        ))
        task = db.get(Task, node.task_id)
        task.run_id = "foreign-run"
        task_id = task.id
    with factory.begin() as db:
        with pytest.raises(RuntimeError, match="does not match workflow run"):
            cancel_workflow_run(db, run_id, actor_id="owner")
    with factory() as db:
        assert db.get(Task, task_id).status == "queued"
        assert db.get(WorkflowRun, run_id).status == "running"


def test_dispatch_requires_task_type_to_be_registered_by_current_runtime(factory):
    nodes = [{"id": "a", "task_type": "build", "payload": {}}]
    run_id, _ = setup_run(factory, nodes, [])
    with factory.begin() as db:
        with pytest.raises(ValueError, match="not registered by this runtime"):
            dispatch_ready(
                db, run_id, registered_task_types={"test"}, actor_id="dispatcher"
            )
    with factory() as db:
        assert db.query(Task).filter(Task.run_id == run_id).count() == 0
        node = db.scalar(select(WorkflowNodeRun).where(
            WorkflowNodeRun.workflow_run_id == run_id
        ))
        assert node.status == "pending"


def test_registration_revalidates_forged_dag_contract(factory):
    import hashlib
    import json
    from app_factory.workflows.dag import ValidatedDAG

    validated = make_definition(
        [{"id": "a", "task_type": "build", "payload": {}}], []
    )
    invalid = dict(validated.definition)
    invalid["edges"] = [{"from": "a", "to": "a"}]
    encoded = json.dumps(
        invalid, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")
    forged = ValidatedDAG(
        definition=invalid,
        definition_digest=hashlib.sha256(encoded).hexdigest(),
        topological_order=("a",),
    )
    with factory.begin() as db:
        with pytest.raises(ValueError, match="self-dependencies"):
            register_workflow_definition(
                db, forged, created_by="owner",
                registered_task_types={"build", "test", "package"},
            )
