# Organize Your Content

Keep the obify software separate from the videos it produces.

Recommended structure:

```text
Automation/
  obify/
  obify.settings.yaml
  content/
    channels/
      the-footnoted/
        channel.yaml
        assets/
          brand/
            prompt.md
          stills/
            prompt.md
          motion/
            prompt.md
          music/
            prompt.md
        videos/
          episode-01-shiphrah-puah/
            manifest.yaml
            assets/
              voiceover/
              stills/
              motion/
              music/
            output/
            cache/
```

## What Each Folder Means

`obify/`

The software. This is where the code, tests, and documentation live.

`content/`

Your production content. This is where channels, episodes, source assets, and
rendered videos live.

`channels/`

Each channel gets one folder. Example: `the-footnoted`.

`channel.yaml`

Optional channel defaults. Use this for shared settings like resolution, render
style, and transition duration.

`assets/`

Optional shared channel assets for all episodes. Keep the same media folders
you use inside a video:

```text
assets/
  brand/
    prompt.md
  stills/
    prompt.md
  motion/
    prompt.md
  music/
    prompt.md
```

Episode manifests can reference these with paths like
`../../assets/stills/ident-card.png` from inside
`videos/<episode>/manifest.yaml`. For generation, add lightweight notes in the
`prompt.md` file beside the assets it describes:

`assets/stills/prompt.md`:

```markdown
ident-card.png - channel ident card for recurring title beats
```

`assets/music/prompt.md`:

```markdown
theme-bed.mp3 - reusable channel music bed
```

Use `assets/brand/` for brand references, templates, and generation prompts.
Timeline-ready images should live in `assets/stills/` so manifest generation can
select them without treating brand references as normal shots.

`videos/`

Every episode gets its own folder inside `videos/`.

`manifest.yaml`

The episode plan. It tells obify which assets to use and how to assemble them.

`assets/`

Source media for the episode.

`output/`

Rendered MP4 files.

`cache/`

Generated analysis files. You normally do not edit this folder.

## Recommended Episode Folder Names

Use lowercase letters, numbers, and dashes:

```text
episode-01-shiphrah-puah
episode-02-the-hidden-name
episode-03-the-buried-footnote
```

Avoid spaces and special characters. Simple folder names reduce command-line
mistakes.

## Settings File

Put `obify.settings.yaml` in the `Automation/` folder:

```yaml
content_root: C:/Users/YourName/Desktop/Automation/content
renderer:
  default: ffmpeg
agent:
  model: anthropic:claude-sonnet-4-6
  api_key_env:
    anthropic: ANTHROPIC_API_KEY
    openai: OPENAI_API_KEY
manifest:
  models:
    shot_plan: anthropic:claude-sonnet-4-6
```

When you run obify from inside `Automation/obify`, it will find this settings
file automatically.

Put API keys in `.env` beside `obify.settings.yaml`:

```env
ANTHROPIC_API_KEY=...
OPENAI_API_KEY=...
```

Obify loads `.env` without overriding environment variables that are already
set in your shell.

Manifest generation uses LangChain model identifiers. Use provider prefixes:

```yaml
agent:
  model: anthropic:claude-sonnet-4-6
```

or:

```yaml
agent:
  model: openai:gpt-5.4
```

Do not put raw API keys in `obify.settings.yaml`. Keep secrets in `.env` and
make the mapping explicit with `agent.api_key_env`:

```yaml
agent:
  api_key_env:
    anthropic: ANTHROPIC_API_KEY
    openai: OPENAI_API_KEY
```

If you override manifest stages to use different providers, set each provider
key in `.env`.

`manifest.models` is optional. Missing stage models fall back to `agent.model`.

Settings discovery order:

1. If you pass `--settings`, obify uses that file.
2. If `OBIFY_HOME` is set, obify uses `%OBIFY_HOME%/settings.yaml`.
3. Otherwise, obify walks upward from the current working directory looking for
   `obify.settings.yaml`.
4. If none is found, obify falls back to `~/.config/obify/settings.yaml`.

`.env` lookup:

1. `.env` beside the discovered or passed settings file
2. `.env` in the current working directory

Because `--settings` is a top-level option, put it before the command group:

```powershell
obify --settings "C:\Users\YourName\Desktop\Automation\obify.settings.yaml" manifest generate episode-02 --dry-run
```

Do not put it after `manifest generate`.

When you pass an episode folder name instead of a full path, obify resolves it
under:

```text
<content_root>/channels/*/videos/<episode-name>
```

If exactly one channel has that episode, obify uses it. If multiple channels
match, pass the full episode path.

## Why This Structure Works

This structure keeps responsibilities clear:

- Software changes stay in `obify/`.
- Channel defaults stay in `channel.yaml`.
- Shared channel assets stay in channel-level `assets/`.
- Episode decisions stay in `manifest.yaml`.
- Media files stay in `assets/`.
- Rendered videos stay in `output/`.
- Generated cache stays in `cache/`.
