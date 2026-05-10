# obify Documentation

obify turns prepared voiceovers, images, clips, music, and a simple episode
plan into a finished MP4 video.

This documentation is organized for two audiences:

- Producers who want to prepare and render videos without thinking like a
  software engineer.
- Technical users who need exact file formats, commands, and system behavior.

## Start Here

1. [Getting started](getting-started.md)
2. [What obify does](01-what-obify-does.md)
3. [Install obify](02-installation.md)
4. [Organize your content](03-content-structure.md)
5. [Prepare good assets](04-prepare-assets.md)
6. [Create channel defaults](05-channel-defaults.md)
7. [Write an episode manifest](06-manifest-guide.md)
8. [Check, render, and review](07-check-render-review.md)
9. [YouTube-ready quality checklist](08-youtube-ready-quality.md)
10. [Troubleshooting](09-troubleshooting.md)
11. [Command reference](10-command-reference.md)

## The Big Picture

```text
Script
  -> voiceover files
  -> images, clips, and music
  -> manifest.yaml
  -> obify render
  -> finished MP4
  -> YouTube upload
```

obify is the assembly and rendering step. It does not replace script writing,
voice generation, image generation, or YouTube upload. It makes the final video
assembly repeatable and consistent.

## Recommended Production Flow

1. Write the script and split it into scenes.
2. Generate one voiceover file per scene.
3. Collect stills, motion clips, and music.
4. Put the assets in the episode folder.
5. Write or update `manifest.yaml`.
6. Run `obify inspect`.
7. Run `obify validate`.
8. Run `obify build --force`.
9. Watch the MP4 from start to finish.
10. Run `obify qa`.
11. Fix issues, then render again.
