# Agent Role Model Recommendations

Obify supports a single default creative provider plus per-role overrides. Use this to spend the strongest models where they change the video most, while keeping review and utility roles cheaper.

For ready-to-paste YAML blocks, see [Agent preset snippets](43-agent-preset-snippets.md).

## Recommended Split

Use the strongest creative model for roles that invent or protect the viewer promise:

- `niche_strategist`: turns a broad interest into pre-channel angle hypotheses, then applies source-linked qualitative judgment after a public market scan.
- `opportunity_strategist`: turns evidence-backed shortlist candidates into pre-selection title, thumbnail, hook, differentiation, and evidence previews.
- `producer`: owns the premise, viewer promise, click trigger, research posture, and downstream creative brief.
- `story_editor`: shapes reveal order, escalation, and the beat structure.
- `retention_director`: turns the premise into open loops, viewer questions, and payoff pressure.
- `scene_writer`: writes the spoken video and must make the opening/payoff satisfy the promise.
- `visual_director`: turns narration into concrete, inspectable visual prompts and should protect the visual click object.
- `publisher`: creates the title, thumbnail concepts, description opening, and packaging diagnostics.

Good candidates for a cheaper or faster model:

- `quality_reviewer`: useful as advisory review, but deterministic checks already protect many hard failures.
- `motion_director`: usually chooses movement and camera intent from an existing visual plan.
- `sound_director`: useful for polish, but less central than script/visual/package strategy.
- `voice_director`: useful for delivery direction, but can often follow script and channel tone.

## Claude-Heavy Creative Example

Use this when the priority is better ideas, stronger scripts, and sharper packaging:

```yaml
agents:
  enabled: true
  provider: openai
  model: gpt-4.1-mini
  fallback_policy: warn
  roles:
    producer:
      model: anthropic:claude-sonnet-4-5
    story_editor:
      model: anthropic:claude-sonnet-4-5
    retention_director:
      model: anthropic:claude-sonnet-4-5
    scene_writer:
      model: anthropic:claude-sonnet-4-5
    visual_director:
      model: anthropic:claude-sonnet-4-5
    publisher:
      model: anthropic:claude-sonnet-4-5
    quality_reviewer: true
    motion_director: true
    sound_director: true
    voice_director: true
```

Plain role values like `quality_reviewer: true` use the default provider/model above. A role model value with `provider:model`, such as `anthropic:claude-sonnet-4-5`, overrides the default provider only for that role.

## Balanced Cost Example

Use this when you want strong creative direction without sending every role to the most expensive model:

```yaml
agents:
  enabled: true
  provider: openai
  model: gpt-4.1-mini
  fallback_policy: warn
  roles:
    producer:
      model: anthropic:claude-sonnet-4-5
    scene_writer:
      model: anthropic:claude-sonnet-4-5
    visual_director:
      model: anthropic:claude-sonnet-4-5
    publisher:
      model: anthropic:claude-sonnet-4-5
    story_editor: true
    retention_director: true
    quality_reviewer: true
```

This balanced setup puts the strongest model on the four roles most likely to affect CTR and viewer satisfaction: premise, script, visuals, and packaging.

## Upload Stage

The upload/package stage should usually use a strong creative model through `publisher`, because it decides the final title, thumbnail concepts, description opening, and packaging strategy metadata. It does not pull analytics. It only packages the finished episode as clearly as possible.

## Practical Default

For channels where quality matters more than minimizing model spend, start with Claude on:

```yaml
producer, scene_writer, visual_director, publisher
```

Then add Claude to:

```yaml
story_editor, retention_director
```

when the videos need stronger structure, suspense, or emotional payoff.
