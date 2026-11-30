# Playbook

The Playbook is what the factory learns. Agents read it before every stage; it changes only through the governed loop below. Model weights are never trained by this path.

Full specification (entry format, experiment format, versioning): CIE `docs/app-factory/playbook-structure.md` (v0.2.0). Summary:

## Layout

| Path | Entry ids | Read by |
|---|---|---|
| `architecture/recipes/` | `PB-ARC-####` | architect |
| `stack/choices.yaml` | `PB-STK-####` | architect |
| `patterns/preferred/` | `PB-PAT-####` | builder, architect (review) |
| `patterns/avoid/` | `PB-AVD-####` | all |
| `qa/checklist.yaml` | `PB-QA-####` | qa |
| `prompts/<role>@<semver>.md` | — | the role |
| `experiments/EXP-H-####.yaml` | — | learning worker, assigned agents |

## Status lifecycle

`proposed` → (owner-approved experiment) `experimental` → (owner Decision) `active` → `deprecated`

- Agents use only `active` entries, plus `experimental` ones for their assigned experiment arm.
- `active` requires a `decision_ref`.
- Entries with `origin: seeded` were written by the owner or Claude at setup; they start as `proposed` until the owner approves this initial Playbook.
- Learned entries come only from aggregated experience metrics, never from a single project's code.

## Governance loop

1. Collect experience records (CIE → 36OS AGP).
2. Learning worker (`genome:experience:assess`) proposes entries/experiments.
3. Owner approves experiment → runs on assigned projects.
4. Learning worker reports results (min sample + guardrails).
5. Owner approves promotion → bump `VERSION`, record in `CHANGELOG.md`.
