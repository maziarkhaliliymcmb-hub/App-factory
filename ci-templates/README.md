# CI templates (inactive)

These are **templates**, not active workflows. Nothing here runs in this repository, because GitHub only runs files under `.github/workflows/`.

The owner copies the matching template into an app repository's `.github/workflows/` after reviewing it. Agents never do this step (see `AGENTS.md`).

| Template | Use for | Runner | Cost note |
|---|---|---|---|
| `android-gradle.yml` | Native Android (Kotlin/Gradle), or the Android side of a KMP project | `ubuntu-latest` | Linux minutes |
| `flutter.yml` | Flutter apps (Android build + tests; optional iOS job) | `ubuntu-latest`, optional `macos-latest` | iOS job uses macOS minutes |
| `ios-xcode.yml` | Native iOS (Swift/Xcode) | `macos-latest` | **macOS minutes cost about 10× Linux on private repos** |

All templates:
- trigger on `workflow_dispatch` only, so the owner decides when to spend minutes; the owner may add `pull_request` later;
- use read-only `contents` permission;
- need no secrets for debug builds and tests; signing is out of scope (the owner signs);
- upload test reports and debug artifacts for the QA agent to reference in `TEST_REPORT.md`.

Placeholders to edit before use are marked `# EDIT:`.
