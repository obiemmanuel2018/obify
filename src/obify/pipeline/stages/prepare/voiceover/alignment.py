from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

from obify.domain import VoiceoverAlignment, VoiceoverAlignmentSegment


def retime_alignment(
    alignment: VoiceoverAlignment,
    *,
    speed_multiplier: float,
    duration_sec: float,
) -> VoiceoverAlignment:
    segments: list[VoiceoverAlignmentSegment] = []
    for segment in alignment.segments:
        metadata = dict(segment.metadata)
        word_timings = metadata.get("word_timings")
        if isinstance(word_timings, (list, tuple)):
            metadata["word_timings"] = tuple(
                {
                    **word,
                    "start_sec": round(float(word["start_sec"]) / speed_multiplier, 3),
                    "end_sec": round(float(word["end_sec"]) / speed_multiplier, 3),
                }
                for word in word_timings
                if isinstance(word, dict)
                and "start_sec" in word
                and "end_sec" in word
            )
        metadata["speed_multiplier"] = speed_multiplier
        segments.append(
            replace(
                segment,
                start_sec=round(segment.start_sec / speed_multiplier, 3),
                end_sec=round(segment.end_sec / speed_multiplier, 3),
                metadata=metadata,
            )
        )
    return replace(
        alignment,
        duration_sec=duration_sec,
        segments=tuple(segments),
        metadata={**alignment.metadata, "speed_multiplier": speed_multiplier},
    )


def offset_alignment_segments(
    alignment: VoiceoverAlignment,
    *,
    offset_sec: float,
    chunk_id: str,
) -> tuple[VoiceoverAlignmentSegment, ...]:
    segments: list[VoiceoverAlignmentSegment] = []
    for segment in alignment.segments:
        metadata = dict(segment.metadata)
        metadata["voiceover_chunk_id"] = chunk_id
        metadata["chunk_offset_sec"] = round(offset_sec, 3)
        word_timings = metadata.get("word_timings")
        if isinstance(word_timings, (list, tuple)):
            metadata["word_timings"] = tuple(
                {
                    **word,
                    "start_sec": round(float(word.get("start_sec", 0.0)) + offset_sec, 3),
                    "end_sec": round(float(word.get("end_sec", 0.0)) + offset_sec, 3),
                }
                for word in word_timings
                if isinstance(word, dict)
            )
        segments.append(
            replace(
                segment,
                segment_id=f"{chunk_id}-{segment.segment_id}",
                start_sec=round(segment.start_sec + offset_sec, 3),
                end_sec=round(segment.end_sec + offset_sec, 3),
                metadata=metadata,
            )
        )
    return tuple(segments)


def forced_alignment_from_alignment(alignment: VoiceoverAlignment) -> dict[str, object]:
    words = [
        {
            "text": str(word["text"]),
            "start": float(word["start_sec"]),
            "end": float(word["end_sec"]),
        }
        for segment in alignment.segments
        for word in segment.metadata.get("word_timings", ())
        if isinstance(word, dict)
        and {"text", "start_sec", "end_sec"}.issubset(word)
    ]
    return {"words": words}


def write_alignment_sidecar_from_alignment(
    output_path: Path, alignment: VoiceoverAlignment
) -> None:
    words: list[dict] = []
    for segment in alignment.segments:
        for word in segment.metadata.get("word_timings", ()):
            if isinstance(word, dict) and {"text", "start_sec", "end_sec"}.issubset(word):
                words.append(
                    {
                        "text": str(word["text"]),
                        "start": float(word["start_sec"]),
                        "end": float(word["end_sec"]),
                    }
                )
    if not words:
        return
    sidecar = output_path.with_suffix(output_path.suffix + ".alignment.json")
    sidecar.write_text(
        json.dumps(
            {"forced_alignment": {"words": words}},
            indent=2,
            sort_keys=True,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )


def write_provider_alignment_sidecar(output_path: Path, metadata: dict) -> None:
    alignment = metadata.get("alignment") if isinstance(metadata, dict) else None
    forced_alignment = metadata.get("forced_alignment") if isinstance(metadata, dict) else None
    payload: dict[str, object] = {}
    if isinstance(alignment, dict):
        payload["alignment"] = alignment
    if isinstance(forced_alignment, dict):
        payload["forced_alignment"] = forced_alignment
    if not payload:
        return
    sidecar = output_path.with_suffix(output_path.suffix + ".alignment.json")
    sidecar.write_text(
        json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False), encoding="utf-8"
    )
