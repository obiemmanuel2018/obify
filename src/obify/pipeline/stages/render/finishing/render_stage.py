from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
from typing import Literal

from obify.domain import AssetRef, Clip, MotionPlan, RenderJob, RenderPlan, ScenePlan, TimingCue
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.contracts.state import PipelineState
from obify.progress import progress_event
from obify.renderers.ffmpeg.color import (
    COLOR_PRESET_LIBRARY_VERSION,
    ColorPresetResolution,
    resolve_color_preset,
)
from obify.renderers.ffmpeg.transitions import (
    TRANSITION_PRESET_LIBRARY_VERSION,
    TransitionPresetResolution,
    resolve_transition_preset,
)
from obify.renderers.v2 import RenderJobRequest, RendererContext, V2Renderer
from obify.storage import ArtifactRef


@dataclass(frozen=True)
class RenderStage:
    """Create and optionally execute scene render jobs."""

    renderers: dict[str, V2Renderer] | None = None
    default_renderer: str = "ffmpeg"
    available_renderers: tuple[str, ...] = ("ffmpeg",)
    unavailable_renderer_policy: Literal["block", "fallback"] = "block"
    execute: bool = False
    name: str = "render"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        pending = (
            state.assets.metadata.get("visual_quality_pending_request_ids", ())
            if state.assets is not None
            else ()
        )
        if pending:
            raise RuntimeError(
                "Render is blocked by unresolved visual-quality review for: " + ", ".join(pending)
            )
        state = _state_with_current_scene_timing(state)
        available_renderers = _available_renderers(self.available_renderers, self.renderers)
        color_preset = _color_preset_resolution(context)
        transition_preset = _transition_preset_resolution(context)
        plan = (
            state.render
            if _can_reuse_render_plan(
                state.render,
                available_renderers=available_renderers,
                unavailable_renderer_policy=self.unavailable_renderer_policy,
                output_spec=_output_spec_metadata(context),
                color_preset=color_preset.name,
                transition_preset=transition_preset.name,
            )
            and _render_plan_matches_scene_timing(state.render, state.scenes)
            and not _render_plan_needs_motion_refresh(state)
            else _build_render_plan(
                context=context,
                state=state,
                default_renderer=self.default_renderer,
                available_renderers=available_renderers,
                unavailable_renderer_policy=self.unavailable_renderer_policy,
                color_preset=color_preset,
                transition_preset=transition_preset,
            )
        )
        plan = _enrich_render_plan(plan)
        updated = state.with_render(plan)
        if not self.execute:
            return updated
        return _execute_plan(
            context=context,
            state=updated,
            renderers=self.renderers or {},
            default_renderer=self.default_renderer,
            unavailable_renderer_policy=self.unavailable_renderer_policy,
        )


def _build_render_plan(
    *,
    context: PipelineContext,
    state: PipelineState,
    default_renderer: str,
    available_renderers: tuple[str, ...],
    unavailable_renderer_policy: Literal["block", "fallback"],
    color_preset: ColorPresetResolution,
    transition_preset: TransitionPresetResolution,
) -> RenderPlan:
    timing = state.require_timing()
    jobs_list: list[RenderJob] = []
    assets = state.assets.assets if state.assets is not None else ()
    clips = state.clips.clips if state.clips is not None else ()
    voiceover_asset_id = timing.voiceover.asset_id if timing.voiceover is not None else None
    for index, scene in enumerate(state.scenes):
        jobs_list.append(
            _job_for_scene(
                context=context,
                scene=scene,
                scene_index=index,
                scenes=state.scenes,
                assets=assets,
                clips=clips,
                motion=state.motion,
                voiceover_asset_id=voiceover_asset_id,
                timeline_duration_sec=timing.duration_sec,
                default_renderer=default_renderer,
                available_renderers=available_renderers,
                unavailable_renderer_policy=unavailable_renderer_policy,
                color_preset=color_preset,
                transition_preset=transition_preset,
            )
        )
    jobs = tuple(jobs_list)
    return RenderPlan(
        jobs=jobs,
        metadata={
            "stage": "render",
            "job_count": len(jobs),
            "timing_duration_sec": timing.duration_sec,
            "available_renderers": available_renderers,
            "unavailable_renderer_policy": unavailable_renderer_policy,
            **_color_preset_metadata(color_preset),
            **_transition_preset_metadata(transition_preset),
            **(
                {"output_spec": output_spec}
                if (output_spec := _output_spec_metadata(context)) is not None
                else {}
            ),
            "execution": "planned",
        },
    )


def _can_reuse_render_plan(
    plan: RenderPlan | None,
    *,
    available_renderers: tuple[str, ...],
    unavailable_renderer_policy: Literal["block", "fallback"],
    output_spec: dict | None = None,
    color_preset: str = "neutral",
    color_preset_library_version: int = COLOR_PRESET_LIBRARY_VERSION,
    transition_preset: str = "dark",
    transition_preset_library_version: int = TRANSITION_PRESET_LIBRARY_VERSION,
) -> bool:
    if plan is None or not plan.jobs:
        return False
    if _render_plan_has_invalid_timed_clips(plan) or _render_plan_has_duplicate_outputs(plan):
        return False
    if output_spec is not None and plan.metadata.get("output_spec") != output_spec:
        return False
    if plan.metadata.get("color_preset") != color_preset:
        return False
    if plan.metadata.get("color_preset_library_version") != color_preset_library_version:
        return False
    if plan.metadata.get("transition_preset") != transition_preset:
        return False
    if plan.metadata.get("transition_preset_library_version") != transition_preset_library_version:
        return False
    for job in plan.jobs:
        requested_renderer = job.metadata.get("requested_renderer")
        execution_fallback_from = job.metadata.get("execution_fallback_from_renderer")
        if (
            isinstance(execution_fallback_from, str)
            and execution_fallback_from in available_renderers
        ):
            return False
        if (
            isinstance(requested_renderer, str)
            and requested_renderer != job.renderer
            and requested_renderer in available_renderers
            and job.metadata.get("fallback_reason")
            in {"requested_renderer_unavailable", "renderer_execution_failed"}
        ):
            return False
    if (
        "available_renderers" not in plan.metadata
        and "unavailable_renderer_policy" not in plan.metadata
    ):
        return True
    return (
        tuple(plan.metadata.get("available_renderers") or ()) == available_renderers
        and plan.metadata.get("unavailable_renderer_policy") == unavailable_renderer_policy
    )


def _output_spec_metadata(context: PipelineContext) -> dict | None:
    value = context.settings.get("output_spec") if isinstance(context.settings, dict) else None
    if not isinstance(value, dict):
        return None
    width = value.get("width")
    height = value.get("height")
    if not isinstance(width, int) or isinstance(width, bool) or width <= 0:
        return None
    if not isinstance(height, int) or isinstance(height, bool) or height <= 0:
        return None
    return dict(value)


def _color_preset_resolution(context: PipelineContext) -> ColorPresetResolution:
    render = context.settings.get("render") if isinstance(context.settings, dict) else None
    value = render.get("color_preset") if isinstance(render, dict) else None
    return resolve_color_preset(value)


def _transition_preset_resolution(context: PipelineContext) -> TransitionPresetResolution:
    render = context.settings.get("render") if isinstance(context.settings, dict) else None
    value = render.get("transition_preset") if isinstance(render, dict) else None
    return resolve_transition_preset(value)


def _color_preset_metadata(resolution: ColorPresetResolution) -> dict[str, object]:
    metadata: dict[str, object] = {
        "color_preset": resolution.name,
        "color_preset_library_version": COLOR_PRESET_LIBRARY_VERSION,
        "requested_color_preset": resolution.requested,
    }
    if resolution.fallback_reason is not None:
        metadata["color_preset_fallback_reason"] = resolution.fallback_reason
        metadata["color_preset_warning"] = resolution.warning
    return metadata


def _transition_preset_metadata(resolution: TransitionPresetResolution) -> dict[str, object]:
    metadata: dict[str, object] = {
        "transition_preset": resolution.name,
        "transition_preset_library_version": TRANSITION_PRESET_LIBRARY_VERSION,
        "requested_transition_preset": resolution.requested,
    }
    if resolution.fallback_reason is not None:
        metadata["transition_preset_fallback_reason"] = resolution.fallback_reason
        metadata["transition_preset_warning"] = resolution.warning
    return metadata


def _render_plan_has_invalid_timed_clips(plan: RenderPlan) -> bool:
    for job in plan.jobs:
        timed_clips = job.metadata.get("timed_clips")
        if not isinstance(timed_clips, (list, tuple)):
            continue
        for item in timed_clips:
            if not isinstance(item, dict):
                return True
            start_sec = _float_or_none(item.get("start_sec"))
            end_sec = _float_or_none(item.get("end_sec"))
            if start_sec is None or end_sec is None or end_sec <= start_sec:
                return True
    return False


def _render_plan_has_duplicate_outputs(plan: RenderPlan) -> bool:
    outputs = [job.output_path for job in plan.jobs if job.output_path]
    return len(outputs) != len(set(outputs))


def _render_plan_matches_scene_timing(
    plan: RenderPlan | None, scenes: tuple[ScenePlan, ...]
) -> bool:
    if plan is None:
        return False
    if not scenes:
        return True
    scenes_by_job_id = {
        f"render-{_render_key_for_scene(scene, scenes=scenes)}": scene for scene in scenes
    }
    if len(plan.jobs) != len(scenes_by_job_id):
        return False
    for job in plan.jobs:
        scene = scenes_by_job_id.get(job.job_id)
        if scene is None:
            return False
        expected_start = _float_or_none(scene.metadata.get("start_sec"))
        expected_end = _float_or_none(scene.metadata.get("end_sec"))
        actual_start = _float_or_none(job.metadata.get("timeline_start_sec"))
        actual_end = _float_or_none(job.metadata.get("timeline_end_sec"))
        if (
            expected_start is None
            or expected_end is None
            or actual_start is None
            or actual_end is None
        ):
            continue
        if round(expected_start, 3) != round(actual_start, 3) or round(expected_end, 3) != round(
            actual_end, 3
        ):
            return False
    return True


def _render_plan_needs_motion_refresh(state: PipelineState) -> bool:
    if state.render is None or state.motion is None or not state.motion.results:
        return False
    rendered_clip_ids = {
        result.clip_id
        for result in state.motion.results
        if result.status == "rendered"
        and state.artifact_registry.get(_motion_artifact_id(result.clip_id)) is not None
    }
    if not rendered_clip_ids:
        return False
    for job in state.render.jobs:
        timed_clips = job.metadata.get("timed_clips")
        if not isinstance(timed_clips, (list, tuple)):
            continue
        for item in timed_clips:
            if (
                isinstance(item, dict)
                and item.get("clip_id") in rendered_clip_ids
                and item.get("render_source") != "motion"
            ):
                return True
    return False


def _enrich_render_plan(plan: RenderPlan) -> RenderPlan:
    return plan


def _state_with_current_scene_timing(state: PipelineState) -> PipelineState:
    if state.timing is None or not state.timing.cues or not state.scenes:
        return state
    cue_by_segment = {
        cue.script_segment_id: cue for cue in state.timing.cues if cue.script_segment_id
    }
    cue_by_scene = {cue.scene_id: cue for cue in state.timing.cues}
    scenes: list[ScenePlan] = []
    changed = False
    for scene in state.scenes:
        cue = _cue_for_scene(scene, cue_by_segment=cue_by_segment, cue_by_scene=cue_by_scene)
        if cue is None:
            scenes.append(scene)
            continue
        metadata = {**scene.metadata, "start_sec": cue.start_sec, "end_sec": cue.end_sec}
        beats = tuple(
            replace(
                beat,
                start_sec=cue.start_sec if beat.start_sec is None else beat.start_sec,
                end_sec=cue.end_sec if beat.end_sec is None else beat.end_sec,
            )
            for beat in scene.beats
        )
        updated = replace(
            scene, beats=beats, actual_duration_sec=cue.duration_sec, metadata=metadata
        )
        if updated != scene:
            changed = True
        scenes.append(updated)
    return state.with_scenes(tuple(scenes)) if changed else state


def _cue_for_scene(
    scene: ScenePlan,
    *,
    cue_by_segment: dict[str, TimingCue],
    cue_by_scene: dict[str, TimingCue],
) -> TimingCue | None:
    for segment_id in scene.script_segment_ids:
        cue = cue_by_segment.get(segment_id)
        if cue is not None:
            return cue
    return cue_by_scene.get(scene.scene_id)


def _job_for_scene(
    *,
    context: PipelineContext,
    scene: ScenePlan,
    scene_index: int,
    scenes: tuple[ScenePlan, ...],
    assets: tuple[AssetRef, ...],
    clips: tuple[Clip, ...],
    motion: MotionPlan | None,
    voiceover_asset_id: str | None,
    timeline_duration_sec: float,
    default_renderer: str,
    available_renderers: tuple[str, ...],
    unavailable_renderer_policy: Literal["block", "fallback"],
    color_preset: ColorPresetResolution,
    transition_preset: TransitionPresetResolution,
) -> RenderJob:
    requested_renderer = default_renderer
    renderer = _capable_renderer(
        requested_renderer=requested_renderer,
        default_renderer=default_renderer,
        available_renderers=available_renderers,
        unavailable_renderer_policy=unavailable_renderer_policy,
    )
    blocked = renderer is None
    renderer = renderer or requested_renderer
    render_key = _render_key_for_scene(scene, scenes=scenes)
    output_name = _output_name_for_renderer(render_key, renderer)
    timeline_start_sec, timeline_end_sec = _scene_timeline_span(
        scene=scene,
        scene_index=scene_index,
        scenes=scenes,
        timeline_duration_sec=timeline_duration_sec,
    )
    clip_render = _clip_render_metadata(
        scene=scene,
        clips=clips,
        assets=assets,
        motion=motion,
        timeline_start_sec=timeline_start_sec,
        timeline_end_sec=timeline_end_sec,
    )
    blocked_reason = "missing_clip_assets" if clip_render["missing_clip_ids"] else None
    input_asset_ids = tuple(asset.asset_id for asset in assets if asset.scene_id == scene.scene_id)
    input_asset_ids = (
        *input_asset_ids,
        *tuple(str(item["asset_id"]) for item in clip_render["timed_clips"]),
    )
    if voiceover_asset_id is not None:
        input_asset_ids = (*input_asset_ids, voiceover_asset_id)
    input_asset_ids = tuple(dict.fromkeys(input_asset_ids))
    return RenderJob(
        job_id=f"render-{render_key}",
        renderer=renderer,
        scene_id=scene.scene_id,
        output_path=context.project.relative_path(context.cache.render_artifact(output_name)),
        duration_sec=timeline_end_sec - timeline_start_sec,
        input_asset_ids=input_asset_ids,
        status="blocked" if blocked or blocked_reason else "ready",
        metadata={
            "stage": "render",
            "scene_title": scene.title,
            "scene_role": scene.role,
            "timeline_start_sec": timeline_start_sec,
            "timeline_end_sec": timeline_end_sec,
            "timed_clips": clip_render["timed_clips"],
            "expected_clip_count": clip_render["expected_clip_count"],
            "timed_clip_count": clip_render["timed_clip_count"],
            "motion_clip_count": clip_render["motion_clip_count"],
            "missing_clip_ids": clip_render["missing_clip_ids"],
            "clip_asset_coverage_status": clip_render["coverage_status"],
            "requested_renderer": requested_renderer,
            "available_renderers": available_renderers,
            **_color_preset_metadata(color_preset),
            **_transition_preset_metadata(transition_preset),
            **(
                {"output_spec": output_spec}
                if (output_spec := _output_spec_metadata(context)) is not None
                else {}
            ),
            **(
                {
                    "blocked_reason": "renderer_unavailable",
                    "unavailable_renderer": requested_renderer,
                }
                if blocked
                else {}
            ),
            **(
                {
                    "blocked_reason": blocked_reason,
                }
                if blocked_reason
                else {}
            ),
            **(
                {
                    "fallback_renderer": renderer,
                    "fallback_reason": "requested_renderer_unavailable",
                }
                if requested_renderer != renderer and not blocked
                else {}
            ),
        },
    )


def _scene_timeline_span(
    *,
    scene: ScenePlan,
    scene_index: int,
    scenes: tuple[ScenePlan, ...],
    timeline_duration_sec: float,
) -> tuple[float, float]:
    start_sec = float(scene.metadata.get("start_sec") or 0.0)
    scene_end_sec = _float_or_none(scene.metadata.get("end_sec"))
    if scene_end_sec is not None and scene_end_sec > start_sec:
        end_sec = scene_end_sec
    elif scene_index + 1 < len(scenes):
        end_sec = float(scenes[scene_index + 1].metadata.get("start_sec") or start_sec)
    else:
        end_sec = timeline_duration_sec
    if end_sec <= start_sec:
        end_sec = start_sec + max(
            0.1, scene.actual_duration_sec or scene.estimated_duration_sec or 0.1
        )
    return round(start_sec, 3), round(end_sec, 3)


def _clip_render_metadata(
    *,
    scene: ScenePlan,
    clips: tuple[Clip, ...],
    assets: tuple[AssetRef, ...],
    motion: MotionPlan | None,
    timeline_start_sec: float,
    timeline_end_sec: float,
) -> dict[str, object]:
    scene_id = scene.scene_id
    script_segment_ids = set(scene.script_segment_ids)
    assets_by_clip = {
        str(asset.metadata.get("clip_id")): asset
        for asset in assets
        if asset.scene_id == scene_id and asset.metadata.get("clip_id")
    }
    scene_clips = tuple(
        clip
        for clip in clips
        if clip.scene_id == scene_id
        and (
            not script_segment_ids
            or str(clip.metadata.get("script_segment_id") or "") in script_segment_ids
        )
    )
    if not scene_clips and script_segment_ids:
        scene_clips = tuple(clip for clip in clips if clip.scene_id == scene_id)
    selected = [clip for clip in scene_clips if clip.clip_id in assets_by_clip]
    missing_clip_ids = tuple(
        clip.clip_id for clip in scene_clips if clip.clip_id not in assets_by_clip
    )
    rendered_motion_by_clip = _rendered_motion_by_clip(motion)
    # Clip timestamps can use a narration/alignment clock that does not include
    # the same pauses as the scene timeline. Rebase each scene to its own first
    # clip instead of subtracting the unrelated absolute scene start.
    clip_origin_sec = min((clip.start_sec for clip in scene_clips), default=timeline_start_sec)
    scene_duration_sec = max(0.1, timeline_end_sec - timeline_start_sec)
    payload: list[dict[str, object]] = []
    for index, clip in enumerate(selected):
        asset = assets_by_clip[clip.clip_id]
        motion_ref = rendered_motion_by_clip.get(clip.clip_id)
        asset_id = motion_ref["asset_id"] if motion_ref is not None else asset.asset_id
        next_start = _next_scene_clip_start(
            clip=clip,
            scene_clips=scene_clips,
            fallback_start_sec=clip_origin_sec + scene_duration_sec,
        )
        payload.append(
            {
                "clip_id": clip.clip_id,
                "asset_id": asset_id,
                "source_asset_id": asset.asset_id,
                "start_sec": round(max(0.0, clip.start_sec - clip_origin_sec), 3),
                "end_sec": round(
                    min(scene_duration_sec, max(0.0, next_start - clip_origin_sec)), 3
                ),
                "anchor_source": clip.metadata.get("anchor_source"),
                "kind": clip.kind,
                "render_source": "motion" if motion_ref is not None else "asset",
                **(
                    {"motion_output_path": motion_ref["output_path"]}
                    if motion_ref is not None
                    else {}
                ),
                "motion_style": clip.motion_style,
                "visual_brief": clip.visual_brief,
                "narration": clip.narration,
                "metadata": clip.metadata,
            }
        )
    return {
        "timed_clips": tuple(payload),
        "expected_clip_count": len(scene_clips),
        "timed_clip_count": len(payload),
        "missing_clip_ids": missing_clip_ids,
        "coverage_status": "complete" if not missing_clip_ids else "missing_assets",
        "motion_clip_count": sum(1 for item in payload if item.get("render_source") == "motion"),
    }


def _rendered_motion_by_clip(motion: MotionPlan | None) -> dict[str, dict[str, str]]:
    if motion is None:
        return {}
    rendered: dict[str, dict[str, str]] = {}
    for clip in motion.clips:
        if clip.status != "rendered":
            continue
        rendered[clip.clip_id] = {
            "asset_id": _motion_artifact_id(clip.clip_id),
            "output_path": clip.output_path,
        }
    return rendered


def _motion_artifact_id(clip_id: str) -> str:
    return f"motion:{clip_id}"


def _next_scene_clip_start(
    *, clip: Clip, scene_clips: tuple[Clip, ...], fallback_start_sec: float
) -> float:
    later = [
        candidate.start_sec for candidate in scene_clips if candidate.start_sec > clip.start_sec
    ]
    return min(later) if later else fallback_start_sec


def _render_key_for_scene(scene: ScenePlan, *, scenes: tuple[ScenePlan, ...]) -> str:
    if sum(1 for candidate in scenes if candidate.scene_id == scene.scene_id) <= 1:
        return scene.scene_id
    suffix = next((segment_id for segment_id in scene.script_segment_ids if segment_id), "")
    return f"{scene.scene_id}-{suffix}" if suffix else scene.scene_id


def _output_name_for_renderer(scene_id: str, renderer: str) -> str:
    if renderer == "ffmpeg":
        return f"{scene_id}.ffmpeg.mp4"
    return f"{scene_id}.{renderer}.txt"


def _float_or_none(value: object) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _float_or_zero(value: object) -> float:
    return _float_or_none(value) or 0.0


def _available_renderers(
    configured: tuple[str, ...],
    renderers: dict[str, V2Renderer] | None,
) -> tuple[str, ...]:
    names = configured
    if renderers:
        names = (*names, *renderers.keys())
    return tuple(dict.fromkeys(names))


def _capable_renderer(
    *,
    requested_renderer: str,
    default_renderer: str,
    available_renderers: tuple[str, ...],
    unavailable_renderer_policy: Literal["block", "fallback"],
) -> str | None:
    if requested_renderer in available_renderers:
        return requested_renderer
    if unavailable_renderer_policy == "fallback" and default_renderer in available_renderers:
        return default_renderer
    return None


def _execute_plan(
    *,
    context: PipelineContext,
    state: PipelineState,
    renderers: dict[str, V2Renderer],
    default_renderer: str,
    unavailable_renderer_policy: Literal["block", "fallback"],
) -> PipelineState:
    jobs: list[RenderJob] = []
    updated = state
    renderer_context = RendererContext(
        project_root=context.project.root,
        artifacts={
            artifact.artifact_id: artifact.path for artifact in state.artifact_registry.artifacts
        },
        progress=context.progress,
    )
    _emit_render_queue_events(context, state.render.jobs)
    for job in state.render.jobs:
        if job.status == "blocked":
            jobs.append(job)
            continue
        renderer = renderers.get(job.renderer)
        if renderer is None:
            jobs.append(
                replace(
                    job,
                    status="failed",
                    metadata={**job.metadata, "error": "renderer_not_registered"},
                )
            )
            continue
        missing_inputs = _missing_input_artifacts(job, renderer_context)
        if missing_inputs:
            jobs.append(
                replace(
                    job,
                    status="failed",
                    metadata={
                        **job.metadata,
                        "error": "missing_input_artifacts",
                        "missing_input_asset_ids": missing_inputs,
                    },
                )
            )
            continue
        _emit_render_job_event(context, "render_job_started", job=job)
        result = renderer.render_job(RenderJobRequest(job=job, context=renderer_context))
        _emit_render_job_event(
            context,
            "render_job_finished" if result.success else "render_job_failed",
            job=job,
            output_path=result.output_path,
            message=result.message,
        )
        if not result.success:
            fallback = _execution_fallback_job(
                context=context,
                job=job,
                default_renderer=default_renderer,
                unavailable_renderer_policy=unavailable_renderer_policy,
                renderers=renderers,
            )
            if fallback is not None:
                fallback_missing_inputs = _missing_input_artifacts(fallback, renderer_context)
                if fallback_missing_inputs:
                    fallback_result = None
                else:
                    fallback_renderer = renderers[fallback.renderer]
                    _emit_render_job_event(context, "render_job_started", job=fallback)
                    fallback_result = fallback_renderer.render_job(
                        RenderJobRequest(job=fallback, context=renderer_context)
                    )
                    _emit_render_job_event(
                        context,
                        "render_job_finished" if fallback_result.success else "render_job_failed",
                        job=fallback,
                        output_path=fallback_result.output_path,
                        message=fallback_result.message,
                    )
                if fallback_result is not None and fallback_result.success:
                    metadata = {
                        **fallback.metadata,
                        "renderer_message": fallback_result.message,
                        "execution_fallback_from_renderer": job.renderer,
                        "execution_fallback_reason": result.message or "renderer_failed",
                    }
                    jobs.append(
                        replace(
                            fallback,
                            status="rendered",
                            output_path=context.project.relative_path(fallback_result.output_path),
                            metadata=metadata,
                        )
                    )
                    updated = updated.with_registered_artifact(
                        ArtifactRef(
                            artifact_id=job.job_id,
                            path=fallback_result.output_path,
                            kind="render",
                            stage="render",
                            metadata={
                                "renderer": fallback_result.renderer,
                                "scene_id": job.scene_id,
                            },
                        )
                    )
                    continue
        status = "rendered" if result.success else "failed"
        metadata = {
            **job.metadata,
            **({"renderer_message": result.message} if result.message else {}),
        }
        if not result.success:
            metadata.setdefault("error", "renderer_failed")
            metadata.setdefault("failure_stage", "render_execution")
        jobs.append(
            replace(
                job,
                status=status,
                output_path=context.project.relative_path(result.output_path),
                metadata=metadata,
            )
        )
        if result.success:
            updated = updated.with_registered_artifact(
                ArtifactRef(
                    artifact_id=job.job_id,
                    path=result.output_path,
                    kind="render",
                    stage="render",
                    metadata={"renderer": result.renderer, "scene_id": job.scene_id},
                )
            )
    return updated.with_render(
        RenderPlan(
            jobs=tuple(jobs),
            metadata={**state.render.metadata, "execution": "executed"},
        )
    )


def _emit_render_queue_events(context: PipelineContext, jobs: tuple[RenderJob, ...]) -> None:
    progress = context.progress
    if progress is None:
        return
    executable_jobs = tuple(job for job in jobs if job.status != "blocked")
    for job in executable_jobs:
        progress.emit(
            progress_event(
                "render_job_queued",
                f"Queued {job.job_id}",
                stage="render",
                metadata={
                    "job_id": job.job_id,
                    "scene_id": job.scene_id,
                    "renderer": job.renderer,
                    "output_path": str(context.project.resolve(job.output_path)),
                },
            )
        )


def _emit_render_job_event(
    context: PipelineContext,
    event_type: str,
    *,
    job: RenderJob,
    output_path: Path | None = None,
    message: str | None = None,
) -> None:
    progress = context.progress
    if progress is None:
        return
    progress.emit(
        progress_event(
            event_type,  # type: ignore[arg-type]
            message or f"{job.job_id} {event_type.replace('render_job_', '').replace('_', ' ')}",
            stage="render",
            metadata={
                "job_id": job.job_id,
                "scene_id": job.scene_id,
                "renderer": job.renderer,
                "output_path": str(output_path or context.project.resolve(job.output_path)),
            },
        )
    )


def _missing_input_artifacts(job: RenderJob, renderer_context: RendererContext) -> tuple[str, ...]:
    missing: list[str] = []
    for asset_id in job.input_asset_ids:
        path = renderer_context.artifacts.get(asset_id)
        if path is None or not path.exists():
            missing.append(asset_id)
    return tuple(missing)


def _execution_fallback_job(
    *,
    context: PipelineContext,
    job: RenderJob,
    default_renderer: str,
    unavailable_renderer_policy: Literal["block", "fallback"],
    renderers: dict[str, V2Renderer],
) -> RenderJob | None:
    if (
        unavailable_renderer_policy != "fallback"
        or job.renderer == default_renderer
        or default_renderer not in renderers
    ):
        return None
    output_name = _fallback_output_name(job, default_renderer)
    metadata = {
        **job.metadata,
        "requested_renderer": job.metadata.get("requested_renderer") or job.renderer,
        "fallback_renderer": default_renderer,
        "fallback_reason": "renderer_execution_failed",
    }
    return replace(
        job,
        renderer=default_renderer,
        output_path=context.project.relative_path(context.cache.render_artifact(output_name)),
        status="ready",
        metadata=metadata,
    )


def _fallback_output_name(job: RenderJob, renderer: str) -> str:
    return _output_name_for_renderer(job.scene_id or job.job_id, renderer)
