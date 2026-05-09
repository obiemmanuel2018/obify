"""Pace strategy: LLM aligns clip descriptions to transcript spans."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import TYPE_CHECKING

from obify.core.pace import PaceResult, register_pace_strategy

if TYPE_CHECKING:
    from obify.core.models import Scene
    from obify.core.settings import Settings
    from obify.core.transcription import Transcription


class AgentResponseError(Exception):
    """Raised when the LLM response can't be parsed or validated."""


_PROMPT_TEMPLATE = """You are aligning visual clips to a voiceover transcript for a video editor.

The voiceover is {scene_duration:.2f} seconds long. Below is the word-level transcript with start/end timestamps in seconds.

Transcript (one word per line, format: start_sec end_sec text):
{transcript_lines}

Visuals to align (in playback order — visual N must end no later than visual N+1 starts):
{visuals_block}

Call the `submit_alignment` tool with one entry per visual:
- visual 0 starts at 0.0
- the last visual ends exactly at {scene_duration:.2f}
- visuals are contiguous and non-overlapping (visual N's end equals visual N+1's start)
- pick natural narrative beats from the transcript word timestamps as cut anchors

Timing anchors in descriptions: when a visual's description includes a phrase
in single quotes (e.g. "covers 'Without these two women'"), that phrase is the
intended timing anchor — find it in the transcript and align the visual so its
span covers those words. The visual's start should be at or just before the
quoted phrase's first word; its end should land at the next visual's anchor (or
the next natural beat). Visuals without an explicit quoted anchor (typically
the last shot of a section) absorb the remaining time.

For stills, choose a ken_burns preset that matches the emotional weight of the description.
For motion clips, set ken_burns to null.

Ken_burns guidance:
- subtle_*  → quiet, intimate, contemplative beats
- dramatic_*  → reveals, climaxes, emphatic moments
- *_hold / *_settle  → motion lands early, freezes for a beat (use sparingly)
- pan_up / pan_down → vertical subjects (sky, scrolls, towers, ground)
- hold → no motion at all (rare; use for punchline beats or end-card-like stills)
- slow_zoom_in / slow_zoom_out / pan_left / pan_right → safe defaults when nothing else fits
"""


def _alignment_tool_schema() -> dict:
    """Build the tool schema for the alignment response.

    The schema enforces the visuals array shape and the ken_burns enum at the
    model level, eliminating brittle JSON-extraction parsing.
    """
    from obify.core.models import KEN_BURNS_VARIANTS
    return {
        "name": "submit_alignment",
        "description": (
            "Submit timing (start/end seconds) and ken_burns motion preset for "
            "each visual in playback order. Visuals must be contiguous and "
            "non-overlapping; visual 0 starts at 0.0; the last visual ends at "
            "the scene's full duration. Use null ken_burns for motion clips."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "visuals": {
                    "type": "array",
                    "description": "One entry per visual, in playback order.",
                    "items": {
                        "type": "object",
                        "properties": {
                            "start": {
                                "type": "number",
                                "description": "Start time in seconds.",
                            },
                            "end": {
                                "type": "number",
                                "description": "End time in seconds.",
                            },
                            "ken_burns": {
                                "type": ["string", "null"],
                                "enum": [*KEN_BURNS_VARIANTS, None],
                                "description": (
                                    "Motion preset for stills; null for motion clips."
                                ),
                            },
                        },
                        "required": ["start", "end", "ken_burns"],
                    },
                },
            },
            "required": ["visuals"],
        },
    }


def _format_transcript(transcription: "Transcription") -> str:
    return "\n".join(
        f"{w.start:.2f} {w.end:.2f} {w.text}"
        for w in transcription.words
    )


def _format_visuals(scene: "Scene") -> str:
    from obify.core.models import StillVisual
    lines = []
    for i, vc in enumerate(scene.visuals):
        desc = vc.description or "(no description)"
        vtype = "still" if isinstance(vc.visual, StillVisual) else "motion"
        lines.append(f"  visual {i} ({vtype}): {desc}")
    return "\n".join(lines)


def _build_prompt(scene: "Scene", transcription: "Transcription",
                   scene_duration: float) -> str:
    return _PROMPT_TEMPLATE.format(
        scene_duration=scene_duration,
        transcript_lines=_format_transcript(transcription),
        visuals_block=_format_visuals(scene),
    )


def _parse_response(data: dict, scene: "Scene", scene_duration: float) -> PaceResult:
    """Validate the schema-conformant tool input and return PaceResult.

    Schema guarantees structure (visuals: list of objects with start/end/ken_burns).
    This function checks semantics: count matches, ken_burns valid (defensive),
    monotonic + non-overlapping spans.
    """
    from obify.core.models import KEN_BURNS_VARIANTS

    visuals = data.get("visuals") if isinstance(data, dict) else None
    if not isinstance(visuals, list) or len(visuals) != len(scene.visuals):
        raise AgentResponseError(
            f"response missing entries: expected {len(scene.visuals)}, got "
            f"{len(visuals) if isinstance(visuals, list) else type(visuals).__name__}"
        )

    starts: list[float] = []
    ends: list[float] = []
    ken_burns: list[str | None] = []
    for entry in visuals:
        try:
            starts.append(float(entry["start"]))
            ends.append(float(entry["end"]))
        except (KeyError, ValueError, TypeError) as e:
            raise AgentResponseError(f"malformed entry: {entry!r}") from e

        kb = entry.get("ken_burns") if isinstance(entry, dict) else None
        # Defensive: schema enum should already enforce, but check anyway
        if kb is not None and kb not in KEN_BURNS_VARIANTS:
            raise AgentResponseError(
                f"unknown ken_burns {kb!r} at index {len(ken_burns)}; "
                f"must be one of {KEN_BURNS_VARIANTS}"
            )
        ken_burns.append(kb)

    for i in range(1, len(starts)):
        if starts[i] < ends[i - 1] - 0.01:
            raise AgentResponseError(
                f"entries not monotonic / out of order at index {i}: "
                f"start {starts[i]} < previous end {ends[i - 1]}"
            )

    return PaceResult(
        durations=[e - s for s, e in zip(starts, ends)],
        ken_burns=ken_burns,
    )


def _hash_inputs(transcription: "Transcription", scene: "Scene", model: str) -> str:
    payload = {
        "transcript": [(w.start, w.end, w.text) for w in transcription.words],
        "descriptions": [vc.description for vc in scene.visuals],
        "model": model,
    }
    blob = json.dumps(payload, sort_keys=True).encode()
    return hashlib.sha256(blob).hexdigest()[:16]


def _cache_path(voiceover_path: Path, key: str) -> Path:
    return voiceover_path.parent / f"{voiceover_path.stem}.agent-{key}.json"


def _anthropic_client(api_key: str):
    import anthropic
    return anthropic.Anthropic(api_key=api_key)


def compute_durations(
    scene: "Scene",
    transcription: "Transcription",
    scene_duration: float,
    settings: "Settings",
) -> PaceResult:
    if settings is None or settings.agent.api_key is None:
        raise AgentResponseError(
            "pace: agent requires an Anthropic api_key in settings.agent or "
            "the ANTHROPIC_API_KEY environment variable"
        )

    model = settings.agent.model
    cache_key = _hash_inputs(transcription, scene, model)
    cache_file = _cache_path(scene.voiceover_path, cache_key)

    if cache_file.exists():
        try:
            cached = json.loads(cache_file.read_text(encoding="utf-8"))
            if cached.get("key") == cache_key:
                return PaceResult(
                    durations=[float(d) for d in cached["durations"]],
                    ken_burns=cached.get("ken_burns"),
                )
        except (json.JSONDecodeError, KeyError, TypeError, ValueError):
            pass

    client = _anthropic_client(settings.agent.api_key)
    prompt = _build_prompt(scene, transcription, scene_duration)
    tool = _alignment_tool_schema()
    response = client.messages.create(
        model=model,
        max_tokens=4096,
        tools=[tool],
        tool_choice={"type": "tool", "name": "submit_alignment"},
        messages=[{"role": "user", "content": prompt}],
    )

    tool_block = next(
        (b for b in response.content if getattr(b, "type", None) == "tool_use"),
        None,
    )
    if tool_block is None:
        raise AgentResponseError(
            f"model returned no tool_use block; got types: "
            f"{[getattr(b, 'type', '?') for b in response.content]}"
        )

    result = _parse_response(tool_block.input, scene, scene_duration)

    cache_file.write_text(
        json.dumps({
            "key": cache_key,
            "durations": result.durations,
            "ken_burns": result.ken_burns,
        }, indent=2),
        encoding="utf-8",
    )
    return result


register_pace_strategy("agent", compute_durations)
