# Worker Runtime v1.0 — Implementation Record

**Status:** Implemented on the App Factory feature branch; not merged, deployed, or started as a persistent service.

## Scope

The runtime is an explicit-start consumer of the App Factory Durable Task Engine. Importing the module has no execution side effects. A caller must construct the runtime with a database session factory and an explicit allowlist of task-type handlers, then call `start()`.

## Implemented

- Explicit opt-in is required: `WorkerRuntimeConfig.enabled` defaults to `False`; both `start()` and `run_once()` reject execution unless the owner/configuration explicitly enables it. No import-time thread, database, network, scheduler, or service startup.
- Bounded in-process concurrency using a configurable number of worker threads (1–32).
- Polling only task types with registered handlers; arbitrary payload code and shell execution are not supported.
- Independent database sessions/transactions for claim, heartbeat, and completion.
- Periodic lease renewal while handlers run; heartbeat failure or rejected renewal cancels the handler context and prevents result commit.
- Existing lease token and fencing generation are passed unchanged to heartbeat/completion.
- Graceful shutdown stops new claims and drains in-flight handlers while heartbeats continue.
- Non-graceful shutdown requests cooperative cancellation. If a handler ignores cancellation, Python cannot safely force-kill its thread; stop returns false if the worker remains alive after the configured wait.
- Handler exceptions are reported through the existing Task Engine failure/retry path without persisting raw exception messages or logging payload/credential-bearing exception text. Cooperative cancellation requeues immediately when attempts remain.
- Synchronous `run_once()` is available for controlled tests/manual operation and cannot be mixed with a started pool.

## Handler contract

A handler is registered by task type and receives `(payload: dict, context: TaskContext)`. It returns a dictionary (or None). It should periodically check `context.raise_if_cancelled()` or wait on `context.wait_for_cancellation()` during long work.

Handlers must make external side effects idempotent: the queue is at-least-once, not exactly-once. Task cancellation is cooperative and in-memory in this slice; durable owner cancellation/status is not implemented. Sandbox, approval-token checks, DAG dispatch, message broker delivery, resource quotas, and production supervision are not included.

## Verification

The CI unit job runs the Worker Runtime tests together with Task Engine and validator contract tests. PostgreSQL concurrency verification remains a separate job. CI success is evidence for the tested commit only; it is not evidence that a worker service has been activated.

## Activation boundary

No worker pool is started by the package, no background process is installed, no service manager or deployment is configured, and no production/paid infrastructure is used. PR #1 remains the integration boundary and is not merged by this change.
