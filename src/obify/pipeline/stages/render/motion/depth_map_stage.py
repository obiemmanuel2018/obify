from __future__ import annotations

from dataclasses import dataclass, replace
import hashlib
from pathlib import Path
import re
from typing import Any

from obify.domain.motion import MotionProviderRequest
from obify.motion.providers.depthflow.depth import (
    DepthAnything3Estimator,
    DepthMapError,
    cached_depth_map_is_valid,
    depth_cache_key,
)
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.observability.activity import emit_stage_activity
from obify.pipeline.contracts.state import PipelineState


_DEPTH_CACHE_KEY_CHARS = 12
_DEPTH_CLIP_SLUG_CHARS = 32


class DepthMapStageError(RuntimeError):
    """Raised when render-time depth maps cannot be prepared."""


@dataclass(frozen=True)
class DepthMapStage:
    """Generate cached depth maps for local motion providers that support them."""

    execute: bool = False
    name: str = "depth_maps"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        if state.motion is None or not state.motion.requests:
            emit_stage_activity(
                context,
                stage=self.name,
                action="skipping depth maps",
                subject="no motion requests",
                prefix="Depth Maps",
            )
            return state
        if not self.execute or not _motion_enabled(context.settings):
            emit_stage_activity(
                context,
                stage=self.name,
                action="skipping depth maps",
                subject="execution disabled",
                detail=f"execute={self.execute}",
                prefix="Depth Maps",
            )
            return state

        estimator_settings = _depth_anything_3_settings(context.settings)
        estimator = DepthAnything3Estimator(
            python=_depth_anything_3_python(estimator_settings),
            model=_depth_anything_3_model(estimator_settings),
            device=_depth_anything_3_device(estimator_settings),
            timeout_sec=_depth_anything_3_timeout_sec(estimator_settings),
        )
        updated_requests: list[MotionProviderRequest] = []
        reused_count = 0
        rendered_count = 0
        skipped_count = 0

        for request in state.motion.requests:
            if not _request_uses_depth_anything_3(context.settings, request):
                skipped_count += 1
                emit_stage_activity(
                    context,
                    stage=self.name,
                    action="skipping depth map",
                    subject=request.clip_id,
                    detail=f"provider={request.provider}",
                    prefix="Depth Maps",
                )
                updated_requests.append(request)
                continue
            try:
                emit_stage_activity(
                    context,
                    stage=self.name,
                    action="preparing depth map",
                    subject=request.clip_id,
                    progress=f"{reused_count + rendered_count + skipped_count + 1}/{len(state.motion.requests)}",
                    detail=estimator.model,
                    prefix="Depth Maps",
                )
                updated, reused = _request_with_depth_map(
                    context,
                    request,
                    estimator=estimator,
                    model=estimator.model,
                )
            except DepthMapError as exc:
                raise DepthMapStageError(str(exc)) from exc
            if reused:
                reused_count += 1
                action = "reusing depth map"
            else:
                rendered_count += 1
                action = "rendered depth map"
            emit_stage_activity(
                context,
                stage=self.name,
                action=action,
                subject=request.clip_id,
                progress=f"{reused_count + rendered_count + skipped_count}/{len(state.motion.requests)}",
                detail=updated.params.get("depth_path"),
                prefix="Depth Maps",
            )
            updated_requests.append(updated)

        motion = replace(
            state.motion,
            requests=tuple(updated_requests),
            metadata={
                **state.motion.metadata,
                "depth_maps": {
                    "provider": "depth_anything_v3",
                    "model": estimator.model,
                    "reused_count": reused_count,
                    "rendered_count": rendered_count,
                    "skipped_count": skipped_count,
                },
            },
        )
        return state.with_motion(motion)


def _request_with_depth_map(
    context: PipelineContext,
    request: MotionProviderRequest,
    *,
    estimator: DepthAnything3Estimator,
    model: str,
) -> tuple[MotionProviderRequest, bool]:
    source_path = context.project.resolve(request.source_path)
    key = depth_cache_key(source_path=source_path, model=model)
    depth_dir = context.project.cache_path("motion", "depth")
    output_path, report_path = _depth_cache_paths(depth_dir, request, key)
    reused = cached_depth_map_is_valid(output_path, report_path)
    if not reused:
        estimator.render(source_path=source_path, output_path=output_path, report_path=report_path)
    params = dict(request.params)
    params["estimator"] = "depth_anything_v3"
    params["depth_path"] = context.project.relative_path(output_path)
    params["depth_estimator"] = "depth_anything_v3"
    params["depth_report_path"] = context.project.relative_path(report_path)
    return replace(request, params=params), reused


def _depth_cache_paths(depth_dir: Path, request: MotionProviderRequest, key: str) -> tuple[Path, Path]:
    stem = f"{_short_depth_clip_slug(request.clip_id)}.{key[:_DEPTH_CACHE_KEY_CHARS]}"
    return depth_dir / f"{stem}.depth.png", depth_dir / f"{stem}.depth.json"


def _short_depth_clip_slug(clip_id: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", clip_id.strip())
    slug = re.sub(r"-{2,}", "-", slug).strip(".-_")
    if not slug:
        return "clip"
    if len(slug) <= _DEPTH_CLIP_SLUG_CHARS:
        return slug
    digest = hashlib.sha1(slug.encode("utf-8")).hexdigest()[:8]
    prefix = slug[: _DEPTH_CLIP_SLUG_CHARS - len(digest) - 1].rstrip(".-_")
    return f"{prefix}-{digest}"


def _motion_enabled(settings: dict[str, Any]) -> bool:
    motion = settings.get("motion") if isinstance(settings.get("motion"), dict) else {}
    return motion.get("enabled") is not False


def _request_uses_depth_anything_3(settings: dict[str, Any], request: MotionProviderRequest) -> bool:
    if request.provider != "depthflow":
        return False
    if _configured_depthflow_estimator(settings) == "depth_anything_v3":
        return True
    estimator = request.params.get("estimator")
    if isinstance(estimator, str) and estimator.strip():
        return estimator.strip() == "depth_anything_v3"
    return False


def _configured_depthflow_estimator(settings: dict[str, Any]) -> str | None:
    motion = settings.get("motion") if isinstance(settings.get("motion"), dict) else {}
    depthflow = motion.get("depthflow") if isinstance(motion.get("depthflow"), dict) else {}
    estimator = depthflow.get("estimator")
    return estimator.strip() if isinstance(estimator, str) and estimator.strip() else None


def _depth_anything_3_settings(settings: dict[str, Any]) -> dict[str, Any]:
    motion = settings.get("motion") if isinstance(settings.get("motion"), dict) else {}
    depthflow = motion.get("depthflow") if isinstance(motion.get("depthflow"), dict) else {}
    nested = depthflow.get("depth_anything_v3") if isinstance(depthflow.get("depth_anything_v3"), dict) else {}
    flat = {key: depthflow[key] for key in ("model", "device", "timeout_sec", "python") if key in depthflow}
    return {**flat, **nested}


def _depth_anything_3_python(settings: dict[str, Any]) -> str:
    value = settings.get("python")
    return value.strip() if isinstance(value, str) and value.strip() else _default_depth_anything_3_python()


def _default_depth_anything_3_python(*, roots: tuple[Path, ...] | None = None) -> str:
    for root in roots or _default_depth_runtime_roots():
        for candidate in _depth_runtime_python_candidates(root):
            if candidate.exists():
                return candidate.as_posix()
    return "python"


def _default_depth_runtime_roots() -> tuple[Path, ...]:
    roots = [Path.cwd()]
    try:
        roots.append(Path(__file__).resolve().parents[5])
    except IndexError:
        pass
    unique: list[Path] = []
    seen: set[str] = set()
    for root in roots:
        key = root.resolve().as_posix()
        if key not in seen:
            unique.append(root)
            seen.add(key)
    return tuple(unique)


def _depth_runtime_python_candidates(root: Path) -> tuple[Path, ...]:
    depth_venv = root / ".da3-venv"
    return (
        depth_venv / "Scripts" / "python.exe",
        depth_venv / "bin" / "python",
    )


def _depth_anything_3_model(settings: dict[str, Any]) -> str:
    value = settings.get("model")
    return value.strip() if isinstance(value, str) and value.strip() else "depth-anything/DA3MONO-LARGE"


def _depth_anything_3_device(settings: dict[str, Any]) -> str:
    value = settings.get("device")
    return value.strip() if isinstance(value, str) and value.strip() else "auto"


def _depth_anything_3_timeout_sec(settings: dict[str, Any]) -> float:
    value = settings.get("timeout_sec")
    try:
        timeout = float(value)
    except (TypeError, ValueError):
        return 1800.0
    return timeout if timeout > 0 else 1800.0
