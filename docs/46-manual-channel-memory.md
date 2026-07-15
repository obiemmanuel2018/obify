# Manual Channel Memory

Manual channel memory gives Obify durable strategy without YouTube analytics.
All files are optional except `strategy/channel-strategy.yaml`; missing extension
files simply contribute no items.

## Files

```text
strategy/
|-- channel-strategy.yaml
|-- topic-map.yaml
|-- packaging-patterns.yaml
|-- retention-lessons.yaml
`-- audience-questions.yaml
```

Every file uses `schema_version: 1` and `document_version: 1`. Increase the
document version whenever a manually edited file meaningfully changes. Writes
through Obify's memory repository increment versions automatically and archive
the previous bytes under `strategy/history/`.

Working examples are in `docs/examples/channel-memory/` and the complete channel
strategy example is `docs/45-channel-strategy-example.yaml`.

## Topic Map

Use the topic map for durable channel territory, not individual video pitches.
Statuses are `active`, `experimental`, `avoid`, or `retired`. Active and
experimental topics may enter creative context.

```yaml
schema_version: 1
document_version: 1
topics:
  - topic_id: hidden-fees
    topic: Hidden fees and forced financial choices
    pillar: Everyday economic traps
    audience_need: Understand why small setbacks become expensive
    angles:
      - Trace one fee chain from trigger to final cost
    priority: 0.9
    status: active
```

## Packaging Patterns

Packaging patterns are reviewed title/thumbnail lessons. Statuses are
`candidate`, `accepted`, `rejected`, or `superseded`. Only `accepted` patterns
enter creative context.

```yaml
schema_version: 1
document_version: 1
patterns:
  - pattern_id: consequence-plus-mechanism
    statement: State the surprising consequence while the thumbnail shows its cause.
    use_when: The cost chain can be shown as one concrete object or number.
    avoid_when: The consequence depends on unsupported assumptions.
    confidence: 0.8
    status: accepted
```

## Retention Lessons

Retention lessons store reviewed structural guidance. Candidate lessons remain
inspectable but do not affect future creative work until accepted.

```yaml
schema_version: 1
document_version: 1
lessons:
  - lesson_id: prove-opening-number
    statement: A surprising opening number needs visible proof before expansion.
    recommended_action: Show the calculation or source inside the opening minute.
    applies_to:
      - financial explainers
    confidence: 0.85
    status: accepted
```

## Audience Questions

Audience questions preserve recurring viewer demand. Keep questions specific
enough to inspire an angle, and mark them accepted before they enter prompts.

```yaml
schema_version: 1
document_version: 1
questions:
  - question_id: emergency-cost-chain
    question: Why does one small emergency keep creating new bills?
    theme: cash-flow fragility
    intent: understand the mechanism and find interruption points
    source: manual research
    priority: 0.9
    status: accepted
```

## Commands

```powershell
obify strategy validate <channel-id>
obify strategy inspect <channel-id>
obify strategy inspect <channel-id> --json
obify strategy inspect <channel-id> --max-chars 8000
```

`validate` checks every present file, identifier, status, score, version, and
selected opportunity. `inspect` prints the exact bounded projection available to
creative stages. The projection includes accepted lessons only and reports its
serialized character count and source hashes.

No command in this phase connects to YouTube or collects analytics.

