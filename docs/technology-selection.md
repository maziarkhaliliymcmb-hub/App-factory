# Technology selection — Hybrid-capable policy

Owner decision (2026-11-30, conditional on the pilot): **no technology is a mandatory default.** Agent 1 chooses per project and records the choice in `ADR/0001-technology.md`.

## Options

| Option | When it fits |
|---|---|
| Native Android (Kotlin) | Android-only app, or deep platform features / performance on Android |
| Native iOS (Swift) | iOS-only app, or deep Apple features (widgets, HealthKit, Foundation Models, App Intents) |
| Native both | Two platforms with heavy, different native needs; budget for two codebases |
| Cross-platform (Flutter or React Native) | Same UX on both platforms, mostly standard UI, network and storage |
| Hybrid | Cross-platform core plus native modules for specific capabilities |

## Decision criteria (score each, record in the ADR)

1. Required device capabilities and OS integrations.
2. Performance and startup constraints.
3. Target platforms and release timeline.
4. Development and maintenance cost (one vs two codebases).
5. Tooling access: availability of CI runners (macOS for iOS), emulators, signing path.
6. Team/agent proficiency evidence from the Playbook (`stack/choices.yaml`).
7. Long-term risks: ecosystem maturity, dependency health.

## ADR must contain

- Context and requirements that drove the choice.
- Chosen option and the alternatives rejected, with reasons.
- Consequences for maintenance, testing and release.
- Acceptance criteria that would show the choice was wrong (revisit triggers).
