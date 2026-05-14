# Getting Started

Use this page when you want the shortest path from "I have assets" to "I have
a finished MP4".

If you are new to obify, read these in order:

1. [What obify does](01-what-obify-does.md)
2. [Install obify](02-installation.md)
3. [Organize your content](03-content-structure.md)
4. [Prepare good assets](04-prepare-assets.md)
5. [Create channel defaults](05-channel-defaults.md)
6. [Write an episode manifest](06-manifest-guide.md)
7. [Check, render, and review](07-check-render-review.md)
8. [YouTube-ready quality checklist](08-youtube-ready-quality.md)
9. [Troubleshooting](09-troubleshooting.md)
10. [Command reference](10-command-reference.md)

## Daily Workflow

For a new workspace, start here:

```powershell
mkdir "C:\Users\YourName\Desktop\Automation"
cd "C:\Users\YourName\Desktop\Automation"
obify init .
obify create channel the-footnoted --name "The Footnoted"
obify create video the-footnoted episode-01-shiphrah-puah --title "Episode 01"
```

That creates `obify.settings.yaml`, `content/channels/`, a channel folder, and
an episode folder with the expected `assets/`, `output/`, `cache/`, and
`manifest.yaml` files.

Most days, the work looks like this:

```powershell
cd "C:\Users\YourName\Desktop\Automation\obify"
.venv\Scripts\Activate.ps1

obify inspect episode-folder-name
obify validate episode-folder-name
obify build episode-folder-name --force
obify qa episode-folder-name
```

Use `inspect` first because it is fast. It checks the folder, manifest, and
asset references without transcribing audio or rendering video.

Use `validate` next because it loads the episode properly and confirms timing.

Use `build` when the episode is ready to render.

Use `qa` after rendering to check the finished MP4.

## Recommended Folder Shape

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
          stills/
          motion/
          music/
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

The simple rule:

- `obify/` is the software.
- `content/` is your media and episodes.
- `obify.settings.yaml` tells obify where the content lives.
- `channel.yaml` stores shared channel defaults.
- Channel-level `assets/` stores reusable brand, still, motion, and music files.
- Each episode has its own `manifest.yaml`.

## What To Read Later

Read [YouTube-ready quality checklist](08-youtube-ready-quality.md) before you
judge whether a video is production-ready.

Read [Troubleshooting](09-troubleshooting.md) when a command fails.

Read [Command reference](10-command-reference.md) when you need the exact
command syntax.
