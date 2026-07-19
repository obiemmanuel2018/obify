# End-to-End Opportunity Release Gate

Status: completed on 2026-07-17.

This milestone gives Obify one authoritative answer to a practical question:
did the creator-selected video opportunity survive planning without losing its
identity, evidence, creative promise, or differentiation?

## Release Chain

For episodes created from a selected opportunity preview, the gate checks:

- the selected strategy and preview identities are present;
- opportunity and preview IDs remain consistent through research, script
  coverage, and final packaging;
- required independent research has a selected-opportunity contract;
- unresolved research remains visible and is not presented as settled fact;
- supported evidence requirements reach claim-bound script segments;
- source grounding survives creative handoffs;
- plan quality is not blocked;
- final title and thumbnail packaging preserve the selected promise;
- market differentiation and no-copying review are not blocked; and
- strategy-quality warnings remain visible.

The gate does not replace the component reports. It summarizes them and adds
cross-contract identity checks that no individual stage can perform alone.

## Outcomes

- `ready`: every required handoff and component gate passed;
- `advisory`: the opportunity remains releasable, but research or strategy
  uncertainty should be reviewed; and
- `blocked`: an identity handoff broke or a required evidence, planning,
  packaging, or originality gate failed.

Episodes without a selected preview remain `not_applicable` and continue
through the standard Obify production workflow.

## Pipeline Integration

`UploadPackageStage` writes the first complete release decision to:

- `cache/plans/opportunity-release-gate.json`;
- the `opportunity_release_gate` state artifact; and
- publish-package and upload-package status metadata.

`ReviewStage` recalculates the report against final pipeline state, writes
`cache/review/opportunity-release-gate.json`, and exposes unique handoff errors
as publishability findings.

Publish readiness adds a required `opportunity_release` check whenever a
selected preview exists. A blocked opportunity therefore cannot become
publish-ready even under a readiness profile that does not independently
require source grounding.

## Verification

- Focused end-to-end release tests: 8 passed.
- Related preview, research, packaging, review, readiness, and pipeline regressions: 519 passed.
- Ruff checks: passed.
- Complete repository suite: 657 passed.
## Next Rollout Milestone

**Real-Channel End-to-End Intelligence Acceptance Run** will select one current
Currency Gap opportunity and run it through research, planning, scripting, and
packaging. It adds real-output proof that the intelligence chain produces a
strong topic, defensible evidence, a satisfying script, and clickable original
packaging outside synthetic fixtures.
