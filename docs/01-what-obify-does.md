# What obify Does

obify is a script-first video production tool.

You can give it:

- `story.md` when you want Obify to develop a production script first
- `script.md` with scene voiceover and creative direction
- `obify.yaml` and `channel.yaml` defaults
- optional existing assets and references
- or a hand-written `manifest.yaml` if you want full manual control

obify produces:

- `cache/planning/plan.json`
- `manifest.yaml`
- generated voiceover, stills, music, sound effects, and motion clips when
  requested
- A finished `.mp4` video file
- `cache/qa/report.json`

## What obify Is Good At

obify is useful when you want to produce many videos with the same standard:

- Same resolution
- Same render settings
- Same folder structure
- Similar motion style
- Similar transitions
- Repeatable quality checks

This is especially useful for channels that publish episodes regularly.

## What obify Does Not Do

obify does not currently:

- Upload the video to YouTube
- Replace human review

Obify can develop a rough `story.md` into `script.md` with the Anthropic development agent,
and it can call providers for source assets. You still need to review the
script, prompts, and final video. It can check technical quality, but it cannot
fully judge taste, story clarity, pacing, or emotional impact.

## The Role of the Manifest

The manifest is the executable episode plan.

It answers questions like:

- What is the video title?
- What should the output file be called?
- Which voiceover belongs to each scene?
- Which image or clip belongs to each scene?
- Should a scene fade, dissolve, or cut in?
- Should a title or caption appear?
- Where should music start and stop?

In the script-first workflow, Obify creates the manifest from `script.md` and
`cache/planning/plan.json`. You can still edit the manifest directly for
advanced control.

## What a Good obify Result Should Look Like

A good obify render should feel intentional:

- Clear voiceover
- Music that supports the narration without covering it
- Images or clips that match the story
- Smooth motion on still images
- Transitions that feel consistent, not random
- Titles and captions that are readable
- No obvious black gaps, stretched images, or broken assets
- A normal YouTube-ready MP4 file

obify helps with the mechanical part. The creative quality still depends on the
script, voice, visuals, music, and review process.
