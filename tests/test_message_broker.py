from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app_factory.message_broker import DatabaseTaskBroker, MessageEnvelope
from app_factory.persistence.base import Base
from app_factory.persistence.models import Task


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
        assert task.task_type == "agent.command"
        assert task.payload == {
            "schema_version": "1.0",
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

    # Acknowledgement uses the exact durable task ID and lease proof.
    delivery = type("DeliveryWithTaskId", (), {
        **delivery.__dict__, "task_id": task_id,
    })()
    with factory.begin() as db:
        assert broker.acknowledge(db, delivery, result={"accepted": True}) == "completed"
    with factory() as db:
        assert db.get(Task, task_id).status == "completed"


def test_retry_uses_bounded_task_engine_retry_and_safe_error_code(factory):
    broker = DatabaseTaskBroker()
    with factory.begin() as db:
        task_id = broker.publish(db, envelope())
    with factory.begin() as db:
        delivery = broker.claim(db, "agent-worker", lease_seconds=30)
    delivery = type("DeliveryWithTaskId", (), {
        **delivery.__dict__, "task_id": task_id,
    })()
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
        delivery = broker.claim(db, "agent-worker", lease_seconds=30)
    delivery = type("DeliveryWithTaskId", (), {
        **delivery.__dict__, "task_id": task_id,
    })()
    with factory.begin() as db:
        with pytest.raises(ValueError, match="safe uppercase code"):
            broker.retry(db, delivery, failure_code="password=secret")
