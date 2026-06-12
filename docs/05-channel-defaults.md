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
channel:
  mode: source_led
  beat: biblical stories, faith lessons, and historical context
  audience: reflective viewers who want cinematic story-driven teaching
  episode_goal: turn source material into an emotionally clear, grounded narrative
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
research:
  discovery:
    depth: standard
    max_topics: 5
    cadence: weekly
    selection_rules:
      - source strength
      - audience relevance
      - visual potential
    coverage_lanes:
      - supplied source material
  selected_topic:
    depth: deep
  source_priorities:
    - primary sources
    - official documents
    - reputable reporting
    - expert context with clear attribution
  avoid_sources:
    - unsourced social posts
    - rumor accounts
presentation:
  profile: documentary
  visual_style: realistic, evidence-led, visual-first
  avoid:
    - baked-in text
    - fake lower-thirds
    - generic illustrations
    - dark overlays hiding visuals
opening:
  channel_announcement:
    enabled: true
    ident_image_path: assets/brand/intent.png
development:
  visual_strategy:
    stills:
      max_per_scene: null
    video:
      mode: selective
      target_per_episode: 3
  audio_strategy:
    music:
      target_tracks: 2
    sfx:
      target_cues: 6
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
        provider: depthflow
        model: cinematic-parallax
        duration: 5
      video:
        provider: fal
        model: bytedance/seedance-2.0/text-to-video
        duration: 8
        resolution: 720p
      voiceover:
        provider: elevenlabs
        model: eleven_v3
        voice: your_eleven_labs_voice_id
      music:
        provider: elevenlabs_music
        model: music_v1
      sfx:
        provider: elevenlabs_sfx
        model: eleven_text_to_sound_v2
```

## What This Means

`channel.mode`

How the channel chooses episodes.

- `discovery_led`: Obify research scans the channel beat, writes a ranked topic
  shortlist, and lets you select the episode topic by number. Use this for news,
  markets, sports updates, and other recurring-current channels.
- `source_led`: the user supplies the episode material, topic, lesson, product,
  story, or documents. Research can verify or enrich the source, but it does not
  choose the topic by itself.

`channel.beat`

The permanent subject area for the channel. This is the reusable channel brain:
US-China economy, Premier League injuries and tactics, consumer tech reviews,
Bible storytelling, history explainers, and so on.

`channel.episode_goal`

The recurring promise every episode should fulfill for the audience.

`content.mode`

The channel's default editorial profile. Use this for the channel niche, such
as `documentary`, `storytelling`, `fictional`, or `news`.

`content.default_format`

The default episode format for the channel, such as `long_form_narrative`,
`reported_update`, `explainer`, `market_explainer`, `macro`, `tech_review`,
`educational_explainer`, `sports_report`, `recap`, or `timeline`.

Episode `story.md` frontmatter can override these with `content_mode` and
`format_profile`. For example, a news channel can default to
`reported_update`, while one episode uses `format_profile: explainer`.

Obify uses the effective format/profile to steer visual planning and renderer
overlay restraint:

- `reported_update`, `news_report` -> news
- `market_explainer`, `macro`, business/economics aliases -> finance
- `tech_review`, `product_review`, technology aliases -> tech review
- `educational_explainer`, `explainer` -> education
- `sports_report` -> sports
- `storytelling` content -> storytelling
- `documentary` content -> documentary unless a specialized format is set

The agent still writes only a compact presentation hint per scene: one headline,
one short supporting line, and an optional single highlight. The renderer owns
screen typography and overlays; generated visuals should not contain baked-in
headlines, labels, charts, lower-thirds, source boxes, or UI panels.

`research.discovery`

Controls topic discovery for recurring-current channels. `selection_rules` tell
research how to rank the shortlist. `coverage_lanes` define what the channel
should scan repeatedly. `depth` controls how hard the topic shortlist pass works,
and `max_topics` is the default number returned by `obify discover topics`.
Use `obify discover topics --limit` to override it for a single run.

Run discovery for an episode with:

```powershell
obify discover topics episode-01
```

This writes `cache/research/topics.md` and `cache/research/topics.json`. Review
the shortlist, then select the episode topic:

```powershell
obify discover select episode-01 --topic 2
```

Selection adds a `Discovery Result` section to `research.md`.

`research.selected_topic.depth` controls the follow-up `obify research run`
pass after a discovered topic has been selected.

```powershell
obify research run episode-01
obify script develop episode-01
```

If the user already knows the episode topic, skip discovery for that episode.
Write the episode seed in `story.md`, research direction in `research.md`, and
supplied source material in `source-material.md`, then run:

```powershell
obify research run episode-01
obify script develop episode-01
```

`research`

Defines reusable source priorities and blocked/weak source types for the
channel. These are included in research prompts so every episode does not need
to repeat them.

`presentation`

Defines the default presentation profile and visual guardrails. Episode
frontmatter or scene output can still specialize the presentation profile when
needed.

`development.visual_strategy`

Controls the channel's script-development visual density and generated-video
cost targets before assets are generated. Keep this in `channel.yaml` when
different channels need different visual pacing. Global `obify.settings.yaml`
`planning.development.visual_strategy` remains a fallback for channels that do
not set it.

`development.audio_strategy`

Controls the channel's music-bed and SFX cue targets during script development.
These are maximum budgets for generated script cues: a positive number means
produce at most that many, `0` means produce none of that cue type, and `null`
means uncapped. The agent should still use judgment under the cap, so
`target_tracks: 2` does not force two tracks when one is enough. Global settings
remain the fallback.

```yaml
development:
  audio_strategy:
    music:
      target_tracks: 0   # no generated music arcs
    sfx:
      target_cues: null  # uncapped SFX cues, still subject to agent judgment
```

`audio_strategy` currently caps `music_arcs` and `sfx_cues`. Ambience cues are
not capped by this setting.

`brand`

The channel identity used by render planning and overlays. Obify starts with
the base renderer style, then applies `brand.colors` and `brand.fonts` from
`channel.yaml` or an episode override where supported.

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

These map into renderer style tokens:

- `primary` -> accent color
- `secondary` -> signal/support color
- `tertiary` -> cool/support color
- `background` -> paper/surface color
- `foreground` -> ink/text color

You can also use the explicit renderer token names directly:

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

Renderer overlays receive these as CSS-style `font-family` values where
supported. Use fonts that are available to the render environment, or include
fallbacks in the value:

```yaml
brand:
  fonts:
    display: "Newsreader, Georgia, serif"
    body: "Inter, Arial, sans-serif"
    mono: "IBM Plex Mono, Consolas, monospace"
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

Use `fal` for generated stills and generated video clips, `depthflow` for
default still-to-motion/parallax clips, `elevenlabs` for generated voiceovers,
`elevenlabs_music` for generated music, and `elevenlabs_sfx` for generated
sound effects. The recommended default motion provider is DepthFlow:

```yaml
generation:
  defaults:
    motion:
      provider: depthflow
      model: cinematic-parallax
      duration: 5
    video:
      provider: fal
      model: bytedance/seedance-2.0/text-to-video
      duration: 8
      resolution: 720p
```

Use `generation.defaults.video` for generated video clips. Compiled
script-generated video normally generates a keyframe first, then animates it for
more controlled results. Imported footage declared with `source_path` does not
use provider/model defaults.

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
the production steps ordered so media generation runs before the build:

```text
obify generate readiness episode-01
obify generate stills episode-01
obify generate voiceover episode-01
obify generate sfx episode-01
obify generate music episode-01
obify generate motion episode-01
obify build episode-01 --force
```

This ensures the final render uses the generated source assets instead of
rendering against missing media.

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
