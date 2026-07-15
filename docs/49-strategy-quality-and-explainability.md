# Strategy Quality and Explainability

Phase 16 adds a deterministic, advisory review over channel memory and the
explicitly selected video opportunity. It does not rewrite strategy, select a
topic, call a model, fetch analytics, or block production.

## Creator Workflow

```powershell
obify strategy review <channel-id>
obify strategy review <channel-id> --opportunity-id <opportunity-id>
obify strategy review <channel-id> --json
```

The human report shows the six quality checks, actionable findings, and totals
for facts, inference, creative judgment, and missing evidence. JSON exposes the
complete source path, source hash, confidence, freshness, and evidence IDs.

## Quality Checks

| Check | What it catches |
| --- | --- |
| Evidence coverage | Accepted lessons or selected requirements without bound `evidence_ids`. |
| Freshness | Missing, invalid, stale, or expired dates in item metadata. |
| Confidence | Unknown or low confidence and recommendation score factors that remain unknown. |
| Duplication | Active opportunities whose topic, angle, and promise substantially overlap. |
| Contradiction | A selected opportunity that overlaps an excluded or `avoid` direction. |
| Overfitting | High-confidence lessons generalized from fewer than two observations. |

Freshness uses explicit `observed_at`, `updated_at`, `reviewed_at`, `captured_at`,
or `created_at` metadata. Optional `expires_at`, `expiry_at`, or `valid_until`
marks evidence that can expire. Obify reports unknown freshness when these fields
are absent; it does not treat file modification time as evidence time.

The default stale threshold is 180 days and can be changed for inspection with
`--stale-after-days`. Dates use ISO 8601 strings such as `2026-07-15`.

## Provenance Classes

- `fact`: an evidence boundary with one or more explicit evidence references
- `inference`: a recommendation or accepted lesson derived from evidence
- `creative_judgment`: channel direction, viewer promise, packaging, structure, or payoff
- `missing_evidence`: an accepted or selected claim that has no bound evidence reference

These labels describe the role a value plays. A title direction is still a
creative judgment even when research supports the underlying topic.

## Production Integration

`ChannelStrategyStage` attaches `strategy_quality_report` alongside channel
memory and the episode strategy brief. With no selected opportunity, the report
reviews channel memory only. With a selection, it also reviews the episode-level
recommendation and creative contract.

`ReviewStage` writes `cache/reviews/strategy-quality.json` and converts warnings
into advisory publishability findings. Warnings do not fail the production gate;
existing research truth, safety, and publishability errors remain authoritative.

The strategy review is deterministic and requires no provider configuration.
YouTube analytics and API access remain optional and are not used in this phase.
