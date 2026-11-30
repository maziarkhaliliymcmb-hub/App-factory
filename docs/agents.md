# Agent roles and runtime boundaries

Status: **role allocation under owner review** (2026-11-30). Role contracts are stable; model-to-role assignments are not yet approved. This document does not activate an agent or runtime.

## Roles

| Role | Responsibility | Model assignment | Execution boundary |
|---|---|---|---|
| Architect / reviewer | Produce PRD, ADR, architecture and scaffold; review builder PRs | Pending owner selection | Repository artifacts and feature-branch PRs only |
| Builder | Implement one issue per branch/PR and run available local checks | Pending owner selection; if Qwen is assigned to this role, its inference runtime must be on the owner's iPhone | Local inference is separate from file, Git and test tools; unrestricted device access is not assumed |
| QA | Independently verify acceptance criteria and prepare a test report | Pending owner selection | Separate session from builder; consumes CI evidence and app artifacts |

The reviewer and QA must not grade their own work. The owner may choose different model families for these roles, but role separation and independent evidence remain mandatory.

## Qwen on iPhone: required architecture

The Qwen inference runtime must be on the iPhone. The previous Windows PC + Ollama + Aider/OpenCode assumption is withdrawn.

The Builder consists of two separately testable parts:

1. **Inference runtime (iPhone):** loads the owner-approved Qwen model locally, exposes a documented local interface, and records model/version, quantization, context length, latency, memory pressure and thermal behaviour.
2. **Execution adapter (not yet selected):** receives a bounded task from the model and performs only explicitly granted operations such as reading an allowlisted project workspace, proposing file edits, creating a feature branch, and returning test/CI evidence. The adapter must not receive repository administration, secrets, signing keys or publishing permissions.

An OpenAI-compatible chat endpoint alone does not provide filesystem, shell, Git or build access. iOS app sandboxing also means that a model running on iPhone must not be assumed to have unrestricted access to repositories or command-line toolchains. Any bridge to Files, a Git client, remote CI or a controlled execution service must be selected and tested as a separate component.

**Builder activation is prohibited** until an end-to-end proof demonstrates local Qwen inference on iPhone; scoped project-file read/write; safe diff review; branch/commit or PR creation; deterministic CI; cancellation and rollback; and no access outside the approved workspace. If a capability cannot run on-device, the ADR must identify the external component and its exact permissions rather than describing it as local execution.

## Runtime acceptance checklist

Before assigning Qwen to an active Builder workflow, record:

- Exact model identifier, quantization, runtime/app version and licence.
- Available memory, peak memory, context length, tokens/second, cold-start time and thermal throttling on the target iPhone.
- Offline behaviour and whether prompts or code leave the device.
- Authentication and network exposure of the local model endpoint.
- Exact file, Git and command capabilities of the execution adapter.
- Permission boundaries, audit trail, cancellation, rollback and failure handling.
- A repeatable small coding task with expected diff and passing CI evidence.

## Role workflow

1. Architect prepares the PRD, ADR, architecture and issues. The owner approves Gate A before implementation.
2. Builder receives one approved issue, creates one feature branch, implements only the stated scope and opens one PR.
3. CI supplies deterministic build/test results.
4. Architect reviews conformance; at most three fix rounds, then escalation to the owner.
5. QA works in an independent session and reports findings against the exact commit.
6. Owner alone approves merge, signing, distribution and publishing.

## Later automation (not enabled)

CIE dispatch, autonomous task claiming, write-enabled workers and production activation remain disabled. Any such capability requires a separate owner decision and least-privilege review.