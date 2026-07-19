# Real-Channel Acceptance Repairs

Status: completed on 2026-07-17.

This milestone repaired the false evidence and packaging decisions found by the
episode 11 real-channel acceptance run. It reused the existing 123-source
research dossier and did not call YouTube, rerun discovery, invoke creative
agents, prepare media, render, or publish.

## Changes

### Requirement intent

Selected research requirements now distinguish:

- factual requirements;
- evidence directives; and
- conditional evidence policies.

Evidence directives can bind independently sourced operational claims even
when the requirement uses broad policy language. Conditional policies become
`not_applicable` when the episode makes no matching factual claim. They no
longer become fake unresolved claims or script warnings.

The selected-opportunity research contract is now schema version 2 and treats
`supported` plus `not_applicable` requirements as ready.

### Publisher enforcement

Packaging validation now blocks an enabled Publisher whose quality repair
ended as `not_repaired`. Weak Publisher output can no longer pass only because
its broad topic words overlap the selected opportunity.

For selected intelligence strategies, fallback thumbnail concepts now begin
with the creator-approved preview concepts and visual directions. Legacy
non-intelligence episodes retain their existing deterministic fallback.

### Stable persistence

Pipeline artifacts now persist to an internal `pipeline-artifacts.json`
snapshot. Typed strategy, market creative, and strategy quality contracts are
rehydrated on load. A release report therefore uses the same canonical inputs
before and after process restart.

The internal snapshot is excluded from the creator-facing resume plan list.

### Agent runtime ownership

Primary and repair calls for Scene Writer and Publisher now use Obify's
configured per-role timeout. Successful bounded calls record both
`runtime_timeout_sec` and `runtime_elapsed_sec` in agent metadata.

## Episode 11 Replay

The bounded replay produced:

- research contract: ready;
- requirements: 4 supported, 1 not applicable, 0 unresolved;
- research-to-script coverage: ready;
- source grounding: ready;
- plan quality: revise, with 3 non-blocking warnings;
- packaging-to-promise: blocked;
- end-to-end release: blocked, score 0.889.

The only release blocker is now the failed Publisher packaging pass. A fresh
`obify inspect` reload reproduced the same 0.889 score, confirming that the
previous 0.60-to-0.333 persistence drift is fixed.

The strategy-aware fallback preview contains:

- `NO BANK?`
- `TRUST LEDGER?`
- `WHAT ACTUALLY MOVES?`

These concepts preserve the selected hidden-money-network documentary instead
of reverting to salary-loss language.

## Verification

- Focused repair suite: 36 passed.
- Full suite: 664 passed.
- Ruff: clean for all changed source and test files.
- Real cached episode replay: completed without network or agent calls.

## Next Phase

**Publisher Packaging Repair and Acceptance** is complete. It turned the
selected fallback into a validated final package and moved episode 11's
end-to-end opportunity release gate to ready at 1.0. See
72-publisher-packaging-repair-and-acceptance.md.
