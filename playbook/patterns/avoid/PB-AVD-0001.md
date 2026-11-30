---
id: PB-AVD-0001
kind: anti_pattern
title: Global mutable singletons for app state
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

## Avoid

Storing app or session state in globally mutable singletons/static fields that any layer can change.

## Why

Hidden coupling, order-dependent bugs, untestable code, and state leaks between users or sessions.

## Instead

Inject dependencies (DI container or constructor injection) and keep state inside the chosen state-management solution, scoped to the feature or session.
