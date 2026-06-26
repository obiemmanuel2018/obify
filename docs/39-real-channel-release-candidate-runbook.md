# Real Channel Release Candidate Runbook

Use this after provider acceptance and the production pilot path are green.

This runbook is the stop point for implementation work. When a real episode
passes this path, Obify should move into creator review and output polish, not
another architecture phase.

## Rehearse With A Fixture First

Before using a real channel episode, run the deterministic dry run:

```powershell
obify acceptance release-candidate-dry-run .\scratch\release-candidate-dry-run
```

This creates a `publish-ready` fixture, prints the release-candidate command
path, runs the acceptance matrix against the fixture, and writes:

```text
cache/reviews/production-acceptance-matrix.json
cache/reviews/release-candidate-dry-run.json
```

Use the known failing fixture when validating failure explanations:

```powershell
obify acceptance release-candidate-dry-run .\scratch\release-candidate-dry-run --fixture-name publish-failing
```

## Goal

Prove that one real channel episode can become a publishable release candidate:

- real provider settings load correctly
- real voiceover timing exists
- clip timing follows voiceover alignment
- character references and visual continuity are used where needed
- existing suitable media is reused before generation
- missing assets are generated only when needed
- selected templates are ready
- FFmpeg, hybrid, or AE rendering produces scene outputs
- assembly and audio mix produce a final MP4
- automated review has no blocking findings
- creator review happens before approval
- the release bar passes after approval

## Generate The Command Path

First select the real candidate without running live providers:

```powershell
obify pilot select-candidate C:\Users\Emmanuel Obi\Desktop\Automation\content\channels\the-footnoted\videos\episode-001
```

Use strict mode when the selection is part of a release checklist:

```powershell
obify pilot select-candidate <episode> --target-release-bar publish --production-mode hybrid --strict
```

This checks the episode config, readiness profile, prompt/story, template
strategy, media strategy, and generation settings. If it is selected, stop and
get creator approval before running live providers.

Record that approval separately from final publish approval:

```powershell
obify pilot approve-live <episode> --confirm-spend --note "Creator approved live provider execution for this release candidate."
```

This writes:

```text
cache/reviews/live-provider-approval.json
```

The approval scope is live provider generation and render execution only. It is
not final publish approval.

Use the planner first:

```powershell
obify pilot release-candidate C:\Users\Emmanuel Obi\Desktop\Automation\content\channels\the-footnoted\videos\episode-001
```

For a hybrid candidate:

```powershell
obify pilot release-candidate <episode> --production-mode hybrid --target-release-bar publish
```

For a candidate where direct After Effects must be part of the release proof:

```powershell
obify pilot release-candidate <episode> --production-mode hybrid --target-release-bar publish --use-ae-renderer-shell
```

The planner does not call paid providers or render anything. It prints the exact
commands, stop conditions, and success condition for the selected episode.

## Recommended Episode Settings

The episode or channel should use the same readiness profile it is trying to
prove:

```yaml
readiness:
  profile: publish
```

Use `pilot` only when validating a production pilot. Use `publish` when deciding
whether the result is ready for real channel publishing review.

## Required Command Path

Run the real episode:

```powershell
obify pilot run <episode> --production-mode hybrid --require-media-ready --require-template-ready
```

Inspect the persisted state:

```powershell
obify inspect <episode>
```

Validate the proof video:

```powershell
obify proof video <episode> --min-duration-sec 360 --max-duration-sec 600
```

Stop here for creator review. Watch the final MP4 and check:

- narration is not doubled
- voiceover is clearly louder than music
- music and SFX support the story
- visuals match the exact narration moments
- recurring characters remain recognizable
- template text is readable and professional
- pacing feels publishable
- there are no obvious visual or audio defects

Approve only after creator review passes:

```powershell
obify approve <episode> --decision approve_with_notes --note "Release candidate reviewed and approved."
```

Run the release bar:

```powershell
obify acceptance matrix <episode> --target-release-bar publish
```

If direct After Effects must be proven too:

```powershell
obify acceptance matrix <episode> --target-release-bar publish --use-ae-renderer-shell
```

## Stop Conditions

Stop and fix before continuing when:

- provider generation fails
- required credentials or media are missing
- voiceover alignment is missing
- clip timing does not cover the narration
- visual quality review has unresolved retry or review items
- template readiness is not ready
- audio mix is too quiet, clipped, or doubled
- proof video validation fails
- creator review requests changes
- release bar status is failed

## Success Condition

The release candidate is successful only when:

```text
creator review passed
human approval is recorded
proof video passed
publish release bar passed
```

At that point Obify has proven the real-channel production path for that
episode. The next work should be content polish, channel scaling, or targeted
bug fixes discovered during review.
