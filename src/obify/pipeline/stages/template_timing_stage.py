from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from obify.domain import (
    AssetRef,
    Clip,
    TemplateAssignment,
    TemplateTimingChunk,
    TemplateTimingPlan,
    TemplateTimingSlotFill,
)
from obify.pipeline.context import PipelineContext
from obify.pipeline.state import PipelineState


@dataclass(frozen=True)
class TemplateTimingStage:
    """Map voice-timed clips onto repeatable template render chunks."""

    name: str = "template_timing"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        if state.template_timing is not None and state.template_timing.chunks:
            return state
        if state.templates is None or not state.templates.assignments:
            return state.with_template_timing(TemplateTimingPlan(metadata={"stage": self.name, "chunk_count": 0}))
        clips = state.clips.clips if state.clips is not None else ()
        assets = state.assets.assets if state.assets is not None else ()
        chunks: list[TemplateTimingChunk] = []
        for assignment in state.templates.assignments:
            if assignment.renderer != "after_effects" or not assignment.scene_id:
                continue
            scene_clips = tuple(clip for clip in clips if clip.scene_id == assignment.scene_id)
            if not scene_clips:
                chunks.append(_fallback_chunk(assignment=assignment))
                continue
            chunks.extend(_chunks_for_assignment(assignment=assignment, clips=scene_clips, assets=assets))
        return state.with_template_timing(
            TemplateTimingPlan(
                chunks=tuple(chunks),
                metadata={
                    "stage": self.name,
                    "chunk_count": len(chunks),
                    "timing_source": "voiceover_clip_plan",
                    "template_renderer": "after_effects",
                },
            )
        )


def _chunks_for_assignment(
    *,
    assignment: TemplateAssignment,
    clips: tuple[Clip, ...],
    assets: tuple[AssetRef, ...],
) -> tuple[TemplateTimingChunk, ...]:
    visual_slots = tuple(fill for fill in assignment.slot_fills if fill.kind in {"image", "video"})
    if not visual_slots:
        return (_fallback_chunk(assignment=assignment, clips=clips),)
    slot_capacity = max(1, len(visual_slots))
    chunk_count = max(1, math.ceil(len(clips) / slot_capacity))
    chunks: list[TemplateTimingChunk] = []
    template_slot_windows = _slot_windows(assignment)
    for chunk_index in range(chunk_count):
        chunk_clips = clips[chunk_index * slot_capacity : (chunk_index + 1) * slot_capacity]
        if not chunk_clips:
            continue
        slot_fills: list[TemplateTimingSlotFill] = []
        for slot_index, slot_fill in enumerate(visual_slots):
            clip = chunk_clips[slot_index % len(chunk_clips)]
            asset = _asset_for_clip(assets, clip, preferred_kind=slot_fill.kind)
            value = asset.path if asset is not None else slot_fill.value
            asset_id = asset.asset_id if asset is not None else slot_fill.asset_id
            template_start, template_end = template_slot_windows.get(slot_fill.slot_id, (None, None))
            slot_fills.append(
                TemplateTimingSlotFill(
                    slot_id=slot_fill.slot_id,
                    kind=slot_fill.kind,
                    value=value,
                    asset_id=asset_id,
                    clip_id=clip.clip_id,
                    voice_start_sec=clip.start_sec,
                    voice_end_sec=clip.end_sec,
                    template_start_sec=template_start,
                    template_end_sec=template_end,
                    confidence=0.85 if asset is not None else slot_fill.confidence,
                )
            )
        chunks.append(
            TemplateTimingChunk(
                chunk_id=f"{assignment.scene_id}-ae-chunk-{chunk_index + 1:03d}",
                scene_id=assignment.scene_id,
                template_id=assignment.template_id,
                renderer=assignment.renderer,
                assignment_id=assignment.assignment_id,
                render_comp=_string_or_none(assignment.metadata.get("entry_comp"))
                or _string_or_none(assignment.metadata.get("render_comp")),
                start_sec=chunk_clips[0].start_sec,
                end_sec=chunk_clips[-1].end_sec,
                slot_fills=tuple(slot_fills),
                clip_ids=tuple(clip.clip_id for clip in chunk_clips),
                repeat_index=chunk_index + 1,
                metadata={
                    "stage": "template_timing",
                    "slot_capacity": slot_capacity,
                    "chunk_count_for_scene": chunk_count,
                    "voice_timing_source": "clip_plan",
                    "template_timing_strategy": "repeat_template_grammar",
                    "template_role": assignment.metadata.get("template_role"),
                    "template_duration_sec": assignment.metadata.get("template_duration_sec"),
                },
            )
        )
    return tuple(chunks)


def _fallback_chunk(
    *,
    assignment: TemplateAssignment,
    clips: tuple[Clip, ...] = (),
) -> TemplateTimingChunk:
    start_sec = clips[0].start_sec if clips else 0.0
    end_sec = clips[-1].end_sec if clips else float(assignment.metadata.get("template_duration_sec") or 0.1)
    return TemplateTimingChunk(
        chunk_id=f"{assignment.scene_id or 'scene'}-ae-chunk-001",
        scene_id=assignment.scene_id or "",
        template_id=assignment.template_id,
        renderer=assignment.renderer,
        assignment_id=assignment.assignment_id,
        render_comp=_string_or_none(assignment.metadata.get("entry_comp")) or _string_or_none(assignment.metadata.get("render_comp")),
        start_sec=start_sec,
        end_sec=end_sec,
        slot_fills=tuple(
            TemplateTimingSlotFill(
                slot_id=fill.slot_id,
                kind=fill.kind,
                value=fill.value,
                asset_id=fill.asset_id,
                confidence=fill.confidence,
            )
            for fill in assignment.slot_fills
        ),
        clip_ids=tuple(clip.clip_id for clip in clips),
        metadata={"stage": "template_timing", "template_timing_strategy": "scene_assignment_fallback"},
    )


def _asset_for_clip(assets: tuple[AssetRef, ...], clip: Clip, *, preferred_kind: str) -> AssetRef | None:
    for asset in assets:
        if asset.scene_id == clip.scene_id and asset.metadata.get("clip_id") == clip.clip_id and asset.kind == preferred_kind:
            return asset
    if preferred_kind == "image":
        for asset in assets:
            if asset.scene_id == clip.scene_id and asset.metadata.get("clip_id") == clip.clip_id and asset.kind == "video":
                return asset
    for asset in assets:
        if asset.scene_id == clip.scene_id and asset.metadata.get("clip_id") == clip.clip_id:
            return asset
    return None


def _slot_windows(assignment: TemplateAssignment) -> dict[str, tuple[float | None, float | None]]:
    raw = assignment.metadata.get("slot_timings")
    if not isinstance(raw, dict):
        return {}
    windows: dict[str, tuple[float | None, float | None]] = {}
    for slot_id, value in raw.items():
        if not isinstance(slot_id, str) or not isinstance(value, dict):
            continue
        windows[slot_id] = (_float_or_none(value.get("start_sec")), _float_or_none(value.get("end_sec")))
    return windows


def _string_or_none(value: object) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _float_or_none(value: object) -> float | None:
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None
