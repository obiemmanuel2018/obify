# Script Narrative Policy

Channels that need cinematic, story-first nonfiction narration can opt in to the script narrative
policy:

```yaml
quality:
  script_narrative:
    enabled: true
    rewrite_attempts: 1
    block_on_unresolved: true
```

`enabled` asks Obify to place the viewer inside documented pressure around a person or collective,
proof object, choice, and consequence. It never permits invented eyewitness voices, dialogue,
private thoughts, motives, or unsupported sensory detail.

`rewrite_attempts` controls how many targeted Scene Writer repairs Obify may make (default: `3`,
maximum: `3`). Set
`block_on_unresolved` only when a channel wants subjective narrative feedback to stop planning.

For creator-led channels that want narrative feedback to improve the work without becoming a
subjective production veto, use:

```yaml
quality:
  script_narrative:
    enabled: true
    rewrite_attempts: 3
    block_on_unresolved: false
```

Obify makes up to two targeted review-and-rewrite passes. If story feedback remains after the
second pass, planning continues with a visible narrative advisory in the normal review artifacts.
Factual, source-grounding, and other deterministic safety failures remain blocking.

Obify writes the result to:

- `cache/plans/script-quality.json`
- `cache/plans/script-narrative-review.json`

Channels without this configuration keep the existing script-quality behavior and do not receive an
additional narrative-review agent call.
