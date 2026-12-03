# R2-H — CI Reproducibility and Workflow Governance

**Status:** Implemented and exact-head CI validated on `ebc623726450bc2bc08866e520949ea17090a5de`. Push run passed: 109 unit tests and 7 PostgreSQL concurrency tests.

## Scope

This slice closes two review findings without changing runtime behavior:

1. CI dependency resolution previously used open version ranges and could silently resolve different packages on a later run.
2. Repository documentation said there were no active workflows, while the repository contained a test workflow. The validator previously allowlisted that workflow by filename only and did not inspect its contents.

## Dependency controls

- Added `constraints-ci.txt` with exact versions captured from the passing Python 3.12.16 CI environment.
- Both CI jobs install with `pip install -r requirements-dev.txt -c constraints-ci.txt`.
- Runtime and development requirement declarations remain readable compatibility ranges; the CI constraints file is the reproducible environment snapshot.
- The constraints include direct and transitive packages resolved in the validated environment.
- Refreshing the snapshot is an explicit reviewed maintenance operation, not an incidental resolver update.

## Workflow policy

- Added workflow-level `permissions: contents: read`.
- The validator parses the active workflow and enforces:
  - exact workflow identity and read-only permissions;
  - only `push` and `pull_request` triggers;
  - exactly the `unit` and `postgres-concurrency` jobs;
  - `ubuntu-latest` runners;
  - only `actions/checkout@v4` and `actions/setup-python@v5`;
  - an explicit allowlist of test, migration and validation commands;
  - only the disposable `postgres:16` service for the concurrency job.
- The YAML BaseLoader is used so the YAML key `on` remains a string.
- Regression tests prove the intended workflow is accepted and reject an added manual trigger or an unapproved shell command.
- README and validator documentation now accurately describe the single allowlisted test-only workflow.

## Safety boundary

No runtime code, Task lifecycle, database schema, worker process, scheduler, Agent provider, network listener, external-effect handler, production deployment or paid service is changed or activated. This PR only constrains CI dependency resolution and the existing test workflow's governance surface.

## Validation plan

- Run repository contract validator and all unit tests.
- Run SQLite migration upgrade.
- Run PostgreSQL 16 migration upgrade and concurrency tests.
- Exact-head Push run [47057485604](https://github.com/maziarkhaliliymcmb-hub/App-factory/actions/runs/47057485604): PASS.
- Unit job: 109 passed; SQLite migration and repository contract validator passed.
- PostgreSQL job: migration 0001–0004 upgraded on PostgreSQL 16; 7 concurrency tests passed.
- The Push event was verified on exact head `ebc623726450bc2bc08866e520949ea17090a5de`. No separate Pull Request event run was returned for this Draft PR.

## GitHub

- Parent: [PR #11 — Strict JSON Payload Contract](https://github.com/maziarkhaliliymcmb-hub/App-factory/pull/11)
- Follow-up PR: [PR #12 — Pin CI Dependencies and Enforce Workflow Policy](https://github.com/maziarkhaliliymcmb-hub/App-factory/pull/12)
- Branch: `feature/ci-reproducibility-governance-r2h`
