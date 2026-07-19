# Packaging-to-Promise Validation

Status: completed on 2026-07-17.

This milestone verifies that the final YouTube title and thumbnail package still
express the opportunity the creator selected, and that the script pays off the
same promise.

## Validation Rules

For episodes created from a selected opportunity preview, Obify checks:

- the publish package retains the selected preview ID;
- the final title remains inside the selected title territory;
- the title-thumbnail pair carries the selected click trigger;
- at least one usable thumbnail direction exists and reflects the selected
  visual strategy;
- at least one thumbnail overlay complements the title instead of repeating it;
- the script visibly addresses the viewer promise or planned payoff;
- `no_copying_required` remains active and the final title does not match a
  known public reference title; and
- the selected differentiation case remains traceable in package metadata.

Structural failures, title drift, missing thumbnails, lost selection trace, and
public-title copying block the gate. Weaker semantic alignment remains advisory
because deterministic wording checks should not reject a truthful paraphrase.

## Pipeline Integration

`UploadPackageStage` writes:

- `cache/plans/packaging-to-promise-validation.json`;
- validation status, readiness, score, and report path in publish-package
  metadata; and
- the full report as the `packaging_to_promise_validation` pipeline artifact.

`ReviewStage` recalculates the same shared report against final state, writes it
under `cache/review`, converts its issues into publishability findings, and
records the status in review metadata.

Episodes without a selected opportunity preview remain `not_applicable`; their
existing manual production behavior is unchanged.

## Outcomes

- `ready`: the selected package, promise, script payoff, and safeguards align;
- `advisory`: the package is usable but has a weak click-trigger, thumbnail,
  differentiation, or script-payoff signal; and
- `blocked`: the final package lost a required structural or no-copying
  contract.

## Verification

- Focused packaging and final-review integration tests: 8 passed.
- Related strategy, preview, research, upload, and review regressions: 510 passed.
- Ruff checks: passed.
- Complete repository suite: 649 passed.
## Next Rollout Milestone

**End-to-End Opportunity Release Gate** will combine preview selection,
independent research, research-to-script coverage, source grounding, and this
packaging validation into one operator-facing release decision. It will answer
one practical question before production or publishing: did the selected video
opportunity survive the complete Obify pipeline without losing its evidence,
creative promise, or differentiation?
