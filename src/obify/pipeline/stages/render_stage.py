from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
from typing import Literal

from obify.domain import AssetRef, Clip, RenderJob, RenderPlan, ScenePlan, TemplateAssignment, TemplateTimingChunk
from obify.pipeline.context import PipelineContext
from obify.pipeline.state import PipelineState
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
        plan = state.render if state.render is not None and state.render.jobs else _build_render_plan(
            context=context,
            state=state,
            default_renderer=self.default_renderer,
            available_renderers=_available_renderers(self.available_renderers, self.renderers),
            unavailable_renderer_policy=self.unavailable_renderer_policy,
        )
        updated = state.with_render(plan)
        if not self.execute:
            return updated
        return _execute_plan(context=context, state=updated, renderers=self.renderers or {})


def _build_render_plan(
    *,
    context: PipelineContext,
    state: PipelineState,
    default_renderer: str,
    available_renderers: tuple[str, ...],
    unavailable_renderer_policy: Literal["block", "fallback"],
) -> RenderPlan:
    timing = state.require_timing()
    assignments = state.templates.assignments if state.templates is not None else ()
    template_chunks = state.template_timing.chunks if state.template_timing is not None else ()
    jobs_list: list[RenderJob] = []
    assets = state.assets.assets if state.assets is not None else ()
    clips = state.clips.clips if state.clips is not None else ()
    voiceover_asset_id = timing.voiceover.asset_id if timing.voiceover is not None else None
    for index, scene in enumerate(state.scenes):
        assignment = _assignment_for_scene(scene.scene_id, assignments)
        scene_chunks = _template_chunks_for_scene(scene.scene_id, template_chunks)
        if assignment is not None and assignment.renderer == "after_effects" and scene_chunks:
            jobs_list.extend(
                _job_for_template_chunk(
                    context=context,
                    scene=scene,
                    assignment=assignment,
                    chunk=chunk,
                    voiceover_asset_id=voiceover_asset_id,
                    default_renderer=default_renderer,
                    available_renderers=available_renderers,
                    unavailable_renderer_policy=unavailable_renderer_policy,
                )
                for chunk in scene_chunks
            )
            continue
        jobs_list.append(
            _job_for_scene(
                context=context,
                scene=scene,
                scene_index=index,
                scenes=state.scenes,
                assignment=assignment,
                assets=assets,
                clips=clips,
                voiceover_asset_id=voiceover_asset_id,
                timeline_duration_sec=timing.duration_sec,
                default_renderer=default_renderer,
                available_renderers=available_renderers,
                unavailable_renderer_policy=unavailable_renderer_policy,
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
            "execution": "planned",
        },
    )


def _job_for_template_chunk(
    *,
    context: PipelineContext,
    scene: ScenePlan,
    assignment: TemplateAssignment,
    chunk: TemplateTimingChunk,
    voiceover_asset_id: str | None,
    default_renderer: str,
    available_renderers: tuple[str, ...],
    unavailable_renderer_policy: Literal["block", "fallback"],
) -> RenderJob:
    requested_renderer = _renderer_for_assignment(assignment, default_renderer)
    renderer = _capable_renderer(
        requested_renderer=requested_renderer,
        default_renderer=default_renderer,
        available_renderers=available_renderers,
        unavailable_renderer_policy=unavailable_renderer_policy,
    )
    blocked = renderer is None
    renderer = renderer or requested_renderer
    output_name = _output_name_for_template_chunk(chunk.chunk_id, renderer)
    input_asset_ids = tuple(fill.asset_id for fill in chunk.slot_fills if fill.asset_id)
    if voiceover_asset_id is not None:
        input_asset_ids = (*input_asset_ids, voiceover_asset_id)
    input_asset_ids = tuple(dict.fromkeys(input_asset_ids))
    return RenderJob(
        job_id=f"render-{chunk.chunk_id}",
        renderer=renderer,
        scene_id=scene.scene_id,
        output_path=context.project.relative_path(context.cache.render_artifact(output_name)),
        duration_sec=chunk.duration_sec,
        template_assignment_id=assignment.assignment_id,
        input_asset_ids=input_asset_ids,
        status="blocked" if blocked else "ready",
        metadata={
            "stage": "render",
            "scene_title": scene.title,
            "scene_role": scene.role,
            "timeline_start_sec": chunk.start_sec,
            "timeline_end_sec": chunk.end_sec,
            "template_id": assignment.template_id,
            "template_renderer": assignment.renderer,
            "template_scope": assignment.scope,
            "template_slots": _template_timing_slots_metadata(chunk),
            "template_routing_explanation": _template_routing_explanation(assignment),
            "template_timing_chunk_id": chunk.chunk_id,
            "template_timing_repeat_index": chunk.repeat_index,
            "template_timing": {
                "chunk_id": chunk.chunk_id,
                "start_sec": chunk.start_sec,
                "end_sec": chunk.end_sec,
                "duration_sec": chunk.duration_sec,
                "clip_ids": chunk.clip_ids,
                **chunk.metadata,
            },
            "requested_renderer": requested_renderer,
            "available_renderers": available_renderers,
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
                    "fallback_renderer": renderer,
                    "fallback_reason": "requested_renderer_unavailable",
                }
                if requested_renderer != renderer and not blocked
                else {}
            ),
        },
    )


def _job_for_scene(
    *,
    context: PipelineContext,
    scene: ScenePlan,
    scene_index: int,
    scenes: tuple[ScenePlan, ...],
    assignment: TemplateAssignment | None,
    assets: tuple[AssetRef, ...],
    clips: tuple[Clip, ...],
    voiceover_asset_id: str | None,
    timeline_duration_sec: float,
    default_renderer: str,
    available_renderers: tuple[str, ...],
    unavailable_renderer_policy: Literal["block", "fallback"],
) -> RenderJob:
    requested_renderer = _renderer_for_assignment(assignment, default_renderer)
    renderer = _capable_renderer(
        requested_renderer=requested_renderer,
        default_renderer=default_renderer,
        available_renderers=available_renderers,
        unavailable_renderer_policy=unavailable_renderer_policy,
    )
    blocked = renderer is None
    renderer = renderer or requested_renderer
    output_name = _output_name_for_renderer(scene.scene_id, renderer)
    timeline_start_sec, timeline_end_sec = _scene_timeline_span(
        scene=scene,
        scene_index=scene_index,
        scenes=scenes,
        timeline_duration_sec=timeline_duration_sec,
    )
    timed_clips = _timed_clips_metadata(
        scene_id=scene.scene_id,
        clips=clips,
        assets=assets,
        timeline_start_sec=timeline_start_sec,
        timeline_end_sec=timeline_end_sec,
    )
    input_asset_ids = tuple(asset.asset_id for asset in assets if asset.scene_id == scene.scene_id)
    if voiceover_asset_id is not None:
        input_asset_ids = (*input_asset_ids, voiceover_asset_id)
    if assignment is not None:
        input_asset_ids = tuple(dict.fromkeys((*input_asset_ids, *filter(None, (fill.asset_id for fill in assignment.slot_fills)))))
    input_asset_ids = tuple(dict.fromkeys(input_asset_ids))
    return RenderJob(
        job_id=f"render-{scene.scene_id}",
        renderer=renderer,
        scene_id=scene.scene_id,
        output_path=context.project.relative_path(context.cache.render_artifact(output_name)),
        duration_sec=timeline_end_sec - timeline_start_sec,
        template_assignment_id=assignment.assignment_id if assignment else None,
        input_asset_ids=input_asset_ids,
        status="blocked" if blocked else "ready",
        metadata={
            "stage": "render",
            "scene_title": scene.title,
            "scene_role": scene.role,
            "timeline_start_sec": timeline_start_sec,
            "timeline_end_sec": timeline_end_sec,
            "timed_clips": timed_clips,
            "template_id": assignment.template_id if assignment else None,
            "template_renderer": assignment.renderer if assignment else None,
            "template_scope": assignment.scope if assignment else None,
            "template_slots": _template_slots_metadata(assignment),
            "template_routing_explanation": _template_routing_explanation(assignment),
            "requested_renderer": requested_renderer,
            "available_renderers": available_renderers,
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
    if scene_index + 1 < len(scenes):
        end_sec = float(scenes[scene_index + 1].metadata.get("start_sec") or start_sec)
    else:
        end_sec = timeline_duration_sec
    if end_sec <= start_sec:
        end_sec = start_sec + max(0.1, scene.actual_duration_sec or scene.estimated_duration_sec or 0.1)
    return round(start_sec, 3), round(end_sec, 3)


def _timed_clips_metadata(
    *,
    scene_id: str,
    clips: tuple[Clip, ...],
    assets: tuple[AssetRef, ...],
    timeline_start_sec: float,
    timeline_end_sec: float,
) -> tuple[dict[str, object], ...]:
    assets_by_clip = {
        str(asset.metadata.get("clip_id")): asset
        for asset in assets
        if asset.scene_id == scene_id and asset.metadata.get("clip_id")
    }
    selected = [clip for clip in clips if clip.scene_id == scene_id and clip.clip_id in assets_by_clip]
    payload: list[dict[str, object]] = []
    for index, clip in enumerate(selected):
        asset = assets_by_clip[clip.clip_id]
        next_start = selected[index + 1].start_sec if index + 1 < len(selected) else timeline_end_sec
        payload.append(
            {
                "clip_id": clip.clip_id,
                "asset_id": asset.asset_id,
                "start_sec": round(max(0.0, clip.start_sec - timeline_start_sec), 3),
                "end_sec": round(max(0.0, next_start - timeline_start_sec), 3),
                "anchor_source": clip.metadata.get("anchor_source"),
            }
        )
    return tuple(payload)


def _renderer_for_assignment(assignment: TemplateAssignment | None, default_renderer: str) -> str:
    if assignment is None:
        return default_renderer
    if assignment.renderer == "static":
        return "ffmpeg"
    return assignment.renderer


def _output_name_for_renderer(scene_id: str, renderer: str) -> str:
    if renderer == "ffmpeg":
        return f"{scene_id}.ffmpeg.mp4"
    if renderer == "after_effects":
        return f"{scene_id}.after_effects.mp4"
    return f"{scene_id}.{renderer}.txt"


def _output_name_for_template_chunk(chunk_id: str, renderer: str) -> str:
    safe_chunk_id = chunk_id.replace("\\", "-").replace("/", "-")
    if renderer == "ffmpeg":
        return f"{safe_chunk_id}.ffmpeg.mp4"
    if renderer == "after_effects":
        return f"{safe_chunk_id}.after_effects.mp4"
    return f"{safe_chunk_id}.{renderer}.txt"


def _template_slots_metadata(assignment: TemplateAssignment | None) -> tuple[dict[str, object], ...]:
    if assignment is None:
        return ()
    return tuple(
        {
            "slot_id": fill.slot_id,
            "kind": fill.kind,
            "value": fill.value,
            "asset_id": fill.asset_id,
            "confidence": fill.confidence,
        }
        for fill in assignment.slot_fills
    )


def _template_timing_slots_metadata(chunk: TemplateTimingChunk) -> tuple[dict[str, object], ...]:
    return tuple(
        {
            "slot_id": fill.slot_id,
            "kind": fill.kind,
            "value": fill.value,
            "asset_id": fill.asset_id,
            "clip_id": fill.clip_id,
            "voice_start_sec": fill.voice_start_sec,
            "voice_end_sec": fill.voice_end_sec,
            "template_start_sec": fill.template_start_sec,
            "template_end_sec": fill.template_end_sec,
            "confidence": fill.confidence,
        }
        for fill in chunk.slot_fills
    )


def _template_routing_explanation(assignment: TemplateAssignment | None) -> dict[str, object]:
    if assignment is None:
        return {}
    explanation = assignment.metadata.get("routing_explanation")
    return explanation if isinstance(explanation, dict) else {}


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


def _assignment_for_scene(
    scene_id: str,
    assignments: tuple[TemplateAssignment, ...],
) -> TemplateAssignment | None:
    for assignment in assignments:
        if assignment.scene_id == scene_id:
            return assignment
    return None


def _template_chunks_for_scene(
    scene_id: str,
    chunks: tuple[TemplateTimingChunk, ...],
) -> tuple[TemplateTimingChunk, ...]:
    return tuple(chunk for chunk in chunks if chunk.scene_id == scene_id)


def _execute_plan(
    *,
    context: PipelineContext,
    state: PipelineState,
    renderers: dict[str, V2Renderer],
) -> PipelineState:
    jobs: list[RenderJob] = []
    updated = state
    renderer_context = RendererContext(
        project_root=context.project.root,
        artifacts={artifact.artifact_id: artifact.path for artifact in state.artifact_registry.artifacts},
    )
    for job in state.render.jobs:
        if job.status == "blocked":
            jobs.append(job)
            continue
        renderer = renderers.get(job.renderer)
        if renderer is None:
            jobs.append(replace(job, status="failed", metadata={**job.metadata, "error": "renderer_not_registered"}))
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
        result = renderer.render_job(RenderJobRequest(job=job, context=renderer_context))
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


def _missing_input_artifacts(job: RenderJob, renderer_context: RendererContext) -> tuple[str, ...]:
    missing: list[str] = []
    for asset_id in job.input_asset_ids:
        path = renderer_context.artifacts.get(asset_id)
        if path is None or not path.exists():
            missing.append(asset_id)
    return tuple(missing)
