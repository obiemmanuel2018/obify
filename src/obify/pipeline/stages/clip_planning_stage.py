from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from obify.agents import AgentContractError, AgentInput, AgentRegistry, validated_intent
from obify.domain import Clip, ClipPlan, ScenePlan, ScriptSegment, TimingCue
from obify.pipeline.context import PipelineContext
from obify.pipeline.state import PipelineState


DEFAULT_MAX_CLIP_DURATION_SEC = 7.0
DEFAULT_MIN_CLIP_DURATION_SEC = 2.0


@dataclass(frozen=True)
class ClipPlanningStage:
    """Split voiceover-timed scenes into production-ready visual clips."""

    agents: AgentRegistry | None = None
    name: str = "clip_planning"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        if state.clips is not None and state.clips.clips:
            return state

        script = state.require_script()
        timing = state.require_timing()
        if not timing.cues:
            raise ValueError("ClipPlanningStage requires voiceover-backed timing cues.")

        density = _clip_density_settings(context.settings)
        scenes_by_id = {scene.scene_id: scene for scene in state.scenes}
        segments_by_id = {segment.segment_id: segment for segment in script.segments}
        clips: list[Clip] = []
        for cue_index, cue in enumerate(timing.cues, start=1):
            scene = scenes_by_id.get(cue.scene_id)
            segment = segments_by_id.get(cue.script_segment_id or "")
            clips.extend(
                _clips_from_cue(
                    cue=cue,
                    cue_index=cue_index,
                    scene=scene,
                    segment=segment,
                    agent_result=_agent_clip_intent(self.agents, cue=cue, scene=scene, segment=segment),
                    max_clip_duration_sec=density["max_clip_duration_sec"],
                )
            )

        plan = ClipPlan(
            clips=tuple(clips),
            source="voiceover_alignment",
            metadata={
                "stage": self.name,
                "timing_duration_sec": timing.duration_sec,
                "timing_cue_count": len(timing.cues),
                "clip_count": len(clips),
                "max_clip_duration_sec": density["max_clip_duration_sec"],
                "min_clip_duration_sec": density["min_clip_duration_sec"],
                "draft_asset_decision_plan": True,
                "draft_template_usage_plan": True,
            },
        )
        return state.with_clips(plan)


def _clips_from_cue(
    *,
    cue: TimingCue,
    cue_index: int,
    scene: ScenePlan | None,
    segment: ScriptSegment | None,
    agent_result: dict[str, Any],
    max_clip_duration_sec: float,
) -> tuple[Clip, ...]:
    chunks = _narration_chunks(
        cue.text or (segment.text if segment else "") or (scene.narration if scene else ""),
        duration_sec=cue.duration_sec,
        max_clip_duration_sec=max_clip_duration_sec,
    )
    word_anchored_spans = _allocate_word_anchored_spans(cue, chunks)
    spans = word_anchored_spans or _allocate_spans(cue.start_sec, cue.end_sec, chunks)
    anchor_source = "elevenlabs_word_alignment" if word_anchored_spans else "proportional_text_allocation"
    scene_id = cue.scene_id
    metadata = _merged_direction_metadata(scene=scene, segment=segment, cue=cue)
    visual_brief_override = _clean_optional(agent_result.get("visual_brief"))
    motion_style = _clean_optional(agent_result.get("motion_style")) or metadata.get("motion_style") or "slow_push"
    template_role = _clean_optional(agent_result.get("template_role")) or _template_role(metadata, scene=scene)
    kind = _clip_kind(template_role=template_role, metadata=metadata)

    clips: list[Clip] = []
    for chunk_index, (chunk, span) in enumerate(zip(chunks, spans, strict=True), start=1):
        clip_id = f"{scene_id}-clip-{cue_index:02d}-{chunk_index:02d}"
        visual_brief = visual_brief_override or _visual_brief(
            scene=scene,
            segment=segment,
            narration=chunk,
            metadata=metadata,
        )
        clips.append(
            Clip(
                clip_id=clip_id,
                scene_id=scene_id,
                start_sec=span[0],
                end_sec=span[1],
                kind=kind,
                narration=chunk,
                visual_brief=visual_brief,
                character_ids=_character_ids(metadata),
                template_role=template_role,
                motion_style=str(motion_style),
                asset_request_ids=(f"visual-{clip_id}",),
                metadata={
                    **metadata,
                    "cue_id": cue.cue_id,
                    "cue_index": cue_index,
                    "clip_index": chunk_index,
                    "clip_count_for_cue": len(chunks),
                    "anchor_source": anchor_source,
                    "script_segment_id": cue.script_segment_id,
                    "asset_decision_requirements": {
                        "prefer_existing_media": True,
                        "prefer_cached_generation": True,
                        "generate_only_if_no_suitable_asset": True,
                    },
                    "template_usage_requirements": {
                        "template_role": template_role,
                        "respect_composition_hints": True,
                    },
                },
            )
        )
    return tuple(clips)


def _agent_clip_intent(
    agents: AgentRegistry | None,
    *,
    cue: TimingCue,
    scene: ScenePlan | None,
    segment: ScriptSegment | None,
) -> dict[str, Any]:
    if agents is None or agents.get("visual_director") is None:
        return {}
    result = agents.run(
        AgentInput(
            role="visual_director",
            task="Create timed clip-level visual direction from voiceover timing.",
            context={
                "scene_id": cue.scene_id,
                "scene_title": scene.title if scene else None,
                "scene_role": scene.role if scene else None,
                "script_segment_id": cue.script_segment_id,
                "narration": cue.text,
                "visual_anchor": (segment.metadata.get("visual_anchor") if segment else None),
                "character_ids": (segment.metadata.get("character_ids") if segment else ()),
                "start_sec": cue.start_sec,
                "end_sec": cue.end_sec,
            },
            constraints=(
                "match the spoken narration span",
                "avoid readable text in generated imagery",
                "preserve recurring character continuity",
                "respect future template composition",
            ),
        )
    )
    try:
        return validated_intent(result, role="visual_director", allow_empty=True)
    except AgentContractError:
        return {}


def _narration_chunks(text: str, *, duration_sec: float, max_clip_duration_sec: float) -> tuple[str, ...]:
    cleaned = " ".join(text.split())
    if not cleaned:
        return ("Untitled narration span.",)
    sentence_chunks = tuple(chunk.strip() for chunk in re.split(r"(?<=[.!?;])\s+", cleaned) if chunk.strip())
    chunks = sentence_chunks or (cleaned,)
    expanded: list[str] = []
    for chunk in chunks:
        words = chunk.split()
        if len(words) <= 28:
            expanded.append(chunk)
            continue
        for start in range(0, len(words), 24):
            expanded.append(" ".join(words[start : start + 24]))
    target_count = max(1, round(duration_sec / max_clip_duration_sec))
    if target_count < len(expanded):
        expanded = list(_merge_evenly(tuple(expanded), target_count))
    if target_count > len(expanded):
        expanded = list(_split_evenly(cleaned, target_count))
    return tuple(expanded)


def _clip_density_settings(settings: dict[str, Any]) -> dict[str, float]:
    raw = settings.get("clip_planning")
    raw_settings = raw if isinstance(raw, dict) else settings
    max_duration = _float_setting(
        raw_settings.get("max_clip_duration_sec"),
        default=DEFAULT_MAX_CLIP_DURATION_SEC,
        minimum=DEFAULT_MIN_CLIP_DURATION_SEC,
        maximum=20.0,
    )
    min_duration = _float_setting(
        raw_settings.get("min_clip_duration_sec"),
        default=DEFAULT_MIN_CLIP_DURATION_SEC,
        minimum=1.0,
        maximum=max_duration,
    )
    return {
        "max_clip_duration_sec": max_duration,
        "min_clip_duration_sec": min_duration,
    }


def _allocate_spans(start_sec: float, end_sec: float, chunks: tuple[str, ...]) -> tuple[tuple[float, float], ...]:
    duration = max(0.0, end_sec - start_sec)
    if not chunks:
        return ((round(start_sec, 3), round(end_sec, 3)),)
    weights = [max(1, len(chunk.split())) for chunk in chunks]
    total_weight = sum(weights)
    cursor = start_sec
    spans: list[tuple[float, float]] = []
    for index, weight in enumerate(weights, start=1):
        if index == len(weights):
            next_cursor = end_sec
        else:
            next_cursor = cursor + (duration * (weight / total_weight))
        spans.append((round(cursor, 3), round(next_cursor, 3)))
        cursor = next_cursor
    return tuple(spans)


def _allocate_word_anchored_spans(cue: TimingCue, chunks: tuple[str, ...]) -> tuple[tuple[float, float], ...]:
    """Anchor each visual handoff to the real ElevenLabs word timeline when present."""
    raw_words = cue.metadata.get("word_timings")
    if not isinstance(raw_words, (tuple, list)) or not raw_words:
        return ()
    words: list[tuple[float, float]] = []
    for raw_word in raw_words:
        if not isinstance(raw_word, dict):
            return ()
        try:
            start_sec = float(raw_word["start_sec"])
            end_sec = float(raw_word["end_sec"])
        except (KeyError, TypeError, ValueError):
            return ()
        if end_sec < start_sec:
            return ()
        words.append((start_sec, end_sec))
    if not words:
        return ()

    word_counts = [len(re.findall(r"[A-Za-z0-9']+", chunk)) for chunk in chunks]
    if not word_counts or sum(word_counts) > len(words):
        return ()
    cursor = 0
    spans: list[tuple[float, float]] = []
    for index, word_count in enumerate(word_counts):
        next_cursor = min(len(words), cursor + max(1, word_count))
        if next_cursor <= cursor:
            return ()
        start = cue.start_sec if index == 0 else spans[-1][1]
        end = cue.end_sec if index == len(word_counts) - 1 else words[next_cursor - 1][1]
        if end <= start:
            return ()
        spans.append((round(start, 3), round(end, 3)))
        cursor = next_cursor
    return tuple(spans)


def _split_evenly(text: str, count: int) -> tuple[str, ...]:
    words = text.split()
    if count <= 1 or len(words) <= count:
        return (text,)
    size = max(1, round(len(words) / count))
    return tuple(" ".join(words[index : index + size]) for index in range(0, len(words), size) if words[index : index + size])


def _merge_evenly(chunks: tuple[str, ...], count: int) -> tuple[str, ...]:
    if count <= 1:
        return (" ".join(chunks),)
    if len(chunks) <= count:
        return chunks
    merged: list[str] = []
    for index in range(count):
        start = round(index * len(chunks) / count)
        end = round((index + 1) * len(chunks) / count)
        selected = chunks[start:end] or chunks[start : start + 1]
        merged.append(" ".join(selected))
    return tuple(item for item in merged if item)


def _float_setting(value: Any, *, default: float, minimum: float, maximum: float) -> float:
    if isinstance(value, (int, float)):
        candidate = float(value)
    elif isinstance(value, str) and value.strip():
        try:
            candidate = float(value)
        except ValueError:
            return default
    else:
        return default
    return max(minimum, min(maximum, candidate))


def _merged_direction_metadata(
    *,
    scene: ScenePlan | None,
    segment: ScriptSegment | None,
    cue: TimingCue,
) -> dict[str, Any]:
    metadata: dict[str, Any] = {}
    if scene is not None:
        metadata.update(scene.metadata)
        metadata["scene_title"] = scene.title
        metadata["scene_role"] = scene.role
        metadata["desired_template_tags"] = scene.desired_template_tags
    if segment is not None:
        metadata.update(segment.metadata)
        metadata["script_segment_kind"] = segment.kind
    metadata.update(cue.metadata)
    return metadata


def _visual_brief(
    *,
    scene: ScenePlan | None,
    segment: ScriptSegment | None,
    narration: str,
    metadata: dict[str, Any],
) -> str:
    parts = [
        _clean_optional(metadata.get("visual_anchor")),
        _clean_optional(metadata.get("image_prompt")),
        scene.title if scene else None,
        narration,
    ]
    if segment is not None and segment.metadata.get("source_notes"):
        parts.append(f"source context: {segment.metadata['source_notes']}")
    return ", ".join(str(part) for part in parts if part)


def _character_ids(metadata: dict[str, Any]) -> tuple[str, ...]:
    value = metadata.get("character_ids") or metadata.get("visible_characters") or ()
    if isinstance(value, str):
        return (value,)
    return tuple(str(item) for item in value)


def _template_role(metadata: dict[str, Any], *, scene: ScenePlan | None) -> str:
    tags = tuple(str(tag) for tag in metadata.get("template_tags") or metadata.get("desired_template_tags") or ())
    if metadata.get("title_card") or (scene is not None and scene.role == "intro"):
        return "opener"
    if metadata.get("lower_third") or "lower-third" in tags:
        return "lower-third"
    if "timeline" in tags or (scene is not None and scene.role == "timeline"):
        return "timeline"
    if "quote" in tags:
        return "quote-card"
    return "narration-visual"


def _clip_kind(*, template_role: str | None, metadata: dict[str, Any]) -> str:
    if template_role in {"opener", "lower-third", "timeline", "quote-card"}:
        return "template"
    if metadata.get("preferred_asset_kind") == "video":
        return "video"
    return "image"


def _clean_optional(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None
