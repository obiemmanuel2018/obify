"""Pace strategy: LLM aligns clip descriptions to transcript spans."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, TYPE_CHECKING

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

Return a JSON array — and ONLY a JSON array — with one object per visual, in order:
[
  {{"visual": 0, "start": 0.0, "end": <seconds>, "ken_burns": "slow_zoom_in"}},
  {{"visual": 1, "start": <seconds>, "end": <seconds>, "ken_burns": null}},
  ...
]

Rules:
- Times are in seconds, fractional values OK.
- visual 0 starts at 0.0.
- The last visual ends exactly at {scene_duration:.2f}.
- Visuals are non-overlapping and contiguous (visual N's end equals visual N+1's start).
- Use the transcript's word timestamps as cut anchors — pick natural narrative beats so each visual covers a coherent passage.
- No prose, no markdown, no explanation. JSON only.

For stills, also pick a ken_burns motion preset that matches the emotional weight
of the description. Choose from this exact list:
{ken_burns_options}

For motion clips set ken_burns to null (they don't use ken_burns).

Ken_burns guidance:
- subtle_*  → quiet, intimate, contemplative beats
- dramatic_*  → reveals, climaxes, emphatic moments
- *_hold / *_settle  → motion lands early, freezes for a beat (use sparingly)
- pan_up / pan_down → vertical subjects (sky, scrolls, towers, ground)
- hold → no motion at all (rare; use for punchline beats or end-card-like stills)
- slow_zoom_in / slow_zoom_out / pan_left / pan_right → safe defaults when nothing else fits
"""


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
    from obify.core.models import KEN_BURNS_VARIANTS
    return _PROMPT_TEMPLATE.format(
        scene_duration=scene_duration,
        transcript_lines=_format_transcript(transcription),
        visuals_block=_format_visuals(scene),
        ken_burns_options=", ".join(KEN_BURNS_VARIANTS),
    )


_JSON_ARRAY_RE = re.compile(r"\[[\s\S]*\]")


def _extract_json(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        text = text.split("```", 2)[1]
        if text.startswith("json"):
            text = text[4:].lstrip()
    m = _JSON_ARRAY_RE.search(text)
    if not m:
        raise AgentResponseError(f"response is not valid JSON: {text[:200]}")
    return m.group(0)


def _parse_response(text: str, scene: "Scene", scene_duration: float) -> PaceResult:
    from obify.core.models import KEN_BURNS_VARIANTS
    raw = _extract_json(text)
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as e:
        raise AgentResponseError(f"response is not valid JSON: {e}") from e
    if not isinstance(data, list) or len(data) != len(scene.visuals):
        raise AgentResponseError(
            f"response missing entries: expected {len(scene.visuals)}, got "
            f"{len(data) if isinstance(data, list) else type(data).__name__}"
        )

    starts: list[float] = []
    ends: list[float] = []
    ken_burns: list[str | None] = []
    for entry in data:
        try:
            starts.append(float(entry["start"]))
            ends.append(float(entry["end"]))
        except (KeyError, ValueError, TypeError) as e:
            raise AgentResponseError(f"malformed entry: {entry!r}") from e
        kb = entry.get("ken_burns") if isinstance(entry, dict) else None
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
    response = client.messages.create(
        model=model,
        max_tokens=4096,
        messages=[{"role": "user", "content": prompt}],
    )
    text = response.content[0].text
    result = _parse_response(text, scene, scene_duration)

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
