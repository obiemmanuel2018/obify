"""Create the compact downstream visual handoff."""

from __future__ import annotations

from dataclasses import replace

from obify.domain import (
    AssetRequest,
    EpisodeVisualBible,
    SceneVisualPlan,
    ShotCard,
    VisualPlan,
)
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.contracts.state import PipelineState
from obify.pipeline.stages.prepare.visuals.prompts import compile_visual_language
from obify.pipeline.stages.prepare.visuals.storyboard import StoryboardBundle, storyboard_metadata


def build_direct_visual_handoff(
    context: PipelineContext,
    state: PipelineState,
    *,
    storyboard: StoryboardBundle | None = None,
) -> PipelineState:
    """Expose one shot per visual request for existing V2 consumers."""
    if state.assets is None or state.clips is None or not state.clips.clips:
        return state
    requests = {
        str(request.metadata.get("clip_id") or request.beat_id): request
        for request in state.assets.requests
        if request.metadata.get("stage") == "visual"
    }
    if set(requests) != {clip.clip_id for clip in state.clips.clips}:
        return state
    if storyboard is not None:
        return _build_storyboard_handoff(state, requests, storyboard)

    language = compile_visual_language(context.settings)
    bible = EpisodeVisualBible(
        medium=_text(language.get("style_anchor")) or "editorial documentary stills",
        palette=_text(language.get("style_anchor")) or "cohesive channel palette",
        lighting="motivated scene lighting",
        camera_language="frame the story clearly at a human scale",
        composition_rules=("one clear hero subject per frame",),
        edit_rhythm="one purposeful visual per timed clip",
        evidence_treatment="show evidence without inventing claims",
        text_treatment=(
            "avoid generated readable text"
            if language.get("channel_rules", {}).get("no_readable_text") is True
            else "generated readable text is allowed"
        ),
        prohibited_styles=_strings(language.get("negative_constraints")),
        metadata={"source": "direct_clip_handoff", "strict": False},
    )
    scenes = {scene.scene_id: scene for scene in state.scenes}
    scene_plans = tuple(
        SceneVisualPlan(
            scene_id=scene.scene_id,
            objective=f"Support the story turn: {scene.title}",
            mood=_text(scene.metadata.get("mood")) or "focused",
            location_id=_text(scene.metadata.get("location_id")) or "unanchored",
            time_context=_text(scene.metadata.get("time_context")) or "story-consistent",
            visual_progression=tuple(
                clip.visual_brief or clip.narration or clip.clip_id
                for clip in state.clips.clips
                if clip.scene_id == scene.scene_id
            ) or (scene.title,),
            transition_in="cut",
            transition_out="cut",
        )
        for scene in state.scenes
    )
    shots: list[ShotCard] = []
    updated: list[AssetRequest] = []
    for index, clip in enumerate(state.clips.clips, start=1):
        request = requests[clip.clip_id]
        metadata = request.metadata
        action = str(metadata.get("asset_action") or "generate")
        if action not in {"generate", "import", "reuse_existing"}:
            action = "generate"
        scene = scenes.get(clip.scene_id)
        shot = ShotCard(
            shot_id=f"shot-{index:03d}",
            clip_id=clip.clip_id,
            scene_id=clip.scene_id,
            start_sec=clip.start_sec,
            end_sec=clip.end_sec,
            purpose=_text(metadata.get("visual_beat_reason")) or "support the narration",
            subject=clip.visual_brief or clip.narration or clip.clip_id,
            action="hold a clear visual moment",
            shot_size="medium",
            camera_angle="eye level",
            composition="one clear hero subject per frame",
            transition="cut",
            motion_treatment=clip.motion_style or "still hold",
            prompt=request.prompt or "",
            negative_constraints=bible.prohibited_styles,
            character_ids=tuple(clip.character_ids),
            location_id=_text(scene.metadata.get("location_id")) if scene else None,
            source_ids=_strings(metadata.get("source_ids")),
            generation_action=action,
            source_path=_text(metadata.get("source_path")),
        )
        shots.append(shot)
        updated.append(
            replace(
                request,
                duration_sec=shot.duration_sec,
                metadata={
                    **metadata,
                    "shot_id": shot.shot_id,
                    "shot_purpose": shot.purpose,
                    "simple_visual_flow": True,
                },
            )
        )
    plan = VisualPlan(
        bible=bible,
        scenes=scene_plans,
        shots=tuple(shots),
        metadata={"stage": "visual", "flow": "clip_prompt_asset"},
    )
    return (
        state.with_assets(replace(state.assets, requests=tuple(updated)))
        .with_visual_plan(plan)
        .with_artifact("visual_handoff", {"flow": "clip_prompt_asset", "request_count": len(updated)})
    )


def _build_storyboard_handoff(
    state: PipelineState,
    requests: dict[str, AssetRequest],
    storyboard: StoryboardBundle,
) -> PipelineState:
    """Preserve the planned cards instead of recreating generic cards from prompts."""
    assert state.assets is not None
    updated: list[AssetRequest] = []
    shots: list[ShotCard] = []
    for clip in state.clips.clips:  # type: ignore[union-attr]
        request = requests[clip.clip_id]
        original = storyboard.shots_by_clip[clip.clip_id]
        action = str(request.metadata.get("asset_action") or "generate")
        if action not in {"generate", "import", "reuse_existing"}:
            action = "generate"
        shot = replace(
            original,
            prompt=request.prompt or "",
            negative_constraints=storyboard.bible.prohibited_styles,
            generation_action=action,  # type: ignore[arg-type]
            source_path=_text(request.metadata.get("source_path")),
        )
        shots.append(shot)
        updated.append(
            replace(
                request,
                duration_sec=shot.duration_sec,
                metadata={
                    **request.metadata,
                    "shot_id": shot.shot_id,
                    "shot_purpose": shot.purpose,
                    "storyboard": storyboard_metadata(shot),
                },
            )
        )
    plan = VisualPlan(
        bible=storyboard.bible,
        scenes=storyboard.scenes,
        shots=tuple(shots),
        schema_version=3,
        metadata={
            "stage": "visual",
            "flow": "storyboard_prompt_asset",
            "story_mode": storyboard.mode,
        },
    )
    return (
        state.with_assets(replace(state.assets, requests=tuple(updated)))
        .with_visual_plan(plan)
        .with_artifact(
            "visual_handoff",
            {"flow": "storyboard_prompt_asset", "request_count": len(updated)},
        )
    )


def _text(value: object) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _strings(value: object) -> tuple[str, ...]:
    if isinstance(value, str):
        return (value.strip(),) if value.strip() else ()
    if isinstance(value, (list, tuple)):
        return tuple(str(item).strip() for item in value if str(item).strip())
    return ()
