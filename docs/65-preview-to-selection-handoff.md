# Preview-to-Selection Handoff

Status: completed on 2026-07-16.

This milestone carries a creator's explicit market-opportunity choice from the
current comparison preview into the authoritative next-video queue and episode
planning contract. It does not make a selection automatically.

## Selection Rules

The command obify strategy select <channel> <opportunity-id> now uses two paths:

- manual and non-market opportunities retain the existing explicit selection path;
- market-derived opportunities require a current, ready opportunity preview.

Market selection fails closed when:

- the queue changed after preview generation;
- the current evidence map differs from the preview evidence map;
- the queue's selected state differs from the previewed state;
- the opportunity is missing, ineligible, rejected, or produced;
- the market quality gate was not accepted;
- the opportunity is absent from the preview set; or
- the preview still needs review.

## Preserved Creative Contract

A successful market selection snapshots the chosen preview into the selected
TopicOpportunity. The handoff preserves:

- target viewer, viewer tension, and viewer promise;
- click trigger and all three title directions;
- primary thumbnail direction and title pairing;
- opening hook and retention path;
- evidence requirements and visual proof directions;
- creative risks, unknowns, and selection risk;
- source record IDs and source URLs;
- coverage classification and differentiation terms; and
- explicit no-copying and independent-verification constraints.

The queue advances to a new document version and records the selected preview ID,
preview-set version, and evidence-map ID. The original preview artifact is not
rewritten, so it remains an audit record of what the creator saw before selection.

## Planning And Production

build_episode_strategy_brief retains the bounded opportunity_preview_contract.
The episode strategy payload, alignment contract, creative brief, and production
metadata all receive that contract. Existing strategy-aware production behavior
therefore uses the selected promise, hook, titles, visual direction, evidence
needs, and constraints without a second model silently reinventing the choice.

## Verification

- Focused preview, handoff, and production tests: 16 passed.
- Ruff checks for all changed Python files: passed.
- Complete repository suite: 628 passed.
- No real Currency Gap opportunity was selected during implementation.

## Next Rollout Milestone

**Selected Opportunity Research Contract** is complete. See
66-selected-opportunity-research-contract.md.

Next, build **Research-to-Script Requirement Gate**. It verifies that supported
requirement claims reach cited script segments and that conflicting or unresolved
requirements are not presented as settled facts.
