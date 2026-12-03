---
id: PB-ARC-0001
kind: recipe
title: Layered, feature-first mobile architecture (default starting point)
status: proposed
origin: seeded
applies_to:
  app_category: [any]
  framework: [any]
  stage: [ARCH_SPEC, ARCH_SCAFFOLD, ARCH_REVIEW]
evidence:
  experience_count: 0
  note: Seeded from common practice; no factory experience yet.
introduced_in: 0.1.0
decision_ref: null
supersedes: null
---

## Guidance

Organise code **by feature first**, and inside each feature **by layer**:

```text
features/<feature>/
  ui/            screens, widgets/views, view models / controllers
  domain/        use cases, entities, pure business rules (no framework imports)
  data/          repositories, data sources (network, local), DTO ↔ entity mapping
core/            shared: networking client, storage, error types, design system, DI setup
```

Rules:
- Dependencies point inward: `ui → domain ← data`. `domain` has no UI or platform imports, so it is unit-testable.
- One state-management approach per app, chosen in the ADR.
- Errors cross layer boundaries as typed results (see PB-PAT-0001), never as raw platform exceptions.
- Every network/storage access goes through a repository interface that tests can fake.

## How QA / review checks it

- No import from `ui` or platform SDKs inside `domain`.
- Each feature has unit tests for its use cases.
