# Durable Task Engine — Implementation Record v1.0

**Status:** Implemented in branch; CI validation recorded below. Not merged or activated as a worker service.

## Reused source

Adapted from CIE source commit `c19d2ca94557c8880b66fd215855c59a51eed67f`, principally:
- `app/services/task_engine.py`
- `app/task_lease_api.py`
- `tests/test_task_engine_durable.py`

App Factory owns its SQLAlchemy models, schema namespace (`af_*`), migrations, task contracts and test suite. It does not import CIE at runtime or share CIE tables.

## Implemented

- Durable Task model with project/run references, canonical payload SHA-256, idempotency key, priority, attempt limits and lifecycle timestamps.
- Idempotent enqueue. Reusing an idempotency key with a different task type, payload hash, project or run is rejected.
- Lease claim with random opaque token, stored token hash, worker binding, expiry and monotonic fencing generation.
- Conditional heartbeat and completion; stale, expired or superseded worker credentials are rejected.
- Expired-lease recovery, bounded exponential retry with jitter, and terminal failure after attempt exhaustion.
- Audit event insert is part of the caller-owned transaction; audit insertion failure aborts the associated task mutation.
- Caller controls transaction commit/rollback. The package import has no worker-start or network side effects.
- PostgreSQL `FOR UPDATE SKIP LOCKED` concurrency proof and SQLite unit coverage.
- Alembic migration baseline for task and audit tables.

## Validation

GitHub Actions workflow: `.github/workflows/app-factory-runtime.yml`.

The successful workflow run for the PR head includes:
- SQLite migration upgrade.
- Unit tests for task idempotency, token hashing, claim/heartbeat/completion, stale-worker fencing, expiry recovery, bounded retry, task-type filtering and audit-failure rollback.
- Existing App Factory schema validator tests.
- PostgreSQL concurrent claim test proving two workers cannot hold the same task lease.

Do not count earlier failed runs as final evidence; those exposed two test fixture timestamp errors, which were corrected. The later successful run supersedes them.

## Known limitations / not yet implemented

- No worker process, scheduler, API server or always-on service is started.
- Audit is transactionally coupled and append-only by application contract, but database-level immutability, hash chaining, signed checkpoints and independent backup are not implemented in this slice.
- Outbox/Inbox and broker delivery are not implemented yet.
- PostgreSQL is the concurrency authority; SQLite tests do not establish production multi-worker locking semantics.
- Task-level cancellation, DAG integration, owner approval binding, sandbox execution and resource quotas remain subsequent work.
- This module is not yet connected to the four seed Agents.

## Activation boundary

No production deployment, background worker activation, secrets, paid services, autonomous execution, or protected-branch merge occurred. PR #1 remains the review and integration boundary.
