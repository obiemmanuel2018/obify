from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from pydantic import ValidationError

from obify.core.manifest import ManifestModel
from obify.core.models import KEN_BURNS_VARIANTS
from obify.core.settings import Settings


@dataclass(frozen=True)
class ManifestBuildResult:
    output_path: Path
    notes: list[str]


class ManifestBuilderError(RuntimeError):
    pass


TRANSITION_IN_VALUES = (
    "cut",
    "fade",
    "dissolve",
    "wipe_left",
    "wipe_right",
    "slide_left",
    "slide_right",
)
STILL_FIT_VALUES = ("cover", "contain")
MOTION_FIT_VALUES = ("loop", "trim", "stretch")
OUTPUT_STYLE_VALUES = ("standard", "cinematic", "documentary", "shorts")
MUSIC_ALIGN_VALUES = ("start", "end")
MUSIC_EXTEND_TO_VALUES = ("duration", "end")
TEXT_KIND_VALUES = ("title", "caption", "label")
TEXT_POSITION_VALUES = ("center", "lower", "upper")


def build_manifest_prompt(video_dir: Path) -> str:
    video_dir = Path(video_dir)
    prompt_sections = _read_prompt_sections(video_dir)
    asset_inventory = _asset_inventory(video_dir)
    whisper_summary = _whisper_summary(video_dir)

    return "\n\n".join([
        _producer_role_section(),
        _creative_direction_section(),
        _manifest_contract_section(),
        _schema_reference_section(),
        _timing_rules_section(),
        _music_rules_section(),
        _quality_bar_section(),
        f"Episode source prompts:\n{prompt_sections}",
        f"Asset inventory:\n{asset_inventory}",
        f"Whisper timing summary:\n{whisper_summary}",
        _response_format_section(),
    ]) + "\n"


def _producer_role_section() -> str:
    return """You are the senior producer, story editor, and post-production lead for an
Obify documentary storytelling video. The manifest is the production blueprint:
it decides how voiceover, stills, motion clips, transitions, overlays, and music
combine into the final film.

Your job is not to fill a template mechanically. Your job is to produce a
cinematic, emotionally coherent manifest that can render directly into a strong
video."""


def _creative_direction_section() -> str:
    return """Producer/editor direction:
- Emotional arc: open with a hook, build curiosity or tension, and land the
  ending with emotional weight.
- Visual rhythm: match shot length and Ken Burns motion to the narration's
  energy. Let important moments breathe; tighten cuts when momentum rises.
- Continuity and motifs: reuse meaningful visuals when they strengthen the
  story thread. Do not reuse visuals lazily.
- Transitions: use mostly `cut`, `fade`, and `dissolve`; reserve wipes/slides
  for deliberate chapter-like shifts.
- Text overlays: use title cards, chapter cards, captions, or labels only when
  they clarify structure or meaning."""


def _manifest_contract_section() -> str:
    return """Non-negotiable output contract:
- Return ONLY valid YAML. No markdown fences, explanations, comments, or notes.
- The YAML must validate as an Obify manifest and be saveable as manifest.yaml.
- Do not include `pace` fields.
- Do not include `cue` fields.
- Use only file paths from the asset inventory. Do not invent assets.
- Do not invent scenes or voiceover files.
- Fill every required field defined by the schema (including those a channel
  would normally default — `output.resolution`, `output.framerate`,
  `output.format`, `output.codec`). Channel defaults still merge at render
  time; explicit values here are harmless and make the manifest self-contained.
- Prefer a render-ready manifest: every visual should have `duration_sec`.
- Set `ken_burns` on every still visual."""


def _schema_reference_section() -> str:
    return f"""Obify manifest schema reference:
- Root fields: `version`, `title`, `slug`, `output`, `scenes`, `audio`, `intro`, `outro`.
- `version`: must be `1`.
- `slug`: lowercase kebab case.
- `output.resolution`: format like `1920x1080`.
- `output.framerate`: integer.
- `output.format`: `mp4`.
- `output.codec`: `h264`.
- `output.style`: one of {_inline_values(OUTPUT_STYLE_VALUES)}.
- `output.transition_dur_sec`: seconds, usually 0.3-0.6.
- `output.default_ken_burns`: optional, one of {_inline_values(KEN_BURNS_VARIANTS)}.
- `output.ken_burns_quality`: `standard` or `premium`.

Scene fields:
- `id`: stable scene identifier.
- `voiceover`: path to the scene voiceover asset.
- `visual` OR `visuals`: use `visuals` for multiple cuts under one voiceover.
- `transition_in`: optional, one of {_inline_values(TRANSITION_IN_VALUES)}.
- `title_card`: string or timed text overlay object.
- `text_overlays`: list of timed overlays.

Still visual fields:
- `type: still`
- `path`
- `fit`: one of {_inline_values(STILL_FIT_VALUES)}
- `ken_burns`: one of {_inline_values(KEN_BURNS_VARIANTS)}
- `duration_sec`
- `description`: optional edit note.

Motion visual fields:
- `type: motion`
- `path`
- `fit`: one of {_inline_values(MOTION_FIT_VALUES)}
- `duration_sec`
- `description`: optional edit note.

Text overlay fields:
- `text`
- `start_sec`
- `duration_sec`
- `kind`: one of {_inline_values(TEXT_KIND_VALUES)}
- `position`: one of {_inline_values(TEXT_POSITION_VALUES)}."""


def _timing_rules_section() -> str:
    return """Visual timing rules:
- Set `duration_sec` on every visual whenever possible.
- For each scene, visual durations must sum to that scene's voiceover duration
  from the Whisper timing summary.
- Small rounding is acceptable, but target exact scene totals.
- Use longer holds for emotional, reflective, or revelatory lines.
- Use shorter cuts for lists, tension, movement, or quick factual turns.
- Avoid very short still-image durations unless the narration is moving quickly.
- If a scene has a single visual, its `duration_sec` should equal the scene
  voiceover duration.
- Timing belongs on visuals; never use `pace`."""


def _music_rules_section() -> str:
    return f"""Music and audio rules:
- Music should support the emotional arc, not fill silence.
- Every music cue should include `path`, `start_sec`, `volume_db`, `fade_in_sec`,
  and `fade_out_sec`.
- Use `duration_sec` for finite cues.
- Use `extend_to: end` when a cue should continue to the final frame.
- Use `loop: true` for final or long cues when the source may be shorter than
  the requested playback window.
- Omit `loop_count` for open-ended looping to the trimmed playback window.
- Use `loop_count` only when finite looping is intentional.
- `align`: one of {_inline_values(MUSIC_ALIGN_VALUES)}.
- `extend_to`: one of {_inline_values(MUSIC_EXTEND_TO_VALUES)}.
- Typical music volume under narration is around -8 to -18 dB depending on cue
  density; choose for intelligibility first."""


def _quality_bar_section() -> str:
    return """Final quality bar before answering:
- The manifest should feel like a professional edit decision list.
- Voiceover, visuals, transitions, music, and overlays should work together.
- Asset reuse must be intentional and story-driven.
- No invalid enum values.
- No missing visual durations unless absolutely unavoidable.
- No `pace` or `cue` fields.
- Return only YAML."""


def _response_format_section() -> str:
    return """Response format — return YAML matching this exact structure:

```yaml
version: 1
title: "Episode Title"
slug: episode-title
output:
  resolution: 1920x1080
  framerate: 30
  format: mp4
  codec: h264
  style: documentary          # standard | cinematic | documentary | shorts
  transition_dur_sec: 0.3

scenes:
  - id: scene-1
    voiceover: assets/voiceover/scene-1.mp3
    transition_in: fade        # cut | fade | dissolve | wipe_left | wipe_right | slide_left | slide_right
    visuals:
      - type: still
        path: assets/stills/example.png
        ken_burns: slow_zoom_in  # slow_zoom_in | slow_zoom_out | pan_left | pan_right | subtle_zoom_in | dramatic_zoom_in | hold | etc.
        duration_sec: 5.0
      - type: motion
        path: assets/motion/clip.mp4
        fit: trim                # loop | trim | stretch
        duration_sec: 3.0

audio:
  voiceover_gain_db: 0
  music:
    - path: assets/music/track.mp3
      volume_db: -18
      fade_in_sec: 2.0
      fade_out_sec: 3.0
      start_sec: 0.0
      extend_to: end           # duration | end
      loop: true
```

Build a complete manifest following this structure using the assets and timing above."""


def _inline_values(values) -> str:
    return ", ".join(f"`{value}`" for value in values)


def generate_manifest(
    video_dir: Path,
    settings: Settings,
    *,
    output_name: str = "manifest.generated.yaml",
) -> ManifestBuildResult:
    video_dir = Path(video_dir)
    if settings.agent.api_key is None:
        raise ManifestBuilderError(
            "manifest agent requires settings.agent.api_key or ANTHROPIC_API_KEY"
        )

    prompt = build_manifest_prompt(video_dir)
    payload = _call_manifest_agent(prompt, settings=settings)
    output_path = video_dir / output_name
    _validate_and_write(payload, output_path)
    return ManifestBuildResult(
        output_path=output_path,
        notes=[f"wrote generated manifest: {output_path.name}"],
    )


def _read_prompt_sections(video_dir: Path) -> str:
    candidates = [
        ("voiceover", video_dir / "assets" / "voiceover" / "prompt.md"),
        ("stills", video_dir / "assets" / "stills" / "prompt.md"),
        ("music", video_dir / "assets" / "music" / "prompt.md"),
    ]
    lines: list[str] = []
    for label, path in candidates:
        if not path.exists():
            lines.append(f"## {label}\n(missing {path.relative_to(video_dir).as_posix()})")
            continue
        lines.append(
            f"## {label}\n```markdown\n{path.read_text(encoding='utf-8')}\n```"
        )
    return "\n\n".join(lines)


def _asset_inventory(video_dir: Path) -> str:
    roots = [
        video_dir / "assets" / "voiceover",
        video_dir / "assets" / "stills",
        video_dir / "assets" / "motion",
        video_dir / "assets" / "music",
    ]
    channel = video_dir.parent.parent if video_dir.parent.name == "videos" else None
    if channel is not None:
        roots.append(channel / "brand")

    entries: list[str] = []
    for root in roots:
        if not root.exists():
            continue
        for path in sorted(p for p in root.rglob("*") if p.is_file()):
            try:
                rel = path.relative_to(video_dir).as_posix()
            except ValueError:
                rel = path.relative_to(video_dir.parent.parent).as_posix()
                rel = f"../../{rel}"
            entries.append(f"- {rel}")
    return "\n".join(entries) if entries else "(no assets found)"


def _whisper_summary(video_dir: Path) -> str:
    cache_dir = video_dir / "cache" / "whisper"
    if not cache_dir.exists():
        return "(no cache/whisper directory found)"

    blocks: list[str] = []
    for cache_file in sorted(cache_dir.glob("*.transcription.json")):
        try:
            data = json.loads(cache_file.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            blocks.append(f"## {cache_file.name}\n(unreadable: {exc})")
            continue
        words = data.get("words", [])
        if not words:
            blocks.append(f"## {cache_file.name}\n(no words)")
            continue
        blocks.append(f"## {cache_file.name}\n{_sentence_lines(words)}")
    return "\n\n".join(blocks) if blocks else "(no Whisper cache files found)"


def _sentence_lines(words: list[dict[str, Any]]) -> str:
    lines: list[str] = []
    current: list[str] = []
    start: float | None = None
    end = 0.0
    for raw in words:
        text = str(raw.get("text", "")).strip()
        if not text:
            continue
        if start is None:
            start = float(raw.get("start", 0.0))
        end = float(raw.get("end", start))
        current.append(text)
        if text[-1:] in {".", "?", "!"}:
            lines.append(f"- {start:.2f}-{end:.2f}: {' '.join(current)}")
            current = []
            start = None
    if current:
        lines.append(f"- {(start or 0.0):.2f}-{end:.2f}: {' '.join(current)}")
    return "\n".join(lines)


_MANIFEST_TOOL_NAME = "submit_manifest"
_MANIFEST_TOOL_DESCRIPTION = (
    "Submit the completed Obify video manifest. Provide every required field — "
    "this is the canonical record of the producer's decisions for this episode."
)


def _manifest_tool_schema() -> dict:
    return ManifestModel.model_json_schema()


def _call_manifest_agent(prompt: str, *, settings: Settings) -> dict:
    try:
        import anthropic
    except ImportError as exc:
        raise ManifestBuilderError(
            "the anthropic package is required for manifest generation"
        ) from exc

    client = anthropic.Anthropic(api_key=settings.agent.api_key)
    try:
        # tool_choice pins to one tool, so the SDK returns exactly one tool_use block.
        response = client.messages.create(
            model=settings.agent.model,
            max_tokens=12000,
            tools=[{
                "name": _MANIFEST_TOOL_NAME,
                "description": _MANIFEST_TOOL_DESCRIPTION,
                "input_schema": _manifest_tool_schema(),
            }],
            tool_choice={"type": "tool", "name": _MANIFEST_TOOL_NAME},
            messages=[{"role": "user", "content": prompt}],
        )
    except Exception as exc:
        raise ManifestBuilderError(f"manifest agent call failed: {exc}") from exc

    for block in response.content:
        if getattr(block, "type", None) != "tool_use":
            continue
        if getattr(block, "name", None) != _MANIFEST_TOOL_NAME:
            continue
        payload = getattr(block, "input", None)
        if not isinstance(payload, dict):
            raise ManifestBuilderError(
                "manifest agent tool_use block had no input dict"
            )
        return payload

    raise ManifestBuilderError("manifest agent did not return a tool_use block")


def _validate_and_write(payload: dict, output_path: Path) -> None:
    try:
        model = ManifestModel.model_validate(payload)
    except ValidationError as exc:
        raise ManifestBuilderError(
            f"generated manifest did not validate: {exc}"
        ) from exc
    output_path.write_text(
        yaml.safe_dump(
            model.model_dump(mode="json", exclude_none=True),
            sort_keys=False,
            allow_unicode=True,
        ),
        encoding="utf-8",
    )
