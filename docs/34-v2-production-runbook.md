# Obify Production Runbook

This is the supported operator path for producing a finished Obify episode.
Obify keeps the creative work, layout planning, upload packaging, rendering,
assembly, review, and human sign-off in one persisted pipeline. FFmpeg is the
supported renderer; scene layouts are native Obify structures rendered into the
final MP4.

## Supported Mode

Obify currently supports one production mode: `ffmpeg`. Layouts are planned as
part of prepare and rendered with the FFmpeg pipeline.

```text
ffmpeg          Native Obify layouts rendered by FFmpeg; safest supported path.
```

## FFmpeg-Only Episode

For normal creator use, start with the simple production command:

```powershell
obify produce <episode>
```

This runs the V2 production pipeline, renders a creator-review draft, writes
`cache/reviews/produce-summary.json`, and stops at review. The creator then
watches the final MP4 and records an approval or revision request.

The summary reports what Obify already tried to repair automatically, including
visual repair attempts, selected repaired visuals, copy repairs, audio mix
status, and any unresolved creator-facing issues.

After the draft renders, use the creator review commands:

```powershell
obify review actions <episode>
obify review approve <episode> --note "Watched final picture and audio."
obify review request-revision <episode> --note "Opening needs more energy."
```

`obify review actions` turns the latest produce summary into simple next steps:
approve, request revision, retry visual repair, remix audio, or rerender. The
older `obify approve` command remains available for advanced/manual gate work,
but creator review should normally use `obify review approve` or
`obify review request-revision`.

For source-led, documentary, history, news, explainer, research, biography, or
other factual channels, creator approval also requires source-grounded research.
Obify may still render a draft without sources so the creator can review pacing,
voice, and visuals, but publish approval blocks until the episode has a
`ResearchDossier` with cited sources and supported claims. Add research through
episode/channel config or the research stage before final approval.

Manual research can be imported before or after a draft:

```powershell
obify research import <episode> <research.yaml>
obify research inspect <episode>
```

The research file should contain `topic`, `sources`, `claims`, optional
`uncertainties`, and optional `visual_opportunities`. Imported dossiers are
stored at `cache/plans/research-dossier.json` and reused by `obify produce`.

For current-source discovery, configure `providers.tavily.api_key` in global
settings, then run:

```powershell
obify research discover <episode> --query "topic or source question"
```

This writes source candidates into the same `ResearchDossier` contract with
`status: needs_synthesis`. Tavily discovery is not final publish-ready research:
it finds candidate sources, snippets, and visual references. A synthesized or
manual dossier with supported claims is still required before final publish
approval. Creative agents still consume only the normalized dossier; they do not
depend directly on Tavily.

Use the lower-level command when you need explicit debug controls:

```powershell
obify run <episode> --production-mode ffmpeg --execute-render --require-rendered-assembly
obify inspect <episode>
obify approve <episode> --decision approve --note "Watched final picture and audio."
```

This produces scene outputs, assembles them into `dist/`, mixes real voiceover,
music, and SFX when available, runs automated review, then records the human
publishing decision in `cache/reviews/human-approval.json`.

For live-provider acceptance and reliability checks, use the isolated
`provider-acceptance` channel and the
[provider acceptance runbook](35-provider-acceptance-runbook.md). Keep those
fixtures separate from production channels.

For recurring audience avatars, documentary subjects, or generated episode
characters, use the [character continuity guide](40-character-continuity.md).
The production acceptance matrix includes a character-continuity proof so
high-lock identities cannot reach generation without ready reference files.

After provider acceptance is green, run one real channel episode through the
[production channel pilot runbook](36-production-channel-pilot-runbook.md)
before bulk production. After the pilot is healthy, use the
[real channel release candidate runbook](39-real-channel-release-candidate-runbook.md)
to prove one publish-profile episode end to end before creator review.

## Layout Rendering

Obify uses built-in layouts such as photo cards, lower thirds, quote cards,
chapter cards, timelines, document cards, and cinematic openers. Layout planning
happens during `obify prepare`, after timing, visuals, copy, sound, and asset
decisions are available.

Use this path for production work:

```powershell
obify plan <episode>
obify prepare <episode>
obify render <episode>
obify review <episode>
```

If a rendered scene looks weak, improve the upstream script, visual direction,
copy, media, or layout selection rather than adding a separate renderer.

## Recovery And Approval

Use persisted state rather than rerunning blindly:

```powershell
obify inspect <episode>
obify resume <episode>
obify resume <episode> --execute-next-stage
```

After automated review passes, watch the final MP4 and record one decision:

```powershell
obify approve <episode> --decision approve
obify approve <episode> --decision approve_with_notes --note "Approved after caption check."
obify approve <episode> --decision revision_requested --note "Replace scene 4 image and rebalance music."
```
