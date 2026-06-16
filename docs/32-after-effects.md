# After Effects Operator Guide

Obify's After Effects support lets a channel use downloaded or custom AE
templates as professional visual skins around the normal Obify production
pipeline. Obify still owns the script, planning, generation, validation, QA, and
production status. After Effects becomes one renderer family that can render a
whole episode, a hybrid title/scene pass, or overlay passes.

Use this guide when you are installing a template, preparing an episode for a
template, debugging AE failures, or choosing the safest render mode.

## What The System Does

The AE workflow is built around staged, inspectable artifacts:

```text
template package
  -> inspection and mapping
  -> compatibility report
  -> smoke render
  -> template-aware direction
  -> template-aware generation
  -> AE render config
  -> AE/hybrid render
  -> AE review and production status
```

The important design rule is simple: agents may propose creative and mapping
choices, but deterministic validators decide whether Obify can proceed.

## Prerequisites

Install Obify with AE support:

```powershell
pip install -e .[after-effects]
```

Configure After Effects and the template library in settings:

```yaml
after_effects:
  app_exe: C:/Program Files/Adobe/Adobe After Effects 2025/Support Files/AfterFX.exe
  templates_dir: C:/Users/you/obify/templates
  require_smoke_render: true
  render_mode: hybrid
  allow_title_fallback: true
  optional_overlay_passes: false
```

After Effects scripting and file access must be enabled in AE preferences for
real inspection and rendering. `ffprobe` is required for smoke render
verification.

## Render Modes

`after_effects` renders the final video in AE. Use it for templates that are
designed as full episode, slideshow, or scene systems with real media, text, and
audio placeholders.

`hybrid` lets FFmpeg render the base edit while AE renders title cards,
wrappers, intros, outros, or other polish passes. This is the recommended
default for most downloaded templates because it keeps a usable master even when
an AE title pass needs attention.

`overlay` lets AE render lower thirds, keyed elements, or transparent overlay
passes over the FFmpeg base edit. Use it for overlay packs and lower-third
systems.

`intro_outro_only` is for logo stings, intro packs, or outro packs that should
not control the full episode timeline.

`unsupported` means Obify can store the package, but the template needs manual
AE work or a new adapter before production rendering.

## Quickstart

1. Put a downloaded AE template into an Obify package folder:

   ```text
   templates/cinematic-doc/
     template.obify.yaml
     template.mapping.yaml
     project.aep
     preview.png
     fonts/
     assets/
   ```

2. Validate the package:

   ```powershell
   obify ae template validate cinematic-doc
   ```

3. Inspect the AE project:

   ```powershell
   obify ae template inspect cinematic-doc
   ```

4. Create or validate the layer mapping:

   ```powershell
   obify ae template map suggest cinematic-doc --purpose "documentary episode template"
   obify ae template map apply cinematic-doc --proposal templates/cinematic-doc/cache/template/map-proposal.json
   obify ae template map validate cinematic-doc
   ```

5. Classify compatibility:

   ```powershell
   obify ae template compatibility cinematic-doc
   ```

6. Audit trust, licensing, scripts, and expressions:

   ```powershell
   obify ae template security cinematic-doc
   ```

7. Smoke test the template:

   ```powershell
   obify ae template smoke cinematic-doc --execute
   ```

8. Configure the channel default:

   ```yaml
   render:
     renderer: after_effects
     template: cinematic-doc
     mode: hybrid
     adapter: cinematic-documentary
   ```

9. Direct the episode against the template:

   ```powershell
   obify ae direct content/channels/my-channel/videos/episode-01 --template cinematic-doc --summary
   ```

10. Generate assets with template adaptation enabled by those directing
   artifacts, then export the AE config:

   ```powershell
   obify ae export content/channels/my-channel/videos/episode-01 --template cinematic-doc --summary
   ```

11. Build and review:

    ```powershell
    obify build content/channels/my-channel/videos/episode-01 --renderer after_effects --force
    obify ae review content/channels/my-channel/videos/episode-01
    ```

12. Before a channel batch, check every episode:

    ```powershell
    obify ae batch-check content/channels/my-channel
    ```

For the one-command path after a template has been reviewed and mapped:

```powershell
obify produce content/channels/my-channel/videos/episode-01 --template cinematic-doc --renderer after_effects --approve-template-risk
```

For a preflight/export-only run:

```powershell
obify produce content/channels/my-channel/videos/episode-01 --template cinematic-doc --skip-generation --skip-render
```

`produce` writes `cache/produce/report.json` and runs the same staged gates:
planning, manifest compile, template security, compatibility, smoke policy,
template direction, generation readiness/generation, AE config export, render,
QA, AE review, and production report.

## Downloaded Template Setup

Downloaded AE templates are inconsistent. Some are full slideshow systems, some
are just lower thirds, and some require paid plugins. Treat every template as
unknown until it passes inspection, mapping validation, compatibility
classification, and smoke rendering.

Recommended setup:

1. Keep the original download outside the shareable adapter folder.
2. Copy only the licensed `.aep` or `.aet` project, required local assets,
   preview, and fonts into a user-owned package folder.
3. Create `template.obify.yaml` with the template ID, AE project path, entry
   comp, render mode, style profile, and high-level slots.
4. Add a `trust` block that records the template source, review status, and
   license confirmation.
5. Run `obify ae template inspect <template>` so Obify can discover comps,
   layers, text layers, media placeholders, expressions, and missing footage.
6. Create `template.mapping.yaml` manually or with `map suggest/apply`.
7. Run security, compatibility, and smoke checks before assigning the template to a
   channel.

The detailed package schema and lifecycle commands are in
`docs/32-after-effects-template-packages.md`.

## Security And Licensing

Every template manifest can include a trust block:

```yaml
trust:
  reviewed: false
  source: envato
  notes: User supplied locally.
  license_confirmed: false
  user_supplied: true
```

Run the security audit:

```powershell
obify ae template security cinematic-doc
```

This writes:

```text
cache/security-report.json
```

The audit warns when:

```text
trust.reviewed is false
trust.source is missing
trust.license_confirmed is false
trust.user_supplied is false
script-like files exist in the package
inspection found AE expression layers
inspection has not been run yet
```

Use `--strict` in CI or channel onboarding when warnings should fail the
command:

```powershell
obify ae template security cinematic-doc --strict
```

The audit is not a malware scanner and does not prove a template is safe. It is
an operator gate that makes risky or legally unclear templates visible before
rendering.

## Mapping Examples

Full episode template:

```yaml
version: 1
template_id: cinematic-doc
render_comp: Main Render
render_modes:
  - after_effects
slots:
  - slot_id: scene
    kind: image
    comp_pattern: Scene {index}
    layer: Hero Placeholder
    required: true
  - slot_id: caption
    kind: text
    comp_pattern: Scene {index}
    layer: Caption
    max_chars: 96
```

Hybrid title-card template:

```yaml
version: 1
template_id: title-pack
render_comp: Title Render
render_modes:
  - hybrid
slots:
  - slot_id: title
    kind: text
    comp: Title Render
    layer: Title
    required: true
    max_chars: 42
  - slot_id: background
    kind: image
    comp: Title Render
    layer: Background
    required: false
```

Overlay/lower-third template:

```yaml
version: 1
template_id: lower-thirds
render_comp: Lower Third Render
render_modes:
  - overlay
slots:
  - slot_id: lower_third_name
    kind: text
    comp: Lower Third Render
    layer: Name
    max_chars: 36
  - slot_id: lower_third_context
    kind: text
    comp: Lower Third Render
    layer: Context
    max_chars: 56
```

## Hybrid Render Example

Use hybrid mode when the AE template adds polish but should not control every
cut in the episode:

```yaml
after_effects:
  template: title-pack
  render_mode: hybrid
  allow_title_fallback: true
```

The render writes:

```text
cache/build/base.mp4
cache/ae/title-cards/<template>.mp4
cache/build/final.mp4
cache/ae/render-report.json
```

If the AE title pass fails and `allow_title_fallback` is true, Obify records an
applied repair attempt and keeps the FFmpeg base as the final output. The render
report still preserves the AE error so the operator can fix the template later.

## Agent-Assisted Install Walkthrough

Use agents to accelerate setup, but keep validation in charge:

1. Run real inspection:

   ```powershell
   obify ae template inspect cinematic-doc
   ```

2. Ask for a mapping proposal:

   ```powershell
   obify ae template map suggest cinematic-doc --purpose "historical documentary episodes with title cards and image scenes"
   ```

3. Review unresolved questions and confidence scores in
   `cache/template/map-proposal.json`.

4. Apply only after review:

   ```powershell
   obify ae template map apply cinematic-doc --proposal templates/cinematic-doc/cache/template/map-proposal.json
   ```

   Add `--approve-low-confidence` only when you have manually checked weak
   slots. Add `--force` only when replacing an existing mapping intentionally.

5. Run deterministic validation:

   ```powershell
   obify ae template map validate cinematic-doc
   obify ae template compatibility cinematic-doc
   obify ae template smoke cinematic-doc --execute
   ```

6. Generate template-aware direction for an episode:

   ```powershell
   obify ae direct content/channels/my-channel/videos/episode-01 --template cinematic-doc --summary
   ```

The direction artifacts tell Obify's visual and typography agents how to make
assets fit the template while preserving the script. This is necessary for
professional output: generated visuals need the right safe areas, negative
space, palette, subject position, motion pace, and story fidelity for the
template slots.

## Template-Aware Generation

For AE-backed episodes, visuals should not be generated only from the script.
They also need template constraints. Obify's directing artifacts provide:

```text
script intent
must-preserve story facts
slot selection
safe areas and negative space
palette
typography density
motion pace
avoid rules
```

Example adapted visual brief:

```text
Elijah waits beside a nearly dry brook, alone and composed. Keep the subject on
the right third, reserve the left 40 percent for title typography, use charcoal
and muted gold, avoid modern objects, readable text, logos, and extra
characters.
```

This is part of the core AE plan, not an optional extra. Without it, a render can
be technically valid while still looking unprofessional because the image fights
the typography or changes the meaning of the script.

## Review And QA

After a render, run:

```powershell
obify ae review content/channels/my-channel/videos/episode-01
```

The review writes:

```text
cache/ae/review.json
cache/ae/review-frames/
```

It checks direction completeness, title and lower-third text fit, caption
density, safe-area metadata, subject occlusion guidance, script fidelity,
contrast-review readiness, unwanted text/logo guardrails, and unsupported
claims in generated typography.

Use this before publishing, especially for templates with strong title layers or
busy lower thirds.

## Troubleshooting

| Symptom | Likely code | What to do |
| --- | --- | --- |
| AE cannot be found | `ae_process_did_not_start` | Set `after_effects.app_exe`, install AE, or use `inspect --dry-run` only for package checks. |
| AE says scripting is blocked | `scripting_disabled` | Enable scripting and file/network access in AE preferences. |
| Template asks for fonts | `missing_fonts` | Install licensed fonts, bundle allowed fonts in `fonts/`, or choose substitutions only after review. |
| Media placeholders are offline | `missing_footage` | Relink footage, regenerate missing assets, or fix mapping paths. |
| A mapped comp does not exist | `comp_not_found` | Re-run inspection and update `template.mapping.yaml`. |
| Expressions fail | `expression_error` | Inspect the AE project manually; some expressions need plugins, fonts, or source layers. |
| A plugin is missing | `plugin_missing` | Install the required third-party plugin or classify the template as unsupported. |
| No output file appears | `render_output_not_written` | Check AE logs, output path permissions, render queue settings, and available disk space. |
| Compatibility is class E | `unsupported_template_feature` | Use a different template, write a custom adapter, or keep this template manual. |
| Text is clipped or too dense | review warning | Shorten title/lower-third copy and adjust max character limits in the mapping. |
| Image fights the typography | review warning | Re-run template-aware direction and regenerate visuals with safe-area constraints. |

AE render failures are stored in `cache/ae/render-report.json` with structured
`failures` and `repair_attempts`. Production status surfaces the same failures
so operators do not need to hunt through raw AE logs first.

## Channel Operations

For repeated channels, set defaults in `channel.yaml`:

```yaml
render:
  renderer: after_effects
  template: cinematic-doc
  mode: hybrid
  adapter: cinematic-documentary
```

Override a single episode in `obify.yaml` or `config.yaml`:

```yaml
render:
  template: episode-specific-template
  mode: overlay
```

Before rendering many episodes:

```powershell
obify ae batch-check content/channels/my-channel
```

The batch report caches smoke status by template and records effective template,
render mode, adapter, compatibility class, adapter issues, and smoke state for
each episode.

## Known-Good Adapters

Built-in adapter metadata exists for these template families:

```text
cinematic-documentary
news-explainer
kinetic-shorts
lower-third-pack
intro-outro-pack
```

Adapter metadata is safe to share because it contains Obify slot expectations,
style guidance, smoke policy, and compatibility snapshots. It must not include
paid `.aep` files, fonts, previews, or vendor assets.

Useful commands:

```powershell
obify ae adapter list
obify ae adapter show cinematic-documentary
obify ae adapter export cinematic-documentary content/templates/adapters/cinematic-documentary
obify ae adapter check cinematic-documentary cinematic-doc
```

## Known Limitations

Not every downloaded template can be fully automated. Some templates are built
for manual AE editing, nested precomps, expressions, or plugin-driven controls
that do not expose clean layer placeholders.

Third-party AE plugins may be required. Obify can detect and report likely
plugin failures, but it cannot legally bundle or install paid plugins for the
user.

Missing fonts can affect layout and polish. Font installation and licensing
remain operator responsibilities.

Arbitrary templates require mapping. Obify can suggest mappings, but the mapping
must be validated and sometimes manually corrected.

Licensing remains the user's responsibility. Obify should not redistribute paid
AE templates, previews, fonts, bundled music, or vendor footage. Keep shareable
adapter metadata separate from user-owned template assets.

AE templates can contain expressions and scripts. Treat templates from unknown
sources as untrusted until they are reviewed. Do not execute arbitrary external
scripts outside AE as part of template setup.

## Reference Files

Core artifacts:

```text
template.obify.yaml
template.mapping.yaml
cache/inspection.json
cache/layer-index.json
cache/compatibility-report.md
cache/smoke/smoke-report.json
cache/ae/directing/template-brief.json
cache/ae/directing/scene-slot-plan.json
cache/ae/render-config.json
cache/ae/render-report.json
cache/ae/review.json
cache/ae/batch-compatibility.json
```

Primary reference:

```text
docs/32-after-effects-template-packages.md
```
