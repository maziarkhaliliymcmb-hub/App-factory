# Agent Reliability Contracts — R0

**Status:** Architecture contract proposal; owner-approved direction under ADR-037  
**Scope:** Contract definitions only. No live Provider, Agent Runtime, Worker, Effect Gateway, or production activation.  
**Parent baseline:** App Factory PR #2 head `ee4ca744909d5628d0b929010899136067627506`

## 1. Purpose and normative rules

This document defines the first provider-neutral contracts needed to build the Agent Reliability & Failover Layer. It refines ADR-037 and does not replace the existing owner-selected architecture decisions.

The terms MUST, MUST NOT, SHOULD, and MAY are normative.

1. Model inference and Agent execution MUST be separate interfaces and separate health domains.
2. A logical Agent role MUST NOT be permanently identified with a specific vendor, model, or hosted runtime.
3. Task Engine and Orchestrator MUST remain authoritative for durable task state, lease ownership, attempts, and workflow continuity.
4. An Agent or inference Provider MUST NOT directly commit external effects. It may return proposed effect intents; the Effect Gateway is the controlled execution boundary.
5. Every attempt MUST carry authenticated workload identity, task identity, attempt identity, lease generation, policy snapshot digest, and bounded resource limits.
6. Failover MUST NOT expand data access, capabilities, credentials, network permissions, or budget.
7. A stale attempt MUST NOT commit a result, checkpoint, or effect.
8. Generic exactly-once execution of external effects is NOT promised. Use destination idempotency and reconciliation; park unknown outcomes when safe reconciliation is impossible.
9. All real adapters and runtime activation MUST remain opt-in and disabled by default.

## 2. Domain model and identity boundaries

The following identifiers have distinct meanings:

| Identifier | Meaning | Stability |
|---|---|---|
| `agent_id` | Logical Agent identity / role instance (e.g. `software-engineer`) | Stable across runtime replacement |
| `runtime_id` | Agent Runtime implementation or deployment adapter | Versioned and replaceable |
| `provider_id` | Inference service/provider identity | Registry-controlled |
| `model_id` | Exact model identifier/revision | Registry-controlled |
| `model_family_id` | Controlled model-family classification | Registry-controlled; never trusted from provider self-description |
| `task_id` | Durable Task Engine task identity | Stable across retries/failover |
| `attempt_id` | One execution attempt | Unique per attempt |
| `attempt_epoch` | Monotonic generation for provider/runtime replacement within a task execution lineage | Monotonic |
| `lease_generation` | Task Engine fencing generation | Authoritative for task ownership |
| `effect_id` | Durable proposed/executed external effect identity | Stable across retries of the same logical effect |

An Agent definition is a logical contract and capability manifest. A runtime binding maps that logical Agent to an eligible Agent Runtime. The runtime may itself call an inference Provider through the Inference Layer. Neither mapping changes the logical `agent_id`.

The Agent Registry MUST distinguish:
- logical Agent definition and role;
- runtime adapter and runtime version;
- inference Provider/model bindings, when applicable;
- validated capabilities and supported data classes;
- policy grants and resource ceilings;
- availability and health state.

## 3. Shared invocation envelope

Every dispatch MUST carry a versioned, canonical envelope:

| Field | Required | Rule |
|---|---:|---|
| `contract_version` | yes | SemVer-compatible contract version |
| `task_id` | yes | Existing durable task |
| `attempt_id` | yes | Unique attempt |
| `attempt_epoch` | yes | Monotonic within the task lineage |
| `lease_generation` | yes | Must match current Task Engine lease |
| `agent_id` | Agent dispatch | Logical Agent identity |
| `runtime_id` | Agent dispatch | Selected runtime binding |
| `provider_id`, `model_id` | Inference dispatch/result | Resolved through trusted registry |
| `project_id`, `run_id` | when scoped | Existing project/run boundary |
| `input_packet_ref` | yes | Durable, access-controlled input/context reference |
| `data_class` | yes | Policy classification; default deny if absent |
| `policy_digest` | yes | Digest of the exact policy snapshot used |
| `capability_grants` | yes | Explicit least-privilege grant set |
| `deadline_at` | yes | Absolute deadline |
| `budget_reservation_ref` | yes | Hard budget reservation or explicit zero-cost local reservation |
| `checkpoint_ref` | optional | Last accepted provider-neutral checkpoint |
| `trace_id` | yes | Correlation across task, attempt, runtime, and effects |

The envelope MUST be authenticated and integrity-protected at the dispatch boundary. A caller-supplied string is not proof of identity. The receiver MUST validate issuer, audience, expiry, signature/token binding, and the task/attempt/lease tuple before accepting work.

Secrets MUST NOT be embedded in the envelope or checkpoint. Use scoped credential references resolved only by an authorized gateway.

## 4. InferencePort contract

### Responsibility

InferencePort performs model inference only. It does not own task lifecycle, Agent identity, workflow orchestration, filesystem access, Git access, shell execution, build execution, or external effects.

### Operations

- `infer(request: InferenceRequest) -> InferenceResult`
- `get_capabilities() -> InferenceCapabilities`
- `health_probe() -> ProviderHealth`

Implementations MAY expose streaming as an optional extension, but the baseline contract MUST support a bounded request/response path.

### InferenceRequest

Required fields:
- shared invocation identifiers: `task_id`, `attempt_id`, `attempt_epoch`, `trace_id`;
- `provider_binding_ref` or a trusted resolved binding;
- `input_packet_ref` and canonical input digest;
- `response_schema_ref` or explicit output format;
- `data_class` and `policy_digest`;
- `deadline_at`, `max_input_tokens`, `max_output_tokens`;
- `budget_reservation_ref`;
- optional `seed` and deterministic-generation constraints when supported.

The adapter MUST resolve model identity from the trusted registry. It MUST NOT trust a provider-returned model-family label as authoritative.

### InferenceResult

Required fields:
- `request_id`;
- `provider_id`, `model_id`, `model_revision` when available;
- `output_ref` and `output_digest`;
- `finish_reason`;
- `usage` (input/output tokens and billable units where reported);
- `started_at`, `completed_at`, `latency_ms`;
- `attempt_id`, `attempt_epoch`, `policy_digest`;
- `provenance_ref`.

Raw hidden reasoning MUST NOT be required, stored, or transferred as a continuity checkpoint. The output is untrusted data until validated against schema, policy, and task acceptance criteria.

### InferenceCapabilities

Must declare supported model IDs, modalities, context/output limits, structured-output support, streaming support, supported data classes, region/residency constraints, and known cost/latency metadata. Unknown capabilities are treated as unsupported.

## 5. AgentRuntimePort contract

### Responsibility

AgentRuntimePort executes a logical Agent assignment. It may use one or more InferencePort bindings, but it does not own durable Task state and does not have authority to bypass the Effect Gateway.

### Operations

- `dispatch(invocation: AgentInvocation) -> AgentRunRef`
- `get_status(run_ref: AgentRunRef) -> AgentRunStatus`
- `fetch_result(run_ref: AgentRunRef) -> AgentResult`
- `request_cancel(run_ref: AgentRunRef, reason_code: CancelReason) -> CancelAck`
- `get_capabilities() -> AgentRuntimeCapabilities`
- `health_probe() -> RuntimeHealth`

Dispatch MUST be idempotent for the tuple `(task_id, attempt_id, attempt_epoch)`. Repeating the same dispatch MUST return the same logical run or a deterministic conflict; it MUST NOT silently start duplicate independent work.

### AgentInvocation

Includes the shared invocation envelope plus:
- `agent_id`, `runtime_id`, role/manifest version;
- task objective and acceptance criteria references;
- permitted input/context references;
- explicit capability grants;
- deadline and resource limits;
- accepted checkpoint reference;
- output contract and allowed artifact types.

The runtime receives no ambient credentials. Tool execution is not implied by model inference or Agent execution.

### AgentResult

Required fields:
- `run_ref`, `agent_id`, `runtime_id`, runtime version;
- `task_id`, `attempt_id`, `attempt_epoch`, `lease_generation`;
- terminal status and typed failure code when unsuccessful;
- proposed output/artifact references with digests;
- proposed effect intents (not executed effects);
- checkpoint candidate references;
- provenance and usage/cost metadata;
- timestamps.

The Orchestrator MUST reject results whose task, attempt, epoch, lease generation, or policy digest is stale or mismatched. Result acceptance is not equivalent to task completion; the configured verification and Task Engine completion gates still apply.

## 6. Checkpoint and continuity contract

A checkpoint is a provider-neutral, bounded state packet, not a transcript dump or hidden reasoning trace.

A checkpoint MUST contain:
- task and workflow step identity;
- checkpoint schema/version and canonical digest;
- accepted decisions and their evidence references;
- completed step outputs as immutable artifact references and hashes;
- open questions, unresolved constraints, and next-step requirements;
- effect ledger references and each effect's state;
- last accepted `attempt_epoch` and relevant lease generation;
- provenance references.

A checkpoint MUST NOT contain raw secrets, unbounded conversation history, hidden chain-of-thought, or unverified claims presented as accepted facts.

Only the Orchestrator/Task Engine boundary may mark a checkpoint accepted. A runtime may submit a checkpoint candidate; it cannot overwrite accepted checkpoints. Checkpoint writes MUST be conditional on the current task/attempt/epoch/lease tuple.

Failover MUST resume from the latest accepted checkpoint and immutable artifacts, not from a provider-specific in-memory session.

## 7. Failure taxonomy and retry contract

Failure classification is explicit and machine-readable:

| Failure code | Default action | Provider fallback |
|---|---|---|
| `TRANSIENT_PROVIDER` | bounded retry with backoff; then alternate eligible binding | yes |
| `CAPACITY_EXHAUSTED` | defer or select eligible lower-capacity/cost alternative | yes |
| `CAPABILITY_MISMATCH` | reject binding; select a compatible one | yes |
| `POLICY_REJECTED` | stop; do not weaken policy | no |
| `AUTHENTICATION_FAILED` | fail closed; investigate identity/configuration | no automatic widening |
| `INVALID_OUTPUT` | one bounded repair/normalization attempt if allowed; then alternate | conditional |
| `SEMANTIC_FAILURE` | reject output; independent eligible reviewer or different family | conditional |
| `DEADLINE_EXCEEDED` | cancel/fence attempt; retry only if budget/deadline policy allows | conditional |
| `LEASE_LOST` | reject all late writes; Task Engine recovery owns next attempt | not within stale lease |
| `AMBIGUOUS_EFFECT` | reconcile destination; otherwise park for owner intervention | never blindly retry |
| `RUNTIME_UNAVAILABLE` | mark runtime unhealthy; choose another eligible runtime | yes |
| `BUDGET_EXHAUSTED` | park and notify; no silent downgrade or budget increase | no unless policy explicitly pre-authorized |

Every failure record MUST include a stable code, retryability decision, attempt identity, safe diagnostic reference, and classification source. Raw exception text and secrets MUST NOT be persisted as diagnostic content.

Retry budgets, deadlines, and total attempt ceilings are hard constraints. Backoff MUST be bounded and jittered. Circuit breakers are separate by failure domain: inference Provider, Agent Runtime, local resource/node, and effect destination. An ambiguous external effect MUST NOT trip the model Provider breaker by default.

## 8. Failover selector contract

Selection occurs in two stages.

### Hard eligibility filters

A candidate MUST be excluded unless all are true:
- registered and in an eligible lifecycle state;
- capability and output contract match;
- authenticated runtime/provider binding;
- data class and residency policy permit the candidate;
- candidate is on the approved allowlist for this task class;
- budget, deadline, and local resource reservations fit;
- required verification independence can be satisfied;
- required checkpoint/context format is supported.

### Ranking

For R0, use deterministic, explainable ranking among eligible candidates: policy priority, validated task-class success rate (when evidence exists), estimated cost, latency, and resource fit. No adaptive or learned weighting is enabled until sufficient measured data and evaluation gates exist.

Selection MUST record:
- eligible and rejected candidate IDs with reason codes;
- selected binding and registry versions;
- policy and budget snapshot digests;
- score inputs and tie-break rule;
- fallback reason and prior attempt reference.

A fallback MUST preserve task scope, acceptance criteria, data classification, permissions, and hard budget. If no eligible candidate remains, park the task with a typed reason.

## 9. Effect Gateway boundary

Agent and inference outputs may propose effects; only the Effect Gateway can authorize and execute them.

Each effect intent MUST include:
- stable `effect_id` and canonical argument digest;
- `task_id`, `attempt_id`, `attempt_epoch`, `lease_generation`;
- authenticated requesting Agent identity;
- destination/adapter identity and version;
- requested capability and policy digest;
- approval-token reference when required;
- destination idempotency key when supported.

The gateway MUST re-check identity, authorization, policy, approval binding, budget, fencing, and destination constraints immediately before execution.

Effect states:
- `PROPOSED`
- `AUTHORIZED`
- `DISPATCHED`
- `CONFIRMED`
- `REJECTED`
- `UNKNOWN`
- `RECONCILED`
- `PARKED_FOR_OWNER`

If the destination supports idempotency, use a stable key derived from the logical effect identity and canonical arguments. If the destination supports status lookup, reconcile before retry. If neither safe idempotency nor reconciliation is available and the outcome is uncertain, set `UNKNOWN` and park; never blindly repeat a potentially irreversible effect.

## 10. Verification contract

Verification policy is selected by task class and risk level, not imposed uniformly.

- Deterministic tasks MAY be accepted through deterministic checks (schema, unit/integration tests, build, policy checks, artifact digest/provenance).
- Non-deterministic or semantic tasks SHOULD require an independent verifier.
- When model-based verification is required, verifier independence requires a different Provider AND a different controlled model family from the producer. Registry evidence must establish this; self-reported family labels are insufficient.
- The verifier receives the artifact and acceptance criteria/evidence, not the producer's hidden reasoning or persuasive narrative.
- Failover-produced outputs receive the scrutiny required by the task risk policy.
- If the required independent verifier is unavailable, park the task rather than silently waive verification.

A verification verdict records policy version, verifier kind, verifier identity, provider/model provenance where applicable, artifact digest, criteria digest, evidence references, and verdict. Deterministic-only verdicts do not need a fictitious external-provider identity.

## 11. Agent and Provider lifecycle minimum

The full lifecycle may evolve, but R0 requires these minimum operational states:

- `REGISTERED`: metadata exists; not eligible for dispatch until validated.
- `PROBATION`: limited test traffic in an isolated/non-production scope.
- `ACTIVE`: eligible within explicit capability and policy grants.
- `DEGRADED`: eligible only if task policy permits and a candidate is still healthy enough.
- `OPEN`: circuit breaker blocks dispatch pending half-open probe.
- `QUARANTINED`: blocked pending investigation and explicit owner release.
- `DISABLED`: administratively unavailable.
- `RETIRED`: no new work; historical provenance retained.

Health state and administrative lifecycle state MUST remain distinct. A transient health failure must not silently change trust grants. Quarantine release is Owner-only in v1.

## 12. Security and audit requirements

Before any real Agent Runtime or Effect Gateway is wired:
- establish authenticated workload identity and binding to task/attempt/lease;
- enforce least privilege at the receiving tool/resource boundary;
- deny by default for unknown provider, runtime, capability, data class, destination, or policy;
- prevent fallback from expanding grants;
- redact diagnostics and minimize retained context;
- record append-only attempt, selection, verification, and effect events;
- preserve immutable raw evidence separately from derived health/scoring summaries.

A provider outage or fallback decision MUST NOT create new credentials, enable a paid service, or increase a budget.

## 13. R0 acceptance criteria

- [ ] InferencePort and AgentRuntimePort are separate versioned contracts.
- [ ] Logical Agent identity is independent from runtime/provider/model identity.
- [ ] Shared invocation envelope binds task, attempt, epoch, lease, policy, identity, deadline, and budget.
- [ ] Provider/runtime health and circuit breakers are separate failure domains.
- [ ] Failure taxonomy defines retry, fallback, park, and no-policy-relaxation behavior.
- [ ] Checkpoints are provider-neutral, bounded, digest-bound, and accepted only by the orchestration boundary.
- [ ] Failover preserves task identity and accepted checkpoints and rejects stale attempts.
- [ ] Effect Gateway is the only external side-effect boundary; unknown outcomes are never blindly retried.
- [ ] Verification policy supports deterministic checks and independent semantic verification by risk class.
- [ ] Authentication and least-privilege enforcement precede any real execution integration.
- [ ] Tests are specified for duplicate dispatch, stale attempt/lease, provider outage, runtime outage, policy denial, budget exhaustion, checkpoint resume, and ambiguous effects.
- [ ] No live adapter, Worker, Agent, paid service, or production path is activated by R0.

## 14. Explicitly deferred to implementation phases

R0 does not implement the registries, databases, auth issuer, checkpoint store, attempt ledger, selector, circuit breakers, Effect Gateway, verifier service, provider adapters, Agent Runtime adapters, UI, or operational metrics. Those are subsequent implementation slices, each requiring its own tests and CI evidence.

R0 also does not select the permanent Agent roster, model-to-role allocation, cloud allowlist, or per-task data-class policy. Cloud access remains default-deny until explicitly authorized.
