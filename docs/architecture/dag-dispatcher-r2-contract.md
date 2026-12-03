# R2 — DAG Dispatcher Contract and Implementation Plan

Status: design contract only; no dispatcher code, schema migration, scheduler, or runtime activation is included in this commit.

## 1. Purpose and boundary

R2 adds a durable workflow layer above the existing Task Engine. A Workflow is a versioned directed acyclic graph (DAG) of logical steps. The dispatcher decides when a step is eligible and enqueues it as a durable Task. The existing Task Engine remains the authority for task leases, attempts, retry timing, fencing, cancellation state, and terminal outcomes.

The DAG layer MUST NOT depend on a particular model, inference provider, Agent vendor, Agent Runtime, Worker identity, or execution host. A node names a registered logical task type and a JSON payload; execution remains behind the existing registered-handler boundary.

R2 does not start a scheduler or Worker. Dispatch is an explicit, bounded operation invoked by a caller. Importing the package has no side effects.

## 2. Immutable workflow definition

A WorkflowDefinition is immutable after validation and creation. It contains:
- schema_version;
- workflow_type and definition_version;
- an ordered collection of uniquely named nodes;
- each node's registered task_type, JSON-object payload template, and bounded retry policy reference;
- a list of directed dependency edges;
- workflow-level concurrency and failure-policy settings.

A canonical JSON representation is hashed with SHA-256. A WorkflowRun pins the exact definition version and digest at creation. Updating a workflow means publishing a new definition version; an existing run is never silently rewritten.

No executable code, shell command, import path, model/provider selection, credential, or arbitrary URL may be embedded in a node definition. Payloads are data only and are passed to pre-registered task handlers.

## 3. DAG validation

Creation MUST reject:
- an empty graph or a graph above the configured node-count ceiling;
- duplicate node IDs;
- duplicate edges, self-edges, unknown source/target nodes;
- cycles, including cycles spanning multiple disconnected components;
- missing or unregistered logical task types;
- non-object payloads or payloads that cannot be canonically serialized;
- concurrency values outside configured hard bounds;
- unsupported failure policies or schema versions.

Validation uses deterministic topological sorting. The validated node and edge representation is persisted in canonical order so the same definition yields the same digest independent of input ordering.

## 4. Durable state model

The proposed persistence model is:
- WorkflowDefinition: immutable versioned graph, canonical digest, validation metadata.
- WorkflowRun: pinned definition reference/digest, idempotency key, lifecycle state, cancellation timestamp, timestamps, and aggregate outcome.
- WorkflowNodeRun: one durable record per (run_id, node_id), dependency status, linked Task ID, attempt/outcome projection, and timestamps.

Suggested WorkflowRun states: `created`, `running`, `succeeded`, `failed`, `cancel_requested`, `cancelled`.

Suggested WorkflowNodeRun states: `pending`, `queued`, `running`, `succeeded`, `failed`, `skipped`, `cancelled`.

Task records remain the execution source of truth. Node status is a durable workflow projection reconciled from the linked Task; it must not invent a separate lease or retry counter.

## 5. Dispatch algorithm

A bounded `dispatch_ready(run_id, limit)` operation runs in a caller-owned database transaction and:
1. locks the WorkflowRun row using database-appropriate row locking;
2. rejects or no-ops terminal/cancel-requested runs;
3. reconciles known linked Task outcomes into node projections;
4. finds pending nodes whose every dependency has succeeded;
5. enforces per-run in-flight concurrency and the caller's dispatch limit;
6. enqueues each eligible node through the existing idempotent Task Engine API;
7. records the resulting Task ID and queued state atomically with the workflow projection;
8. recalculates aggregate WorkflowRun state and writes audit events.

The idempotency key for a node Task is derived from the immutable run ID, definition digest, and node ID. Repeated dispatch calls therefore cannot create duplicate logical Task instances for the same node. Any digest or routing mismatch is a hard conflict, not a second execution.

The dispatcher MUST NOT claim or execute Tasks itself. WorkerRuntime remains a separate opt-in component.

## 6. Dependency and failure semantics (R2 v1)

The only dependency condition in R2 v1 is `all_success`: a node becomes eligible only when every direct predecessor has succeeded.

The default workflow failure policy is `fail_fast_per_branch`:
- when a node reaches terminal failure, its pending descendants are marked `skipped` with a causal reference to the failed ancestor;
- already-running independent branches are allowed to finish;
- no new descendant of a failed node is dispatched;
- the WorkflowRun becomes `failed` when no node remains queued/running and at least one node failed.

A failure in one branch does not cancel unrelated branches. Global fail-fast cancellation, continue-on-error dependencies, conditional edges, compensation/Saga behavior, and human approval nodes are explicitly deferred; they require separate versioned contracts.

If every node succeeds, the run succeeds. If the owner cancels a run, pending nodes become cancelled and linked queued/running Tasks receive the existing durable Task cancellation request. The run becomes cancelled only after no linked Task remains running. Cancellation is cooperative for running handlers, consistent with the Task Engine contract.

## 7. Retry, recovery, and reconciliation

Task Engine owns retry and lease recovery. A node remains linked to its same Task across Task-level retries. The dispatcher does not create a replacement Task merely because a Task is queued for retry or has an expired lease.

A bounded reconciliation pass reads linked Task states and updates WorkflowNodeRun projections. Repeated reconciliation is idempotent. A crash between Task enqueue and workflow projection must be prevented by one database transaction; if a future adapter cannot share that transaction, it must use an explicit outbox protocol rather than best-effort dual writes.

A run can be resumed by invoking dispatch/reconciliation again. No in-memory scheduler state is authoritative.

## 8. Concurrency and resource controls

R2 v1 includes:
- hard maximum node count per definition;
- hard maximum dispatch batch size;
- per-run maximum in-flight node count;
- optional caller-supplied global dispatch budget;
- deterministic node ordering among equally eligible nodes;
- database locking to prevent two dispatchers from concurrently materializing the same node.

A workflow-level concurrency limit is a ceiling, not a promise that capacity exists. The dispatcher never raises a WorkerRuntime pool limit, starts workers, allocates cloud resources, or purchases services.

## 9. Audit, provenance, and observability

Every definition publication, run creation, node enqueue, node outcome projection, cancellation request, and terminal run transition emits an audit event in the same transaction as the state mutation.

Records must preserve:
- definition version and digest;
- workflow run ID and node ID;
- linked Task ID and Task payload hash;
- actor identity and operation timestamp;
- causal failure reference where a node is skipped.

R2 v1 does not claim cryptographic audit immutability beyond the existing audit contract. Hash chaining, signed checkpoints, and external immutable backups remain governed by the separate audit/integrity roadmap.

## 10. Transaction and database requirements

- Workflow state changes and Task enqueue must commit atomically on the same database transaction.
- Unique constraints are required for (definition type, version), (run idempotency scope, key), and (run_id, node_id).
- Foreign keys must prevent orphaned node runs and invalid Task references.
- Row-locking behavior must be tested on PostgreSQL; SQLite tests alone are insufficient evidence for concurrent dispatch correctness.
- SQLite support remains useful for deterministic unit tests but is not a substitute for PostgreSQL concurrency proof.
- No assumption of exactly-once execution is made. The contract guarantees idempotent logical Task creation; handlers must still make external effects idempotent/reconcilable.

## 11. Proposed implementation slices

R2-A — Persistence and immutable definitions
- SQLAlchemy models and migration for definitions, runs, and node runs.
- Canonical serializer, DAG validator, deterministic topological order.
- Unit tests for invalid graphs, digest stability, and definition immutability.

R2-B — Run creation and dispatch
- Idempotent run creation.
- Transactional node Task enqueue using the Task Engine.
- Dependency resolver and per-run concurrency ceiling.
- SQLite integration tests and audit assertions.

R2-C — Reconciliation, failure propagation, cancellation
- Task-to-node state projection.
- Branch-local skip propagation and aggregate run state.
- Workflow cancellation mapped to existing Task cancellation.
- Crash/retry/repeated-dispatch tests.

R2-D — PostgreSQL concurrency and adversarial validation
- Concurrent dispatcher tests proving one logical Task per node.
- Race tests for cancellation versus dispatch and completion.
- Migration upgrade tests and full existing regression suite.
- Independent review before considering the PR ready.

## 12. Explicit non-goals and safety gates

This contract does not implement or authorize:
- an always-on scheduler or automatic polling service;
- starting or enabling WorkerRuntime;
- Agent selection, Agent Runtime invocation, model inference, or provider failover;
- shell, filesystem, Git, deployment, network, or external side effects;
- dynamic graph mutation during a run;
- automatic release/merge to main or production activation;
- paid infrastructure or cloud services.

All runtime execution remains disabled unless separately enabled through the existing explicit controls. Any future side effect must pass through the approved Effect Gateway design and owner authorization boundary.

## 13. Acceptance criteria

R2 is not considered complete until:
1. DAG validation rejects every invalid graph class listed above.
2. Definition and run idempotency are proven under repeated and concurrent requests.
3. Two concurrent dispatchers cannot enqueue duplicate logical node Tasks.
4. Only nodes with all-success dependencies are dispatched.
5. Failure propagation skips descendants without suppressing independent branches.
6. Workflow cancellation durably requests cancellation of linked Tasks and does not report terminal cancellation while a linked Task is still running.
7. Reconciliation is repeatable and recovers after process interruption.
8. PostgreSQL concurrency, migration, and complete regression CI pass on the exact PR head.
9. No Worker, Scheduler, Agent, Provider, or production service is activated by tests or imports.
