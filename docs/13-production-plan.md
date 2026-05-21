# Production Plan

`cache/planning/plan.json` is the reviewable bridge between `script.md` and
`manifest.yaml`.

It answers one question: what should Obify create for this video?

## Generate A Plan

Run:

```powershell
obify plan episode-folder-name
```

By default, this uses the intelligent LangChain planning agent and falls back to
the deterministic planner when the local environment is not ready for agent
planning. Use `--planner deterministic` when you want the direct script-to-plan
mapping explicitly.

This reads:

- `script.md`
- `obify.yaml`
- channel-level `channel.yaml` when the video lives under
  `content/channels/<channel>/videos/<video>`

It writes:

```text
cache/planning/plan.json
```

Preview without writing:

```powershell
obify plan episode-folder-name --dry-run
```

Check whether a video and planner configuration are ready:

```powershell
obify plan readiness episode-folder-name --planner intelligent
```

This command validates `script.md`, loads project config, reports planner
settings, checks LangChain agent readiness, and prints the diagnostics location
without calling the LLM.

Run the official planning smoke fixture:

```powershell
obify plan smoke
```

Use `--live` to call the configured LangChain agent and write
`examples/intelligent-plan-video/cache/planning/plan.json`.

## Plan Shape

The plan is JSON so other tooling can inspect or transform it later:

```json
{
  "version": 1,
  "title": "Shiphrah and Puah",
  "slug": "episode-01-shiphrah-puah",
  "source_script": "script.md",
  "defaults": {
    "generation": {
      "defaults": {
        "voiceover": {"provider": "elevenlabs"},
        "stills": {"provider": "fal"},
        "motion": {"provider": "fal"}
      }
    }
  },
  "scenes": [
    {
      "id": "scene-01",
      "title": "Cold Open",
      "duration": "25s",
      "voiceover": {
        "kind": "voiceover",
        "output": "assets/voiceover/scene-01.mp3",
        "text": "The king thought fear would be enough."
      },
      "still": {
        "kind": "still",
        "output": "assets/stills/scene-01.png",
        "prompt": "A dark royal court, torchlight, tense atmosphere."
      },
      "motion": {
        "kind": "motion",
        "output": "assets/motion/scene-01.mp4",
        "source": "assets/stills/scene-01.png",
        "prompt": "Slow push toward the empty throne."
      }
    }
  ]
}
```

## Deterministic Defaults

The planner runs through a first-class planner contract. The deterministic
planner maps script fields directly into production assets. The intelligent
planner uses a LangChain agent to inspect the script, project defaults, and
required schema through tools, validates the agent's production direction, and
then writes the same `ProductionPlan` contract.

The deterministic planner maps each scene to stable asset paths:

- Voiceover: `assets/voiceover/<scene-id>.mp3`
- Still image: `assets/stills/<scene-id>.png`
- Motion: `assets/motion/<scene-id>.mp4`
- Music: `assets/music/<scene-id>.mp3`
- SFX: `assets/sfx/<scene-id>.mp3`

Provider and model defaults are copied from the merged project config when
available. The merge order is channel config first, then video config overrides.

## Intelligent Planning Contract

The intelligent planner uses a separate production-intelligence schema before it
writes `ProductionPlan`. This keeps the LLM-facing layer creative while keeping
the execution layer deterministic.

Configure it in `settings.yaml`:

```yaml
planning:
  planner: intelligent
  fallback: deterministic
  provider: openai
  model: gpt-4o-mini
  api_key_env: OPENAI_API_KEY
  temperature: 0.2
  max_tokens: 4000
  max_repair_attempts: 1
```

Supported LangChain providers are currently `openai` and `anthropic`.
Provider packages are loaded only when the intelligent planner runs. The agent
requires LangChain's current `create_agent` API; install `langchain>=1.0` for
agent-based intelligent planning.

The LLM may decide:

- production style
- scene title refinement
- voiceover text
- still prompt
- motion prompt
- music prompt
- sound effect prompt
- duration hints
- continuity notes
- provider/model overrides when both are supplied together

The LLM may not decide:

- scene ids
- output file paths
- generated asset folder names
- manifest structure
- renderer behavior

Those are still owned by Obify. After validation, Obify maps the intelligent
result to stable paths:

- Voiceover: `assets/voiceover/<scene-id>.mp3`
- Still image: `assets/stills/<scene-id>.png`
- Motion: `assets/motion/<scene-id>.mp4`
- Music: `assets/music/<scene-id>.mp3`
- SFX: `assets/sfx/<scene-id>.mp3`

During manifest compilation, repeated generated music or SFX with the same
generation signature can collapse to one reusable audio path. The plan remains
scene-oriented for review, but the compiled manifest avoids paying for duplicate
audio generations when the prompt and duration are effectively the same.

Before a live intelligent run, Obify checks the configured API key environment
variable, the installed LangChain version, `create_agent`, LangChain tools, and
the provider package. Invalid intelligent output is rejected before a plan is
written. Validation checks include:

- every original script scene must be present
- unknown or duplicate scene ids are blocked
- voiceover text is required for every scene
- every scene needs still or motion direction
- generated motion requires still direction
- still, motion, music, and SFX directions need prompts when present
- duration hints must be parseable by the manifest compiler
- a model override must include a provider override

When the agent returns invalid JSON or schema-invalid direction, Obify can ask
the same LangChain agent to repair only the JSON. The number of repair calls is
bounded by `planning.max_repair_attempts`. Diagnostics are written to:

```text
cache/planning/intelligence.input.json
cache/planning/intelligence.raw.json
cache/planning/intelligence.error.json
```

Diagnostics include sanitized settings, the planning input, raw attempt text,
and validation errors. API key values are not written.

## Review And Approval

Before compiling a plan into `manifest.yaml`, inspect and approve it:

```powershell
obify plan inspect episode-folder-name
obify plan approve episode-folder-name
obify plan status episode-folder-name
```

`plan inspect` reports title, slug, planner mode, scene count, asset counts,
providers, models, duration summary, missing prompts/text, visual coverage, and
whether the plan is ready for manifest compilation.

`plan approve` writes:

```text
cache/planning/approved.json
```

The approval stores a hash of the current `plan.json`, approval timestamp,
title, slug, scene count, and planner mode. If `plan.json` changes, the approval
no longer matches and `manifest compile` will require a new approval.

`plan status` checks the full handoff: `script.md`, `plan.json`,
`approved.json`, and `manifest.yaml`. It reports whether the manifest has
current approved-plan provenance and is ready for generation.

## Why This Exists

`plan.json` is not the execution contract. `manifest.yaml` remains the contract
used by generation and rendering.

The plan exists so Obify can:

- show what it intends to generate before paid provider calls
- let users review scene-level production decisions
- support deterministic re-runs
- add AI-assisted planning later without changing rendering internals
- make AI-assisted planning the production planner without changing rendering
  internals

## Compile The Plan

After reviewing `cache/planning/plan.json`, compile it into the manifest used by
generation and rendering:

```powershell
obify manifest compile episode-folder-name --force
```

The compiler writes generated voiceover, still, motion, music, and sound effect
declarations into `manifest.yaml`. Approved compiles also write provenance with
the source plan path, plan hash, approval timestamp, compile timestamp, and
planner mode. `generate all` uses that provenance to block stale or manual
manifests before provider calls.

Use `--dry-run` to validate the plan without writing the manifest. To bypass
the approval gate explicitly:

```powershell
obify manifest compile episode-folder-name --force --allow-unapproved
```
