# Check, Render, and Review

Use this workflow for every episode.

## 1. Activate obify

```powershell
cd "C:\Users\YourName\Desktop\Automation\obify"
.venv\Scripts\Activate.ps1
```

## 2. Inspect the Episode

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

## 3. Validate the Episode

```powershell
obify validate episode-01-shiphrah-puah
```

Validation loads the manifest and checks the episode more deeply.

A good result looks like:

```text
OK: Episode Title (episode-01-shiphrah-puah) - 10 scenes, 411.51s total
```

## 4. Render the Episode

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

## 5. Run MP4 QA

```powershell
obify qa episode-01-shiphrah-puah
```

QA checks the rendered MP4 for basic technical problems:

- Container information
- Expected duration
- Black-frame sections
- Audio peak level

QA helps catch technical mistakes. It does not replace watching the video.

## 6. Watch the Video Fully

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

## 7. Fix and Render Again

If you change assets or the manifest, render again:

```powershell
obify build episode-01-shiphrah-puah --force
```

Then watch again.
