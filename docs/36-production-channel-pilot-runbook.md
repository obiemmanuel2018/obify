# Production Channel Pilot Runbook

## Goal

Run one real episode through the current 11-milestone pipeline and verify the complete visual-first creator flow.

## Recommended command path

```powershell
obify plan <episode>
obify prepare <episode>
obify render <episode>
obify review <episode>
```

Use `obify produce <episode>` only when you intentionally want the complete graph in one command. Paid provider calls still require readiness, cost visibility, approval, and an enforced spending limit.

## Default production shape

New channels use still visuals and voiceover by default. Motion, music, SFX, and caption burn-in run only when explicitly enabled. Character references become canonical after technical validation and bind automatically to relevant visual requests.

## Inspect the pilot

```powershell
obify inspect <episode>
```

Verify the production brief, script, timing, clip plan, visual bible, scene plans, shot cards, production anchors, character plan, continuity proof, asset plan, render plan, assembly, review report, and final MP4. For factual content, also verify evidence provenance and source grounding.

## Pass criteria

- all 11 milestones satisfy their typed completion predicates;
- every generated visual is technically valid;
- every managed character has a valid canonical reference and complete bindings;
- voiceover is present in the final MP4;
- enabled optional branches complete successfully;
- deterministic publishability review passes;
- the creator explicitly approves the final video before publishing.