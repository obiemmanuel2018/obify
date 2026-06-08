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
        inputs/
          brand/
          references/
          existing-assets/
        assets/
          brand/
          stills/
          motion/
          video/
          music/
          sfx/
        videos/
          episode-01-shiphrah-puah/
            story.md
            research.md
            production.md
            source-material.md
            script.md
            obify.yaml
            manifest.yaml
            inputs/
              references/
              brand/
              existing-assets/
            assets/
              voiceover/
              stills/
              motion/
              video/
              music/
              sfx/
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

`inputs/`

Optional planning input folders. These are not generated production assets.
Use them to give Obify reusable context:

- `inputs/brand/`: logos, style notes, fonts, title-card references, and other
  channel identity files.
- `inputs/references/`: research notes, inspiration images, source links, or
  creative references that should guide planning.
- `inputs/existing-assets/`: user-supplied media that may be selected or copied
  into an episode plan.

`assets/`

Optional shared channel assets for all episodes. Keep the same media folders
you use inside a video:

```text
assets/
  brand/
  stills/
  motion/
  video/
  music/
  sfx/
```

Episode manifests can reference these with paths like
`../../assets/stills/ident-card.png` from inside
`videos/<episode>/manifest.yaml`. Use `inputs/` for notes and references that
should guide planning.

Use `assets/brand/` for reusable brand media and templates. Timeline-ready
images should live in `assets/stills/`; still-to-motion outputs should live in
`assets/motion/`; imported source footage should live in `assets/video/`.

`videos/`

Every episode gets its own folder inside `videos/`.

`script.md`

The script-first input for a video. This is the user-facing writing file:
voiceover text, scene headings, and optional creative notes. Planning commands
compile this into a production plan and then into `manifest.yaml`.

`story.md`

Optional rough-story input. Run `obify script develop story.md` to create or
replace the episode `script.md` before planning. Keep this file focused on the
clean episode seed: what the episode is about.

`research.md`

Research-only input. Put discovery selections, research questions, source URLs,
uncertainty, and verification tasks here. `obify discover select` writes the
selected topic into this file.

`production.md`

Development-agent direction. Put tone, pacing, visual treatment, narration,
sound, presentation, and avoidance notes here.

`source-material.md`

Raw user-supplied material. Paste links, excerpts, transcripts, documents,
claims, notes, or approved references here. Research and production agents can
use it as supplied context.

`obify.yaml`

Optional episode-level config. Use this for video-specific defaults and
overrides without editing `channel.yaml`. Video values override channel values
when Obify builds a planning context.

`manifest.yaml`

The execution contract. It tells obify which assets to use or generate and how
to assemble them. In the script-first workflow, Obify will generate this from
`script.md`, `obify.yaml`, and channel defaults. Advanced users can still edit
or provide a manifest directly.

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
  default: hybrid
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

When you run obify from inside `Automation/obify`, it will find this settings
file automatically.

Put API keys in `.env` beside `obify.settings.yaml`:

```env
ELEVENLABS_API_KEY=...
FAL_KEY=...
```

Obify loads `.env` without overriding environment variables that are already
set in your shell.

Do not put raw API keys in `obify.settings.yaml`. Generated source assets read
provider keys from `.env`. ElevenLabs is used
for generated voiceover, music, and sound effect jobs, and fal.ai is used for
generated stills and motion when manifests or channel defaults select those
providers.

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
obify --settings "C:\Users\YourName\Desktop\Automation\obify.settings.yaml" plan episode-02
```

Do not put it after the subcommand.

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
- Planning context stays in channel-level or episode-level `inputs/`.
- Shared channel assets stay in channel-level `assets/`.
- Human writing starts in `script.md`.
- Episode overrides stay in `obify.yaml`.
- Execution decisions stay in `manifest.yaml`.
- Media files stay in `assets/`.
- Rendered videos stay in `output/`.
- Generated cache stays in `cache/`.
