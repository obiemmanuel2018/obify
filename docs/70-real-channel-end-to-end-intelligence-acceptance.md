# Real-Channel End-to-End Intelligence Acceptance

Status: completed with a blocked release decision on 2026-07-17.

This acceptance run used the real `the-currency-gap` channel, its public-market
catalog, creator-ready previews, configured research provider, and production
agents. It did not use private YouTube analytics and did not prepare media,
render, or publish.

## Selected Opportunity

- Rank: 1
- Opportunity: `discovery-informal-or-historical-banking-syste-a349a61a`
- Preview: `opportunity-preview-235ab8b9126d20be`
- Episode: `11-how-families-move-money-without-a-bank`
- Working offer: explain how lawful informal value-transfer and community trust
  systems work, why families use them, and what viewers should verify.

Obify selected this opportunity because it expands the channel from salary and
fee explainers into a hidden financial-system documentary. Its known risk was
high legal and factual nuance, making it a useful acceptance case.

## Real Outputs

- Research: 123 normalized sources and 12 verified claims.
- Selected evidence requirements: 5 total, 3 supported, 2 unresolved.
- Script: 12 segments, 515 seconds planned against a 480-second target.
- Script quality: approved, score 1.0 after one accepted rewrite.
- Final title: `The Money Network Banks Don’t Control`.
- Packaging-to-promise: ready, score 1.0.
- End-to-end opportunity release: blocked, score 0.60 at plan completion.
- Known provider-reported cost: $0.5133; four model calls lacked usage cost.
- Reported agent latency: 887.3 seconds.
- Complete plan runtime: 1,968.6 seconds.

The script has a strong human opening, clearly distinguishes hawala from
ROSCAs, preserves legal nuance, avoids treating informal systems as inherently
criminal or noble, and ends with a useful verification checklist.

## Blocking Findings

### Requirement binding

The research contract failed to bind two broad evidence directives:

- how named systems operate; and
- fee, exchange-rate, settlement, and consumer-protection claims.

The dossier already contains a verified operational claim explaining the
hawaladar-counterparty mechanism, but deterministic phrase matching did not
connect it to the “how systems operate” directive. The second directive is
conditional, while the script mainly asks viewers to verify fees and rates
rather than asserting a numeric fee or rate. The current gate cannot distinguish
a conditional evidence policy from an unsupported factual claim.

### Publisher fallback quality

The publisher reported zero usable thumbnail concepts and
`publisher_repair_status: not_repaired`, then deterministic fallback produced:

- `STILL TIGHT?`
- `WHERE DID IT GO?`
- `WHAT EATS IT?`

Those overlays belong more naturally to salary-loss packaging than a hidden
money-network documentary. Two visual directions were also truncated. The
packaging validator still returned ready because it checked broad semantic
alignment but did not consume publisher copy-quality failures or repair status.

### Persisted release stability

The canonical plan report scored 0.60, but a later `obify inspect` recomputed
0.333 because the loadable typed state restored zero generic artifacts and was
behind the latest upload-package checkpoint. Publish readiness must read the
same canonical contracts after process restart as it did during planning.

## Operational Finding

The Scene Writer quality rewrite took 636.6 seconds and the publisher took
611.8 seconds. The external command wrapper reached 30 minutes, although the
Obify child process continued safely and completed all 14 planning stages.
Provider timeout, progress, and cancellation ownership need clearer boundaries
for long real-channel runs.

## Acceptance Decision

Do not run `prepare` for this episode yet. The topic and script are promising,
but the evidence and thumbnail issues are real release blockers. The gate
correctly prevented a polished-looking plan from being treated as production
ready.

## Next Rollout Milestone

**Real-Channel Acceptance Repairs** will add requirement-intent binding and
conditional evidence handling, enforce publisher fallback quality inside the
packaging gate, preserve canonical release inputs across state reloads, and
improve long-agent timeout ownership. It will then rerun episode 11 from cached
research until the release gate is genuinely ready or only honestly advisory.
