# Getting Started

Use this page when you want the shortest path from "I have a story or script"
to "I have a finished MP4".

If you are new to obify, read these in order:

1. [What obify does](01-what-obify-does.md)
2. [Install obify](02-installation.md)
3. [Organize your content](03-content-structure.md)
4. [Prepare good assets](04-prepare-assets.md)
5. [Create channel defaults](05-channel-defaults.md)
6. [Script format](12-script-format.md)
7. [Production plan](13-production-plan.md)
8. [Manifest compiler](14-manifest-compiler.md)
9. [Generation readiness](15-generation-readiness.md)
10. [Render readiness](16-render-readiness.md)
11. [QA layer](17-qa-layer.md)
12. [Smoke test](18-smoke-test.md)
13. [Command reference](10-command-reference.md)

## Daily Workflow

For a new workspace, start here:

```powershell
mkdir "C:\Users\YourName\Desktop\Automation"
cd "C:\Users\YourName\Desktop\Automation"
obify init .
obify create channel --name "The Footnoted"
obify create video the-footnoted --title "Episode 01"
```

That creates `obify.settings.yaml`, `content/channels/`, a channel folder, and
an episode folder with the expected `story.md`, `obify.yaml`, `inputs/`,
`assets/`, `output/`, and `cache/` files. `script.md` is created later by
`obify script develop`, or you can write it manually.

Most days, the work looks like this:

```powershell
cd "C:\Users\YourName\Desktop\Automation\obify"
.venv\Scripts\Activate.ps1

obify script validate episode-folder-name
obify plan episode-folder-name
obify manifest compile episode-folder-name --force
obify generate readiness episode-folder-name
obify generate cost episode-folder-name
obify generate all episode-folder-name --max-cost 10
obify render readiness episode-folder-name
obify inspect episode-folder-name
obify validate episode-folder-name
obify build episode-folder-name --force
obify qa episode-folder-name
```

If you start from `story.md`, run this before `script validate`:

```powershell
obify script develop path\to\story.md
```

With `content_root` configured, the same command can take an episode slug:

```powershell
obify script develop episode-04-widow-of-zarephath
```

If story development cannot run the configured agent, the command fails instead of
writing a lower-quality fallback script.

For a discovery-led channel, choose the episode topic before script development:

```powershell
obify discover topics episode-01
obify discover select episode-01 --topic 1
obify research run episode-01
obify script develop episode-01
```

Use `--query` when you want to narrow the scan inside the channel beat:

```powershell
obify discover topics episode-01 --query "rare earth export controls" --limit 5
```

If you already know the episode topic, skip discovery. Put the episode seed in
`story.md`, research direction in `research.md`, making notes in
`production.md`, and raw supplied material in `source-material.md`. Then run
research before script development:

```powershell
obify research run episode-01
obify script develop episode-01
```

Use `script validate`, `plan`, and `manifest compile` to turn `script.md` into
the executable `manifest.yaml`.

Use `generate readiness` and `generate cost` before `generate all` so paid
provider calls are explicit.

Use `render readiness`, `inspect`, and `validate` before `build` so render
failures are caught early.

Use `qa` after rendering to check the finished MP4 and write
`cache/qa/report.json`.

## Recommended Folder Shape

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
              captions/
              thumbnails/
            output/
            cache/
            story.md
            research.md
            production.md
            source-material.md
            obify.yaml
```

The simple rule:

- `obify/` is the software.
- `content/` is your media and episodes.
- `obify.settings.yaml` tells obify where the content lives.
- `channel.yaml` stores shared channel defaults.
- Channel-level `assets/` stores reusable brand, still, motion, video, and music files.
- Each episode starts with `story.md`, `research.md`, `production.md`, and
  `source-material.md`; `script.md` is added by script development or written
  manually, then compiles to `manifest.yaml`.

## What To Read Later

Read [YouTube-ready quality checklist](08-youtube-ready-quality.md) before you
judge whether a video is production-ready.

Read [Troubleshooting](09-troubleshooting.md) when a command fails.

Read [Command reference](10-command-reference.md) when you need the exact
command syntax.
