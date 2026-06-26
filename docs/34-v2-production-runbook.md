# Obify Production Runbook

This is the supported operator path for producing a finished Obify episode.
Obify keeps the creative work, template routing, rendering, assembly, review, and
human sign-off in one persisted pipeline. FFmpeg remains the dependable default;
After Effects is optional and uses Nexrender when a scene needs a mapped AE
template.

## Choose A Mode

Use `ffmpeg` for a dependable fully local episode. Use `hybrid` when AE scenes
can add polish but FFmpeg should still complete the rest of the episode. Use
`after_effects` only when every selected scene must be rendered through AE.

```text
ffmpeg          FFmpeg/static templates only; safest default.
hybrid          Prefer AE where suitable, with FFmpeg fallback.
after_effects   Require AE; block clearly if it cannot render.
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

After provider acceptance is green, run one real channel episode through the
[production channel pilot runbook](36-production-channel-pilot-runbook.md)
before bulk production. After the pilot is healthy, use the
[real channel release candidate runbook](39-real-channel-release-candidate-runbook.md)
to prove one publish-profile episode end to end before creator review.

## Add An After Effects Template

Install the vendor project as an Obify template package, inspect its actual
composition and layers, and validate its mapping before asking a scene to use
it:

```powershell
obify ae template install C:\path\to\template-folder --name documentary-lower-thirds
obify ae template preflight documentary-lower-thirds --probe-project
obify ae template inspect documentary-lower-thirds
obify ae template map validate documentary-lower-thirds
obify ae template trust documentary-lower-thirds --confirm-license
```

The final command confirms that you reviewed the vendor licence and package.
Obify intentionally does not make that decision for you. Use `obify templates
install` to add a renderer-neutral library record that makes the template
available to Creative Director routing for a channel or episode.

## Hybrid Or AE Episode

Run hybrid first for a vendor template unless the project has already been
validated as a complete episode system:

```powershell
obify run <episode> --production-mode hybrid --execute-render --execute-nexrender --require-rendered-assembly
obify inspect <episode>
```

`--execute-nexrender` uses the configured local Nexrender CLI and `aerender`.
It requires a mapped and trust-approved template. When the runner, mapping, or
environment is not ready, Obify writes a handoff JSON with the exact cause
instead of reporting a false render success.

Final assembly handles different renderer outputs: compatible streams are
concatenated directly; incompatible dimensions, frame rates, codecs, or audio
layouts are normalized to a 1920x1080, 25fps H.264/AAC final timeline.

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

The deprecated direct `after-effects-automation` renderer is not supported.
All After Effects execution goes through the Nexrender path above.
