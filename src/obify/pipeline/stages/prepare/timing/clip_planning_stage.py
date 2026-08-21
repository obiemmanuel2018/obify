from __future__ import annotations

from dataclasses import dataclass

from obify.agents import AgentRegistry
from obify.domain import Clip, ClipPlan, ScenePlan, ScriptSegment, TimingCue
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.contracts.state import PipelineState

from .clip_direction import (
    agent_clip_intent,
    character_ids,
    clip_kind,
    clip_purpose,
    clean_optional,
    merged_direction_metadata,
    motion_style_for_clip,
    visual_brief,
    visual_moment,
    viewer_takeaway,
)
from .clip_timing import (
    allocate_spans,
    allocate_word_anchored_spans,
    clip_density_settings,
    narration_chunk_plan,
)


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

        density = clip_density_settings(context.settings)
        scenes_by_id = {scene.scene_id: scene for scene in state.scenes}
        segments_by_id = {segment.segment_id: segment for segment in script.segments}
        clips: list[Clip] = []
        for cue_index, cue in enumerate(timing.cues, start=1):
            scene = scenes_by_id.get(cue.scene_id)
            segment = segments_by_id.get(cue.script_segment_id or "")
            clips.extend(
                _clips_from_cue(
                    context=context,
                    state=state,
                    agents=self.agents,
                    cue=cue,
                    cue_index=cue_index,
                    scene=scene,
                    segment=segment,
                    max_clip_duration_sec=density["max_clip_duration_sec"],
                    min_clip_duration_sec=density["min_clip_duration_sec"],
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
            },
        )
        return state.with_clips(plan)


def _clips_from_cue(
    *,
    context: PipelineContext,
    state: PipelineState,
    agents: AgentRegistry | None,
    cue: TimingCue,
    cue_index: int,
    scene: ScenePlan | None,
    segment: ScriptSegment | None,
    max_clip_duration_sec: float,
    min_clip_duration_sec: float,
) -> tuple[Clip, ...]:
    narration = cue.text or (segment.text if segment else "") or (scene.narration if scene else "")
    chunk_plan = narration_chunk_plan(
        narration,
        duration_sec=cue.duration_sec,
        max_clip_duration_sec=max_clip_duration_sec,
        min_clip_duration_sec=min_clip_duration_sec,
    )
    chunks = tuple(item["text"] for item in chunk_plan)
    word_spans = allocate_word_anchored_spans(cue, chunks)
    spans = word_spans or allocate_spans(cue.start_sec, cue.end_sec, chunks)
    anchor_source = "elevenlabs_word_alignment" if word_spans else "proportional_text_allocation"
    metadata = merged_direction_metadata(scene=scene, segment=segment, cue=cue)
    agent_result = agent_clip_intent(
        context,
        state,
        agents,
        cue=cue,
        scene=scene,
        segment=segment,
    )
    visual_brief_override = clean_optional(agent_result.get("visual_brief"))
    base_motion_style = (
        clean_optional(agent_result.get("motion_style"))
        or metadata.get("motion_style")
        or "slow_push"
    )

    clips: list[Clip] = []
    for chunk_index, (chunk, span) in enumerate(zip(chunks, spans, strict=True), start=1):
        chunk_info = chunk_plan[chunk_index - 1]
        clip_id = f"{cue.scene_id}-clip-{cue_index:02d}-{chunk_index:02d}"
        purpose = clip_purpose(
            chunk_index,
            len(chunks),
            narration=chunk,
            scene=scene,
            semantic_role=clean_optional(chunk_info.get("semantic_role")),
        )
        moment = visual_moment(
            scene=scene,
            segment=segment,
            metadata=metadata,
            narration=chunk,
            clip_index=chunk_index,
            clip_count=len(chunks),
            clip_purpose=purpose,
        )
        takeaway = viewer_takeaway(
            narration=chunk,
            visual_moment=moment,
            clip_purpose=purpose,
            metadata=metadata,
        )
        motion = motion_style_for_clip(
            str(base_motion_style),
            clip_purpose=purpose,
            clip_index=chunk_index,
            clip_count=len(chunks),
        )
        brief = visual_brief_override or visual_brief(
            scene=scene,
            segment=segment,
            narration=chunk,
            metadata=metadata,
            visual_moment=moment,
            clip_purpose=purpose,
        )
        visible_character_ids = character_ids(metadata, visible_only=True)
        clips.append(
            Clip(
                clip_id=clip_id,
                scene_id=cue.scene_id,
                start_sec=span[0],
                end_sec=span[1],
                kind=clip_kind(metadata=metadata),
                narration=chunk,
                visual_brief=brief,
                viewer_takeaway=takeaway,
                visual_purpose=purpose,
                character_ids=visible_character_ids,
                motion_style=motion,
                asset_request_ids=(f"visual-{clip_id}",),
                metadata={
                    **metadata,
                    "candidate_character_ids": character_ids(metadata),
                    "character_ids": visible_character_ids,
                    "cue_id": cue.cue_id,
                    "cue_index": cue_index,
                    "clip_index": chunk_index,
                    "clip_count_for_cue": len(chunks),
                    "clip_purpose": purpose,
                    "viewer_takeaway": takeaway,
                    "visual_purpose": purpose,
                    "visual_beat_role": chunk_info.get("semantic_role"),
                    "visual_beat_reason": chunk_info.get("reason"),
                    "semantic_split_source": chunk_info.get("split_source"),
                    "narration_anchor": chunk,
                    "visual_moment": moment,
                    "clip_duration_sec": round(span[1] - span[0], 3),
                    "max_clip_duration_sec": max_clip_duration_sec,
                    "min_clip_duration_sec": min_clip_duration_sec,
                    "anchor_source": anchor_source,
                    "script_segment_id": cue.script_segment_id,
                    "asset_decision_requirements": {
                        "prefer_existing_media": True,
                        "prefer_cached_generation": True,
                        "generate_only_if_no_suitable_asset": True,
                    },
                },
            )
        )
    return tuple(clips)
