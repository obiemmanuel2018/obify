# Research-to-Script Requirement Gate

Status: completed on 2026-07-17.

This milestone verifies that the evidence which justified selecting a video
opportunity actually reaches the final planned script.

## Coverage Rules

For each selected evidence requirement:

- supported requirements must be linked to at least one script segment through
  an approved claim ID;
- unresolved or conflicting requirements may be discussed only with explicit
  uncertainty language; and
- unresolved or conflicting claims presented as settled facts block the gate.

Generic source grounding is not enough. A script can cite valid research and
still fail when it omits the specific supported proof promised by the selected
opportunity.

## Pipeline Integration

The shared coverage report runs after source-grounding repair in
EvidenceBinderStage. It is included in:

- research-to-script-requirement-coverage.json;
- evidence-binder.json;
- the source-grounding report;
- plan-quality findings; and
- publish-readiness source-grounding checks.

Channels without a selected opportunity research contract remain
not_applicable, so manual and non-market videos keep their existing behavior.

## Outcomes

- ready: every supported requirement is claim-bound in the script and no gap is
  overstated;
- advisory: unresolved or conflicting requirements remain visible but are
  omitted or explicitly qualified; and
- blocked: supported proof is missing or unresolved material is asserted as
  established fact.

## Verification

- Focused requirement-gate, research-contract, and preview tests: 17 passed.
- Existing source-grounding, binder, and plan-quality compatibility tests: 8 passed.
- Ruff and whitespace checks: passed.
- Complete repository suite: 641 passed.

## Next Rollout Milestone

**Packaging-to-Promise Validation** will verify that final upload titles and
thumbnail directions preserve the selected click trigger and viewer promise,
remain differentiated from public reference videos, obey no-copying rules, and
make a promise the completed script actually pays off.
