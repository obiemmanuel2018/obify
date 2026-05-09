# Getting Started with obify

A step-by-step guide from "fresh computer" to "your first finished video MP4."

This tutorial is written for **someone who is comfortable following instructions but is not a software developer.** It assumes you have a Windows computer, can run commands in PowerShell, and can edit a plain-text file. If you can do those three things, you can use obify.

---

## Contents

- [What obify does (and doesn't do)](#what-obify-does-and-doesnt-do)
- [Step 1: Install the prerequisites](#step-1-install-the-prerequisites)
  - [Python](#python)
  - [ffmpeg](#ffmpeg)
- [Step 2: Set up obify](#step-2-set-up-obify)
- [Step 3: Plan your first video](#step-3-plan-your-first-video)
- [Step 4: Where to get assets](#step-4-where-to-get-assets)
  - [Voiceover audio](#voiceover-audio-one-mp3-per-scene)
  - [Images](#images-one-pngjpg-per-scene)
  - [Music](#music-optional-one-mp3-for-the-whole-video)
- [Step 5: Create the content folder structure](#step-5-create-the-content-folder-structure)
- [Step 6: Write the manifest](#step-6-write-the-manifest)
- [Step 7: Configure obify (one-time setup)](#step-7-configure-obify-one-time-setup)
- [Step 8: Validate before rendering](#step-8-validate-before-rendering)
- [Step 9: Render](#step-9-render)
- [Step 10: Make changes and re-render](#step-10-make-changes-and-re-render)
- [Step 11: Doing many videos at once](#step-11-doing-many-videos-at-once)
- [Tips and troubleshooting](#tips-and-troubleshooting)
- [After the render: distribution](#after-the-render-distribution)
- [Where to go next](#where-to-go-next)
- [Quick reference](#quick-reference)

---

## What obify does (and doesn't do)

**obify takes pre-produced assets and stitches them into a finished MP4 video.**

You provide:
- One audio file (a voiceover) per scene
- One image (or video clip) per scene
- An optional music track
- A small text file (the *manifest*) that describes the structure

obify produces:
- A finished `.mp4` you can upload to YouTube, post to social, etc.

obify does **NOT**:
- Generate the voiceover audio (you do that with a text-to-speech tool — see [Where to get assets](#where-to-get-assets))
- Generate the images (you do that with Midjourney / DALL·E / stock photos / your camera)
- Upload the MP4 anywhere (you handle distribution after the render)

Picture the full pipeline like this:

```
[ your script ]
      │
      ▼  (you use a TTS tool: ElevenLabs, OpenAI TTS, etc.)
[ voiceover .mp3 files ]   +   [ images / clips / music ]
      │                                  │
      └──────────────┬───────────────────┘
                     ▼
                 [ obify ]   ←── this tutorial
                     │
                     ▼
              [ finished MP4 ]
                     │
                     ▼  (you upload manually or with another tool)
              [ YouTube / TikTok / etc. ]
```

This tutorial covers the middle box — getting obify installed and producing your first MP4.

---

## Step 1: Install the prerequisites

You need three things on your computer **before** you touch obify:

1. **Python 3.10 or newer**
2. **ffmpeg** (the video processing engine obify uses)
3. **A text editor** (Notepad works; VS Code or Notepad++ is nicer)

### Python

1. Go to <https://www.python.org/downloads/> and download Python 3.10 or newer.
2. Run the installer. **On the first screen, check the box that says "Add Python to PATH."** This is important.
3. Click "Install Now."

Verify it worked:

1. Press <kbd>Windows</kbd>, type `PowerShell`, hit Enter. A blue window opens.
2. Type `python --version` and press Enter.
3. You should see something like `Python 3.10.x` or `Python 3.11.x`.

If you get "command not found," restart your computer and try again. If still broken, re-run the Python installer with the PATH checkbox.

### ffmpeg

1. Go to <https://www.gyan.dev/ffmpeg/builds/> (a trusted Windows ffmpeg distributor).
2. Under "release builds," download **ffmpeg-release-essentials.zip**.
3. Extract the zip. Inside is a folder like `ffmpeg-7.x.x-essentials_build`.
4. **Rename that folder to just `ffmpeg`** and move it to `C:\` so the path becomes `C:\ffmpeg`.
5. Add `C:\ffmpeg\bin` to your PATH:
   - Press <kbd>Windows</kbd>, type `environment variables`, click "Edit the system environment variables."
   - Click "Environment Variables..." button.
   - Under "User variables for...", select `Path`, click "Edit..."
   - Click "New" and paste `C:\ffmpeg\bin`
   - Click OK on every dialog.
6. **Close every PowerShell window and open a fresh one.** PATH changes don't apply to already-open shells.

Verify:

```powershell
ffmpeg -version
ffprobe -version
```

Both should print version information. If either says "command not found," double-check the PATH step.

---

## Step 2: Set up obify

### 2a. Get the obify code

If you have the obify project folder already (e.g., at `C:\Users\YourName\Desktop\Automation\obify`), use that. If not, ask whoever set this up for you to share the folder, or clone it from your team's source.

For the rest of this tutorial we'll assume the folder is at:

```
C:\Users\YourName\Desktop\Automation\obify
```

Adjust paths to match your actual location.

### 2b. Open it in PowerShell

```powershell
cd "C:\Users\YourName\Desktop\Automation\obify"
```

(Use quotes around the path because of the space in `Users\YourName`.)

### 2c. Create a virtual environment

A virtual environment is a private, isolated copy of Python just for this project. It prevents obify's dependencies from interfering with anything else.

```powershell
python -m venv .venv
```

This creates a `.venv` folder. Takes ~10 seconds. Only done once.

### 2d. Activate the virtual environment

```powershell
.venv\Scripts\Activate.ps1
```

Your prompt should now show `(.venv)` at the start of the line. **You'll need to do this every time you open a new PowerShell window to use obify.**

> **PowerShell may complain** with a "running scripts is disabled" error. If so, run this once (as Administrator), then close and reopen PowerShell:
>
> ```powershell
> Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
> ```

### 2e. Install obify

```powershell
pip install -e .
```

This downloads dependencies (rich, click, pydantic, etc.) and installs obify itself. Takes ~30 seconds.

### 2f. Verify everything works

```powershell
obify --help
```

You should see a usage screen listing commands: `validate`, `build`, `batch`, `list`, `doctor`.

```powershell
obify doctor
```

This should print:

```
OK ffprobe: C:\ffmpeg\bin\ffprobe.EXE
OK ffmpeg:  C:\ffmpeg\bin\ffmpeg.EXE
```

Both lines green. If either says "FAIL," go back and fix the corresponding install above before continuing.

---

## Step 3: Plan your first video

Before you create folders or write anything, decide on paper:

1. **How many scenes** does this video have? (Each scene is one shot with one voiceover line.)
2. **For each scene, what's the visual?** A still image? A short video clip? Decide for each.
3. **What's the script for each scene?** You'll need to convert each scene's text into a voiceover audio file in Step 4.
4. **Is there background music?** Optional. If yes, you'll need one music file for the whole video.

For your first video, **start small** — 3 scenes is plenty. You can always do longer videos once you have one working.

Example plan for a 3-scene horror short:

| Scene | Visual | Voiceover script |
|---|---|---|
| 1 | Dark mansion exterior at night | "It was 1873 when Charles Whitfield first set foot inside the mansion." |
| 2 | Empty hallway with old portraits | "He had inherited the property from an uncle he'd never met." |
| 3 | Locked door with strange symbols | "The letter said only one thing: never open the door at the end of the hall." |

---

## Step 4: Where to get assets

obify expects you to have the assets ready before rendering. You'll need:

### Voiceover audio (one MP3 per scene)

Use any **text-to-speech (TTS)** tool. Popular options:
- **[ElevenLabs](https://elevenlabs.io)** — paid, very natural-sounding voices.
- **[OpenAI TTS](https://platform.openai.com/docs/guides/text-to-speech)** — paid, good quality, simple API.
- **[Google Cloud TTS](https://cloud.google.com/text-to-speech)** — paid, many voices.
- **Local options** like [Coqui TTS](https://github.com/coqui-ai/TTS) — free, more setup.

For each scene's script, generate an MP3 file. Save them as `scene-01.mp3`, `scene-02.mp3`, `scene-03.mp3`.

### Images (one PNG/JPG per scene)

Options:
- **Midjourney / DALL·E** — AI-generated images. Best for stylized content.
- **Stable Diffusion** (local or via [civitai.com](https://civitai.com)) — free if you have a GPU.
- **Stock photos** from Pexels, Unsplash, Pixabay (free) or Shutterstock (paid).
- **Your own photos** — phone camera works.

Recommended size: **1920×1080** (matches obify's default output). Larger is fine; obify will scale down.

Save them as `scene-01.png`, `scene-02.png`, `scene-03.png`.

### Music (optional, one MP3 for the whole video)

- [YouTube Audio Library](https://www.youtube.com/audiolibrary) (free, royalty-free)
- [Pixabay Music](https://pixabay.com/music/) (free, royalty-free)
- [Epidemic Sound](https://www.epidemicsound.com/) (paid subscription)

Save it as something like `bed.mp3`.

---

## Step 5: Create the content folder structure

Pick a base folder where all your videos will live. Recommended:

```
C:\videos\
```

Then create this structure (you'll make one of these per video):

```
C:\videos\
  channels\
    horror-stories\
      videos\
        2026-05-08-haunted-mansion\
          manifest.yaml             ← we write this in Step 6
          assets\
            voiceover\
              scene-01.mp3          ← from Step 4
              scene-02.mp3
              scene-03.mp3
            stills\
              scene-01.png          ← from Step 4
              scene-02.png
              scene-03.png
            music\
              bed.mp3               ← optional
```

**Why all those folders?** The `channels` and `videos` layers let you organize many videos by topic later. For your first video, just follow the structure above — it'll make scaling up easier.

The video folder name (`2026-05-08-haunted-mansion`) is yours to pick. The convention `YYYY-MM-DD-<short-slug>` is recommended because it sorts chronologically. No spaces, no special characters — use dashes.

Quick PowerShell to create the empty structure:

```powershell
$videoDir = "C:\videos\channels\horror-stories\videos\2026-05-08-haunted-mansion"
New-Item -ItemType Directory -Force -Path `
  "$videoDir\assets\voiceover", `
  "$videoDir\assets\stills", `
  "$videoDir\assets\motion", `
  "$videoDir\assets\music" | Out-Null
```

Then drop your MP3s and PNGs into the right subfolders.

---

## Step 6: Write the manifest

The `manifest.yaml` file tells obify how to assemble your video. Open Notepad (or VS Code) and create a new file at `C:\videos\channels\horror-stories\videos\2026-05-08-haunted-mansion\manifest.yaml` with this content:

```yaml
version: 1
title: Haunted Mansion
slug: 2026-05-08-haunted-mansion

output:
  resolution: 1920x1080
  framerate: 30
  format: mp4
  codec: h264

scenes:
  - id: scene-01
    voiceover: assets/voiceover/scene-01.mp3
    visual:
      type: still
      path: assets/stills/scene-01.png

  - id: scene-02
    voiceover: assets/voiceover/scene-02.mp3
    visual:
      type: still
      path: assets/stills/scene-02.png
      ken_burns: slow_zoom_in
    transition_in: fade

  - id: scene-03
    voiceover: assets/voiceover/scene-03.mp3
    visual:
      type: still
      path: assets/stills/scene-03.png
      ken_burns: pan_right
    transition_in: dissolve

audio:
  music:
    path: assets/music/bed.mp3
    volume_db: -12
    fade_in_sec: 1.0
    fade_out_sec: 2.0
  voiceover_gain_db: 0
```

**What each section means:**

- **`title`** — for your reference; doesn't affect the output.
- **`slug`** — becomes the output filename (the MP4 will be `<slug>.mp4`).
- **`output`** — final video resolution, framerate, codec. The values above are good defaults.
- **`scenes`** — the heart of the manifest. One block per scene.
  - **`id`** — short label for the scene. Must be unique. Convention: `scene-01`, `scene-02`, etc.
  - **`voiceover`** — relative path to the audio file. The scene's duration is automatically set to match the voiceover length.
  - **`visual.type: still`** — the visual is an image. (Use `type: motion` for video clips.)
  - **`visual.path`** — relative path to the image.
  - **`visual.ken_burns`** — optional zoom/pan effect. Options: `slow_zoom_in`, `slow_zoom_out`, `pan_left`, `pan_right`, or omit for no movement.
  - **`transition_in`** — how this scene transitions from the previous one. Options: `cut` (default — instant cut), `fade`, `dissolve`.
- **`audio.music`** — optional. Plays under the voiceover for the whole video.
  - **`volume_db`** — in dB. Negative values are quieter. `-12` is a typical "background music" level.
  - **`fade_in_sec` / `fade_out_sec`** — fade duration in seconds.
- **`audio.voiceover_gain_db`** — boost or cut the voiceover. Usually `0`.

> **YAML is picky about formatting:**
> - Indentation must use spaces (not tabs)
> - Two-space indents
> - Items in a list start with `- `
> - If unsure, copy the example above exactly.

### Going further: multiple cuts within a scene, or multiple music cues

The manifest above gives each scene one image for the duration of its voiceover. If you want **multiple visual cuts** under a single voiceover (good for longer narration sections), use the plural `visuals:` form:

```yaml
scenes:
  - id: scene-03
    voiceover: assets/voiceover/scene-03.mp3
    visuals:
      - type: still
        path: assets/stills/03a-landscape.png
        duration_sec: 5
        ken_burns: pan_right
      - type: still
        path: assets/stills/03b-people.png
        duration_sec: 4
      - type: still
        path: assets/stills/03c-detail.png
        # no duration_sec → fills remainder of the VO
```

Clips without an explicit `duration_sec` split the remaining time equally.

For **multiple music cues** at different timecodes (intro music + climax cue + outro music, for example), use the plural list form for `music`:

```yaml
audio:
  voiceover_gain_db: 0
  music:
    - path: assets/music/intro.mp3
      start_sec: 0
      duration_sec: 15
      volume_db: -10
      fade_in_sec: 1
      fade_out_sec: 2
    - path: assets/music/climax.mp3
      start_sec: 180
      duration_sec: 30
      volume_db: -8
      fade_in_sec: 2
      fade_out_sec: 3
```

`start_sec` is when the cue begins in the global video timeline. Cues can overlap or sit gap-apart.

### Even better: line up cuts to spoken words (cue alignment)

If you want a cut to land *exactly* when the narrator says a specific word
(documentary-style precision), use the `cue` field instead of `duration_sec`:

```yaml
- id: section-04-the-order
  voiceover: assets/voiceover/04-the-order.mp3
  visuals:
    - path: assets/motion/shot-15.mp4
      type: motion
      cue: "their names are Shiphrah"     # appears at this word
    - path: assets/stills/shot-16.png
      type: still
      cue: "Pharaoh tells them"           # appears at this word
    - path: assets/motion/shot-19.mp4
      type: motion
      cue: "first recorded order"         # appears at this word
```

obify will transcribe the voiceover with [Whisper](https://github.com/openai/whisper)
(automatic on first build, then cached) and find each cue phrase in the
transcription. The clip's start time becomes that word's timestamp.

You can mix `cue` and `duration_sec` clips in the same scene — one or the
other per clip, never both. Implicit clips (neither set) split the gap
between two cues evenly.

Whisper sometimes mishears proper nouns ("Shiphrah" might come back as
"shifra"). obify uses fuzzy matching so reasonable approximations still
align. If a cue can't be found at all, validation fails with a clear error
naming the scene and missing cue.

---

## Step 7: Configure obify (one-time setup)

Tell obify where your videos live so you can refer to them by short name instead of full paths.

Create a settings file at `~/.config/obify/settings.yaml` (which is `C:\Users\YourName\.config\obify\settings.yaml`):

```powershell
$settingsDir = "$HOME\.config\obify"
New-Item -ItemType Directory -Force -Path $settingsDir | Out-Null

@'
content_root: C:/videos
renderer:
  default: ffmpeg
'@ | Set-Content -Path "$settingsDir\settings.yaml" -Encoding utf8
```

Now obify will look for videos under `C:\videos\channels\<channel>\videos\<video>`.

### Or skip the file: pass `--content-root` per command

If you don't want to write a settings file yet, you can point obify at your content tree from the command line. Two important rules:

1. `--content-root` (and `--settings`) are **top-level options** — they must come *before* the subcommand name (`build`, `validate`, `batch`, etc.).
2. The directory you pass should contain `channels/...` inside it.

```powershell
# ✓ correct — top-level flag before subcommand:
obify --content-root C:/videos build my-video

# ✗ wrong — produces "Error: No such option: --content-root":
obify build my-video --content-root C:/videos
```

The settings file approach (above) is recommended once you're past trying things out — you only set it up once and stop having to type the path.

---

## Step 8: Validate before rendering

This catches errors (missing files, malformed manifest) **before** spending time on a render:

```powershell
obify validate 2026-05-08-haunted-mansion
```

If everything is right, you'll see:

```
OK: Haunted Mansion (2026-05-08-haunted-mansion) — 3 scenes, 14.32s total
```

If something's wrong, you'll see an error pointing at the issue. Common ones:

| Error | What it means | Fix |
|---|---|---|
| "no manifest.yaml at..." | The folder doesn't exist or has no manifest | Check the folder name, check the file is saved |
| "voiceover file not found" | A path in your manifest doesn't match a real file | Check filenames/paths exactly — capitalization matters |
| "yaml parse error" | manifest.yaml has a syntax issue | Tabs vs spaces, missing colons, broken indentation |
| "video name is ambiguous" | Same folder name exists in multiple channels | Either rename one, or pass the full path |

Fix any issues, run `validate` again until green.

---

## Step 9: Render

```powershell
obify build 2026-05-08-haunted-mansion
```

You'll see a live progress bar:

```
Rendering 2026-05-08-haunted-mansion
  ████████████░░░░░░░░░░░  62% • 0:00:08 / 0:00:13
```

When it finishes:

```
rendered: C:\videos\channels\horror-stories\videos\2026-05-08-haunted-mansion\output\2026-05-08-haunted-mansion.mp4
```

Open that path in File Explorer and double-click the MP4 to play it. **That's your finished video.**

---

## Step 10: Make changes and re-render

Want to tweak something? Edit the manifest (or replace an asset file), then run `build` again.

By default, obify is smart: if nothing has changed, it'll skip re-rendering:

```
skipped (already done): 2026-05-08-haunted-mansion
```

To force a re-render anyway:

```powershell
obify build 2026-05-08-haunted-mansion --force
```

If you change a manifest field or replace an asset, obify automatically detects this and re-renders without needing `--force`.

---

## Step 11: Doing many videos at once

Once you have several videos in a channel:

```
C:\videos\channels\horror-stories\videos\
  2026-05-08-haunted-mansion\
  2026-05-09-the-attic\
  2026-05-10-cellar-door\
  ...
```

Render them all in one go:

```powershell
obify batch horror-stories
```

You'll see batch progress + per-video progress, and a final summary:

```
[obify] batch done: 3 rendered, 0 skipped, 0 failed
```

To see what state each video is in (rendered, never run, errored):

```powershell
obify list horror-stories
```

---

## Tips and troubleshooting

### "ffmpeg not found on PATH"
Run `obify doctor`. If ffmpeg is missing, redo the ffmpeg install (Step 1). Make sure you closed and reopened PowerShell after editing PATH.

### Voiceover sounds rushed
Generate it again at a slower speaking rate in your TTS tool. obify uses the voiceover's natural duration as the scene duration — it doesn't speed up or slow down audio.

### Image looks stretched
Make sure your image's aspect ratio matches your output (`1920x1080` is 16:9). If your image is a different shape, obify scales it to fit and adds black bars. Crop or resize the image first for best results.

### Music is too loud / drowns out the voiceover
Lower `volume_db` in the manifest. Try `-18` or `-20` for very quiet background music.

### Render is slow
Most time is spent encoding the final MP4. ~5 seconds of output video takes ~1 second to render. A 5-minute video takes about 1 minute. Bigger images (4K source) make it slower.

### "validation failed" but I can't tell what's wrong
The error message includes a line/path. Open the manifest in a YAML-aware editor (VS Code with the YAML extension) — it'll highlight syntax errors visually.

### I want to test without burning render time
Use `--renderer fake` to dry-run. It writes a tiny placeholder file instead of a real MP4 — useful for verifying your folder structure and manifest are correct:

```powershell
obify build 2026-05-08-haunted-mansion --renderer fake
```

---

## After the render: distribution

obify produces an MP4. From there:

- **YouTube:** upload manually via [studio.youtube.com](https://studio.youtube.com) or use the [YouTube Data API](https://developers.google.com/youtube/v3) for automation.
- **TikTok / Instagram Reels / Shorts:** these prefer 9:16 vertical. To target them, set `resolution: 1080x1920` in your manifest's `output` block.
- **Local archive:** the MP4 is just a normal video file. Drag it anywhere.

This part is outside obify's scope. The MP4 is yours to do with as you please.

---

## Where to go next

- **The full manifest reference:** see `docs/superpowers/specs/2026-05-08-obify-design.md` for every available field.
- **Reproducing the test fixture as a working example:** look at `tests/fixtures/tiny-video/` — a known-good 2-scene setup.
- **Writing custom renderers:** see `src/obify/renderers/base.py` for the `Renderer` protocol if you want to add (say) a TikTok-formatted output mode.

---

## Quick reference

```powershell
# Activate the venv (do this once per new PowerShell window)
cd "C:\Users\YourName\Desktop\Automation\obify"
.venv\Scripts\Activate.ps1

# Daily commands
obify doctor                                  # check setup is healthy
obify validate <video-name>                   # check a manifest
obify build <video-name>                      # render one video
obify build <video-name> --force              # re-render even if done
obify batch <channel-name>                    # render whole channel
obify list <channel-path>                     # see status of channel

# Top-level flags go BEFORE the subcommand:
obify --content-root C:/videos build my-video       # ✓
obify --settings C:/path/to/settings.yaml build my-video   # ✓
# obify build my-video --content-root C:/videos     # ✗ "No such option"
```

That's the full pipeline. Good luck.
