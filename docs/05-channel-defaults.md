# Create Channel Defaults

`channel.yaml` stores settings that should apply to every video in a channel.

This keeps episode manifests shorter and more consistent.

## Location

Place it in the channel folder:

```text
content/
  channels/
    the-footnoted/
      channel.yaml
      videos/
```

## Recommended Starting Point

```yaml
name: The Footnoted
brand:
  colors:
    primary: "#b4493d"
    secondary: "#d8a94a"
    tertiary: "#536c7a"
    background: "#f4efe7"
    foreground: "#17191c"
  fonts:
    display: "Georgia"
    body: "Inter"
    mono: "IBM Plex Mono"
content:
  mode: documentary
  default_format: long_form_narrative
presentation:
  template_family: documentary
  style_pack: documentary_editorial
  format_profile: long_form_narrative
  density: medium
  max_active_overlays: 1
  source_policy: compact
  chart_policy: prefer_renderer_charts
  motion_style: restrained
  darkness_limit: medium
opening:
  channel_announcement:
    enabled: true
    ident_image_path: assets/brand/intent.png
defaults:
  output:
    resolution: 1920x1080
    framerate: 30
    format: mp4
    codec: h264
    style: cinematic
    default_ken_burns: subtle_zoom_in
    ken_burns_quality: standard
    transition_dur_sec: 0.4
  audio:
    voiceover_gain_db: 0
    voiceover_cleanup:
      enabled: false
      highpass_hz: 80
      noise_floor_db: -25
  generation:
    defaults:
      stills:
        provider: fal
        model: openai/gpt-image-2
        reference_model: openai/gpt-image-2/edit
        size: landscape_16_9
      motion:
        provider: fal
        model: fal-ai/kling-video/v2.1/master/image-to-video
        duration_sec: 5
      voiceover:
        provider: elevenlabs
        model: eleven_multilingual_v2
      music:
        provider: elevenlabs_music
        model: music_v1
      sfx:
        provider: elevenlabs_sfx
        model: eleven_text_to_sound_v2
```

## What This Means

`content.mode`

The channel's default editorial profile. Use this for the channel niche, such
as `documentary`, `storytelling`, `fictional`, or `news`.

`content.default_format`

The default episode format for the channel, such as `long_form_narrative`,
`reported_update`, `explainer`, `recap`, or `timeline`.

Episode `story.md` frontmatter can override these with `content_mode` and
`format_profile`. For example, a news channel can default to
`reported_update`, while one episode uses `format_profile: explainer`.

`brand`

The channel identity passed into Remotion renders. Obify starts with the
selected presentation `style_pack`, then applies `brand.colors` and
`brand.fonts` from `channel.yaml` or an episode override.

Supported color keys:

```yaml
brand:
  colors:
    primary: "#cc2936"
    secondary: "#d8a94a"
    tertiary: "#536c7a"
    background: "#080a0d"
    foreground: "#f5f7fa"
```

These map into Remotion style tokens:

- `primary` -> accent color
- `secondary` -> signal/support color
- `tertiary` -> cool/support color
- `background` -> paper/surface color
- `foreground` -> ink/text color

You can also use the explicit Remotion token names directly:

```yaml
brand:
  colors:
    accent: "#cc2936"
    signal: "#d8a94a"
    cool: "#536c7a"
    paper: "#080a0d"
    ink: "#f5f7fa"
```

Supported font keys:

```yaml
brand:
  fonts:
    display: "Newsreader"
    body: "Inter"
    mono: "IBM Plex Mono"
```

Remotion receives these as CSS `font-family` values. Use fonts that are
available to the Remotion render environment, or include fallbacks in the value:

```yaml
brand:
  fonts:
    display: "Newsreader, Georgia, serif"
    body: "Inter, Arial, sans-serif"
    mono: "IBM Plex Mono, Consolas, monospace"
```

`presentation`

The channel's visual grammar. `template_family` and `style_pack` select the
registered Remotion visual family and identity. `format_profile`, `density`,
`max_active_overlays`, `source_policy`, `chart_policy`, `motion_style`, and
`darkness_limit` describe how busy, source-heavy, chart-heavy, animated, and
dark the channel is allowed to be. `avoid` lists channel-specific presentation
anti-patterns such as `paragraph_overlays` or `theatrical_red_boxes`.

For a calm financial-news channel:

```yaml
presentation:
  template_family: news
  style_pack: news_editorial
  format_profile: reported_update
  density: low_to_medium
  max_active_overlays: 1
  source_policy: compact
  chart_policy: prefer_renderer_charts
  motion_style: restrained
  darkness_limit: medium
  avoid:
    - theatrical_red_boxes
    - giant_overlapping_cards
    - paragraph_overlays
```

`resolution`

The final video size. `1920x1080` is standard landscape YouTube.

`framerate`

Frames per second. `30` is a good default.

`format`

The output container. Use `mp4`.

`codec`

The video codec. Use `h264` for wide compatibility.

`style`

The final visual treatment. `cinematic` adds subtle polish.

`default_ken_burns`

The default still-image motion when a visual does not set its own movement.

`ken_burns_quality`

Controls the internal working canvas used for Ken Burns still-image motion.

- `standard` uses a `1.5x` working canvas. This is the recommended default for
  most 1920x1080 videos.
- `premium` uses a `2x` working canvas. This can look smoother during slow
  zooms and pans, but it renders slower and uses more memory.

When `premium` is used, obify automatically uses chunked rendering earlier so
large episodes do not need one huge FFmpeg graph.

`transition_dur_sec`

How long transitions last. `0.4` seconds is short enough to feel smooth without
becoming distracting.

`voiceover_gain_db`

Voiceover volume adjustment. Start with `0`.

`voiceover_cleanup`

Optional light voiceover denoise. Leave `enabled: false` when source voiceovers
are clean. Turn it on for small steady background noise:

```yaml
audio:
  voiceover_cleanup:
    enabled: true
    highpass_hz: 80
    noise_floor_db: -25
```

The cleanup runs before scene audio is concatenated and before music is mixed.
If the voice sounds watery or metallic, reduce the strength by using
`noise_floor_db: -20`.

`generation.defaults`

Default providers and models for generated source assets. Episode manifests can
still override these per job.

Use `fal` for generated stills and still-to-motion clips, `elevenlabs` for
generated voiceovers, `elevenlabs_music` for generated music, and
`elevenlabs_sfx` for generated sound effects. The recommended default motion
model is Kling 2.1 Master through fal.ai:

```yaml
generation:
  defaults:
    motion:
      provider: fal
      model: fal-ai/kling-video/v2.1/master/image-to-video
      duration_sec: 5
```

For generated stills, `model` controls normal image generation. `reference_model`
controls the reference-capable image endpoint used when a still job includes
approved character reference images. If `reference_model` is omitted, Obify falls
back to the global fal provider setting
`generation.providers.fal.image_reference_model`.

Generated music uses the same defaults shape:

```yaml
generation:
  defaults:
    music:
      provider: elevenlabs_music
      model: music_v1
    sfx:
      provider: elevenlabs_sfx
      model: eleven_text_to_sound_v2
```

`opening.channel_announcement`

When enabled, Obify inserts a short channel announcement after the first hook
scene. The story-development agent writes the announcement voiceover; the
configured image is held on screen while that voiceover plays.

Keep the configured image under the channel or video directory. In
`channel.yaml`, use an Obify asset path such as `assets/brand/intent.png`.
During planning, Obify resolves it from the channel directory first, then writes
a safe manifest-relative path.

## Generated Command File

`obify create channel` also writes `command.md` into the channel folder. Keep
the production steps ordered so presentation preparation runs after asset
generation:

```text
obify generate readiness episode-01
obify generate stills episode-01
obify generate voiceover episode-01
obify generate sfx episode-01
obify generate music episode-01
obify generate motion episode-01
obify presentation prepare episode-01
```

This ensures the presentation review is built against the generated source
assets instead of planning against missing media.

## Episode Manifests Can Override Defaults

If one episode needs different settings, put those values in that episode's
`manifest.yaml`. The manifest wins over `channel.yaml`.

Example:

```yaml
output:
  resolution: 1080x1920
```

That episode would render as vertical video while the rest of the channel can
stay landscape.
