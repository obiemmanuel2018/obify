# Agent Role Model Recommendations

Obify supports a single default creative provider plus per-role overrides. Use this to spend the strongest models where they change the video most, while keeping review and utility roles cheaper.

For ready-to-paste YAML blocks, see [Agent preset snippets](43-agent-preset-snippets.md).

## Direct API Transports

`provider: anthropic` and `anthropic:model-name` use Anthropic's direct Messages API.
`provider: openai` and `openai:model-name` use OpenAI's direct Responses API.
Existing channel configuration does not need to change. Both transports support
optional settings under `agents` or `models.creative`:

- `request_timeout_sec`: per-request HTTP timeout, capped by `agents.timeout_sec`.
- `max_output_tokens`: response budget from 256 to 65,536 tokens.
- `max_retries`: recoverable result-read retry count from 0 to 3; the default is 1.
- `prompt_cache`: enables shared-prefix prompt caching for every model-backed role.
  It accepts legacy `true`/`false` values or `{enabled: true, ttl: 1h,
  openai_retention: 24h}`. Anthropic uses `ttl`; OpenAI uses a 24-hour retention window.
- `durable_requests`: `auto`, `true`, or `false`; `auto` uses durable OpenAI background requests and normal synchronous Anthropic Messages.
- `poll_interval_sec`: provider result polling interval from 0.1 to 30 seconds; the default is 1.
- `max_concurrent_requests`: shared per-provider request limit from 1 to 16; the default is 4.

With `durable_requests: auto`, OpenAI submits a background Response and polls its
response ID. Anthropic stays on normal synchronous Messages for lower latency and
fewer batch-specific failures. With `durable_requests: true`, Anthropic submits a
one-request Message Batch and polls its batch ID and custom ID. Obify disables SDK
retries for the initial submission and retries only reads against the known ID. A
successful result records the IDs and polling counts in agent metadata. If the
initial connection fails before Obify receives an ID, delivery is marked `unknown`
and Obify does not blindly submit the same paid request again.

Anthropic Message Batches can add provider queue latency and may fail
asynchronously for request/model compatibility reasons. Keep `durable_requests: auto` or set `durable_requests: false` when minimum Anthropic response time matters
more than recovering accepted work after a dropped connection. The synchronous path
still records provider request and message IDs when a response arrives.

Agent SDK routing is not supported. Obify uses the providers' standard Python clients
only as direct HTTP API transports. Each provider client is reused across roles and
calls so its HTTP connection pool remains warm. Anthropic receives an explicit one-hour
cache breakpoint, while OpenAI receives a stable prompt-cache key with 24-hour retention.
Both are applied after each role's stable instructions, task contract, constraints, and
creative brief. The per-call context, such as a timed clip's narration and neighbors,
remains uncached. Agent metadata records cache reads and writes so cost reports can show
the result.

Install the direct clients with `obify[models]` or `.[models]` from a source checkout.
The old `agents` package extra remains only as an install-time compatibility alias; it
contains the same direct clients and no Agent SDK dependency. Existing channel YAML
continues to use `agents:` for Obify's creative roles and needs no migration.


Model prompts include only creative settings such as audience, format, duration,
tone, research posture, and visual identity. Provider routing, generation policy,
and other runtime configuration are intentionally excluded.

## Creative Brief and Prompt Authority

Every model-backed role receives a typed, role-sized projection of the same
`AgentCreativeBrief`. The complete resolved artifact is written to
`cache/plans/agent-creative-brief.json`. Its authority order is:

1. safety, evidence, output schema, and role ownership boundaries;
2. explicitly selected episode strategy;
3. episode input and episode-level role overrides;
4. channel strategy and channel-level role overrides;
5. bundled role heuristics, used as defaults only when the brief is silent.

Long episode source text stays in the working context once. The brief carries its
direction or a reference plus source hash, so changing only the channel prompt or
video input changes the relevant role fingerprint without duplicating the full text.

Provider responses return `brief_application` beside business `intent`. Obify
checks the exact brief fingerprint, known directive IDs, all required directives,
and a short decision explanation. A miss gets one complete correction call. A
second miss blocks or uses the existing deterministic fallback according to
`agents.fallback_policy`. This trace is audit metadata and never becomes domain
creative content.

Visual and Motion Director use bounded rolling queues: they submit only the active
window, replenish it after completed work succeeds, and stop scheduling new batches
after an exception. New projects set `agents.visual_director.max_parallel_scene_batches:
4` and `agents.motion_director.max_parallel_batches: 2`; existing Motion Director
projects remain sequential until configured. Both stages merge output in source order.

The stage limits control how much work each director prepares concurrently.
`max_concurrent_requests` is the final shared ceiling across all roles using the same
provider client. Agent metadata records `provider_api_latency_sec` separately from
`provider_queue_wait_sec`. Rate-limit failures also retain `provider_rate_limited` and
numeric `provider_retry_after_sec` when the provider sends `Retry-After` headers.

## Role-Aware Request Policy

When no global `max_output_tokens` is configured, Obify applies role-sized output
ceilings: 12,288 for the bundled plan, script, and publisher package; 8,192 for
research/strategy and visual direction; 6,144 for fallback planning roles; 4,096
for voice; and 3,072 for motion, sound, and quality review. A role or bucket override remains
authoritative. Setting a global limit disables these automatic ceilings except
where a role has an explicit override.

Publisher output is intentionally larger than ordinary review output because one response
contains 12 title-thumbnail candidate pairs plus the upload copy. Explicit publisher limits
below the default remain authoritative, but a provider response that reaches that ceiling now
fails with an output-limit diagnostic instead of being reported as generic malformed JSON.

New channel scaffolds enable Producer, Story Editor, and Retention Director and use
the stronger existing writing model for `scene_writer`, `visual_director`, and
`publisher`, with role-specific temperatures and output budgets. Existing channels
keep their current roles and routing.

OpenAI performs one correction call only when local schema validation fails.
Provider refusals, empty responses, and malformed JSON fail immediately instead
of spending a second call on an unlikely repair.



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
