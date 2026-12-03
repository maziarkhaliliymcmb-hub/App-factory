# Bootstrap Module Design v1.0

**Status:** Design baseline for Phase 0 / Phase 1. Not implemented.  
**Date:** 2026-12-03  
**Target runtime:** Python control-plane service, provider-neutral model adapters, isolated execution adapters.  
**Reuse policy:** Adapt CIE/36OS components through explicit package boundaries; no shared operational database.

## 1. Repository layout

The current repository is a specification/validation scaffold. Introduce the runtime under `app_factory/` without moving or replacing the existing top-level `schemas/`, `scripts/`, `tests/`, `docs/`, or `playbook/` directories.

```text
app_factory/
  __init__.py
  api/
    health.py
    projects.py
    agents.py
    tasks.py
    approvals.py
  domain/
    contracts/
      project.py
      agent.py
      capability.py
      task.py
      lease.py
      approval.py
      artifact.py
    enums.py
    errors.py
  control/
    orchestrator.py
    dag.py
    scheduler.py
    state_machine.py
    recovery.py
    policy.py
    approval.py
  agents/
    identity.py
    manifest.py
    registry.py
    runtime.py
  messaging/
    envelope.py
    broker.py
    inbox.py
    outbox.py
    dead_letter.py
  models/
    registry.py
    router.py
    adapters/
      base.py
      openai_compatible.py
      anthropic_compatible.py
      local_http.py
  execution/
    workspace.py
    tool_gateway.py
    sandbox.py
    adapters/
      base.py
      git.py
      test_runner.py
      build.py
  persistence/
    database.py
    models.py
    repositories/
    migrations/
  security/
    principal.py
    scopes.py
    enforcement.py
    secrets.py
    egress.py
  audit/
    events.py
    writer.py
    integrity.py
  quality/
    test_orchestrator.py
    evidence.py
  artifacts/
    manifest.py
    provenance.py
  evolution/
    experience.py
    genome.py
    evaluator.py
tests/
  unit/
  integration/
  contract/
  security/
```

The tree is a target module boundary, not a requirement to create every file in the first commit. Phase 1 should create only the packages needed for contracts, persistence, task lifecycle, agent registry, broker interface, policy enforcement and audit.

## 2. Dependency direction

Allowed dependency direction:

- `api` → `control` / `agents` / `domain`
- `control` → `domain` / interfaces in `messaging`, `persistence`, `security`
- `agents` → `domain` / `models` / interfaces in `execution`
- adapters implement interfaces; domain/control code must not import provider SDKs directly.
- `audit` and `security` are enforcement services; Agent code cannot write around them.
- `evolution` consumes versioned evidence; it cannot mutate active policies, credentials or its own evaluator.

No circular imports. No CIE or 36OS imports from core domain modules. Cross-repository reuse is copied/adapted into App Factory with source provenance and contract tests, not imported at runtime from another repository.

## 3. Initial contracts

### Project

Required fields: `project_id`, `name`, `goal`, `platform_targets`, `contract_level`, `contract_version`, `owner_id`, `created_at`.

Contract levels start at A and can advance A→B→C→D based on evidence. A project may remain at a simpler level. Promotion must preserve prior contract versions and record who approved scope/acceptance changes.

### Agent Manifest

Required fields: `agent_id`, `manifest_version`, `role`, `capabilities`, `model_requirements`, `tool_grants`, `data_scope`, `risk_ceiling`, `budget_limit`, `timeout_seconds`, `lifecycle_state`.

The model/provider identity is separate from Agent identity. Manifest updates create a new version; active runs pin the exact version. Agent cannot change its own grants or risk ceiling.

### Task

Required fields: `task_id`, `project_id`, `run_id`, `task_type`, `payload_ref`, `payload_hash`, `status`, `priority`, `attempt`, `max_attempts`, `idempotency_key`, `created_at`, `available_at`.

A Task is part of a versioned DAG. The DAG is immutable after run start. A recovery plan is separately versioned and may not silently change approved scope or acceptance criteria.

### Lease

Required fields: `lease_id`, `task_id`, `worker_principal_id`, `lease_token_hash`, `generation`, `issued_at`, `expires_at`, `heartbeat_at`.

The worker receives the opaque lease token once. Persistence stores a hash where feasible. Heartbeat and completion must match task, principal, token, generation, running state and unexpired lease. Stale generations are rejected.

### Approval

Required fields: `approval_id`, `operation_type`, `operation_hash`, `input_hash`, `requested_by`, `approved_by`, `scope`, `expires_at`, `nonce`, `status`.

Approval is one-time and bound to the exact operation and input. Any payload change invalidates the approval. Approval does not itself execute the operation.

## 4. CIE reuse adapter mapping

| App Factory interface | CIE source | Adaptation |
|---|---|---|
| `TaskRepository` / lifecycle service | `app/services/task_engine.py` | Preserve fencing and bounded retry; replace CIE ORM models with App Factory-owned models and migrations. |
| `LeaseAPI` | `app/task_lease_api.py` | Preserve explicit claim/heartbeat/complete credentials; add App Factory principal and project binding. |
| `AgentRegistryPort` | `app/services/agent_registry.py` | Extend to immutable Agent identity and versioned manifests; do not treat provider/model row as Agent identity. |
| `ModelAdapter` | `app/services/adapters.py` | Reuse canonical request envelope pattern; inference only, no implicit tool execution. |
| `EgressTransportPort` | `app/services/runtime.py` | Reuse hardened transport concepts; move distributed quotas/circuit state to shared persistence and enforce centrally. |

## 5. 36OS reuse boundary

- Use the fail-closed atomic audit pattern from 36OS as a reference for App Factory privileged writes.
- Use Change Record and Decision schemas as provenance references, with App Factory-specific records.
- Do not share 36OS operational tables or bypass its canonical governance API.
- Genome integration is an adapter planned after the Bootstrap Runtime; App Factory's development genome cannot mutate protected 36OS root data.

## 6. Persistence decision for the first implementation

Use SQLAlchemy with explicit versioned migrations. SQLite may be used for fast unit tests, but PostgreSQL is the concurrency authority for lease/locking integration tests. Do not rely on `create_all` as production migration strategy.

Every state transition and its required audit event must commit atomically. Outbox records must be committed with the state change they publish. Delivery is at-least-once; handlers must be idempotent.

## 7. First implementation slice

Implement only this vertical slice:

1. App Factory-owned database models and migration baseline.
2. Task enqueue with idempotency key and payload hash.
3. Task claim with lease token and monotonic fencing generation.
4. Heartbeat and completion conditional on valid lease.
5. Expiry recovery, bounded retry and terminal failure.
6. Atomic audit events for claim/heartbeat/complete and privileged mutations.
7. Unit tests plus PostgreSQL integration tests for concurrent claim and stale-worker fencing.

Do not yet implement autonomous scheduling, always-on workers, arbitrary shell, unrestricted filesystem, provider tool-calls, deployment, signing, or production publishing.

## 8. Acceptance tests

- Same idempotency key + same task payload returns the original task; mismatched payload is rejected.
- Two PostgreSQL workers cannot claim the same active task lease.
- Expired lease is recoverable; old token/generation cannot heartbeat or complete.
- Retry delay is bounded; max-attempt exhaustion is terminal.
- Audit insert failure rolls back the privileged state mutation.
- Outbox and state mutation are atomic.
- Importing the application does not start a worker or network call.
- Cancellation and graceful worker shutdown are covered before any worker is enabled.

## 9. Source provenance

Initial source candidates are recorded in `reuse-inventory-v1.0.md`. Each adapted module must carry a provenance entry with source repository, source commit, source path, adaptation summary, license/ownership check, and local test evidence.

## 10. Activation boundary

This design does not create or start workers, add secrets, connect paid services, enable CI deployment, grant GitHub permissions, sign applications, or publish releases. Those are separate operations requiring their own verification and owner authorization.
