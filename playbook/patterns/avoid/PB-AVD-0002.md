---
id: PB-AVD-0002
kind: anti_pattern
title: Secrets or API keys compiled into the app
status: proposed
origin: seeded
applies_to:
  app_category: [any]
  framework: [any]
  stage: [ARCH_SPEC, IMPLEMENT_FEATURE, ARCH_REVIEW, QA_RELEASE]
evidence:
  experience_count: 0
introduced_in: 0.1.0
decision_ref: null
supersedes: null
---

## Avoid

Embedding private API keys, service-role keys, signing material or backend admin credentials in source, config files or the app binary.

## Why

Anything shipped in an APK/IPA can be extracted. A leaked privileged key compromises all users.

## Instead

- Only public, restricted client keys in the app (e.g. a Supabase anon key protected by row-level security).
- Privileged operations go through a backend the owner controls.
- Build-time values come from CI secrets provided by the owner, never committed.
