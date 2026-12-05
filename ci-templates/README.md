# CI templates (active)

These are **templates**, not active workflows. Nothing here runs in this repository, because GitHub only runs files under `.github/workflows/`.

The owner copies the matching template into an app repository's `.github/workflows/` after reviewing it. Agents never do this step (see `AGENTS.md`).

| Template | Use for | Runner | Cost note |
|---|---|---|---|
| `android-gradle` | Tests; signing is out of scope (the owner signs);
- upload test reports and debug artifacts for the QA agent to reference in `TEST_REPORT.md`.

Placeholders to edit before use are marked `# EDIT:`.