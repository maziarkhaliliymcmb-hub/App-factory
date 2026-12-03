# Message Broker v1.0 — Implementation Record

**Status:** Implemented on the App Factory feature branch; not merged, deployed, or activated as a service.

## Architecture

`DatabaseTaskBroker` implements the transport-neutral `MessageBroker` contract by adapting the existing App Factory Durable Task Engine. It deliberately does not introduce a second queue or message database. The Task Engine remains the source of truth for persistence, idempotency, lease ownership, fencing, retry, and transactional audit.

## Envelope

Every published message has:
- stable caller-supplied `message_id`;
- `message_type` used for handler/capability routing, stored under the reserved `mb:` Task Engine namespace and isolated from ordinary Task types;
- JSON-object payload;
- schema version (`1.0` in this implementation);
- optional project/run scope, priority, and availability time.

The durable Task Engine idempotency key is derived from the message ID. Re-publishing the same message ID with the same envelope is idempotent; reusing it for different content is rejected by the Task Engine's existing payload/type/scope conflict checks.

## Delivery semantics

- `publish` persists the envelope through `enqueue_task` using task type `mb:<message_type>`.
- `claim` requires an explicit message type and leases only that exact reserved Broker task type. It cannot claim, retry, or fail ordinary Task types, even when their task_type string matches the message_type.
- A malformed envelope is rejected only after a lease has been obtained from the reserved Broker namespace.
- `acknowledge` completes the underlying task using the lease proof.
- `retry` delegates retry policy and attempt exhaustion to the Task Engine. Only a constrained failure code is accepted; raw exception text is not stored.
- Delivery is at-least-once, not exactly-once. Consumers must make external side effects idempotent.

All methods accept a caller-owned SQLAlchemy session. The caller owns transaction boundaries; broker state changes and Task Engine audit events commit or roll back together.

## Security and activation boundary

This adapter does not authenticate callers or grant permissions. Authorization must be enforced by the future authenticated Orchestrator/Policy boundary before `publish` or `claim` is called. The adapter does not start workers, schedulers, network listeners, or services. It is an in-process library component only.

## Verification

The CI unit job runs the broker contract tests alongside Task Engine, Worker Runtime, and repository validator tests. Regression tests prove that ordinary Tasks remain queued and unmodified when the Broker claims a matching message type, and that omitting the message type is rejected before mutation. PostgreSQL concurrency verification remains a separate CI job.

## Known limitation in this slice

The first adapter is database-backed and process-local at the API boundary. A networked broker transport, durable inbox/outbox for external delivery, dead-letter administration, per-agent authorization, and owner approval enforcement remain future work.
