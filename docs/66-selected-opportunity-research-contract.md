# Selected Opportunity Research Contract

Status: completed on 2026-07-16.

This milestone reconciles every evidence requirement from a creator-selected
opportunity preview against the episode research dossier before writing.

## Resolution Contract

Each selected requirement receives a stable ID and one status:

- supported: a matching verified claim cites an independent, non-YouTube source;
- conflicting: explicit bindings or dossier evidence indicate disagreement; or
- unresolved: no adequate matching verified claim and source were found.

The episode-level contract records the opportunity ID, preview ID, evidence-map
ID, requirement text, linked claim IDs, linked source IDs, match method, notes,
resolution counts, and source policy. Public YouTube references cannot satisfy a
factual evidence requirement.

## Research Integration

A selected preview automatically forces at least standard research, even when a
producer returns research_need: none. GPT Researcher and Tavily research queries
receive every selected requirement with its stable ID and instructions to use
independent sources and report unresolved or conflicting evidence.

After research, BriefResearchStage writes
selected-opportunity-research-contract.json, attaches the contract to the
ResearchDossier, and includes it in research briefings and role-specific evidence
packets for retention, editorial, writing, visuals, and review.

No new channel YAML is required. Existing research_missing_policy behavior is
preserved:

- placeholder carries visible gaps downstream without inventing support;
- block stops before writing when any selected requirement is incomplete; and
- skip retains its existing opt-out behavior before a research need is active.

## Verification

- Focused research-contract, preview, market, and production tests: 21 passed.
- Existing research compatibility tests: 59 passed.
- Ruff checks for all changed Python files: passed.
- Complete repository suite: 634 passed.

## Next Rollout Milestone

**Research-to-Script Requirement Gate** is complete. See
67-research-to-script-requirement-gate.md.

Next, build **Packaging-to-Promise Validation**. It verifies that final titles
and thumbnail directions preserve the selected click promise, remain original,
and are supported by the completed script.
