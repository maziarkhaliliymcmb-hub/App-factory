---
id: PB-PAT-0001
kind: pattern
title: Typed result for operations that can fail
status: proposed
origin: seeded
applies_to:
  app_category: [any]
  framework: [any]
  stage: [IMPLEMENT_FEATURE, ARCH_REVIEW]
evidence:
  experience_count: 0
introduced_in: 0.1.0
decision_ref: null
supersedes: null
---

## Guidance

Repositories and use cases return a typed success/failure value (e.g. `Result<T, AppError>`, a sealed class, or a discriminated union) instead of throwing across layers. `AppError` is a small closed set: `network`, `unauthorized`, `notFound`, `validation`, `storage`, `unknown`.

- UI maps each `AppError` case to a user-visible state (message + retry where it makes sense).
- Raw exceptions are caught at the data-layer boundary and converted once.

## How QA / review checks it

- Every screen that loads data has a tested error state.
- No unhandled exception path from data layer to UI.
