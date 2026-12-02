# App Factory Architecture Blueprint v1.0

**Status:** Owner-selected target architecture; documentation baseline only.  
**Date:** 2026-12-03  
**Repository:** `maziarkhaliliymcmb-hub/App-factory`  
**Scope:** App Factory platform architecture, not an activation or deployment authorization.

## 1. Purpose and scope

App Factory is an independent, governed factory for designing, implementing, validating, and preparing Android and iOS mobile applications for installation. Backend services, databases, and APIs are supporting components only when a mobile product requires them. The technology stack is selected per project; Native, Cross-platform, and Hybrid implementations are all permitted when justified by a project ADR.

The architecture is intended to evolve from a small, verifiable core into a more capable distributed system. The first implementation follows the owner's **Core + Pilot** decision: build only the minimum viable core and validate it against one real pilot application. The full target architecture in this document is not a requirement to implement every subsystem in the first release.

This document records the target architecture derived from the 36 owner decisions. It does not activate agents, workers, workflows, telemetry, paid infrastructure, production services, signing, or publishing. Existing repository gates and owner approvals remain in force.

## 2. Architectural principles

1. **Independent product:** App Factory has its own repository and lifecycle. Each generated app has its own repository.
2. **Three-plane separation:** Control Plane, Execution Plane, and Evolution Plane have separate responsibilities and trust boundaries.
3. **Hybrid and replaceable infrastructure:** Model Runtime, Execution Runtime, and Orchestration Runtime are independent; Nodes and Providers are replaceable through adapters.
4. **Agent autonomy within policy:** Agents have distinct identities and bounded permissions. Central policy defines authorization; enforcement occurs at each tool/resource boundary.
5. **Evidence over assertions:** Build, test, security, and release-readiness claims require machine-verifiable evidence tied to an exact commit and artifact.
6. **Progressive contracts:** Project contracts start minimal and grow only when project complexity and system maturity justify it.
7. **Controlled evolution:** The system may generate and evaluate changes to its software components, but generation, validation, approval, activation, and rollback are separate operations.
8. **Owner authority:** Scope changes, sensitive access, budget increases, control-plane changes, signing, publishing, and other irreversible actions remain owner-controlled.
9. **Fail closed on trust boundaries:** Missing policy, identity, provenance, approval, or audit evidence must not silently grant access.
10. **Cost is a hard constraint:** Optimization may select among already authorized resources; it may not create paid commitments or raise approved limits.

## 3. Top-level architecture

The system is divided into three planes.

### 3.1 Control Plane

Owns intent, policy, coordination, and durable state.

- **Owner Interface / Control Tower:** conversational intake plus dashboard for projects, agents, tasks, approvals, budgets, evidence, versions, and audit history. Provides pause, cancel, inspect, diff, and approval actions.
- **Project Contract Manager:** starts with a minimal contract (idea, purpose, target platform, core capabilities) and progressively adds requirements, architecture, UX, security, testing, and delivery contracts.
- **Orchestrator:** coordinates workflows, policy boundaries, resource allocation, and lifecycle gates. It does not directly execute unbounded shell or code operations.
- **Task Engine:** represents project work as a dependency DAG, schedules eligible tasks, tracks leases and state, and coordinates recovery.
- **Message Broker:** sole inter-agent communication transport; supports durable messages, delivery tracking, retry, idempotency, timeouts, and dead-letter handling.
- **Identity and Policy Services:** issue/resolve agent identities, evaluate policy, and publish capability-scoped authorization decisions.
- **Credential Broker:** provides short-lived, task-scoped credentials without exposing raw secrets to agents.
- **Model Registry and Router:** records model capabilities and selects among owner-approved models using quality, latency, cost, device capacity, access constraints, and measured performance. Owner override remains available.
- **Technology and Plugin Registry:** stores approved adapters, plugins, toolchains, platform capabilities, versions, licences, and trust status.
- **Budget and Resource Governor:** enforces project/task budgets and quotas; forecasts cost and allocates approved compute capacity.
- **Approval Service:** creates single-use approvals bound to an exact operation digest, inputs, scope, expiry, and approver identity.
- **State Store:** persists task/workflow state, idempotency keys, inbox/outbox records, and transaction metadata.

### 3.2 Execution Plane

Performs bounded work in isolated environments.

- **Agent Runtime:** runs role-specific agents with distinct identities and capability manifests. Logical roles can include product analysis, architecture, engineering, review, QA, security, and release preparation; the model assigned to each role remains owner-configurable.
- **Model Runtime:** executes inference on approved local or cloud model providers. Qwen local inference on the owner's iPhone is a requirement, but this does not assign Qwen to a particular role.
- **Execution Runtime:** performs file, Git, build, test, emulator, and tool operations through a separately selected and proven execution adapter. Local inference does not imply filesystem, shell, Git, or CI access.
- **Task Sandbox Scheduler:** selects an isolation profile for each task according to risk, data classification, and required capabilities.
- **Tool Gateway / Enforcement Points:** enforce identity, capability, policy, scope, and approval checks at the point of use.
- **Network Egress Gateway:** mediates outbound network requests; checks destination, protocol, identity, policy, and risk.
- **Build and Test Workers:** execute deterministic lint, unit, integration, UI, end-to-end, security, and packaging tasks on suitable runners.
- **Artifact Store:** stores source snapshots, build outputs, test reports, SBOMs, provenance statements, and release candidates with immutable identifiers.

### 3.3 Evolution Plane

Improves the factory through evidence-backed, versioned changes.

- **Experience Memory:** stores operational outcomes, failures, metrics, and evidence references with data minimization.
- **Genome Registry:** stores only validated and approved reusable capabilities, patterns, prompts, policies, and workflow knowledge.
- **Evaluation Engine:** runs fixed and generated benchmark scenarios; compares candidate and incumbent versions across quality, security, cost, latency, reliability, and compatibility.
- **Evolution Orchestrator:** proposes changes to agents, orchestrator, runtimes, and modules; runs candidates in isolated test environments; records evidence and routes changes through approval/activation gates.
- **Technology Discovery and Evaluation:** discovers candidate technologies and plugins, evaluates security, licence, maturity, compatibility, and maintenance cost, then proposes them for registry admission.

Memory and Genome remain distinct: experience is evidence; Genome is validated reusable knowledge. No raw customer/project code or prompts are added to shared learning by default.

## 4. Component relationships

```mermaid
flowchart TB
  Owner[Owner] --> UI[Owner Interface / Control Tower]
  UI --> Contract[Project Contract Manager]
  Contract --> Orch[Orchestrator]
  Orch --> Task[Task Engine / DAG]
  Orch --> Policy[Identity & Policy Services]
  Orch --> Budget[Budget & Resource Governor]
  Orch --> ModelRouter[Model Registry & Router]
  Task <--> Broker[Durable Message Broker]
  Broker <--> Agents[Agent Runtime]
  Agents --> ModelRuntime[Model Runtime]
  Agents --> ToolGW[Tool Gateway / Enforcement]
  Policy --> ToolGW
  Policy --> Cred[Credential Broker]
  Cred --> ToolGW
  ToolGW --> Sandbox[Task Sandbox Scheduler]
  Sandbox --> Workers[Execution / Build / Test Workers]
  Workers --> Artifacts[Artifact & Provenance Store]
  Workers --> Egress[Network Egress Gateway]
  Egress --> External[Approved Providers / APIs / Repositories]
  Workers --> Audit[Append-only Audit Ledger]
  Orch --> Audit
  UI --> Approval[Owner Approval Service]
  Approval --> Policy
  Workers --> Obs[Observability]
  Agents --> Obs
  Orch --> Obs
  Artifacts --> Evolution[Evolution & Evaluation Plane]
  Audit --> Evolution
  Obs --> Evolution
  Evolution --> Genome[Versioned Genome Registry]
  Evolution --> Memory[Experience Memory]
  Genome --> Contract
  Genome --> Agents
```

The diagram is a logical view. It does not prescribe a single deployment topology or vendor. Every cross-component call must use a versioned contract and authenticated identity.

## 5. Agent model and authority

Agents are independent principals, not trusted peers. Each agent has:

- a unique identity and version;
- a declared capability manifest;
- task-scoped input and output contracts;
- a private memory namespace;
- explicit project/task data access;
- an auditable execution identity;
- no ability to grant itself additional privileges.

Inter-agent communication occurs through the Message Broker, not undocumented direct chat or shared mutable state. Agents may access approved resources directly through permitted tools, but each access is enforced by the relevant gateway/resource boundary under central policy.

The Architect/Reviewer, Builder, and independent QA separation in the current pilot remains valid. The broader role catalogue is a target capability, not a requirement to instantiate all roles immediately. Model-to-role assignment remains pending owner selection.

## 6. Task and workflow semantics

### 6.1 Project graph

A project is represented by a directed acyclic graph (DAG). Each task has a stable identifier, type, input/output schema, dependencies, owner, required capabilities, risk classification, budget envelope, timeout, retry policy, and acceptance criteria.

Independent tasks may execute in parallel. A task becomes eligible only when its dependencies have satisfied their completion conditions.

### 6.2 Immutable project graph and adaptive recovery

The approved project DAG is immutable during normal execution. Recovery may generate a separate, versioned **Execution Plan** that changes the route used to complete already-approved work (for example, retry on another worker or select an approved fallback provider). It must not silently alter project scope, acceptance criteria, task dependencies, or architecture. Those changes require owner approval and a new approved graph revision.

### 6.3 Delivery and state

- Use durable state machines for projects, workflows, tasks, approvals, and artifacts.
- Use leases, heartbeats, fencing tokens, bounded retries with backoff, timeouts, and dead-letter handling.
- Use Inbox/Outbox patterns and idempotency keys for message and operation deduplication.
- Use Saga/compensation for multi-step operations that cannot share one database transaction.
- Assume at-least-once delivery; do not claim exactly-once execution. Make repeated delivery safe through idempotency and reconciliation.
- Persist checkpoints and evidence so interrupted work can resume without assuming that an external side effect did not happen.

## 7. Project contract and product lifecycle

The contract maturity path is progressive:

| Maturity | Contract content | Use |
|---|---|---|
| A | Name, goal, target platform, core capabilities | Initial intake and simple projects |
| B | Functional/non-functional requirements, constraints, acceptance criteria | Projects needing structured scope |
| C | Separate product, architecture, UX, security, test, and delivery contracts | Complex projects |
| D | Adaptive generation and refinement of project-specific contracts | Mature factory operation |

A project may remain at a lower maturity level when appropriate. Maturity is not a forced linear checklist; it is selected based on complexity and risk. Contract changes that alter scope or acceptance require owner approval.

Lifecycle: idea → contract → product specification → architecture/ADRs → scaffold → implementation tasks → CI and independent review → independent QA/security → build/package → release-readiness manifest → owner-controlled signing/distribution/publishing. Release readiness is not release authorization.

## 8. Security, trust, and data boundaries

### 8.1 Adaptive isolation with a non-reducible floor

Isolation is selected per task based on risk and data classification. Low-risk metadata-only work may use a constrained shared worker; untrusted code, dependency installation, secret-adjacent work, and sensitive data processing require isolated ephemeral environments. The adaptive selector may strengthen controls; it cannot bypass mandatory isolation floors or weaken host protections.

### 8.2 Data isolation

Data is partitioned by organization, project, agent, task, and runtime. Cross-boundary sharing requires an explicit policy decision and a purpose-limited transfer path. Agent-private memory, project memory, experience memory, and Genome have separate access and retention rules. Cross-project access is denied by default.

### 8.3 Credentials

Agents never receive raw long-lived secrets. The Credential Broker issues short-lived, least-privilege credentials bound to agent identity, task, resource, action, and expiry. Credentials are revoked on completion, cancellation, policy change, or suspected compromise. Rotation and just-in-time issuance are automated where supported.

### 8.4 Network egress

All outbound connections pass through the egress gateway. Unknown destinations are denied by default. Adaptive detection can flag or block unusual behavior, but cannot independently promote an unknown destination to trusted status. New sensitive destinations require owner approval and registry admission.

### 8.5 Owner approval

Approvals are structured, risk-aware, single-use, time-bounded, and bound to the exact operation digest and input version. Any material change to the operation invalidates the approval. Approval evidence records the approver, decision, scope, timestamp, expiry, and operation hash. Conversational consent alone is not sufficient for sensitive or irreversible actions.

### 8.6 Audit integrity

Raw audit events are append-only and cryptographically chained/signed. Agents and analysis engines cannot alter or delete raw evidence. Independent checkpoints and backups protect against wholesale history replacement. Analytics may derive findings but must preserve references to source evidence.

## 9. Reliability, observability, and disaster recovery

Reliability includes heartbeat, lease, fencing, retry/backoff, circuit breaker, fallback, dead-letter handling, recovery plans, and compensation. Adaptive recovery can select among already approved options; it cannot turn a failed or unverified task into a success.

Observability uses correlated logs, metrics, and distributed traces with project/task/agent/run identifiers. Root-cause analysis and anomaly detection may propose mitigations. Cost controls must not suppress mandatory security, approval, or audit evidence.

Backups cover source/configuration, databases, agent/project/experience memory, Genome, audit checkpoints, artifacts, provenance, and registry metadata. Backups are encrypted, access-controlled, integrity-checked, and periodically restore-tested. RPO/RTO are defined per subsystem before production operation. Disaster recovery cannot create paid capacity or move sensitive data to an unapproved provider without owner authorization.

## 10. Artifact provenance and software supply chain

Every buildable artifact is linked to:

- source commit and repository identity;
- project/task/workflow identifiers;
- agent, model, runtime, toolchain, and configuration versions;
- dependency lockfiles and SBOM;
- build environment and runner identity;
- test, security, and QA evidence;
- artifact digest and signature/provenance statement.

Builds should be reproducible where the platform/toolchain permits. Differences must be recorded rather than hidden. Plugin and dependency admission includes licence, security, maturity, compatibility, maintenance, and provenance checks. Discovery or successful sandbox testing does not grant production trust.

## 11. Model, compute, and technology strategy

Model Runtime, Execution Runtime, and Orchestration Runtime are independent interfaces. The Model Router selects only among owner-approved providers and models using capability matching, quality, latency, cost, capacity, privacy constraints, and measured outcomes. The owner can pin or override a model.

Qwen inference is required to run locally on the owner's iPhone. The iPhone inference requirement does not imply that Git, filesystem, shell, build, or CI execution runs on the phone. The execution adapter is a separate component and must pass an end-to-end permission and rollback proof before Builder activation.

Compute placement is hybrid across iPhone, local devices, and cloud nodes. A resource optimizer may forecast and allocate within approved budgets and quotas. Any purchase, paid service activation, budget increase, or unapproved data transfer requires owner approval.

Adapters normalize provider-specific APIs; plugins add optional capabilities. The core must remain usable without CIE/AGP. CIE/AGP integration is optional and separately versioned, never a hard dependency of the factory core.

## 12. Controlled self-evolution

The Evolution Plane may generate candidate changes to agents, orchestrator, runtimes, and internal modules. The lifecycle is:

1. observe and collect minimized operational evidence;
2. identify a measurable improvement hypothesis;
3. generate a versioned candidate;
4. run isolated tests, security checks, and comparative benchmarks;
5. compare candidate with incumbent across quality, reliability, security, cost, latency, and compatibility;
6. create a provenance-backed change proposal;
7. activate only within pre-authorized low-risk policy; otherwise request owner approval;
8. monitor the canary/activated version and roll back on regression.

Generating a candidate never activates it. Security roots, identity authority, policy enforcement, owner approval, budget ceilings, and signing/publishing authority are protected boundaries. Experience Memory does not automatically become Genome; promotion requires validation and the required approval.

## 13. Deployment architecture

The target deployment separates Control Plane from Execution Plane. Control services may be hosted centrally while model, execution, storage, and worker services run on suitable local, mobile, or cloud Nodes. Node placement is selected using approved capacity, latency, cost, data classification, and provider constraints.

Deployment adapters abstract infrastructure providers. Migration must preserve identity, state, policy, secrets references, audit continuity, and artifact provenance. Control-plane migration, credential movement, data residency changes, and paid capacity activation require explicit owner approval. Provider independence is a design goal, not a claim that migration is already implemented.

## 14. Versioning and reproducibility

Version independently:
- product/project contract;
- agent definition and prompt;
- model and inference configuration;
- orchestration and execution runtimes;
- toolchain and plugins/adapters;
- Playbook and Genome;
- task/workflow schema;
- artifact and release manifest.

Each run records a manifest of exact versions, configuration digests, dependencies, inputs, outputs, and evidence references. A prior run should be reconstructable to the extent allowed by external provider availability and platform nondeterminism.

## 15. Initial implementation boundary: Core + Pilot

The first implementation should validate the smallest useful vertical slice, not build the entire target platform.

**Core-first capabilities for the pilot:**
1. versioned project contract at maturity A, with a path to later maturity levels;
2. one Orchestrator and durable DAG Task Engine;
3. Message Broker contract (an initial implementation may be lightweight but must preserve the durable message semantics);
4. explicit agent identities and minimum capability manifests;
5. policy checks at tool boundaries;
6. task-level sandbox appropriate to the pilot risk;
7. one selected Model Adapter and one separately proven Execution Adapter;
8. deterministic repository/build/test workflow with independent QA evidence;
9. durable state, idempotency, audit events, and basic correlated observability;
10. artifact manifest and owner-controlled approval gates.

**Defer until evidence justifies them:** adaptive policy learning, automatic plugin discovery/admission, multi-provider migration, broad autonomous self-modification, sophisticated compute economy, advanced predictive observability, and cross-node disaster recovery. Define extension contracts early where they are cheap; do not implement speculative infrastructure before the pilot requires it.

The pilot app itself remains to be selected and approved. Agent/model assignment, iPhone Qwen execution adapter, CI workflow activation, paid infrastructure, secrets, signing, publishing, and production activation remain separate owner decisions.

## 16. Architecture decision register

This register summarizes the 36 owner selections. The linked ADRs should be created as implementation work is decomposed; this blueprint is the consolidated baseline, not a substitute for individual change records.

| # | Decision area | Owner selection |
|---:|---|---|
| 1 | Product identity | A — App production factory |
| 2 | Production domain | D — Extensible domain |
| 3 | Production model | D — Self-evolving factory |
| 4 | Evolution scope | C — All software components |
| 5 | Learning architecture | C — Memory + Genome |
| 6 | Agent coordination | C — Hierarchical hybrid |
| 7 | Compute infrastructure | C — Hybrid distributed computing |
| 8 | Model selection | D — Adaptive hybrid allocation |
| 9 | Quality control | C — Independent multi-layer validation |
| 10 | Version management | C — Multi-layer dependency-aware versioning |
| 11 | Agent access model | B — Independent Agent identities/access |
| 12 | Agent communication | B — Message Broker |
| 13 | Memory/context | C — Hybrid multi-layer memory |
| 14 | Owner interface | C — Conversation + Control Tower |
| 15 | Product lifecycle | C — Development to release readiness |
| 16 | Technology strategy | D — Adaptive technology ecosystem |
| 17 | Workflow automation | C — Automation with control points |
| 18 | Task execution | C — Dependency DAG |
| 19 | Project contract | A → D — Progressive maturity |
| 20 | Policy enforcement | C — Central policy, distributed enforcement |
| 21 | Execution isolation | D — Adaptive isolation |
| 22 | Secrets/credentials | D — Adaptive credential management |
| 23 | Resilience/recovery | D — Adaptive resilience |
| 24 | Artifact provenance | D — Adaptive verifiable provenance |
| 25 | Resource/cost governance | D — Self-optimizing compute economy |
| 26 | Agent evaluation/evolution | D — Evidence-driven adaptive evolution |
| 27 | Plugin architecture | D — Adaptive plugin ecosystem |
| 28 | MVP strategy | C — Core + Pilot |
| 29 | Data isolation | D — Adaptive multi-layer isolation |
| 30 | Network egress | D — Adaptive egress governance |
| 31 | Audit integrity | D — Adaptive audit and event integrity |
| 32 | Owner approvals | D — Adaptive, operation-bound approval |
| 33 | State/transactions | D — Adaptive state and transaction management |
| 34 | Backup/DR | D — Adaptive disaster recovery |
| 35 | Observability | D — Adaptive observability |
| 36 | Factory deployment | D — Adaptive, infrastructure-agnostic deployment |

## 17. Explicitly unapproved or unproven items

- Final model-to-role mapping.
- Exact Qwen model/runtime configuration and successful iPhone execution proof.
- Execution adapter for filesystem, Git, shell/build/test operations.
- Pilot app selection.
- Activation of GitHub Actions or other CI workflows.
- Repository administration, secrets, signing, publishing, and production permissions.
- Any paid provider, new cloud capacity, or budget increase.
- Runtime deployment or autonomous operation of the target architecture.

## 18. Acceptance criteria for this blueprint

- [ ] All 36 owner decisions are represented without changing their selected options.
- [ ] Existing Android/iOS product boundary is preserved.
- [ ] Control, Execution, and Evolution responsibilities are separated.
- [ ] Agent identity, policy, credentials, data, sandbox, and egress boundaries are explicit.
- [ ] DAG immutability is reconciled with adaptive recovery through a separate execution plan.
- [ ] No exactly-once execution claim is made.
- [ ] Candidate generation is separated from validation, approval, activation, and rollback.
- [ ] The Core + Pilot implementation boundary is explicit.
- [ ] Unapproved decisions and unproven capabilities are listed.
- [ ] No workflow, worker, secret, paid service, or production system is activated by this document.

---

**Change control:** Changes to owner-selected decisions require a new explicit owner decision and a corresponding ADR/change record. This document may be refined for implementation detail without silently changing the selected architecture.
