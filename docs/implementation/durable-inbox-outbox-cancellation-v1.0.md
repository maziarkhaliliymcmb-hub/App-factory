# Durable Inbox, Outbox and Task Cancellation v1.0

**Status:** Implemented on the feature branch as a library/persistence slice. Not merged, deployed, or activated.

## Inbox contract

`accept_inbound` stores a unique `(source, external_message_id)` receipt and enqueues the corresponding durable Task in the caller's transaction. Re-delivery with the same route and payload returns the original Task ID. Reuse of the external key with different content or routing is rejected. The Task Engine's idempotency key and the Inbox unique index protect separate failure/race boundaries.

The caller must commit the transaction before acknowledging the upstream transport. If the transaction rolls back, neither the Inbox receipt nor the Task is accepted.

## Outbox contract

`enqueue_outbound` stores a durable outbound event with a caller-provided idempotency key. A dispatcher claims pending events with an opaque lease token and monotonically increasing fencing generation. Acknowledgement and retry require the exact unexpired lease. Expired leases are recovered with bounded exponential backoff and jitter (2-second base, 300-second cap); the retry delay is derived from the already-consumed delivery attempt. An expired lease at the attempt limit transitions directly to terminal `failed` and is never requeued. Recovery clears the old lease, increments the fencing generation, and records the chosen delay in the audit event. Attempts are bounded; failure codes are constrained and raw exception text is not stored.

Delivery is **at-least-once**. A crash after the remote destination accepts a message but before local acknowledgement can cause redelivery. Destination adapters must pass the stable idempotency key to destinations that support deduplication, or otherwise implement an idempotent side effect.

No network transport or dispatcher loop is included in this increment.

## Task cancellation

- Queued tasks transition immediately to `cancelled`.
- Running tasks receive a durable `cancel_requested_at` timestamp.
- The Worker Runtime checks the durable flag during heartbeat and signals the handler's cooperative cancellation context.
- Finalization serializes against cancellation using a row lock. If cancellation was recorded first, the task ends as `cancelled` and the handler result is discarded. If completion committed first, a later cancellation request observes the terminal state.
- Expired running tasks with a cancellation request recover to `cancelled`, not back to the queue.

Cancellation is cooperative. A handler that does not observe its context cannot be safely force-killed; lease expiry/fencing prevents stale completion from being accepted.

## Transaction and security boundaries

All service functions use caller-owned SQLAlchemy sessions and transactions. No credentials, permissions, network clients, worker processes, schedulers, or production settings are introduced. Authorization must be enforced by the future authenticated Orchestrator/Policy boundary before these primitives are called.

## Validation scope

Tests cover inbound replay and conflict detection, outbox idempotency, claim/acknowledge/retry, stale-lease fencing, expired-lease backoff and attempt exhaustion, and queued/running cancellation. PostgreSQL concurrency tests prove distinct workers cannot claim the same Outbox message, concurrent expired-lease recovery applies one fenced recovery with backoff, and exhausted leases become terminal without requeue. The CI migration job applies the additive Alembic revision on SQLite; PostgreSQL Task, DAG, and Outbox concurrency checks run separately.
