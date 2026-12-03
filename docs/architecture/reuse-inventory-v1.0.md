# Reuse Inventory v1.0 — App Factory

**Status:** Reviewed design inventory; no source code copied or activated by this document.  
**Review date:** 2026-12-03  
**Target branch:** `agent/claude-dev`

## Objective

Accelerate App Factory by reusing verified implementation assets from the owner's existing repositories. Reuse is selective: source code is not trusted merely because it is internal. Each candidate must pass compatibility, security, licensing, dependency, test, and ownership review before integration.

## Repository survey

Repositories inspected on their default branches:

- `collective-intelligence-engine` (private, Python): task lifecycle, lease API, agent registry, provider adapters, guarded outbound runtime, trusted-model authorization, and associated tests/docs.
- `36OS-database` (private, Python): canonical 36OS persistence patterns, fail-closed audit atomicity tests, trusted-model security dependencies, genome API, change-record and decision schemas, and runtime reconciliation.
- `M36`, `M666`, `M1296` (Python): domain-specific genome/matrix/graph implementations and schemas. These are domain libraries, not a general-purpose Agent Runtime.
- `cie-mobile` (Swift): iOS Mobile Node UI, secure token storage, CIE API client, and a local inference proof of concept using Apple Foundation Models.
- `36OS-android-node` (Kotlin/Gradle): Android node project skeleton; no general-purpose App Factory execution runtime was established by this survey.
- `App-factory`: existing schemas, validator, tests, CI templates, playbooks, and architecture documentation on the working branch.

## Reuse decisions

| App Factory capability | Existing asset | Decision | Integration boundary / required work |
|---|---|---|---|
| Durable Task Engine | CIE `app/services/task_engine.py` | **Adapt** | Preserve lease token + monotonic generation fencing, dedupe, bounded retry, expiry recovery, caller-owned transactions. Rework task/project/agent ownership and migration model for App Factory. |
| Lease Worker API | CIE `app/task_lease_api.py` and `tests/test_task_lease_api.py` | **Adapt** | Reuse contract shape and stale-worker rejection. Add worker identity binding, cancellation semantics, idempotency policy, and App Factory-specific authorization. Do not start workers as a side effect of API setup. |
| Agent Registry | CIE `app/services/agent_registry.py` | **Extend** | Current registry is a provider/model registration primitive, not a complete role/capability/identity lifecycle. Add immutable Agent ID, role manifest version, capability grants, lifecycle states, provenance and owner-scoped permissions. |
| Model/Provider Adapters | CIE `app/services/adapters.py` | **Adapt** | Reuse provider-neutral request-envelope pattern. Keep model inference separate from tool execution. Add explicit model capability, context, modality, cost and device constraints. |
| Egress Guard / Transport | CIE `app/services/runtime.py` | **Reuse selectively** | HTTPS, exact-host allowlist, DNS validation, redirect blocking and bounded transport are useful. Replace process-local rate/circuit state for distributed use; add policy-version binding and central network gateway integration. Existing environment resolver is not a managed vault. |
| Trusted identity / scopes | CIE `app/security/authorization.py`; 36OS trusted-model security | **Adapt** | Use as reference implementation. App Factory requires Agent identities and least-privilege grants distinct from model/provider identity. No self-escalation. |
| Audit atomicity | 36OS `app/database.py`, `tests/test_audit_atomicity.py` | **Reuse pattern** | Preserve fail-closed transaction semantics: privileged mutation and audit record commit or roll back together. App Factory still needs append-only storage, tamper evidence, retention and independent backup verification. |
| Change / Decision contracts | 36OS `schemas/change-record.schema.json`, `decision.schema.json` | **Adapt** | Map project changes and ADR references into App Factory provenance. Keep 36OS canonical governance authority separate; do not make App Factory a second 36OS database. |
| Genome integration | 36OS `app/genome_api.py`; M36/M666/M1296 libraries | **Defer adapter** | Preserve explicit version domains and protected-root semantics. App Factory Genome should store validated development patterns, not mutate 36OS root genome. No direct import of all domain engines into MVP. |
| iOS local inference UI | `cie-mobile/36OSMobileNode/LocalModel.swift` | **Reuse as reference only** | Current code is an Apple Foundation Models code-review POC with no tools/repository access. It is not Qwen runtime and is not an execution agent. Define a provider-neutral iOS inference adapter separately. |
| iOS secure API token storage | `cie-mobile/36OSMobileNode/CIEAPIClient.swift` | **Adapt later** | Keychain storage and authenticated HTTPS client are useful patterns. App Factory mobile client needs scoped App Factory credentials and explicit API contracts. |
| Android node shell | `36OS-android-node` | **Defer** | Treat as a future execution/model node adapter. First establish stable task, model and execution contracts on the server/runtime side. |
| Existing App Factory validators/schemas/tests | Current App Factory branch | **Reuse** | Keep as the project's native contract and validation layer; extend rather than duplicate. |

## Important evidence boundaries

1. CIE's durable task documentation explicitly describes at-least-once execution, not exactly-once side effects. External effects require idempotency or compensation.
2. CIE's durable task runtime is a library/API plus tests; the documentation says it does not start or deploy a worker. App Factory must prove a bounded worker lifecycle separately.
3. SQLite tests do not prove PostgreSQL `SKIP LOCKED` concurrency semantics. PostgreSQL integration tests are required for production concurrency claims.
4. CIE's runtime guard maintains rate-limit/circuit-breaker state per process. That is insufficient as the only control in a multi-node deployment.
5. The iOS local-model POC uses Apple Foundation Models and explicitly has no tools, file access, repository access or test execution. It does not establish Qwen availability or execution capability.
6. Repository presence, endpoint definitions, or merged code do not prove deployed/operational capability.

## Integration order

1. Reuse App Factory-native schemas and validators.
2. Adapt CIE Task Engine primitives and lease contracts into an isolated App Factory package.
3. Adapt CIE provider adapter interfaces; keep inference and execution separate.
4. Extend Agent Registry with versioned role/capability manifests and identities.
5. Apply 36OS audit atomicity and change-record patterns at the App Factory boundary.
6. Add isolated worker, sandbox, Git and test-runner adapters only after their contracts are accepted.
7. Add iOS/Android node adapters after server-side contracts and conformance tests exist.

## Non-goals

- No cross-repository direct database sharing.
- No copying secrets, production environment variables, or private credentials.
- No enabling always-on workers, autonomous production changes, or deployments.
- No importing M36/M666/M1296 as an unrestricted self-modification mechanism.
- No claiming local Qwen inference or iOS code execution has been proven.

## Acceptance gate for every reused component

A component can move from candidate to integrated only with: source commit and file provenance; license/ownership check; dependency and security review; adapter contract; unit tests; integration tests; failure/rollback test; and an explicit activation boundary.
