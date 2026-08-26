# Obify Core Roadmap

Obify is a local-first Python application for turning an idea into a reviewable,
YouTube-style episode. This checkout intentionally focuses on the core pipeline;
Codex plugin packaging, MCP adapters, platform installers, and release automation are
out of scope for now.

The supported creator flow remains:

```text
idea -> plan -> prepare -> render -> review
```

## Current focus

- Keep `ProductionBrief`, research, `ScriptPlan`, `ScenePlan`, `VisualPlan`, and
  `PublishPackage` authoritative.
- Preserve deterministic stage gates, local persistence, resumable jobs, and artifact
  provenance.
- Keep provider work explicit and approval-gated; planning must work without credentials.
- Maintain the CLI and V2 pipeline as the core public interfaces.

## Deferred

Plugin integration, MCP transport, native desktop handoff, Windows/Linux packaging,
installers, update feeds, marketplace metadata, and publishing automation are deferred
until the core pipeline is stable.

## Validation expectations

Every core change should include focused deterministic tests, lint, and a review of the
affected stage contracts. Tests must not use real credentials, paid providers, network
calls, publishing, or user content.
