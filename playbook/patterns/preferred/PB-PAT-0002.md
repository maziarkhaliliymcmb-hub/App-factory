---
id: PB-PAT-0002
kind: pattern
title: Explicit UI state per screen (loading / content / empty / error)
status: proposed
origin: seeded
applies_to:
  app_category: [any]
  framework: [any]
  stage: [IMPLEMENT_FEATURE, ARCH_REVIEW, QA_RELEASE]
evidence:
  experience_count: 0
introduced_in: 0.1.0
decision_ref: null
supersedes: null
---

## Guidance

Each screen's view model exposes one immutable state value with explicit cases: `loading`, `content(data)`, `empty`, `error(AppError)`. The view renders purely from that state.

## How QA / review checks it

- UI tests cover all four states for data-driven screens.
- No boolean flag combinations (`isLoading && hasError`) that allow impossible states.
