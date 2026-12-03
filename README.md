# App Factory

A governed chain of AI agents that designs, builds, tests and prepares **Android and iOS** apps from an idea to an installable build.

> **Status: pilot preparation.** This repository holds the contracts, templates, Playbook and CI checks for the pilot of the *plan under review* (see [docs/pipeline.md](docs/pipeline.md)). A narrowly allowlisted, read-only GitHub Actions workflow validates migrations, unit/worker-runtime behavior and PostgreSQL concurrency. CI dependencies are constrained to the reviewed snapshot in `constraints-ci.txt`. No agent or worker service is running; no secrets, signing, publishing or production deployment are active. The extended six-layer agent architecture recorded in Notion is conditional on the pilot succeeding (see [docs/pilot-success-criteria.md](docs/pilot-success-criteria.md)) and on separate owner approval.

## Scope

- Product: mobile apps for Android and iOS of any category and complexity.
- Backend, database or API work is done only when an app needs it, as a supporting part of that app.
- Technology is chosen per project (Hybrid-capable policy, no mandatory default) and recorded in an ADR — see [docs/technology-selection.md](docs/technology-selection.md).
- Agent roles are Architect/Reviewer, Builder and independent QA. Model-to-role assignments are **pending owner selection**.
- Qwen must run locally on the owner's iPhone. Its execution adapter for project files, Git and tests is a separate, not-yet-selected component — see [docs/agents.md](docs/agents.md).
- Every app the factory builds lives in **its own repository**. This repository is the factory, not the apps.

## Architecture baseline

The owner-selected target architecture is consolidated in [Architecture Blueprint v1.0](docs/architecture/blueprint-v1.0.md). It defines the Control, Execution and Evolution planes, agent and task boundaries, security controls, memory/Genome lifecycle, recovery, provenance, resource governance and the Core + Pilot implementation boundary. It is a target design, not proof that those capabilities are implemented or activated.

## Pipeline at a glance

| # | Actor | Output | Gate |
|---|---|---|---|
| 0 | Owner | App idea | — |
| 1 | Agent 1 — Architect | PRD, ADRs, architecture, scaffold, CI, issues with acceptance criteria | **Owner approves PRD + architecture** |
| 2 | Agent 2 — Builder | One PR per issue | CI must pass |
| 3 | CI (deterministic) | Build + tests per PR | — |
| 4 | Agent 1 — Review | Conformance review, fix requests (max 3 rounds) | Escalate to owner after 3 |
| 5 | Agent 3 — QA | Test report, findings, release candidate (APK/AAB, IPA) | Independent session |
| 6 | Owner | Signing, distribution, publishing | **Owner only** |

Agents communicate through repository artifacts (PRD, ADR, issues, PRs, test reports and release manifests), not undocumented free-chat state.

## Repository layout

```text
AGENTS.md                 rules every agent must follow in this repo and in app repos
docs/                     pipeline, architecture, agent assignment, technology selection, pilot success criteria
templates/                PRD, ADR, issue, test report, release manifest templates copied into each app repo
.github/                  issue and PR templates plus one allowlisted, read-only test workflow
playbook/                 learned + seeded guidance read by agents (governed, versioned)
schemas/                  experience-record contract for a future, optional CIE/AGP adapter
ci-templates/             CI workflow templates; inactive until the owner copies them into an app repo
scripts/                  repository and contract validator
tests/                    repeatable validator regression tests
```

## CI dependency reproducibility

The GitHub Actions test environment installs from the declared requirements files with the exact reviewed versions in `constraints-ci.txt`. This constraints snapshot was captured from the passing Python 3.12 CI environment. Do not refresh it implicitly during unrelated changes. To update dependencies, change the constraints deliberately, inspect the complete resolver diff, run both SQLite and PostgreSQL CI jobs, and record the reason for the update.

The active workflow is intentionally limited to read-only repository checkout, dependency installation, migrations against disposable CI databases, validation and tests. The repository validator checks its triggers, permissions, action allowlist, commands, job set and PostgreSQL service image; adding a trigger, action, command or job requires a reviewed policy change.

## Learning

When an approved CIE/AGP integration is enabled, a pattern-only experience record ([schemas/experience-record.schema.json](schemas/experience-record.schema.json)) may be emitted for each stage. Records have no free-text fields, reducing collection risk. This is not a privacy guarantee: internal identifiers and deterministic digests may remain linkable. Review data minimization, access, retention and identifier design before enabling telemetry. What improves is the [Playbook](playbook/README.md), and only through experiments plus owner approval — model weights are never trained by this path.

## Relationship to CIE

CIE may provide a future execution and governance integration. App Factory's core contracts must remain usable without CIE; integration belongs behind a separately versioned adapter and must not make an AGP endpoint a hard dependency.

## Validate locally

```bash
python3 -m pip install -r requirements-dev.txt -c constraints-ci.txt
python3 scripts/validate.py
python3 -m unittest discover -s tests -v
```
