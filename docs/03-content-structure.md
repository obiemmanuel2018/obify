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
```

When you run obify from inside `Automation/obify`, it will find this settings
file automatically.

## Why This Structure Works

This structure keeps responsibilities clear:

- Software changes stay in `obify/`.
- Channel defaults stay in `channel.yaml`.
- Episode decisions stay in `manifest.yaml`.
- Media files stay in `assets/`.
- Rendered videos stay in `output/`.
- Generated cache stays in `cache/`.
