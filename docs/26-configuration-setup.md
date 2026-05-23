# Configuration Setup

Use this flow for a new Obify install before creating channels or episodes.

## Create User Configuration

Run:

```powershell
obify init-config
```

This creates:

```text
~/.config/obify/settings.yaml
~/.config/obify/.env
~/obify/content/channels/
```

On Windows, those default to:

```text
C:\Users\<User>\.config\obify\settings.yaml
C:\Users\<User>\.config\obify\.env
C:\Users\<User>\obify\content\channels\
```

To choose a content directory:

```powershell
obify init-config --content-root "C:\Users\YourName\Desktop\Automation\content"
```

To choose the config directory too:

```powershell
obify init-config `
  --config-dir "C:\Users\YourName\.config\obify" `
  --content-root "C:\Users\YourName\Desktop\Automation\content"
```

The command does not overwrite existing `settings.yaml` or `.env` unless you pass
`--force`.

## Fill In Provider Keys

Open `.env` locally and fill in the keys you need:

```env
ANTHROPIC_API_KEY=
ELEVENLABS_API_KEY=
FAL_KEY=
```

Do not put raw API keys in `settings.yaml`, MCP tool arguments, or chat.

## What Goes In Settings

`settings.yaml` stores paths and provider environment variable names:

```yaml
content_root: C:/Users/YourName/obify/content
renderer:
  default: ffmpeg
planning:
  provider: anthropic
  model: sonnet
  api_key_env: ANTHROPIC_API_KEY
generation:
  providers:
    elevenlabs:
      api_key_env: ELEVENLABS_API_KEY
    elevenlabs_music:
      api_key_env: ELEVENLABS_API_KEY
    elevenlabs_sfx:
      api_key_env: ELEVENLABS_API_KEY
    fal:
      api_key_env: FAL_KEY
```

## MCP Plugin Setup

When using Obify through Codex MCP, the agent can call:

```text
initialize_config
```

That creates the same `settings.yaml`, `.env` template, and content root. The
user still fills provider keys into `.env` locally.

After editing `.env`, restart Codex or the MCP client so the Obify MCP server
reloads the environment.

## Verify Before Paid Generation

Before any paid provider calls, run readiness and cost checks:

```powershell
obify generate readiness episode-folder-name
obify generate cost episode-folder-name
```

For MCP workflows, the agent should call `generation_readiness`,
`estimate_generation_cost`, and `plan_generation_assets`, show the results, and
only then ask for approval to run generation.
