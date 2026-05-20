# Check, Render, and Review

Use this workflow for every episode after `script.md` is written.

## 1. Activate obify

```powershell
cd "C:\Users\YourName\Desktop\Automation\obify"
.venv\Scripts\Activate.ps1
```

## 2. Validate the Script

```powershell
obify script validate episode-01-shiphrah-puah
```

Fix script errors before planning.

## 3. Plan and Compile the Manifest

```powershell
obify plan episode-01-shiphrah-puah
obify manifest compile episode-01-shiphrah-puah --force
```

Review `cache/planning/plan.json` when you want to see what Obify intends to
generate.

## 4. Generate Assets

```powershell
obify generate readiness episode-01-shiphrah-puah
obify generate cost episode-01-shiphrah-puah
obify generate all episode-01-shiphrah-puah --max-cost 10
```

`generate readiness` checks API keys, provider routing, prompts, and output
folders before paid provider calls.

## 5. Inspect the Episode

```powershell
obify inspect episode-01-shiphrah-puah
```

This is the fastest check. It looks for:

- Missing manifest
- Missing voiceovers
- Missing visuals
- Missing music
- Wrong still or motion file types
- Agent pacing descriptions
- Missing overlays
- Missing output folder

It does not transcribe audio, call an agent, or render video.

## 6. Validate the Episode

```powershell
obify validate episode-01-shiphrah-puah
```

Validation loads the manifest and checks the episode more deeply.

A good result looks like:

```text
OK: Episode Title (episode-01-shiphrah-puah) - 10 scenes, 411.51s total
```

## 7. Check Render Readiness

```powershell
obify render readiness episode-01-shiphrah-puah
```

This checks the assembled render inputs before FFmpeg starts.

## 8. Render the Episode

```powershell
obify build episode-01-shiphrah-puah --force
```

The finished file appears in:

```text
episode-folder/output/
```

For large visual-heavy episodes, obify may render scene chunks first and then
stitch them into the final MP4. This is expected. It keeps FFmpeg memory usage
lower while preserving the configured Ken Burns quality.

## 9. Run MP4 QA

```powershell
obify qa episode-01-shiphrah-puah
```

QA checks the rendered MP4 for basic technical problems:

- Container information
- Expected duration
- Black-frame sections
- Audio peak level
- Near-silent audio
- Output size
- Codec, framerate, resolution, and pixel format

QA helps catch technical mistakes. It does not replace watching the video.

## 10. Watch the Video Fully

Watch the final MP4 from beginning to end.

Look for:

- Does the hook work in the first 5 to 10 seconds?
- Is the narration clear?
- Is the music too loud?
- Do visuals match what is being said?
- Are transitions smooth?
- Are title cards readable?
- Is anything stretched, blurry, or awkwardly cropped?
- Does the ending feel complete?

## 11. Fix and Render Again

If you change assets or the manifest, render again:

```powershell
obify build episode-01-shiphrah-puah --force
```

Then watch again.
