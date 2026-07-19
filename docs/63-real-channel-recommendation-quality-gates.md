# Real-Channel Recommendation Quality Gates

Status: completed on 2026-07-16.

This rollout milestone prevents broad finance topics, prohibited subjects, thin
evidence, and malformed deterministic labels from competing with credible
channel-specific opportunities. It applies only to candidates derived from the
public YouTube market catalog. Manual creator ideas and durable channel memory
remain unchanged.

## Gate Order

Each market candidate is checked in this order:

1. channel exclusions;
2. minimum independent source breadth;
3. minimum evidence for deterministic interpretation;
4. deterministic topic-label quality;
5. explicit statements that the topic is outside the channel scope;
6. channel-specific context.

The first failed gate becomes the candidate's rejection reason. Accepted and
rejected candidates retain:

- `quality_gate_status`;
- `quality_gate_reason`;
- `channel_specificity_matches`;
- `topic_label_quality`;
- `rejection_reason` when rejected.

The queue also records `quality_gate_rejection_counts`, making the behavior
auditable without reading every candidate.

## Channel Fit

Specialized channels activate their own context vocabulary from the channel
promise, target audience, pillars, and priorities. For The Currency Gap, a
market candidate must directly contain cross-border, international, immigrant,
expat, remittance, foreign-currency, relocation, or equivalent context in its
topic, angle, tension, promise, or title direction.

Generic channels are not forced into The Currency Gap vocabulary. They use
meaningful anchors from their own promise and content pillars.

Configured exclusions also recognize close concept aliases. For example, a
`Forex trading speculation` exclusion rejects trader and stop-loss topics while
leaving legitimate exchange-rate and currency-conversion education eligible.

## Real-Channel Acceptance

The existing Currency Gap catalog was reprocessed without another YouTube API
request. Queue version 11 contains 50 auditable candidates and no automatic
selection. The gates rejected 34 candidates:

- 19 for insufficient source breadth;
- 8 for weak deterministic labels;
- 3 for channel exclusions;
- 3 for insufficient channel specificity;
- 1 for explicitly describing itself as outside the channel scope.

The ten shortlisted candidates are now grounded in cross-border money,
immigrant or expat financial life, remittances, foreign currency, or newcomer
banking. Public own-channel coverage remains active: adjacent ideas retain the
matched upload and source-linked differentiation terms, while repeats remain
ineligible.

## Verification

Focused recommendation, market-decision, and evidence-map tests pass. The full
repository acceptance suite also passes: 617 tests on 2026-07-16.

## Next Rollout Milestone

**Creator-Ready Opportunity Preview** is complete. See
`64-creator-ready-opportunity-preview.md`.

Next, **Preview-to-Selection Handoff** carries the creator's explicitly chosen
preview into the authoritative selected opportunity and planning contract while
preserving evidence, differentiation, and no-copying boundaries.