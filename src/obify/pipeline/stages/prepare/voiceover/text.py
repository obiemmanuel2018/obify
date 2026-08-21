from __future__ import annotations

from pathlib import Path

from obify.domain import ScriptPlan


def is_text_voiceover(path: Path) -> bool:
    return path.name.endswith(".fake.txt") or path.suffix.lower() == ".txt"


def estimate_script_duration(script: ScriptPlan) -> float:
    segment_durations = [
        segment.estimated_duration_sec
        if segment.estimated_duration_sec is not None
        else max(3.0, len(segment_voiceover_text(segment).split()) / 2.6)
        for segment in script.segments
    ]
    if not segment_durations:
        return 0.0
    pause_total = max(0, len(segment_durations) - 1) * 0.35
    return round(sum(segment_durations) + pause_total, 2)


def voiceover_text(script: ScriptPlan) -> str:
    chunk_tts = (
        script.metadata.get("voiceover_chunk_tts_text")
        if isinstance(script.metadata, dict)
        else None
    )
    if isinstance(chunk_tts, str) and chunk_tts.strip():
        return chunk_tts.strip()
    return "\n\n".join(segment_voiceover_text(segment) for segment in script.segments)


def segment_voiceover_text(segment) -> str:
    value = segment.metadata.get("tts_text") if isinstance(segment.metadata, dict) else None
    if isinstance(value, str) and value.strip():
        return value.strip()
    return segment.text
