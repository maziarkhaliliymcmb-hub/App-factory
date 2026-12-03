# Pipeline (plan under review)

Status: declared by the owner as the **plan under review** on 2026-11-30. This document is the contract for the pilot. Nothing here is active until the owner approves each gate.

## Roles

| Agent | Role | Stages | Must not |
|---|---|---|---|
| Agent 1 | Architect / lead | `ARCH_SPEC`, `ARCH_SCAFFOLD`, `ARCH_REVIEW` | write feature code, approve its own spec |
| Agent 2 | Builder | `IMPLEMENT_FEATURE` | change architecture or acceptance criteria |
| Agent 3 | QA / release preparation | `QA_RELEASE` | share a session with the builder, sign or publish |

Deterministic tools (CI, emulators, linters, test runners) decide pass/fail. Agents read their results.

## Stages

### 0. Idea (owner)
Input: a short description of the app. Agent 1 may ask questions to remove ambiguity that would change scope.

### 1a. `ARCH_SPEC` — Agent 1
Outputs (in the new app repository, from [templates/](../templates)):
- `PRD.md` — problem, users, scenarios, functional and non-functional requirements, out of scope, assumptions, risks.
- `ADR/0001-technology.md` — technology choice per [technology-selection.md](technology-selection.md).
- `ARCHITECTURE.md` — modules, data flow, state, errors, security, storage, backend need (if any).

**Gate A: owner approves PRD + architecture.** No code before this.

### 1b. `ARCH_SCAFFOLD` — Agent 1
- Project skeleton that builds, folder structure, lint and test setup.
- Proposed CI file(s) adapted from [ci-templates/](../ci-templates) — added to the app repo only by the owner.
- Issues created from [templates/ISSUE.md](../templates/ISSUE.md): small, ordered, each with acceptance criteria and dependencies.

### 2. `IMPLEMENT_FEATURE` — Agent 2
One PR per issue. Several builder instances may work in parallel on independent issues.

### 3. CI
Build + unit tests + lint on every PR (Android always; iOS when a macOS runner is available — limitations recorded, never hidden).

### 4. `ARCH_REVIEW` — Agent 1
Checks conformance with PRD/ADR/architecture and code health. Findings with severity and exact location. **Max 3 rounds**, then `needs-owner`.

### 5. `QA_RELEASE` — Agent 3 (independent session)
- UI / integration / end-to-end tests on emulators (and devices if available).
- Crash, performance, permissions, accessibility, localization, security and dependency checks; Playbook QA checklist.
- `TEST_REPORT.md` pinned to the exact commit.
- Release candidate: APK/AAB; iOS archive/IPA only if a valid signing path exists (owner-provided).
- `RELEASE_MANIFEST.md`.

### 6. Release (owner)
Signing, provisioning, distribution channel and publishing. Agents never hold signing keys.

## "Ready to install" — definition of done

All must hold for the release candidate commit:
1. Builds succeed in CI for each target platform (or the iOS limitation is explicitly recorded).
2. All tests pass; no acceptance criterion is skipped or weakened.
3. Lint has no errors.
4. Test coverage meets the threshold set in the PRD (default 70% for business logic).
5. No crash in the QA end-to-end run on the target emulators.
6. No open `blocker` or `major` QA finding.
7. Playbook QA checklist completed.
8. No secret in code, logs or artifacts.

## Mapping to CIE

| Stage | CIE `task_type` | Notion record |
|---|---|---|
| 1a | `ARCH_SPEC` | Run + Agent Analysis; Gate A in Decisions |
| 1b | `ARCH_SCAFFOLD` | Run |
| 2 | `IMPLEMENT_FEATURE` | Run per issue |
| 4 | `ARCH_REVIEW` | Agent Analysis |
| 5 | `QA_RELEASE` | Run + Evidence (test report) |
| 6 | — | Decision (owner) |

Each stage emits one experience record ([schemas/](../schemas)).
