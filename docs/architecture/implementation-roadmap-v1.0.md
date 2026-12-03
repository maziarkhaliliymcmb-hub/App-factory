# Implementation Roadmap v1.0 — Reuse-First Bootstrap

**Status:** Planned; implementation not yet activated.  
**Date:** 2026-12-03  
**Architecture basis:** 36 accepted App Factory architecture decisions and Architecture Blueprint v1.0.  
**Reuse basis:** `reuse-inventory-v1.0.md`.

## Delivery strategy

Build App Factory as a self-bootstrapping system using its own initial Agents, but do not allow the system under construction to approve its own sensitive changes. Start with existing CIE/36OS assets through explicit adapters; do not share databases or silently inherit deployment privileges.

## Phase 0 — Repository and contract foundation

**Purpose:** establish a reproducible, testable foundation.

Work:
- Preserve current App Factory schemas, validator, tests and CI templates.
- Define versioned contracts for Project, Agent, Capability, Task, Lease, Run, Artifact, Approval and Evidence.
- Define repository module boundaries and dependency direction.
- Add source-provenance records for every reused component.
- Add a minimal local test profile and PostgreSQL CI service profile.

Exit criteria:
- Schema validation passes for valid and invalid fixtures.
- Contract compatibility tests run in CI.
- Dependency graph has no circular imports.
- Every imported/reused component has provenance and a license/ownership record.
- No worker, external network call or deployment starts during application import or test discovery.

## Phase 1 — Bootstrap Runtime

**Purpose:** safely execute bounded internal tasks.

Reuse:
- Adapt CIE `task_engine.py` lease, fencing, retry and dedupe primitives.
- Adapt CIE lease API request/response semantics.
- Reuse 36OS fail-closed audit transaction pattern.

Build:
- App Factory-owned persistence and migrations.
- Agent identity and versioned capability manifest.
- Task state machine and bounded worker loop with explicit start/stop.
- Message envelope and broker interface; begin with a database-backed queue adapter.
- Cancellation and recovery path.
- Owner-scoped policy enforcement.

Exit criteria:
- PostgreSQL concurrent claims prove no duplicate active lease.
- Expired lease is recovered and stale worker is fenced.
- Retry is bounded; attempt exhaustion becomes terminal failure.
- Duplicate submission is idempotent.
- Worker stops cleanly and can resume after restart.
- Audit write failure rolls back privileged state mutation.
- No Agent can grant itself additional scopes.

## Phase 2 — Four Seed Agents

**Purpose:** create the first internal development team.

Seed roles:
1. Architect — requirements, architecture and ADR proposals.
2. Builder — code changes inside an allowlisted workspace.
3. QA — independent test execution and evidence.
4. Security — dependency, permission and attack-surface review.

Each Agent has a versioned manifest: stable identity, role, capabilities, model requirements, tool grants, input/output schemas, risk ceiling, timeout/budget, and lifecycle state.

Exit criteria:
- Agents can be registered, paused, revoked and version-pinned.
- Builder cannot merge, deploy, edit policy or approve its own changes.
- QA obtains test evidence independently of Builder's claims.
- Security findings block configured high-risk acceptance gates.
- Agent-to-Agent communication uses broker contracts, not direct shared mutable state.

## Phase 3 — Development Toolchain

**Purpose:** enable real application construction.

Adapters:
- Workspace and filesystem allowlist.
- Git branch/commit/PR adapter.
- Test runner with captured logs and exit status.
- Build/package adapter.
- Artifact hash and provenance recorder.
- Network gateway for explicitly approved destinations.

Exit criteria:
- Builder produces a reviewable diff in a disposable workspace.
- No path traversal or writes outside the workspace.
- Every command has timeout, resource ceiling and cancellation.
- CI result is linked to exact source commit.
- Artifact is linked to source, dependencies, toolchain, Agent and test evidence.
- Rollback restores the last accepted version.

## Phase 4 — First Independent Pilot App

**Purpose:** prove the factory on a product other than itself.

Select a small cross-platform or single-platform application with deterministic acceptance criteria. Avoid using App Factory itself as the only pilot, which risks circular validation.

Exit criteria:
- Requirements → architecture → code → tests → build → delivery-readiness report completed.
- QA and Security independently evaluate the output.
- Build is reproducible or differences are explained.
- No production release without separate owner approval.

## Phase 5 — Self-Bootstrapping and Evolution

**Purpose:** allow App Factory to propose and implement improvements to itself.

Lifecycle:
`Observe → Analyze → Propose → Branch → Implement → Test → Independent QA → Risk Gate → Owner Approval (when required) → Activate → Monitor → Rollback`

Rules:
- Self-modification occurs only in a separate branch/workspace.
- The active control plane cannot be replaced by the candidate it is evaluating.
- Policy, credentials, approval protocol, audit integrity and root trust boundaries are protected.
- Promotion from Experience Memory to Genome requires validation evidence.
- Low-risk automated activation is allowed only within a previously approved policy envelope.
- Every activation has a rollback target.

Exit criteria:
- A self-change is proposed, tested and compared against the active baseline.
- Candidate cannot modify its own evaluator or approval authority.
- Failed candidate is rejected or rolled back.
- Full provenance and audit evidence are retained.

## Phase 6 — Distributed Nodes

**Purpose:** add iPhone, Android and optional cloud compute without coupling the core to a device.

Order:
1. Provider-neutral model adapter.
2. iPhone inference adapter (Qwen is a target candidate; device proof and benchmark required).
3. Android node adapter.
4. Optional cloud execution adapter behind budget and egress controls.

Exit criteria:
- Node registration, attestation/trust state, capability and resource reporting.
- Task placement respects privacy, capacity, cost and latency.
- Model inference does not grant tool execution rights.
- Node loss triggers lease recovery without false completion.
- Cloud spend remains under a hard owner-defined budget.

## Critical path

`Contracts → Task/Lease Runtime → Agent Identity & Broker → Seed Agents → Workspace/Git/Test/Build → Independent Pilot → Self-Evolution → Distributed Nodes`

## Explicitly out of scope until separate approval

- Production deployment or public release.
- Always-on autonomous worker activation.
- Paid cloud resources or new paid providers.
- Self-modification of root trust, policy, credential or approval systems.
- Automatic merge of protected branches.

## Reporting rule

A phase is complete only when code, tests and evidence agree. Distinguish:
- **Designed:** contract/specification exists.
- **Implemented:** code exists.
- **Tested:** tests actually ran and passed.
- **Operational:** real environment evidence exists.
- **Activated:** the owner-authorized runtime is enabled.

A merged PR alone does not establish operational readiness.
