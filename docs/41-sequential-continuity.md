# Sequential Continuity

Obify treats sequential continuity as a first-class production contract for shots that should feel like one unfolding event. It is enabled by default and runs after visual direction and character development, before visual generation.

The pipeline shape is:

```text
Visual Direction
-> Character Development
-> Sequence Direction
-> Reference QA
-> Character and Sequence Binding
-> Dependency-Aware Generation
-> Transition QA and Repair
-> Motion and Boundary QA
-> General Visual Quality
-> Render
-> Final Continuity Proof
```

## What Gets Linked

The sequence director links only clips that are visually connected with enough confidence:

- continuous physical actions, such as approach -> reach -> open -> enter;
- same-moment shots, such as extract root -> examine root -> taste root;
- persistent location continuity;
- deliberate editorial progressions where geography, props, and state should carry forward.

Montages, time jumps, flashbacks, location changes, graphics, and uncertain relationships stay independent. If the model-backed sequence director fails or returns an invalid contract, Obify falls back to deterministic same-moment grouping rather than inventing a dependency graph.

## State Contract

Each linked shot records:

- predecessor clip and request IDs;
- action start, action end, and action delta;
- character, wardrobe, physical condition, prop, environment, lighting, and geography state;
- screen direction, eyeline, camera orientation, anchors, and fingerprint.

The prompt is rewritten into sequence sections: invariants, start state, action delta, end state, camera continuity, and forbidden changes. This prevents a generated shot from resetting the same root, door, hand, wardrobe, lighting, or geography just because the next prompt is phrased differently.

## Generation Strategy

Obify uses a hybrid strategy:

- `still_chain`: pass the previous approved frame into the next still-image request when capacity permits.
- `video_chain`: for action-capable motion providers, render from the approved starting frame, extract the final frame, and use it as the next segment's source.
- `independent`: generate unrelated clips without predecessor frames.

DepthFlow is treated as camera-only motion. It can move through a still image, but it is never asked to invent physical body or object action. Continuous-action sequences requested as video chains fall back to still chains under DepthFlow and record the fallback in the sequence plan.

Required character references are protected first. Sequence predecessor frames are useful, but they cannot silently displace required identity or look references.

## Review And Recovery

After generation, the sequence reviewer inspects the previous boundary frame, current image or sampled motion frames, canonical references, and the sequence state contract. It checks identity, wardrobe, props, object ownership, lighting, geography, eyelines, screen direction, action causality, crowd diversity, and identity leakage.

A failed transition gets one sequence-specific regeneration. If that still fails, Obify tries one continuity-safe bridge such as a hand detail, object macro, reaction, or environmental insert. If recovery is exhausted, production continues with the strongest candidate and marks the sequence `degraded`.

This is intentionally different from enforced character continuity. Character continuity can block production when required identities are unverified or required references are dropped. Sequential continuity protects flow and quality, but exhausted recovery degrades instead of blocking.

## Configuration

Only the public controls are needed in channel YAML:

```yaml
generation:
  sequence_continuity:
    enabled: true
    mode: hybrid

quality:
  sequence_continuity:
    enabled: true
    enforce: false
    shot_repair_attempts: 1
    bridge_fallback_attempts: 1
```

Internal defaults keep planning automatic, detection confidence at `0.80`, uncertain clips independent, and independent fallback allowed.

## Proof

The final continuity proof includes detected sequences, clip order, strategies, fingerprints, anchors, handoffs, selected assets, repair attempts, bridge attempts, sampled motion frames, review decisions, and degraded warnings.

For the poison-taster case, the intended result is that `extract root -> examine root -> clean root -> transfer root -> taste root` preserves the same root, hand ownership, cave geography, lighting, wardrobe, and named identities, while anonymous crowds remain diverse and never receive a shared face reference.
