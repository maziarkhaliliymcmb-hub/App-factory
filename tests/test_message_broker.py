from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app_factory.message_broker import DatabaseTaskBroker, MessageEnvelope
from app_factory.persistence.base import Base
from app_factory.persistence.models import Task
from app_factory.task_engine import enqueue_task


@pytest.fixture
def factory():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    yield sessions
    engine.dispose()


def envelope(message_id="msg-001", message_type="agent.command", payload=None):
    return MessageEnvelope(
        message_id=message_id,
        message_type=message_type,
        payload=payload or {"command": "inspect"},
        project_id="project-1",
        schema_version="1.0",
    )


def test_publish_is_idempotent_and_persists_versioned_envelope(factory):
    broker = DatabaseTaskBroker()
    with factory.begin() as db:
        first_id = broker.publish(db, envelope(), actor_id="owner")
        duplicate_id = broker.publish(db, envelope(), actor_id="owner")
    assert first_id == duplicate_id

    with factory() as db:
        task = db.get(Task, first_id)
        assert task.status == "queued"
        assert task.task_type == "mb:agent.command"
        assert task.payload == {
            "schema_version": "1.0",
            "message_type": "agent.command",
            "message_id": "msg-001",
            "body": {"command": "inspect"},
        }


def test_claim_acknowledges_with_fencing_lease(factory):
    broker = DatabaseTaskBroker()
    with factory.begin() as db:
        task_id = broker.publish(db, envelope())
    with factory.begin() as db:
        delivery = broker.claim(db, "agent-worker", lease_seconds=30, message_type="agent.command")
    assert delivery is not None
    assert delivery.message_id == "msg-001"
    assert delivery.payload == {"command": "inspect"}
    assert delivery.lease_generation == 1

    assert delivery.task_id == task_id
    with factory.begin() as db:
        assert broker.acknowledge(db, delivery, result={"accepted": True}) == "completed"
    with factory() as db:
        assert db.get(Task, task_id).status == "completed"


def test_retry_uses_bounded_task_engine_retry_and_safe_error_code(factory):
    broker = DatabaseTaskBroker()
    with factory.begin() as db:
        task_id = broker.publish(db, envelope())
    with factory.begin() as db:
        delivery = broker.claim(db, "agent-worker", lease_seconds=30, message_type="agent.command")
    assert delivery.task_id == task_id
    with factory.begin() as db:
        assert broker.retry(
            db, delivery, failure_code="PROVIDER_BUSY", retry_delay_seconds=0,
        ) == "queued"
    with factory() as db:
        task = db.get(Task, task_id)
        assert task.status == "queued"
        assert task.error == "broker_retry:PROVIDER_BUSY"


def test_retry_rejects_untrusted_error_text(factory):
    broker = DatabaseTaskBroker()
    with factory.begin() as db:
        task_id = broker.publish(db, envelope())
    with factory.begin() as db:
        delivery = broker.claim(db, "agent-worker", lease_seconds=30, message_type="agent.command")
    delivery = type("DeliveryWithTaskId", (), {
        **delivery.__dict__, "task_id": task_id,
    })()
    with factory.begin() as db:
        with pytest.raises(ValueError, match="safe uppercase code"):
            broker.retry(db, delivery, failure_code="password=secret")


def test_claim_is_scoped_to_reserved_broker_namespace(factory):
    broker = DatabaseTaskBroker()
    with factory.begin() as db:
        ordinary = enqueue_task(
            db, task_type="agent.command", payload={"ordinary": True},
            idempotency_key="ordinary-agent-command",
        )
        broker_task_id = broker.publish(db, envelope())

    with factory.begin() as db:
        delivery = broker.claim(db, "broker-worker", lease_seconds=30, message_type="agent.command")
    assert delivery is not None
    assert delivery.task_id == broker_task_id
    assert delivery.message_type == "agent.command"

    with factory() as db:
        ordinary_after = db.get(Task, ordinary.id)
        broker_after = db.get(Task, broker_task_id)
        assert ordinary_after.status == "queued"
        assert ordinary_after.attempts == 0
        assert ordinary_after.claimed_by is None
        assert broker_after.status == "running"


def test_claim_requires_message_type_before_any_task_mutation(factory):
    broker = DatabaseTaskBroker()
    with factory.begin() as db:
        ordinary = enqueue_task(
            db, task_type="agent.command", payload={"ordinary": True},
            idempotency_key="ordinary-agent-command",
        )
        broker_task_id = broker.publish(db, envelope())

    with factory.begin() as db:
        with pytest.raises(TypeError):
            broker.claim(db, "broker-worker", lease_seconds=30)

    with factory() as db:
        assert db.get(Task, ordinary.id).status == "queued"
        assert db.get(Task, ordinary.id).attempts == 0
        assert db.get(Task, broker_task_id).status == "queued"
        assert db.get(Task, broker_task_id).attempts == 0


@pytest.mark.parametrize("bad_payload", [
    {"nested": float("nan")},
    {"nested": float("-inf")},
    {"nested": {9: "non-string key"}},
    {"nested": (1, 2)},
    {"nested": {1, 2}},
    {"nested": b"bytes"},
    {"nested": "\\x00"},
])
def test_message_envelope_rejects_non_strict_json_payloads(bad_payload):
    with pytest.raises(ValueError):
        envelope(payload=bad_payload)
