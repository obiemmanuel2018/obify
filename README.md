# Obify

Obify helps you turn an idea into a finished YouTube-style video.

## Codex Desktop plugin (in development)

Obify is adding a local-first Codex Desktop plugin. Its supported creator flow stays the same:
Obify owns project state, quality gates, cost controls, rendering, and review; Codex provides the
guided production interface. The plugin can prepare the exact image request used by Fal for Codex
native image generation and safely import the result into Obify's canonical asset cache.

This is not yet a public release. See [roadmap.md](roadmap.md) for platform support, privacy,
native-image handoff, signed-installer, and release gates.

You give Obify the idea. Obify plans the story, writes the script, prepares upload copy and thumbnail prompts, creates voiceover timing, locks recurring character identities, generates or reuses still visuals, renders the video, and prepares it for creator review. Motion, enhanced sound, and caption burn-in are optional.

The normal user flow is:

```text
idea -> plan -> prepare -> render -> review
```
The V2 graph has 11 durable milestones:

```text
plan_foundation -> story -> plan_validation
-> voiceover -> timing -> visual
-> characters -> assets -> render -> finalize -> review
```

Internal steps are persisted for recovery without crowding the creator-facing flow.

Inside `visual`, Obify first creates an episode visual bible and scene storyboard, then writes one
visual request per timed shot. The storyboard gives each shot a story function, evidence class,
continuity anchors, transition, and required visual change so documentary and narrative sequences
play as a progression rather than unrelated B-roll. Inside `characters`, it creates one profile and
reusable reference image per visible named character, then attaches those references to
character-bearing shots before generation.

The signed private-beta installer is being prepared for creators who should not need Python, Git,
terminal commands, or manual FFmpeg setup. Until its clean-machine acceptance gates pass,
`setup.ps1` below remains the developer/source-install route.

## Install Obify

Open PowerShell in the Obify folder and run:

```powershell
.\setup.ps1
```

If PowerShell says scripts are blocked, run this once from the Obify folder:

```powershell
powershell -ExecutionPolicy Bypass -File .\setup.ps1
```

If you want your channel files on another drive, tell setup where to put them:

```powershell
.\setup.ps1 -ContentRoot "D:\content"
```

That command does the boring setup work:

- checks that Python is installed
- creates Obify's private app environment
- installs Obify
- creates your private settings file
- checks FFmpeg
- shows the first command to run next

Your private settings file is created here:

```text
C:\Users\<you>\.config\obify\settings.yaml
```

That file is where your API keys go. It is not saved into git.

Setup installs the direct OpenAI and Anthropic model clients. For a manual editable
install, use:

```powershell
python -m pip install -e ".[models]"
```

## Use Obify

After setup, list the available CLI commands:

```powershell
.\obify.ps1 --help
```

When `obify` is installed on your PATH, you can also run:

```powershell
obify --help
```

The sections below show the normal channel and video workflow.

## Add Your Keys

Signed-runtime creators add provider keys through the local OS-vault flow; Obify never writes them
to project files, diagnostics, or the runtime settings YAML. The YAML instructions below apply only
to legacy source installs while their credentials are migrated.

After setup, open:

```text
C:\Users\<you>\.config\obify\settings.yaml
```

Paste your keys where the value is `null`.

For example:

```yaml
providers:
  openai:
    api_key: null
  fal:
    api_key: null
  elevenlabs:
    api_key: null
  tavily:
    api_key: null
```

Change only the `null` values. Keep the rest of the file structure.

## Discover And Create A Channel

For a guided, evidence-informed channel recommendation:

```powershell
.\obify.ps1 new-channel
```

Obify asks what you want to create and who it should serve, checks public YouTube
evidence, ranks up to eight channel directions, and shows three at a time. Type `more`
to continue or select several with commas. Matching fresh discoveries are reused unless
you pass `--refresh`.

To create a blank channel directly instead:

```powershell
.\obify.ps1 init channel hidden-cost
```

A channel is a folder for one YouTube channel or one content brand. Obify creates it with a `README.md` that explains the normal channel workflow.

## Create A Video

Inside a channel, a video is called an episode.

Example:

```powershell
.\obify.ps1 init episode hidden-cost why-you-cant-stop-checking-your-phone
```

Obify will create a video folder with:

- `input.md`
- `obify.yaml`
- `README.md`
- asset folders

Episodes may remain directly under `videos/` or be organized in nested category folders,
for example `videos/football/01-player-story/`. Pass the nested episode path to production
commands; channel settings and character references are inherited from the same channel.

Put your idea, notes, story, research, or long prompt into:

```text
input.md
```

If your idea is one sentence, that is fine.

If your idea is many pages, that is also fine.

## Make The Video

Run the four main commands in this order:

```powershell
.\obify.ps1 plan "D:\content\channels\hidden-cost\videos\why-you-cant-stop-checking-your-phone"
.\obify.ps1 prepare "D:\content\channels\hidden-cost\videos\why-you-cant-stop-checking-your-phone"
.\obify.ps1 render "D:\content\channels\hidden-cost\videos\why-you-cant-stop-checking-your-phone"
.\obify.ps1 review "D:\content\channels\hidden-cost\videos\why-you-cant-stop-checking-your-phone"
```

Use the path that Obify prints when it creates your episode. It may be different from the example above.

What each command means:

```text
plan     Obify thinks through the idea, writes the script plan, and prepares upload copy plus thumbnail prompts.
prepare  Obify creates voice timing, a complete shot plan, canonical identity/location/prop anchors, still visuals, thumbnail candidates, and assets.
render   Obify builds the video file.
review   Obify checks what was made and tells you what to inspect.
```

To regenerate only packaging without rendering the video, use `package`:

```powershell
.\obify.ps1 package "D:\content\channels\discomentary\videos\football\01-messi-napkin"
```

Packaging reads the final title and one thumbnail prompt directly from `obify.yaml`.
It makes one publisher call for description and upload metadata, then generates one
creator-locked thumbnail. Use `--force` for a complete rebuild, `--copy-only` to
refresh metadata without an image, or `--thumbnails-only` to regenerate the one image.

New channels use a modest narration speed increase before Obify calculates scene,
motion, and caption timing:

~~~yaml
voiceover:
  speed_multiplier: 1.08
~~~

Values above 1.0 make only the spoken voice faster while preserving pitch and
configured pauses. They do not accelerate the completed video, music, transitions,
or effects. Existing channels without this field retain 1.0. An episode can
override its channel by putting the same field in obify.yaml; supported values
are 0.90 through 1.15.

During planning, Obify resolves the channel identity, episode input, selected
strategy, accepted lessons, and role overrides into one inspectable agent creative
brief. It writes that brief to `cache/plans/agent-creative-brief.json`. The brief
leads tone, angle, pacing, visual identity, and packaging, while safety, evidence,
schemas, and each role's ownership boundary remain fixed. `obify inspect` shows the
brief sources, role fingerprints, repair attempts, and unresolved alignment misses.

New channels enable Producer, Story Editor, and Retention Director as part of the
planning team. Existing channel YAML is not changed automatically.

The final video is usually written under:

```text
videos/[category/]<your-video>/dist/final.audio.mp4
```

Upload-ready copy and thumbnail files are split like this:

```text
cache/plans/publish-package.json      structured creator-locked title, metadata, and thumbnail prompt
cache/assets/image/thumbnail-01.png   generated creator-locked thumbnail
dist/upload/publish.md                copy-and-paste upload notes
dist/upload/upload-handoff.json       machine-readable upload handoff
dist/upload/thumbnail.png             selected thumbnail copied from the cache
dist/upload/packaging-report.json        creator-locked package status and review reminder
```


Packaging is YAML-locked: `title`, `publish.thumbnail.prompt`, and
`publish.thumbnail.overlay_text` are required. The image model renders the exact
overlay text; Obify does not write text onto the image. Optional
`publish.thumbnail.reference_images` is optional (`null` when no creator-supplied
reference is needed). When provided, it contains one or more project-relative local
image paths, such as `assets/thumbnails/references/subject.jpg`, and those images are
validated and attached to the thumbnail image request.
Packaging does not rewrite the title, generate variants, trigger another paid
generation, or publish anything.

Packaging cache fingerprints invalidate metadata when the title or publisher settings
change, and invalidate the thumbnail when its YAML prompt, overlay, references, image
settings, or provider changes.

## Optional Motion Setup

Obify can optionally add local cinematic motion to still images with DepthFlow. New channels start with `motion.enabled: false`; enable it only when the video needs camera movement.

DepthFlow uses the version 2 safety-bounded preset library. The Motion Director chooses either
an intentional still hold or a validated preset, intensity, and direction for each image. Still
decisions do not generate a video asset. If a rendered motion clip fails deterministic duration,
resolution, motion-change, or jump checks, Obify records the finding and renders that clip from
its original still instead. The production presets are `subject_focus_push`,
`horizontal_parallax`, `slow_reveal_push`, `ambient_depth_drift`, `pressure_drift_push`,
`micro_push_in`, `micro_pull_out`, and `soft_depth_float`.

To install the motion tools:

```powershell
.\setup.ps1 -Motion
```

To try GPU motion support:

```powershell
.\setup.ps1 -Motion -Gpu
```

GPU setup downloads a very large PyTorch package. It can take a long time. If it fails because the download is slow, run the same command again later.

## Updating Obify

When the code changes, run:

```powershell
.\setup.ps1
```

It will reuse the existing environment and update the install.

## What Goes Into Git

Git should contain:

- Obify source code
- setup scripts
- example settings
- documentation

Git should not contain:

- `.venv`
- `.da3-venv`
- API keys
- private settings
- downloaded/generated videos
- user channel content

## If Something Breaks

Run setup again:

```powershell
.\setup.ps1
```

If motion is the problem:

```powershell
.\setup.ps1 -Motion
```

If GPU motion is the problem:

```powershell
.\setup.ps1 -Motion -Gpu
```

If a provider key is the problem, open:

```text
C:\Users\<you>\.config\obify\settings.yaml
```

and check the key value.

## Developer Notes

For normal users, use `setup.ps1`.

For development:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
python -m pytest
```
