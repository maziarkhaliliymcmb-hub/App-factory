# Source Provenance Register v1.0

**Snapshot date:** 2026-12-03  
**Purpose:** pin the exact upstream repository revisions inspected for App Factory reuse planning. These are provenance references, not vendored code and not evidence that the components are operational in App Factory.

| Source repository | Inspected default-branch commit | Candidate source paths | Planned use |
|---|---|---|---|
| `collective-intelligence-engine` | `c19d2ca94557c8880b66fd215855c59a51eed67f` | `app/services/task_engine.py`, `app/task_lease_api.py`, `app/services/agent_registry.py`, `app/services/adapters.py`, `app/services/runtime.py`, `app/security/authorization.py`, `tests/test_task_engine_durable.py`, `tests/test_task_lease_api.py` | Adapt Task/Lease, Agent Registry, model adapter and egress patterns. |
| `36OS-database` | `ec8bf55d662fe29a8c969a2ab10de28f68893f8c` | `app/database.py`, `app/genome_api.py`, `app/runtime_reconciliation.py`, `app/security/*`, `schemas/change-record.schema.json`, `schemas/decision.schema.json`, `tests/test_audit_atomicity.py`, `tests/test_core_interoperability_contract.py` | Adapt audit atomicity, provenance and governance boundary patterns. |
| `M36` | `64f6e325f04c7a9ad43ab3eb4e3428919fb76adf` | `app/*`, `m36/*`, `schemas/*`, `tests/*` | Later Genome/domain adapter review. |
| `M666` | `77ba7e8699c28b439d5c3be505c181e14ec3d276` | `app/*`, `m666/*`, `schemas/*`, `tests/*` | Later relation-matrix adapter review. |
| `M1296` | `17dec924ca02a15b49b277a93715734cfe5991d8` | `app/*`, `m1296/*`, `schemas/*`, `tests/*` | Later directed-graph adapter review. |
| `cie-mobile` | `903648b02fa8bb69c327172614ce918ded3fc054` | `36OSMobileNode/LocalModel.swift`, `36OSMobileNode/CIEAPIClient.swift` | iOS local inference and secure API client reference only. |
| `36OS-android-node` | `9d183541d996e6ec4afd7be19aa61b9f671a337f` | `app/*`, Gradle/Kotlin build files | Future Android node adapter reference. |

## Source integrity and caveats

- The source commit is the default branch HEAD observed on the snapshot date. Future upstream changes do not silently change this register.
- Before code is copied or adapted, record the exact source file blob SHA and license/ownership review for that file.
- The CIE repository metadata reports no license field. Treat reuse as owner-controlled internal code, but perform a repository-level rights review before external distribution.
- Public visibility of M666/M1296 does not remove the need to retain source provenance and review licenses.
- No source files have been copied into App Factory by the creation of this register.
- The CIE task engine tests include SQLite tests; the source documentation requires PostgreSQL integration tests to prove `FOR UPDATE SKIP LOCKED` behavior.
- The iOS local inference source uses Apple Foundation Models. It is not evidence that Qwen runs on the target iPhone.
