# R2-D — PostgreSQL Concurrency and Race Validation

Status: validation slice; no production runtime or autonomous service is activated.

## Purpose

Prove the database-level concurrency guarantees for DAG dispatch and cancellation on PostgreSQL. SQLite remains the deterministic unit-test backend but is not accepted as proof of row-lock behavior.

## Added PostgreSQL coverage

1. **Concurrent dispatchers:** two independent database sessions start together against the same WorkflowRun. The WorkflowRun row lock serializes dispatch. With three root nodes and a per-run concurrency limit of two, exactly two node Tasks are materialized, each linked to one unique node, and the third node remains pending.
2. **Dispatch versus workflow cancellation:** concurrent dispatch and cancellation must converge to a cancelled run. If dispatch wins the lock first, the subsequently committed cancellation cancels every newly queued Task. If cancellation wins first, dispatch sees the terminal run and creates no Tasks.
3. **Task completion versus workflow cancellation:** concurrent completion and cancellation must converge to one consistent terminal state. If completion wins, the node and run remain succeeded. If cancellation wins, Task Engine records cancellation and the workflow reconciles to cancelled.
4. Existing Task lease concurrency proof remains in the same PostgreSQL suite.

## Migration validation

The PostgreSQL CI job now runs `alembic upgrade head` against a fresh PostgreSQL 16 database before executing concurrency tests. SQLite migration validation remains in the unit job.

## Invariants under test

- One logical Task per workflow node.
- No dispatch beyond the per-run concurrency ceiling.
- WorkflowRun row locking serializes dispatcher and cancellation operations.
- No newly queued Task remains after a committed workflow cancellation.
- Task completion/cancellation races never leave contradictory terminal Task, node, and run states.
- All changes are transactional; audit records remain coupled to the state mutations.

## Non-goals

These tests do not start WorkerRuntime, a scheduler, an Agent, a model/provider, or any production service. They do not prove external side-effect exactly-once semantics or distributed authentication. The Task handler remains manually invoked in tests through the Task Engine API.

## CI acceptance

Both Push and Pull Request CI must pass on the exact R2-D head, including PostgreSQL migration upgrade and all concurrency/race tests. Independent code review remains required before integration.
