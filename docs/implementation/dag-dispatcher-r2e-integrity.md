# R2-E — Pinned Definition and Task Link Integrity

Status: integrity hardening slice; no new runtime service or external effect is enabled.

## Findings addressed

An independent review identified that the initial dispatcher compared a run's pinned digest with the digest field on its definition row, but did not recompute the digest from the stored definition content. It also trusted node snapshots and Task links after initial creation. Direct data corruption or an unintended database write could therefore cause dispatch or cancellation to act on a Task that did not belong to the workflow node.

## Controls added

- Revalidate definitions against the host-supplied registered task-type set at registration; dispatch also requires the current runtime's registered task-type set.
- Recompute canonical SHA-256 from the stored definition JSON at registration, run creation, dispatch, and cancellation boundaries.
- Reject a definition row whose JSON content no longer matches its digest.
- Verify every WorkflowNodeRun record set matches the pinned definition's exact node IDs, task types, payloads, and sorted dependency lists.
- Reject pending/skipped nodes that unexpectedly reference Tasks and execution-state nodes that lack a Task.
- Verify each linked Task belongs to the same WorkflowRun and matches node task type, payload, payload hash, deterministic node idempotency key, and configured maximum attempts.
- Apply the same Task ownership checks before cancellation so a corrupted node-to-Task link cannot cancel another run's Task.
- Enforce concurrency-limit consistency even in the concurrent idempotent run-creation conflict path.

## Tests

- Tampered definition content is rejected before dispatch.
- Tampered node snapshots are rejected.
- Foreign Task links are rejected during reconciliation and cancellation.
- A rejected cancellation does not mutate the foreign Task or workflow state.

## Safety boundary

This is validation and integrity hardening only. No scheduler, WorkerRuntime, Agent, model/provider, network, external effect, paid service, or production activation is started or enabled.
