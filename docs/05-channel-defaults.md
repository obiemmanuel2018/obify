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
content:
  mode: documentary
  default_format: long_form_narrative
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
