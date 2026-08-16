from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
import shutil
import subprocess
from typing import Protocol

from obify.domain.motion import MotionClip, MotionPlan, MotionProviderRequest, MotionProviderResult, MotionSegment
from obify.motion.cache import motion_request_fingerprint, reusable_motion_result, with_motion_cache_metadata
from obify.motion.providers.base import MotionProviderError
from obify.motion.providers.depthflow import DepthFlowMotionProvider
from obify.motion.providers.fal import FalMotionProvider, FalSdkMotionClient
from obify.pipeline.context import PipelineContext
from obify.pipeline.stage_activity import emit_stage_activity
from obify.pipeline.state import PipelineState
from obify.storage import ArtifactRef


class MotionRenderStageError(RuntimeError):
    """Raised when motion clips cannot be rendered for assembly."""


class MotionProvider(Protocol):
    def render(self, request: MotionProviderRequest) -> MotionProviderResult:
        """Render one motion provider request."""


@dataclass(frozen=True)
class MotionRenderStage:
    """Execute planned motion requests and register rendered motion clips."""

    providers: dict[str, MotionProvider] | None = None
    execute: bool = False
    name: str = "motion_render"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        if state.motion is None or not state.motion.requests:
            emit_stage_activity(
                context,
                stage=self.name,
                action="skipping motion render",
                subject="no motion requests",
                prefix="Motion Render",
            )
            return state
        if not _motion_enabled(context.settings):
            emit_stage_activity(
                context,
                stage=self.name,
                action="registering existing motion outputs",
                subject="motion disabled",
                prefix="Motion Render",
            )
            return _register_existing_motion_outputs(context, state)
        if not self.execute:
            emit_stage_activity(
                context,
                stage=self.name,
                action="registering existing motion outputs",
                subject="execution disabled",
                prefix="Motion Render",
            )
            return _register_existing_motion_outputs(context, state)

        providers = _providers_for_context(context, self.providers)
        results_by_clip = {result.clip_id: result for result in state.motion.results}
        failed_quality_clip_ids = set(state.motion.quality.failed_clip_ids) if state.motion.quality is not None else set()
        updated = state
        new_results: list[MotionProviderResult] = []
        executed_requests: list[MotionProviderRequest] = []
        reused_count = 0
        rendered_count = 0
        failed_count = 0
        for request in state.motion.requests:
            request = _bind_motion_sequence_source(
                context,
                request,
                results_by_clip=results_by_clip,
            )
            executed_requests.append(request)
            current_index = reused_count + rendered_count + failed_count + 1
            request_fingerprint = motion_request_fingerprint(context, request)
            reusable = reusable_motion_result(
                context,
                request=request,
                result=results_by_clip.get(request.clip_id),
                failed_quality_clip_ids=failed_quality_clip_ids,
            )
            if reusable is not None:
                reused_count += 1
                emit_stage_activity(
                    context,
                    stage=self.name,
                    action="reusing motion clip",
                    subject=request.clip_id,
                    progress=f"{current_index}/{len(state.motion.requests)}",
                    detail=request.output_path,
                    prefix="Motion Render",
                )
                new_results.append(reusable)
                results_by_clip[request.clip_id] = reusable
                updated = _register_motion_artifact(context, updated, request=request, result=reusable)
                continue
            provider = providers.get(request.provider)
            if provider is None:
                raise MotionRenderStageError(f"no motion provider registered for {request.provider!r}")
            try:
                emit_stage_activity(
                    context,
                    stage=self.name,
                    action="rendering motion clip",
                    subject=request.clip_id,
                    progress=f"{current_index}/{len(state.motion.requests)}",
                    detail=f"provider={request.provider}",
                    prefix="Motion Render",
                )
                result = provider.render(request)
            except MotionProviderError as exc:
                failed_count += 1
                result = MotionProviderResult(
                    request_id=request.request_id,
                    clip_id=request.clip_id,
                    provider=request.provider,
                    output_path=request.output_path,
                    status="failed",
                    duration_sec=request.duration_sec,
                    metadata={"error": str(exc)},
                )
                new_results.append(result)
                emit_stage_activity(
                    context,
                    stage=self.name,
                    action="failed motion clip",
                    subject=request.clip_id,
                    progress=f"{current_index}/{len(state.motion.requests)}",
                    detail=str(exc),
                    status="failed",
                    prefix="Motion Render",
                )
                raise MotionRenderStageError(str(exc)) from exc
            result = with_motion_cache_metadata(
                result,
                request_fingerprint=request_fingerprint,
                cache_status="rendered",
            )
            rendered_count += 1
            emit_stage_activity(
                context,
                stage=self.name,
                action="rendered motion clip",
                subject=request.clip_id,
                progress=f"{current_index}/{len(state.motion.requests)}",
                detail=result.output_path,
                prefix="Motion Render",
            )
            new_results.append(result)
            results_by_clip[request.clip_id] = result
            updated = _register_motion_artifact(context, updated, request=request, result=result)

        motion = _motion_with_results(
            context,
            replace(state.motion, requests=tuple(executed_requests)),
            tuple(new_results),
            reused_count=reused_count,
            rendered_count=rendered_count,
            failed_count=failed_count,
        )
        return updated.with_motion(motion)


def _bind_motion_sequence_source(
    context: PipelineContext,
    request: MotionProviderRequest,
    *,
    results_by_clip: dict[str, MotionProviderResult],
) -> MotionProviderRequest:
    if request.metadata.get("sequence_execution_strategy") != "video_chain":
        return request
    predecessor_clip_id = request.metadata.get("sequence_predecessor_clip_id")
    if not isinstance(predecessor_clip_id, str) or not predecessor_clip_id.strip():
        return request
    predecessor = results_by_clip.get(predecessor_clip_id)
    if predecessor is None or predecessor.status != "rendered":
        return replace(
            request,
            metadata={
                **request.metadata,
                "sequence_motion_handoff_delivered": False,
                "sequence_motion_handoff_fallback_reason": "predecessor_motion_unavailable",
            },
        )
    source_video = context.project.resolve(predecessor.output_path)
    output = context.project.cache_path(
        "motion", "sequence-frames", f"{predecessor_clip_id}.final.png"
    )
    if not _extract_final_frame(source_video, output):
        return replace(
            request,
            metadata={
                **request.metadata,
                "sequence_motion_handoff_delivered": False,
                "sequence_motion_handoff_fallback_reason": "final_frame_extraction_failed",
            },
        )
    return replace(
        request,
        source_path=context.project.relative_path(output),
        metadata={
            **request.metadata,
            "sequence_motion_handoff_delivered": True,
            "sequence_motion_handoff_source_clip_id": predecessor_clip_id,
            "sequence_motion_handoff_path": context.project.relative_path(output),
            "sequence_motion_handoff_fallback_reason": None,
        },
    )


def _extract_final_frame(source: Path, output: Path) -> bool:
    if not source.exists() or source.stat().st_size <= 0:
        return False
    output.parent.mkdir(parents=True, exist_ok=True)
    try:
        result = subprocess.run(
            [
                "ffmpeg",
                "-hide_banner",
                "-loglevel",
                "error",
                "-sseof",
                "-0.08",
                "-i",
                str(source),
                "-frames:v",
                "1",
                "-y",
                str(output),
            ],
            capture_output=True,
            timeout=60,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0 and output.exists() and output.stat().st_size > 0


def _motion_enabled(settings: dict) -> bool:
    motion = settings.get("motion") if isinstance(settings.get("motion"), dict) else {}
    return motion.get("enabled") is not False


def _providers_for_context(context: PipelineContext, providers: dict[str, MotionProvider] | None) -> dict[str, MotionProvider]:
    resolved = dict(providers or {})
    if "depthflow" not in resolved:
        resolved["depthflow"] = DepthFlowMotionProvider(
            root=context.project.root,
            executable=_depthflow_executable(context.settings),
            scene_executable=_depthflow_scene_executable(context.settings),
            timeout_sec=_depthflow_timeout_sec(context.settings),
        )
    if "fal" not in resolved:
        api_key = _fal_api_key(context.settings)
        resolved["fal"] = FalMotionProvider(client=FalSdkMotionClient(api_key=api_key), root=context.project.root)
    return resolved


def _depthflow_executable(settings: dict) -> str:
    motion = settings.get("motion") if isinstance(settings.get("motion"), dict) else {}
    depthflow = motion.get("depthflow") if isinstance(motion.get("depthflow"), dict) else {}
    for key in ("exe", "executable"):
        value = depthflow.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return _default_depthflow_executable()


def _default_depthflow_executable() -> str:
    if shutil.which("depthflow"):
        return "depthflow"
    local_exe = Path.home() / ".local" / "bin" / "depthflow.exe"
    if local_exe.exists():
        return local_exe.as_posix()
    return "depthflow"


def _depthflow_scene_executable(settings: dict) -> str | None:
    motion = settings.get("motion") if isinstance(settings.get("motion"), dict) else {}
    depthflow = motion.get("depthflow") if isinstance(motion.get("depthflow"), dict) else {}
    for key in ("scene_executable", "scene_python", "python"):
        value = depthflow.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _depthflow_timeout_sec(settings: dict) -> float:
    motion = settings.get("motion") if isinstance(settings.get("motion"), dict) else {}
    depthflow = motion.get("depthflow") if isinstance(motion.get("depthflow"), dict) else {}
    value = depthflow.get("timeout_sec")
    try:
        timeout = float(value)
    except (TypeError, ValueError):
        return 1800.0
    return timeout if timeout > 0 else 1800.0


def _fal_api_key(settings: dict) -> str | None:
    generation = settings.get("generation") if isinstance(settings.get("generation"), dict) else {}
    fal = generation.get("fal") if isinstance(generation.get("fal"), dict) else {}
    motion = settings.get("motion") if isinstance(settings.get("motion"), dict) else {}
    motion_fal = motion.get("fal") if isinstance(motion.get("fal"), dict) else {}
    for value in (motion_fal.get("api_key"), fal.get("api_key"), settings.get("fal_api_key")):
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _register_existing_motion_outputs(context: PipelineContext, state: PipelineState) -> PipelineState:
    if state.motion is None:
        return state
    updated = state
    for request in state.motion.requests:
        result = next((item for item in state.motion.results if item.clip_id == request.clip_id and item.status == "rendered"), None)
        if result is not None and _result_output_exists(context, result):
            updated = _register_motion_artifact(context, updated, request=request, result=result)
    return updated


def _register_motion_artifact(
    context: PipelineContext,
    state: PipelineState,
    *,
    request: MotionProviderRequest,
    result: MotionProviderResult,
) -> PipelineState:
    if result.status != "rendered":
        return state
    path = context.project.resolve(result.output_path)
    if not path.exists():
        return state
    return state.with_registered_artifact(
        ArtifactRef(
            artifact_id=_motion_artifact_id(request.clip_id),
            path=path,
            kind="motion",
            stage="motion_render",
            metadata={
                "clip_id": request.clip_id,
                "source_asset_id": request.metadata.get("source_asset_id"),
                "provider": request.provider,
                "duration_sec": result.duration_sec,
                "provider_report": result.report_path,
            },
        )
    )


def _motion_with_results(
    context: PipelineContext,
    motion: MotionPlan,
    results: tuple[MotionProviderResult, ...],
    *,
    reused_count: int,
    rendered_count: int,
    failed_count: int,
) -> MotionPlan:
    results_by_clip = {result.clip_id: result for result in results}
    clips = tuple(_clip_with_render_result(context, clip, results_by_clip.get(clip.clip_id)) for clip in motion.clips)
    return replace(
        motion,
        clips=clips,
        results=results,
        metadata={
            **motion.metadata,
            "execution": "executed",
            "rendered_clip_count": sum(1 for result in results if result.status == "rendered"),
            "failed_clip_count": sum(1 for result in results if result.status == "failed"),
            "motion_render_reused_count": reused_count,
            "motion_render_new_count": rendered_count,
            "motion_render_failed_count": failed_count,
        },
    )


def _clip_with_render_result(context: PipelineContext, clip: MotionClip, result: MotionProviderResult | None) -> MotionClip:
    if result is None or result.status != "rendered":
        return clip
    output_path = context.project.relative_path(context.project.resolve(result.output_path))
    segment = MotionSegment(
        segment_id=f"{clip.clip_id}-motion-001",
        clip_id=clip.clip_id,
        provider=result.provider,
        output_path=output_path,
        start_sec=clip.start_sec,
        duration_sec=result.duration_sec or clip.duration_sec,
        status="rendered",
        metadata={"provider_report": result.report_path, **result.metadata},
    )
    return replace(clip, output_path=output_path, status="rendered", segments=(segment,))


def _result_output_exists(context: PipelineContext, result: MotionProviderResult) -> bool:
    return result.status == "rendered" and context.project.resolve(result.output_path).exists()


def _motion_artifact_id(clip_id: str) -> str:
    return f"motion:{clip_id}"
