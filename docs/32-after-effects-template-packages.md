# After Effects Template Packages

For the end-to-end operator workflow, render-mode guidance, troubleshooting,
and downloaded-template setup checklist, start with
`docs/32-after-effects.md`. This file is the lower-level package and command
reference.

An Obify After Effects template package is a local folder that contains a
downloaded `.aep` or `.aet` file plus an Obify manifest named
`template.obify.yaml`.

Recommended structure:

```text
templates/cinematic-documentary/
  template.obify.yaml
  project.aep
  preview.png
  README.md
  fonts/
  assets/
```

Minimal manifest:

```yaml
version: 1
id: cinematic-documentary
name: Cinematic Documentary
ae_project: project.aep
entry_comp: Main Render
render_mode: after_effects
preview: preview.png
docs:
  - README.md
fonts_dir: fonts
assets_dir: assets
slots:
  - id: title
    kind: text
    layer: Title
    required: true
    max_chars: 42
  - id: hero-image
    kind: image
    layer: Hero Placeholder
    required: true
style_profile:
  visual_style: cinematic documentary
  typography: condensed editorial titles
  palette:
    - "#111111"
    - "#f2efe8"
  motion_pace: moderate
trust:
  reviewed: false
  source: envato
  notes: User supplied locally.
  license_confirmed: false
  user_supplied: true
```

Template resolution uses nearest-wins precedence:

```text
episode/templates
channel/templates
content_root/templates
after_effects.templates_dir
```

Phase 2 only validates the package format and discovers installed templates.
Rendering, AE project inspection, automatic mapping, and `aerender` execution
are later phases.

## Lifecycle Commands

```powershell
obify ae template list
obify ae template show cinematic-documentary
obify ae template validate cinematic-documentary
obify ae template validate C:\path\to\template-folder
obify ae template inspect cinematic-documentary --dry-run
obify ae template map validate cinematic-documentary
obify ae template compatibility cinematic-documentary
obify ae template security cinematic-documentary
obify ae template smoke cinematic-documentary
obify ae template smoke cinematic-documentary --execute
obify ae export episode-01 --template cinematic-documentary --summary
obify ae template install C:\path\to\template-folder --name cinematic-documentary
```

Use `--project <episode>` with `list`, `show`, or `validate` when you want
episode-level and channel-level template folders to participate in resolution.
Use `--force` with `install` only when replacing an existing local copy.

## Inspection

`obify ae template inspect <template>` writes:

```text
cache/inspection.json
cache/layer-index.json
```

Use `--dry-run` to validate the package and write package-derived cache files
without opening After Effects. A real inspection requires `after_effects.app_exe`
or an `AfterFX.exe`/`AfterFX` executable on PATH. If AE cannot be found, Obify
prints a diagnostic instead of silently falling back.

## Manual Mapping

Manual mapping lives in `template.mapping.yaml` inside the template package.
It connects Obify slot IDs to concrete AE comps and layers discovered by
inspection.

```yaml
version: 1
template_id: cinematic-documentary
render_comp: Main Render
render_modes:
  - after_effects
duration_behavior: fit_scene
min_duration_sec: 5
slots:
  - slot_id: title
    kind: text
    comp: Main Render
    layer: Title
    required: true
    duration_behavior: fixed
    min_duration_sec: 2
  - slot_id: hero-image
    kind: image
    layer_path: Main Render/Hero Placeholder
    required: true
    safe_area:
      left: 0.08
      top: 0.1
      right: 0.92
      bottom: 0.9
```

Run `obify ae template map validate <template>` after a real inspection. Dry-run
inspection is useful for package validation, but mapping validation needs actual
composition and layer data.

## Assisted Mapping

After a real inspection, Obify can propose a mapping:

```powershell
obify ae template map suggest cinematic-doc --purpose "full episode documentary title system"
```

This writes:

```text
cache/template/map-proposal.json
```

The proposal includes:

```text
proposed template.mapping.yaml data
slot confidence scores
unresolved questions
compatibility classification
smoke-test recommendation
```

Apply a reviewed proposal:

```powershell
obify ae template map apply cinematic-doc --proposal path/to/map-proposal.json
```

Safety rules:

```text
low-confidence slots:
  require --approve-low-confidence

existing template.mapping.yaml:
  never overwritten unless --force is passed

applied proposal:
  must pass deterministic mapping validation before it is accepted
```

## Compatibility

`obify ae template compatibility <template>` classifies the template and writes:

```text
cache/compatibility-report.md
```

Compatibility classes:

```text
A: Full episode template
B: Scene or slideshow template
C: Title, lower-third, or overlay pack
D: Intro, outro, or logo pack
E: Unsupported or manual setup required
```

The report recommends one of:

```text
after_effects
hybrid
overlay
intro_outro_only
unsupported
```

It also includes confidence, blocking issues, and warnings such as missing audio
support, missing media placeholders, fixed duration behavior, missing footage,
or resolution mismatch.

## Security And Licensing Audit

`obify ae template security <template>` audits the package trust block and
template folder for operator risks. It writes:

```text
cache/security-report.json
```

The report warns when the template has not been reviewed, the source is missing,
license confirmation is missing, the package is marked as not user-supplied,
script-like files are present, or inspection found expression layers.

Use `--strict` to make warnings fail the command. The audit does not execute
external scripts and should not be treated as a complete malware scan.

## Template Review

After directing, generating, and rendering an AE-backed episode, run:

```powershell
obify ae review path/to/episode
```

This writes:

```text
cache/ae/review.json
cache/ae/review-frames/
```

The review checks:

```text
direction artifacts are complete
title and lower-third copy fit template character limits
caption density stays readable
palette is sufficient for text contrast review
visual slots carry safe-area metadata
visual prompts reserve negative space for title layers
script-critical subject, setting, and mood are preserved
generated visuals are guarded against readable text, logos, and watermarks
title/lower-third copy does not appear to add unsupported claims
```

If `cache/qa/report.json` already exists, the AE review is merged into it under
`after_effects` and a template-review check is appended to the normal QA checks.

Use `--no-frames` when you want to validate the template artifacts before a
final MP4 exists:

```powershell
obify ae review path/to/episode --no-frames
```

The current review is deterministic. Frame-based readability, subject occlusion,
and brand-fit judgments are reported as manual-review warnings until a later
vision-model QA pass is added.

## Render Supervision

AE renders write:

```text
cache/ae/render-report.json
```

When a render or AE pass fails, the report includes both the raw error string
and structured diagnosis fields:

```json
{
  "errors": ["missing footage: assets/stills/scene-01.png"],
  "failures": [
    {
      "code": "missing_footage",
      "repair_actions": ["relink_footage", "regenerate_media", "manual_template_fix"]
    }
  ],
  "repair_attempts": [
    {
      "action": "relink_footage",
      "status": "recommended"
    }
  ]
}
```

Detected failure codes include:

```text
missing_fonts
missing_footage
expression_error
plugin_missing
comp_not_found
render_output_not_written
ae_process_did_not_start
scripting_disabled
unsupported_template_feature
unknown
```

For hybrid and overlay renders, configured FFmpeg/base fallback is recorded as
an applied repair when the AE pass fails but the final render can safely
continue. If fallback is not allowed, the repair attempt is recorded as skipped
and the render fails.

Other actions such as font substitution, footage relinking, media regeneration,
text shortening, and template mutation are currently recommendations. They are
stored so future repair agents can act on the same report format.

## Known-Good Adapters

Obify includes adapter metadata for tested template families. These adapters do
not include `.aep`, `.aet`, fonts, previews, paid media, or other template
assets. They describe the slot expectations, render-mode expectations, style
profile, smoke policy, and compatibility snapshot for a template family.

List adapters:

```powershell
obify ae adapter list
```

Show an adapter:

```powershell
obify ae adapter show cinematic-documentary
```

Export adapter metadata into a local library folder:

```powershell
obify ae adapter export cinematic-documentary content/templates/adapters/cinematic-documentary
```

This writes:

```text
adapter.obify.yaml
compatibility.snapshot.json
```

Check an installed template against an adapter:

```powershell
obify ae adapter check cinematic-documentary cinematic-doc
```

Built-in adapter families:

```text
cinematic-documentary
news-explainer
kinetic-shorts
lower-third-pack
intro-outro-pack
```

Suggested local library structure:

```text
content/templates/
  adapters/
    cinematic-documentary/
      adapter.obify.yaml
      compatibility.snapshot.json
  vendor/
    cinematic-doc/
      template.obify.yaml
      template.mapping.yaml
      project.aep
      fonts/
      assets/
```

The `adapters/` folder is safe to share because it contains Obify metadata only.
The `vendor/` folder is user-owned and must contain only templates the user is
licensed to use.

## Channel Defaults And Batch Checks

A channel can select its default AE renderer/template in `channel.yaml`:

```yaml
render:
  renderer: after_effects
  template: cinematic-doc
  mode: hybrid
  adapter: cinematic-documentary
```

Episode-level `obify.yaml` or `config.yaml` still wins:

```yaml
render:
  template: episode-specific-template
  mode: overlay
```

Before rendering a full channel queue, run:

```powershell
obify ae batch-check path/to/channel
```

This writes:

```text
cache/ae/batch-compatibility.json
```

The report includes one item per episode:

```text
effective template ID
effective render mode
adapter ID
compatibility class
adapter/template issues
smoke status
```

Smoke status is cached once per template ID in the report, so a channel with
many episodes using the same AE template does not need to recompute the same
template smoke metadata for every episode.

Production status also carries AE render metadata from `cache/ae/render-report.json`:

```text
template ID
render mode
adapter ID and version
smoke status
AE render passes
failures and repair attempts
```

## Config Export

`obify ae export <episode> --template <template>` writes:

```text
<episode>/cache/ae/render-config.json
```

The export is intentionally non-rendering. It combines the assembled Obify
timeline, template package, and validated mapping into a debuggable automation
contract containing:

```text
template project path
render comp
output path and render settings
scene timing
text replacements
media replacements
audio placements
```

Use `--summary` to print the selected template, render comp, output path,
duration, replacement count, and scene count.

## Production Rendering

Select a template globally:

```yaml
after_effects:
  templates_dir: C:/Users/you/obify/templates
  template: cinematic-doc
```

Or select one per episode in `obify.yaml`:

```yaml
after_effects:
  template: cinematic-doc
```

Then render with:

```powershell
obify build content/channels/my-channel/videos/episode-01 --renderer after_effects --force
```

The renderer writes:

```text
cache/ae/render-config.json
cache/ae/render-report.json
cache/render/summary.json
```

The render report preserves the selected template, config path, output path,
client result, and errors. The normal Obify render summary uses renderer
`after_effects`. If `after_effects.require_smoke_render: true` is enabled,
production rendering refuses templates that have not passed
`obify ae template smoke --execute`.

## Hybrid And Overlay Modes

Templates can declare:

```yaml
render_mode: hybrid
```

or:

```yaml
render_mode: overlay
```

You can also override the mode in settings or an episode `obify.yaml`:

```yaml
after_effects:
  template: title-pack
  render_mode: hybrid
  allow_title_fallback: true
  optional_overlay_passes: false
```

Hybrid and overlay renders write intermediate assets:

```text
cache/build/base.mp4
cache/ae/title-cards/<template>.mp4
cache/ae/overlays/<template>.mov
cache/build/final.mp4
```

`cache/ae/render-report.json` records each pass:

```text
ffmpeg_base
after_effects_hybrid_pass or after_effects_overlay_pass
ffmpeg_finalize
```

Current Phase 10 behavior is conservative: Obify preserves the FFmpeg base edit
and finalizes from it while still producing and reporting the AE pass. This makes
downloaded title/overlay templates usable without risking a lost final master.
True alpha/keyed overlay compositing is a later enhancement on top of the same
intermediate paths and pass report.

Failure behavior:

```text
hybrid title pass failure:
  continues with FFmpeg base when allow_title_fallback is true.

overlay pass failure:
  blocks by default.
  continues only when optional_overlay_passes is true.

full after_effects render failure:
  preserves cache/ae/render-config.json and cache/ae/render-report.json.
```

## Template-Aware Direction Before Generation

Before generating visuals for an AE-backed episode, write directing artifacts:

```powershell
obify ae direct content/channels/my-channel/videos/episode-01 --template cinematic-doc --summary
```

This creates:

```text
cache/ae/directing/template-brief.json
cache/ae/directing/scene-slot-plan.json
cache/ae/directing/visual-style-briefs.json
cache/ae/directing/typography-plan.json
cache/ae/directing/motion-plan.json
```

These files combine:

```text
scene voiceover and story intent
template style profile
template slot requirements
safe areas
palette and typography constraints
motion pace
render mode
script-fidelity notes
```

When present, Obify passes this context to the development agents and attaches
scene-specific `template_direction` metadata to visual generation jobs. Still
and motion prompt builders use that metadata to keep generated images aligned
with the template while preserving the scene meaning and avoiding unsupported
story additions.

## Template-Aware Generation Metadata

Generation jobs also receive normalized `template_adaptation` metadata:

```json
{
  "template_id": "cinematic-doc",
  "render_mode": "hybrid",
  "slot": "hero-image",
  "script_intent": "Elijah waits beside the dry brook.",
  "must_preserve": ["Elijah is alone", "the brook is dry"],
  "safe_areas": {"hero-image": {"left": 0.08, "top": 0.1, "right": 0.92, "bottom": 0.9}},
  "palette": ["charcoal", "muted gold"]
}
```

This metadata is included in generation cache inputs and in
`cache/generation/summary.json`, so changing template direction invalidates stale
visual generation and leaves an audit trail for each asset. Generation readiness
warns when template direction exists but key adaptation fields are missing, such
as script intent, must-preserve facts, safe areas, palette, typography-safe
negative space, or motion guidance.

## Smoke Rendering

`obify ae template smoke <template>` prepares:

```text
cache/smoke/smoke-config.json
cache/smoke/smoke-report.json
cache/smoke/placeholder.png
cache/smoke/silent.wav
```

Use `--execute` to run the smoke config through `after-effects-automation`.
When execution succeeds, Obify expects:

```text
cache/smoke/smoke-render.mp4
```

and verifies it with `ffprobe`. Without `--execute`, the command prepares the
smoke contract but does not mark the template as passed. Set
`after_effects.require_smoke_render: true` when production rendering should
require a successful smoke report.
