# Agent Preset Snippets

These are optional copy-paste blocks for `channel.yaml`. They do not change Obify defaults. Use them when you want a known agent/model routing pattern without hand-writing each role.

## Quality First

Use this when output quality matters more than model spend. It puts the strongest creative model on planning, script, visuals, and packaging.

```yaml
agents:
  enabled: true
  provider: openai
  model: gpt-4.1-mini
  temperature: 0.2
  fallback_policy: warn
  roles:
    producer:
      model: anthropic:claude-sonnet-4-5
      temperature: 0.25
    story_editor:
      model: anthropic:claude-sonnet-4-5
      temperature: 0.25
    retention_director:
      model: anthropic:claude-sonnet-4-5
      temperature: 0.25
    scene_writer:
      model: anthropic:claude-sonnet-4-5
      temperature: 0.35
    visual_director:
      model: anthropic:claude-sonnet-4-5
      temperature: 0.25
    publisher:
      model: anthropic:claude-sonnet-4-5
      temperature: 0.25
    quality_reviewer: true
    motion_director: true
    sound_director: true
    voice_director: true
```

## Balanced Cost

Use this when you want the strongest model only on the roles most likely to affect CTR and viewer satisfaction.

```yaml
agents:
  enabled: true
  provider: openai
  model: gpt-4.1-mini
  temperature: 0.2
  fallback_policy: warn
  roles:
    producer:
      model: anthropic:claude-sonnet-4-5
      temperature: 0.25
    scene_writer:
      model: anthropic:claude-sonnet-4-5
      temperature: 0.35
    visual_director:
      model: anthropic:claude-sonnet-4-5
      temperature: 0.25
    publisher:
      model: anthropic:claude-sonnet-4-5
      temperature: 0.25
    story_editor: true
    retention_director: true
    quality_reviewer: true
```

## Publisher Only Upgrade

Use this when the video plan is already good, but upload copy and thumbnail concepts need a stronger packaging brain.

```yaml
agents:
  enabled: true
  provider: openai
  model: gpt-4.1-mini
  temperature: 0.2
  fallback_policy: warn
  roles:
    publisher:
      model: anthropic:claude-sonnet-4-5
      temperature: 0.25
```

## How To Use

Paste one snippet under the channel-level `channel.yaml`. Episode-level `obify.yaml` can still override a role for a one-off video.

`provider:model` values such as `anthropic:claude-sonnet-4-5` override the default provider for only that role. Plain `true` roles use the default `provider` and `model` in the same block.

After changing agent routing, run a dry acceptance check before producing:

```powershell
obify acceptance agents --provider anthropic --model claude-sonnet-4-5 --with-research --dry-run
```

Then run the real acceptance probe once provider keys are configured:

```powershell
obify acceptance agents --provider anthropic --model claude-sonnet-4-5 --with-research
```
