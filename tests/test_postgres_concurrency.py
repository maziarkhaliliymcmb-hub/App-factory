"""PostgreSQL-only concurrency proof. Set APP_FACTORY_DATABASE_URL in CI."""
import os
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app_factory.persistence.base import Base
from app_factory.persistence.models import Task
from app_factory.task_engine import claim_next_task, enqueue_task


URL = os.getenv("APP_FACTORY_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL or not URL.startswith("postgresql"), reason="PostgreSQL integration URL not configured")


def test_two_workers_never_hold_the_same_task_lease():
    engine = create_engine(URL, pool_pre_ping=True)
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    try:
        with sessions.begin() as db:
            task = enqueue_task(db, task_type="concurrency-proof", payload={"case": "skip-locked"},
                                idempotency_key="postgres-concurrency-proof")
            task_id = task.id

        def claim(worker):
            with sessions.begin() as db:
                lease = claim_next_task(db, worker, lease_seconds=60, task_type="concurrency-proof")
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
            db.query(Task).filter(Task.task_type == "concurrency-proof").delete(synchronize_session=False)
        engine.dispose()
