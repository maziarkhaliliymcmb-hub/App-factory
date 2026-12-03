# R1 — Task Engine and Worker Runtime Hardening

Status: implementation branch; initial exact-head CI passed, followed by a process-control exception review fix requiring fresh CI. No merge or runtime activation.

## Scope

R1 hardens the existing durable Task Engine and explicitly started Worker Runtime. It does not introduce a scheduler, external Agent Runtime, provider adapter, network listener, or production worker service.

## Implemented changes

1. **Lease-expiry recovery:** expired leases are fenced by incrementing the lease generation. Retryable tasks return to the queue with bounded exponential backoff and jitter. Exhausted tasks become terminal failures.
2. **Failure classification:** an error value of an empty string is still a failure. retryable=False terminates immediately. Failure codes are restricted to safe uppercase identifiers.
3. **Dead-letter quarantine:** terminal task failures create one durable af_dead_letters record in the same transaction as the Task state and audit event. Quarantine is a holding state; replay/release is not implemented.
4. **UTC normalization:** naive timestamps are interpreted as UTC; aware timestamps are converted to UTC before comparison or persistence.
5. **Database invariants:** check constraints cover Task and Outbox states, attempt bounds, and fencing generations. Inbox and Dead Letter rows reference their Task with restrictive foreign keys.
6. **Worker identity boundary:** WorkerRuntime requires a host-injected credential for each worker identity. Credentials are hashed in memory for constant-time comparison and are never written to the database or logs. This protects the local WorkerRuntime entry point; it is not yet a distributed Agent authentication service.
7. **Handler deadlines:** WorkerRuntime enforces a configured cooperative deadline. A timed-out handler is signalled, its lease is no longer renewed, and its result cannot be committed after fencing. Python threads are not forcibly killed; non-cooperative handlers can continue running and must be treated as an operational risk.
8. **Fatal handler signals:** handler BaseException failures are recorded as terminal failures rather than silently leaving a running lease without a recorded outcome.
9. **Stacked-branch CI:** the workflow now runs for the reliability feature branches and pull requests targeting non-main integration branches.

## State and delivery semantics

- Task delivery remains at-least-once.
- A lease token and monotonically increasing generation fence stale workers from updating Task state.
- A timeout is cooperative, not process isolation. A hard kill requires a process/container execution boundary and is outside R1.
- Dead-letter records are quarantined and immutable by application contract; no replay or release operation is provided in this phase.
- Worker credentials are injected by the host. There is no credential issuance, rotation service, remote authentication endpoint, or Agent identity federation in this phase.
- Cloud access, paid services, and external side effects remain disabled by default.

## Validation plan

- Alembic upgrade from the existing 0002 revision through 0003 on SQLite.
- Task Engine tests for UTC normalization, empty error handling, retry backoff, terminal quarantine, and lease fencing.
- Worker Runtime tests for credential rejection, cooperative timeout, non-retryable errors, and BaseException handling.
- Existing broker, inbox/outbox, cancellation, repository contract, and PostgreSQL lease-concurrency tests.
- CI must pass on the exact PR head before the work can be considered validated. The workflow listens to push events on all branches and pull requests targeting any integration branch.

## Explicitly not done

No PR merge, Worker start, scheduler, Agent activation, network delivery, Telegram integration, external model/provider connection, production deployment, or paid resource activation.