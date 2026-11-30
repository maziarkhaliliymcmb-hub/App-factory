# App Factory

A governed chain of AI agents that designs, builds, tests and prepares **Android and iOS** apps from an idea to an installable build.

> **Status: pilot preparation.** This repository holds the contracts, templates, Playbook and CI templates for the pilot of the *plan under review* (see [docs/pipeline.md](docs/pipeline.md)). No agent, worker, CI workflow, secret or deployment is active. The extended six-layer agent architecture recorded in Notion is conditional on the pilot succeeding (see [docs/pilot-success-criteria.md](docs/pilot-success-criteria.md)) and on separate owner approval.

## Scope

- Product: mobile apps for Android and iOS of any category and complexity.
- Backend, database or API work is done only when an app needs it, as a supporting part of that app.
- Technology is chosen per project (Hybrid-capable policy, no mandatory default) and recorded in an ADR — see [docs/technology-selection.md](docs/technology-selection.md).
- Agents: Claude (architect/reviewer), local Qwen via Ollama (builder), ChatGPT (QA) — see [docs/agents.md](docs/agents.md).
- Every app the factory builds lives in **its own repository**. This repository is the factory, not the apps.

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

Agents communicate only through repository artifacts (PRD, ADR, issues, PRs, test reports, release manifests) — never through free chat.

## Repository layout

```text
AGENTS.md                 rules every agent must follow in this repo and in app repos
docs/                     pipeline, agent assignment, technology selection, pilot success criteria
templates/                PRD, ADR, issue, test report, release manifest templates copied into each app repo
.github/                  issue and PR templates (no workflows)
playbook/                 learned + seeded guidance read by agents (governed, versioned)
schemas/                  experience record sent to 36OS AGP after each stage
ci-templates/             CI workflow templates; inactive until the owner copies them into an app repo
scripts/                  local validators (Playbook entries, schema example)
```

## Learning

After every stage a pattern-only experience record ([schemas/experience-record.schema.json](schemas/experience-record.schema.json)) is reported through CIE to 36OS AGP. Records have no free-text fields, so code, prompts, repository names and user data cannot leak into learning. What improves is the [Playbook](playbook/README.md), and only through experiments plus owner approval — model weights are never trained by this path.

## Relationship to CIE

[CIE](https://github.com/maziarkhaliliymcmb-hub/collective-intelligence-engine) is the execution and governance engine (task queue, approvals, Runs / Agent Analyses / Decisions in Notion). App Factory holds no CIE-specific logic and works for apps unrelated to CIE.

## Validate locally

```bash
python3 scripts/validate.py
```
