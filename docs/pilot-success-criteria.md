# Pilot success criteria

The extended agent architecture (recorded in Notion as a conditional proposal) may start only after the pilot of the plan under review meets these criteria **with reviewable evidence**, and the owner approves. Agent self-reports are not evidence.

| # | Criterion | Evidence to attach |
|---|---|---|
| 1 | End-to-end path from idea/spec to a buildable project and PRs | Links: PRD, ADR, scaffold PR, feature PRs |
| 2 | Traceability: tasks, PRs, commits and CI results are linked | Issue ↔ PR ↔ commit ↔ CI run table |
| 3 | Real CI for Android; valid build/test path for iOS, or an explicit recorded limitation (e.g. no macOS runner) | CI run links; limitation note |
| 4 | At least one small pilot app built against pre-defined acceptance criteria and independently tested | PRD acceptance criteria + `TEST_REPORT.md` |
| 5 | QA detects real failures and reports them independently with evidence | At least one QA finding that led to a fix, with links |
| 6 | Fix loop has a cap and an escalation path; no agent turned failure into success by changing criteria | Review history; diff of acceptance criteria (should be empty) |
| 7 | No secret or signing key exposed in code, logs or public artifacts | Secret scan output |
| 8 | No merge to main without passing CI; no production activation or publishing without separate owner approval | Branch protection / merge history; Decisions |
| 9 | Cost, run time, errors and tool limitations recorded | Experience records + summary table |

## Gates

1. **Gate 1** — pilot evidence presented to the owner.
2. **Gate 2** — owner explicitly approves moving beyond the plan under review.
3. **Release gate** — separate owner approval for signing, distribution or publishing.

## Pilot app suggestion

Pick a small app with real but bounded features so every stage is exercised:
- 3–4 screens, local persistence, one network call, one runtime permission.
- Example: a notes app with offline storage, sync to a mock API and optional camera attachment.
