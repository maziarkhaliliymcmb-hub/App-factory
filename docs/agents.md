# Agent assignment

Owner decision, 2026-11-30.

| Role | Agent | Runs where | Stages | Prompt |
|---|---|---|---|---|
| 1. Architect and reviewer | **Claude** | Claude session with GitHub access, branch `agent/claude-*` | ARCH_SPEC, ARCH_SCAFFOLD, ARCH_REVIEW | `playbook/prompts/architect@1.0.0.md` |
| 2. Builder | **Qwen, local** (Ollama, owner's Windows PC) driven by a coding-agent harness | Owner's PC; pushes `feat/*` branches | IMPLEMENT_FEATURE | `playbook/prompts/builder@1.0.0.md` |
| 3. QA | **ChatGPT** | ChatGPT session, reads CI results and artifacts | QA_RELEASE | `playbook/prompts/qa@1.0.0.md` |

Three different model families: the reviewer and QA never grade their own work.

## Builder setup (local Qwen)

The model alone cannot edit files or run tests. It needs a harness on the PC. Pick one:

| Harness | Why | Start |
|---|---|---|
| **Aider** (recommended first) | Git-native: edits files, auto-commits, easy undo | `aider --model ollama_chat/<qwen-model>` inside the app repo, on a `feat/*` branch |
| OpenCode | Full agent loop (runs commands, tests) | `ollama launch opencode --model <qwen-model>` |

Requirements on the PC:
- Ollama running with the Qwen model already used by CIE's local-model-worker (e.g. the 27B model); set a context length of at least 32K.
- Git, plus the app's toolchain to run tests before pushing: Android SDK / Gradle, or Flutter. iOS cannot be built on Windows; iOS checks run only in CI on macOS.
- GitHub access for pushing: the owner's own login on the PC (`gh auth login`) or a fine-grained token limited to the app repo with Contents + Pull requests. The owner keeps this credential; it is never written into the repo.

Workflow per issue:
1. `git switch -c feat/<n>-<slug>` from `main`.
2. Start the harness, give it the issue text and `builder@1.0.0.md`, and add only the files the issue touches.
3. Harness implements and runs the tests locally.
4. Push the branch and open a PR with the repo template (owner, or the harness via `gh pr create`).
5. Claude reviews; the builder fixes; at most 3 rounds.

Limits to plan for:
- Runs only while the PC is on; slower than cloud agents.
- A local 27B-class model needs small, very explicit issues. The architect therefore writes issues with exact files, function signatures and test names.
- Builder output is never trusted without CI and review.

## Later automation (not enabled)

CIE's `feature/cie-local-model-worker-v1` worker could claim `IMPLEMENT_FEATURE` tasks so the builder runs without manual start. It is analysis-only today; giving it write access needs a separate owner decision.
