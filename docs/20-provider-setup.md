# Provider Setup

Obify keeps provider secrets out of YAML files. Put API keys in your shell or
in `.env`.

For a new install, create the settings file and `.env` template with:

```powershell
obify init-config
```

See [Configuration setup](26-configuration-setup.md) for the full first-run
workflow.

## Generation Environment Variables

```env
ELEVENLABS_API_KEY=...
FAL_KEY=...
```

ElevenLabs is used for:

- voiceover through `elevenlabs`
- music through `elevenlabs_music`
- sound effects through `elevenlabs_sfx`

fal is used for:

- still images
- still-to-motion video

Story development can also use an LLM provider when you run:

```powershell
obify script develop story.md
```

## Story Development Environment Variables

Set the key that matches the provider prefix in `planning.model` or
`planning.development.models` when using `obify script develop`:

```env
ANTHROPIC_API_KEY=...
OPENAI_API_KEY=...
```

This is separate from planning. `obify plan` is local and does not call an LLM.

## Research Provider Setup

The default research provider is `gpt_researcher`. It is optional, so install
the research extra when you want to run live research:

```powershell
python -m pip install -e ".[dev,research]"
```

Set the keys required by your configured research models and retriever:

```env
TAVILY_API_KEY=...
OPENAI_API_KEY=...
```

If you configure Anthropic research models, also set:

```env
ANTHROPIC_API_KEY=...
```

Check readiness before running network research:

```powershell
obify research readiness
```

## Settings

Copy:

```text
config/settings.example.yaml
```

to your own settings file and edit paths or provider defaults as needed.

Important provider section:

```yaml
planning:
  model: anthropic:sonnet
  temperature: 0.2
  max_tokens: 8000
  max_repair_attempts: 1
  development:
    models:
      producer: anthropic:claude-opus-4-6
      scene_writer: openai:gpt-5.5

generation:
  providers:
    elevenlabs:
      api_key_env: ELEVENLABS_API_KEY
      model_id: eleven_multilingual_v2
    elevenlabs_music:
      api_key_env: ELEVENLABS_API_KEY
      model_id: music_v1
      force_instrumental: true
    elevenlabs_sfx:
      api_key_env: ELEVENLABS_API_KEY
      model_id: eleven_text_to_sound_v2
    fal:
      api_key_env: FAL_KEY
      image_model: openai/gpt-image-2
      motion_model: fal-ai/kling-video/v2.1/master/image-to-video
      motion_aspect_ratio: "16:9"
```

The default fal motion model is Kling 2.1 Master image-to-video.

## Preflight

Before generation, run:

```powershell
obify generate readiness episode-folder-name
obify generate cost episode-folder-name
```

Readiness checks provider registration, API key environment variables, required
prompts, output folders, and motion source dependencies.

Cost estimates are guardrails. Provider pricing can drift, so use `--max-cost`
on real generation:

```powershell
obify generate all episode-folder-name --max-cost 10
```

## Smoke Test

Start with the free smoke preview:

```powershell
obify smoke run
```

Then run the live smoke only when the keys are set and you are ready to spend:

```powershell
obify smoke run --live --force --max-cost 2
```
