from __future__ import annotations

from dataclasses import dataclass
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
import hashlib
import json
import mimetypes
from pathlib import Path
import re
from typing import Any, Callable

from obify.agents import AgentContractError, AgentInput, AgentMedia, AgentRegistry, validated_intent
from obify.domain import AssetRef, Clip
from obify.domain.motion import MotionClip, MotionDecision, MotionPlan, MotionProviderRequest
from obify.motion import (
    MotionProviderCapabilities,
    motion_provider_capabilities_from_config,
    validate_motion_director_intent,
)
from obify.motion.validation import MotionDirectionValidationError
from obify.motion.providers.depthflow.presets import (
    DEPTHFLOW_MOVE_PROGRESS_MODE,
    DEPTHFLOW_PRESET_LIBRARY_VERSION,
    validate_depthflow_controls,
)
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.shared.creative_brief import creative_brief_for_role
from obify.pipeline.observability.activity import emit_stage_activity
from obify.pipeline.contracts.state import PipelineState


class MotionStageError(ValueError):
    """Raised when motion planning cannot produce trusted requests."""


@dataclass(frozen=True)
class MotionStage:
    """Create provider-ready motion requests from voice-timed clips and resolved assets."""

    agents: AgentRegistry | None = None
    name: str = "motion"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        if state.motion is not None and (state.motion.clips or state.motion.decisions):
            if (
                state.motion.provider == "depthflow"
                and state.motion.metadata.get("preset_library_version")
                != DEPTHFLOW_PRESET_LIBRARY_VERSION
            ):
                emit_stage_activity(
                    context,
                    stage=self.name,
                    action="invalidating legacy motion plan",
                    subject="DepthFlow preset library changed",
                    detail=f"version={DEPTHFLOW_PRESET_LIBRARY_VERSION}",
                    prefix="Motion Director",
                )
            else:
                emit_stage_activity(
                    context,
                    stage=self.name,
                    action="reusing existing motion plan",
                    subject=f"{len(state.motion.clips)} clip(s)",
                    detail=f"provider={state.motion.provider}",
                    prefix="Motion Director",
                )
                return state
        capabilities = motion_provider_capabilities_from_config(context.settings)
        if capabilities is None:
            emit_stage_activity(
                context,
                stage=self.name,
                action="skipping motion",
                subject="motion provider disabled",
                detail="no provider capabilities configured",
                prefix="Motion Director",
            )
            return state.with_motion(
                MotionPlan(
                    provider="fal",
                    metadata={
                        "stage": self.name,
                        "enabled": False,
                        "request_count": 0,
                        "clip_count": 0,
                    },
                )
            )

        clips = tuple(state.clips.clips if state.clips is not None else ())
        if not clips or state.assets is None:
            emit_stage_activity(
                context,
                stage=self.name,
                action="skipping motion",
                subject="missing clips or assets",
                detail=f"provider={capabilities.provider_id}",
                prefix="Motion Director",
            )
            return state.with_motion(
                MotionPlan(
                    provider=capabilities.provider_id,
                    metadata={
                        "stage": self.name,
                        "enabled": True,
                        "request_count": 0,
                        "clip_count": 0,
                        "skip_reason": "missing_clips_or_assets",
                    },
                )
            )

        assets_by_clip = _assets_by_clip(state.assets.assets)
        image_clips = tuple(
            clip
            for clip in clips
            if _asset_for_clip(clip, assets_by_clip, kind="image") is not None
        )
        skipped = tuple(
            _skip_payload(clip, assets_by_clip) for clip in clips if clip not in image_clips
        )
        emit_stage_activity(
            context,
            stage=self.name,
            action="planning motion requests",
            subject=f"{len(image_clips)} image clip(s)",
            progress=f"0/{len(image_clips)}",
            detail=(
                f"provider={capabilities.provider_id} skipped={len(skipped)} "
                "- awaiting Motion Director direction"
            ),
            prefix="Motion Director",
        )
        directions = _motion_directions(
            context,
            state,
            self.agents,
            image_clips=image_clips,
            assets_by_clip=assets_by_clip,
            capabilities=capabilities,
        )

        decisions: list[MotionDecision] = []
        motion_clips: list[MotionClip] = []
        requests: list[MotionProviderRequest] = []
        for index, clip in enumerate(image_clips, start=1):
            asset = _asset_for_clip(clip, assets_by_clip, kind="image")
            if asset is None:
                continue
            direction = directions.get(clip.clip_id) or _deterministic_direction(
                context,
                clip=clip,
                asset=asset,
                capabilities=capabilities,
            )
            if capabilities.provider_id == "depthflow":
                decision = _depthflow_motion_decision(direction, clip_id=clip.clip_id)
                decisions.append(decision)
                if decision.treatment == "still":
                    continue
            output_path = context.project.relative_path(
                context.project.cache_path("motion", "clips", f"{clip.clip_id}.motion.mp4")
            )
            output_spec = _output_spec_payload(context)
            params = _motion_params(
                context,
                direction=direction,
                capabilities=capabilities,
                asset=asset,
                output_spec=output_spec,
            )
            motion_clip = MotionClip(
                clip_id=clip.clip_id,
                source_asset_id=asset.asset_id,
                provider=capabilities.provider_id,
                output_path=output_path,
                start_sec=round(float(clip.start_sec), 3),
                end_sec=round(float(clip.end_sec), 3),
                duration_sec=round(float(clip.duration_sec), 3),
                motion_intent=str(
                    direction.get("reason")
                    or direction.get("motion_intent")
                    or clip.motion_style
                    or "subtle documentary motion"
                ),
                params=params,
                metadata={
                    **_metadata_payload(
                        scene_id=clip.scene_id,
                        asset_path=asset.path,
                        source_asset_kind=asset.kind,
                        direction_source=direction.get("_source", "agent"),
                        reason=direction.get("reason") or direction.get("camera_behavior"),
                        preset=params.get("preset"),
                        treatment=direction.get("treatment"),
                        intensity=direction.get("intensity"),
                        direction=direction.get("direction"),
                        risk_flags=direction.get("risk_flags"),
                        confidence=direction.get("confidence"),
                        output_spec=output_spec,
                    ),
                },
            )
            motion_clips.append(motion_clip)
            requests.append(
                MotionProviderRequest(
                    request_id=f"motion-request-{index:03d}",
                    clip_id=clip.clip_id,
                    provider=capabilities.provider_id,
                    source_path=asset.path,
                    output_path=output_path,
                    duration_sec=motion_clip.duration_sec,
                    params=params,
                    metadata={
                        "source_asset_id": asset.asset_id,
                        "scene_id": clip.scene_id,
                        "clip_start_sec": motion_clip.start_sec,
                        "clip_end_sec": motion_clip.end_sec,
                        "output_spec": output_spec,
                    },
                )
            )

        emit_stage_activity(
            context,
            stage=self.name,
            action="planned motion requests",
            subject=f"{len(requests)} request(s)",
            progress=f"{len(requests)}/{len(clips)}",
            detail=f"provider={capabilities.provider_id}",
            prefix="Motion Director",
        )
        return state.with_motion(
            MotionPlan(
                provider=capabilities.provider_id,
                decisions=tuple(decisions),
                clips=tuple(motion_clips),
                requests=tuple(requests),
                metadata={
                    "stage": self.name,
                    "enabled": True,
                    "provider": capabilities.provider_id,
                    "preset_library_version": (
                        DEPTHFLOW_PRESET_LIBRARY_VERSION
                        if capabilities.provider_id == "depthflow"
                        else None
                    ),
                    "move_progress_mode": (
                        DEPTHFLOW_MOVE_PROGRESS_MODE
                        if capabilities.provider_id == "depthflow"
                        else None
                    ),
                    "decision_count": len(decisions),
                    "still_count": sum(
                        1 for decision in decisions if decision.treatment == "still"
                    ),
                    "depthflow_count": sum(
                        1 for decision in decisions if decision.treatment == "depthflow"
                    ),
                    "intensity_distribution": _intensity_distribution(decisions),
                    "request_count": len(requests),
                    "clip_count": len(motion_clips),
                    "skipped_clip_count": len(skipped),
                    "skipped_clips": skipped,
                    "provider_capabilities": _capability_payload(capabilities),
                    "output_spec": _output_spec_payload(context),
                },
            )
        )


def _assets_by_clip(assets: tuple[AssetRef, ...]) -> dict[str, tuple[AssetRef, ...]]:
    grouped: dict[str, list[AssetRef]] = {}
    for asset in assets:
        clip_id = (
            asset.metadata.get("clip_id")
            if isinstance(asset.metadata.get("clip_id"), str)
            else asset.beat_id
        )
        if clip_id:
            grouped.setdefault(str(clip_id), []).append(asset)
    return {clip_id: tuple(values) for clip_id, values in grouped.items()}


def _asset_for_clip(
    clip: Clip, assets_by_clip: dict[str, tuple[AssetRef, ...]], *, kind: str
) -> AssetRef | None:
    for asset in assets_by_clip.get(clip.clip_id, ()):
        if asset.kind == kind and asset.path:
            return asset
    return None


def _skip_payload(clip: Clip, assets_by_clip: dict[str, tuple[AssetRef, ...]]) -> dict[str, Any]:
    kinds = tuple(asset.kind for asset in assets_by_clip.get(clip.clip_id, ()))
    reason = "video_asset" if "video" in kinds else "no_image_asset"
    return {"clip_id": clip.clip_id, "reason": reason, "asset_kinds": kinds}


def _motion_directions(
    context: PipelineContext,
    state: PipelineState,
    agents: AgentRegistry | None,
    *,
    image_clips: tuple[Clip, ...],
    assets_by_clip: dict[str, tuple[AssetRef, ...]],
    capabilities: MotionProviderCapabilities,
) -> dict[str, dict[str, Any]]:
    if not image_clips or agents is None or agents.get("motion_director") is None:
        return {}
    directions: dict[str, dict[str, Any]] = {}
    pending: list[Clip] = []
    exact_cache_hits = 0
    stale_cache_hits = 0
    for clip in image_clips:
        cached = _load_cached_motion_direction(
            context,
            clip,
            assets_by_clip=assets_by_clip,
            capabilities=capabilities,
        )
        if cached is None:
            pending.append(clip)
        else:
            directions[clip.clip_id] = cached
            if cached.get("_cache_status") == "stale_reused":
                stale_cache_hits += 1
            else:
                exact_cache_hits += 1
    if exact_cache_hits or stale_cache_hits:
        emit_stage_activity(
            context,
            stage="motion",
            action="reused motion direction cache",
            subject=f"{exact_cache_hits + stale_cache_hits} clip(s)",
            progress=f"{exact_cache_hits + stale_cache_hits}/{len(image_clips)}",
            detail=f"exact={exact_cache_hits} stale={stale_cache_hits} pending={len(pending)}",
            prefix="Motion Director",
        )
    batch_size = _motion_director_batch_size(context)
    batches = _clip_batches(tuple(pending), batch_size)
    max_workers = _motion_director_parallelism(context, batch_count=len(batches))
    _emit_motion_direction_progress(
        context,
        action="preparing motion direction batches",
        subject=f"{len(pending)} uncached clip(s)",
        batch_progress=f"0/{len(batches)} batches",
        clip_progress=f"{exact_cache_hits + stale_cache_hits}/{len(image_clips)} clips directed",
        detail=f"batch_size={batch_size} parallel={max_workers}",
    )

    def cache_batch(batch: tuple[Clip, ...], batch_directions: dict[str, dict[str, Any]]) -> None:
        directions.update(batch_directions)
        for clip in batch:
            direction = directions.get(clip.clip_id)
            if direction is not None:
                _write_cached_motion_direction(
                    context,
                    clip,
                    assets_by_clip=assets_by_clip,
                    capabilities=capabilities,
                    direction=direction,
                )

    if max_workers <= 1:
        for batch_index, batch in enumerate(batches, start=1):
            _emit_motion_direction_progress(
                context,
                action="requesting motion direction",
                subject=f"batch {batch_index}/{len(batches)}",
                batch_progress=f"{batch_index - 1}/{len(batches)} batches",
                clip_progress=(
                    f"{exact_cache_hits + stale_cache_hits + (batch_index - 1) * batch_size}"
                    f"/{len(image_clips)} clips directed"
                ),
                detail=f"{len(batch)} clip(s) sent to Motion Director",
            )
            cache_batch(
                batch,
                _run_motion_direction_batch(
                    context,
                    agents,
                    state=state,
                    batch=batch,
                    batch_index=batch_index,
                    batch_count=len(batches),
                    assets_by_clip=assets_by_clip,
                    capabilities=capabilities,
                ),
            )
            _emit_motion_direction_progress(
                context,
                action="received motion direction",
                subject=f"batch {batch_index}/{len(batches)}",
                batch_progress=f"{batch_index}/{len(batches)} batches",
                clip_progress=(
                    f"{exact_cache_hits + stale_cache_hits + min(batch_index * batch_size, len(pending))}"
                    f"/{len(image_clips)} clips directed"
                ),
                detail=f"{len(batch)} clip(s) validated and cached",
            )
    else:
        _run_parallel_motion_direction_batches(
            context,
            agents,
            state=state,
            batches=batches,
            max_workers=max_workers,
            assets_by_clip=assets_by_clip,
            capabilities=capabilities,
            on_batch_result=lambda result_index, batch_directions: cache_batch(
                batches[result_index], batch_directions
            ),
        )
    return directions


def _emit_motion_direction_progress(
    context: PipelineContext | None,
    *,
    action: str,
    subject: str,
    batch_progress: str,
    clip_progress: str,
    detail: str,
) -> None:
    if context is None:
        return
    emit_stage_activity(
        context,
        stage="motion",
        action=action,
        subject=subject,
        progress=batch_progress,
        detail=f"{clip_progress}; {detail}",
        prefix="Motion Director",
    )


def _run_parallel_motion_direction_batches(
    context: PipelineContext,
    agents: AgentRegistry,
    *,
    state: PipelineState | None = None,
    batches: tuple[tuple[Clip, ...], ...],
    max_workers: int,
    assets_by_clip: dict[str, tuple[AssetRef, ...]],
    capabilities: MotionProviderCapabilities,
    on_batch_result: Callable[[int, dict[str, dict[str, Any]]], None] | None = None,
) -> tuple[dict[str, dict[str, Any]], ...]:
    batch_count = len(batches)
    ordered_results: list[dict[str, dict[str, Any]] | None] = [None] * batch_count
    next_batch_index = 0
    in_flight: dict[Future[dict[str, dict[str, Any]]], int] = {}
    completed_batches = 0
    completed_clips = 0

    with ThreadPoolExecutor(
        max_workers=max_workers,
        thread_name_prefix="obify-motion-director",
    ) as executor:

        def submit_next() -> bool:
            nonlocal next_batch_index
            if next_batch_index >= batch_count:
                return False
            result_index = next_batch_index
            batch = batches[result_index]
            future = executor.submit(
                _run_motion_direction_batch,
                context,
                agents,
                state=state,
                batch=batch,
                batch_index=result_index + 1,
                batch_count=batch_count,
                assets_by_clip=assets_by_clip,
                capabilities=capabilities,
            )
            in_flight[future] = result_index
            next_batch_index += 1
            _emit_motion_direction_progress(
                context,
                action="requesting motion direction",
                subject=f"batch {result_index + 1}/{batch_count}",
                batch_progress=f"{completed_batches}/{batch_count} batches",
                clip_progress=f"{completed_clips}/{sum(len(batch) for batch in batches)} clips directed",
                detail=f"{len(batch)} clip(s) sent; {len(in_flight)} batch(es) in flight",
            )
            return True

        for _ in range(min(max_workers, batch_count)):
            submit_next()
        _emit_motion_direction_progress(
            context,
            action="waiting for Motion Director",
            subject=f"{len(in_flight)} batch(es) in flight",
            batch_progress=f"0/{batch_count} batches",
            clip_progress=f"0/{sum(len(batch) for batch in batches)} clips directed",
            detail="agent responses are validated as each batch returns",
        )

        try:
            while in_flight:
                done, _ = wait(tuple(in_flight), return_when=FIRST_COMPLETED)
                completed: list[tuple[int, dict[str, dict[str, Any]]]] = []
                first_error: BaseException | None = None
                for future in sorted(done, key=in_flight.__getitem__):
                    result_index = in_flight[future]
                    try:
                        completed.append((result_index, future.result()))
                    except (
                        BaseException
                    ) as exc:  # pragma: no cover - defensive around worker failures.
                        first_error = first_error or exc
                for future in done:
                    del in_flight[future]
                for result_index, result in completed:
                    ordered_results[result_index] = result
                    if on_batch_result is not None:
                        on_batch_result(result_index, result)
                    completed_batches += 1
                    completed_clips += len(batches[result_index])
                    _emit_motion_direction_progress(
                        context,
                        action="received motion direction",
                        subject=f"batch {result_index + 1}/{batch_count}",
                        batch_progress=f"{completed_batches}/{batch_count} batches",
                        clip_progress=(
                            f"{completed_clips}/{sum(len(batch) for batch in batches)} clips directed"
                        ),
                        detail=f"validated; {len(in_flight)} batch(es) still in flight",
                    )
                if first_error is not None:
                    raise first_error
                for _ in completed:
                    submit_next()
        except Exception:
            for future in in_flight:
                future.cancel()
            raise

    if any(result is None for result in ordered_results):
        raise MotionStageError(
            "motion direction batch scheduling ended before all results completed"
        )
    return tuple(result for result in ordered_results if result is not None)


def _run_motion_direction_batch(
    context: PipelineContext,
    agents: AgentRegistry,
    *,
    state: PipelineState | None = None,
    batch: tuple[Clip, ...],
    batch_index: int,
    batch_count: int,
    assets_by_clip: dict[str, tuple[AssetRef, ...]],
    capabilities: MotionProviderCapabilities,
) -> dict[str, dict[str, Any]]:
    result = agents.run(
        AgentInput(
            role="motion_director",
            creative_brief=creative_brief_for_role(
                context, state or PipelineState(), "motion_director"
            ),
            task="Create provider-aware motion direction for voice-timed visual clips.",
            context={
                "provider": capabilities.provider_id,
                "provider_capabilities": _capability_payload(capabilities),
                "provider_guidance": _provider_guidance(capabilities),
                "visual_identity": context.settings.get("visual_identity", {}),
                "clips": tuple(_clip_context(clip, assets_by_clip) for clip in batch),
                "batch": {
                    "index": batch_index,
                    "total": batch_count,
                },
            },
            constraints=(
                "do not change the selected provider",
                "match each supplied clip_id exactly once",
                "do not invent durations",
                "preserve visual continuity and source image identity",
            ),
            media=_motion_media(context, batch, assets_by_clip),
        )
    )
    try:
        intent = validated_intent(result, role="motion_director")
        validate_motion_director_intent(
            intent,
            capabilities=capabilities,
            expected_clip_ids=tuple(clip.clip_id for clip in batch),
        )
    except (AgentContractError, MotionDirectionValidationError) as exc:
        raise MotionStageError(
            f"motion_director returned unusable motion direction: {exc}"
        ) from exc
    return {
        str(item["clip_id"]): {**item, "_source": "motion_director"}
        for item in intent.get("clip_directions", ())
        if isinstance(item, dict) and item.get("clip_id")
    }


def _clip_batches(clips: tuple[Clip, ...], batch_size: int) -> tuple[tuple[Clip, ...], ...]:
    return tuple(
        tuple(clips[index : index + batch_size]) for index in range(0, len(clips), batch_size)
    )


def _motion_director_batch_size(context: PipelineContext) -> int:
    motion_config = (
        context.settings.get("motion") if isinstance(context.settings.get("motion"), dict) else {}
    )
    director_config = (
        motion_config.get("director") if isinstance(motion_config.get("director"), dict) else {}
    )
    configured = director_config.get("max_batch_clips")
    if isinstance(configured, int) and not isinstance(configured, bool):
        return max(1, min(configured, 8))
    return 4


def _motion_director_parallelism(context: PipelineContext, *, batch_count: int) -> int:
    if batch_count <= 1:
        return 1
    agents_config = (
        context.settings.get("agents") if isinstance(context.settings.get("agents"), dict) else {}
    )
    agent_config = (
        agents_config.get("motion_director")
        if isinstance(agents_config.get("motion_director"), dict)
        else {}
    )
    motion_config = (
        context.settings.get("motion") if isinstance(context.settings.get("motion"), dict) else {}
    )
    director_config = (
        motion_config.get("director") if isinstance(motion_config.get("director"), dict) else {}
    )
    configured = agent_config.get(
        "max_parallel_batches",
        director_config.get("max_parallel_batches"),
    )
    if isinstance(configured, int) and not isinstance(configured, bool):
        return max(1, min(configured, batch_count, 4))
    return 1


def _load_cached_motion_direction(
    context: PipelineContext,
    clip: Clip,
    *,
    assets_by_clip: dict[str, tuple[AssetRef, ...]],
    capabilities: MotionProviderCapabilities,
) -> dict[str, Any] | None:
    path = _motion_direction_cache_path(context, clip.clip_id)
    if not path.exists():
        return None
    try:
        data = context.manifests.read_json(path)
    except (OSError, json.JSONDecodeError, ValueError):
        return None
    if data.get("fingerprint") != _motion_direction_cache_fingerprint(
        context,
        clip,
        assets_by_clip=assets_by_clip,
        capabilities=capabilities,
    ):
        return _stale_cached_motion_direction(data, clip=clip, capabilities=capabilities)
    direction = data.get("direction")
    if not isinstance(direction, dict) or direction.get("clip_id") != clip.clip_id:
        return None
    return {**direction, "_source": "motion_director"}


def _stale_cached_motion_direction(
    data: dict[str, Any],
    *,
    clip: Clip,
    capabilities: MotionProviderCapabilities,
) -> dict[str, Any] | None:
    if capabilities.provider_id != "depthflow":
        return None
    if data.get("preset_library_version") != DEPTHFLOW_PRESET_LIBRARY_VERSION:
        return None
    if data.get("provider") != capabilities.provider_id:
        return None
    direction = data.get("direction")
    if not isinstance(direction, dict) or direction.get("clip_id") != clip.clip_id:
        return None
    try:
        if direction.get("treatment") == "depthflow":
            validate_depthflow_controls(
                direction.get("preset"),
                intensity=direction.get("intensity"),
                direction=direction.get("direction"),
                confidence=float(direction.get("confidence", 0.0)),
                risk_flags=tuple(direction.get("risk_flags", ())),
            )
        elif direction.get("treatment") != "still":
            return None
    except ValueError:
        return None
    return {
        **direction,
        "_source": "motion_director_stale_cache",
        "_cache_status": "stale_reused",
    }


def _write_cached_motion_direction(
    context: PipelineContext,
    clip: Clip,
    *,
    assets_by_clip: dict[str, tuple[AssetRef, ...]],
    capabilities: MotionProviderCapabilities,
    direction: dict[str, Any],
) -> None:
    context.manifests.write_json(
        _motion_direction_cache_path(context, clip.clip_id),
        {
            "kind": "obify.v2.motion_director_clip_cache",
            "clip_id": clip.clip_id,
            "provider": capabilities.provider_id,
            "preset_library_version": (
                DEPTHFLOW_PRESET_LIBRARY_VERSION
                if capabilities.provider_id == "depthflow"
                else None
            ),
            "fingerprint": _motion_direction_cache_fingerprint(
                context,
                clip,
                assets_by_clip=assets_by_clip,
                capabilities=capabilities,
            ),
            "direction": _motion_direction_cache_payload(direction, capabilities=capabilities),
        },
    )


def _motion_direction_cache_path(context: PipelineContext, clip_id: str) -> Path:
    return context.project.plans_dir / "motion-director-clips" / f"{_safe_cache_name(clip_id)}.json"


def _motion_direction_cache_fingerprint(
    context: PipelineContext,
    clip: Clip,
    *,
    assets_by_clip: dict[str, tuple[AssetRef, ...]],
    capabilities: MotionProviderCapabilities,
) -> str:
    payload = {
        "provider": capabilities.provider_id,
        "provider_guidance": _provider_guidance(capabilities),
        "visual_identity": context.settings.get("visual_identity", {}),
        "clip": _clip_context(clip, assets_by_clip),
        "asset_signature": _clip_asset_signature(context, clip, assets_by_clip),
    }
    encoded = json.dumps(payload, sort_keys=True, default=str, separators=(",", ":")).encode(
        "utf-8"
    )
    return hashlib.sha256(encoded).hexdigest()


def _clip_asset_signature(
    context: PipelineContext,
    clip: Clip,
    assets_by_clip: dict[str, tuple[AssetRef, ...]],
) -> dict[str, Any]:
    asset = _asset_for_clip(clip, assets_by_clip, kind="image")
    if asset is None:
        return {}
    path = context.project.resolve(asset.path)
    try:
        stat = path.stat()
    except OSError:
        return {"path": asset.path, "exists": False}
    return {
        "path": asset.path,
        "size": stat.st_size,
        "mtime_ns": stat.st_mtime_ns,
    }


def _safe_cache_name(value: str) -> str:
    safe = re.sub(r"[^A-Za-z0-9_.-]+", "-", value.strip())
    return safe.strip(".-") or "clip"


def _motion_direction_cache_payload(
    direction: dict[str, Any],
    *,
    capabilities: MotionProviderCapabilities,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "clip_id": direction.get("clip_id"),
        "provider": capabilities.provider_id,
        "reason": direction.get("reason")
        or direction.get("camera_behavior")
        or direction.get("motion_intent"),
    }
    if capabilities.provider_id == "depthflow":
        payload.update(
            treatment=direction.get("treatment"),
            risk_flags=direction.get("risk_flags", ()),
            confidence=direction.get("confidence", 0.0),
        )
        if direction.get("treatment") == "depthflow":
            payload.update(
                preset=direction.get("preset"),
                intensity=direction.get("intensity"),
                direction=direction.get("direction"),
            )
    elif capabilities.provider_id == "fal":
        payload["prompt"] = direction.get("prompt")
        if direction.get("negative_prompt"):
            payload["negative_prompt"] = direction.get("negative_prompt")
        options = direction.get("options")
        if isinstance(options, dict) and options:
            payload["options"] = options
    return {key: value for key, value in payload.items() if value not in (None, "", (), {})}


def _clip_context(clip: Clip, assets_by_clip: dict[str, tuple[AssetRef, ...]]) -> dict[str, Any]:
    asset = _asset_for_clip(clip, assets_by_clip, kind="image")
    return {
        "clip_id": clip.clip_id,
        "scene_id": clip.scene_id,
        "start_sec": clip.start_sec,
        "end_sec": clip.end_sec,
        "duration_sec": clip.duration_sec,
        "narration": clip.narration,
        "visual_brief": clip.visual_brief,
        "motion_style": clip.motion_style,
        "character_ids": clip.character_ids,
        "source_asset": {
            "asset_id": asset.asset_id if asset else None,
            "kind": asset.kind if asset else None,
            "path": asset.path if asset else None,
            "width": asset.width if asset else None,
            "height": asset.height if asset else None,
            "metadata": asset.metadata if asset else {},
        },
        "clip_metadata": clip.metadata,
    }


def _motion_media(
    context: PipelineContext,
    image_clips: tuple[Clip, ...],
    assets_by_clip: dict[str, tuple[AssetRef, ...]],
) -> tuple[AgentMedia, ...]:
    media: list[AgentMedia] = []
    for clip in image_clips:
        asset = _asset_for_clip(clip, assets_by_clip, kind="image")
        if asset is None:
            continue
        resolved_path = context.project.resolve(asset.path)
        media.append(
            AgentMedia(
                kind="image",
                path=resolved_path.as_posix(),
                label=clip.clip_id,
                mime_type=_image_mime_type(resolved_path.as_posix()),
                metadata={
                    "clip_id": clip.clip_id,
                    "scene_id": clip.scene_id,
                    "asset_id": asset.asset_id,
                    "source_path": asset.path,
                    "width": asset.width,
                    "height": asset.height,
                },
            )
        )
    return tuple(media)


def _image_mime_type(path: str) -> str:
    return mimetypes.guess_type(path)[0] or "image/png"


def _provider_guidance(capabilities: MotionProviderCapabilities) -> dict[str, Any]:
    guidance = dict(capabilities.guidance)
    if capabilities.provider_id == "depthflow":
        from obify.motion.providers.depthflow.presets import (
            depthflow_preset_guidance,
            depthflow_preset_names,
        )

        for key in ("provider_params", "camera_limits", "camera_behavior"):
            guidance.pop(key, None)
        guidance["preset_selection"] = {
            "mode": "validated_depthflow_presets",
            "library_version": DEPTHFLOW_PRESET_LIBRARY_VERSION,
            "agent_task": (
                "choose still when motion does not add meaning; otherwise choose compatible validated "
                "preset, intensity, and direction controls"
            ),
            "current_contract": (
                "Return treatment, risk_flags, confidence, and reason for every clip. DepthFlow "
                "treatments also require preset, intensity, and direction."
            ),
        }
        guidance["allowed_preset_names"] = depthflow_preset_names()
        guidance["preset_options"] = depthflow_preset_guidance()
    return guidance


def _metadata_payload(**values: Any) -> dict[str, Any]:
    return {key: value for key, value in values.items() if value not in (None, "", (), {})}


def _deterministic_direction(
    context: PipelineContext,
    *,
    clip: Clip,
    asset: AssetRef,
    capabilities: MotionProviderCapabilities,
) -> dict[str, Any]:
    prompt_parts = [
        clip.visual_brief,
        f"narration moment: {clip.narration}" if clip.narration else None,
        f"motion: {clip.motion_style}" if clip.motion_style else "subtle documentary motion",
        "keep the source image identity stable",
    ]
    direction: dict[str, Any] = {
        "_source": "deterministic",
        "clip_id": clip.clip_id,
        "provider": capabilities.provider_id,
        "reason": clip.motion_style or "subtle documentary motion",
    }
    if capabilities.provider_id == "depthflow":
        return {
            **direction,
            "treatment": "still",
            "risk_flags": (),
            "confidence": 0.0,
            "reason": "No validated AI direction was available, so preserve the source still.",
        }
    return {
        **direction,
        "prompt": ", ".join(part for part in prompt_parts if part),
        "negative_prompt": _negative_prompt(context, capabilities),
    }


def _depthflow_motion_decision(direction: dict[str, Any], *, clip_id: str) -> MotionDecision:
    treatment = str(direction.get("treatment") or "still")
    return MotionDecision(
        clip_id=clip_id,
        treatment="depthflow" if treatment == "depthflow" else "still",
        reason=str(direction.get("reason") or "Preserve the source still."),
        preset=str(direction["preset"]) if treatment == "depthflow" else None,
        intensity=direction.get("intensity") if treatment == "depthflow" else None,
        direction=direction.get("direction") if treatment == "depthflow" else None,
        risk_flags=tuple(str(value) for value in direction.get("risk_flags", ())),
        confidence=float(direction.get("confidence", 0.0)),
        source=str(direction.get("_source") or "motion_director"),
    )


def _intensity_distribution(decisions: list[MotionDecision]) -> dict[str, int]:
    return {
        intensity: sum(1 for decision in decisions if decision.intensity == intensity)
        for intensity in ("micro", "subtle", "expressive")
    }


def _motion_params(
    context: PipelineContext,
    *,
    direction: dict[str, Any],
    capabilities: MotionProviderCapabilities,
    asset: AssetRef | None = None,
    output_spec: dict[str, Any] | None = None,
) -> dict[str, Any]:
    motion_config = (
        context.settings.get("motion") if isinstance(context.settings.get("motion"), dict) else {}
    )
    provider_config = (
        motion_config.get(capabilities.provider_id)
        if isinstance(motion_config.get(capabilities.provider_id), dict)
        else {}
    )
    if capabilities.provider_id == "depthflow":
        params = _depthflow_motion_params(
            provider_config, direction, asset=asset, output_spec=output_spec
        )
    else:
        options = direction.get("options") if isinstance(direction.get("options"), dict) else {}
        params = {**provider_config, **options}
    if capabilities.supports_prompts:
        params["prompt"] = direction.get("prompt")
    if capabilities.supports_negative_prompts:
        params["negative_prompt"] = direction.get("negative_prompt") or _negative_prompt(
            context, capabilities
        )
    if capabilities.provider_id != "depthflow":
        _apply_output_dimensions(params, output_spec=output_spec, asset=asset)
    return {key: value for key, value in params.items() if value not in (None, "", ())}


def _depthflow_motion_params(
    provider_config: dict[str, Any],
    direction: dict[str, Any],
    *,
    asset: AssetRef | None = None,
    output_spec: dict[str, Any] | None = None,
) -> dict[str, Any]:
    params = {
        key: value for key, value in provider_config.items() if key not in {"preset", "camera"}
    }
    preset_name = direction.get("preset") if isinstance(direction.get("preset"), str) else None
    if preset_name is None:
        configured = provider_config.get("preset")
        preset_name = (
            configured
            if isinstance(configured, str) and configured.strip()
            else "soft_depth_float"
        )
    intensity = str(direction.get("intensity") or "micro")
    motion_direction = str(direction.get("direction") or "centered")
    confidence = float(direction.get("confidence", 0.0))
    risk_flags = tuple(str(value) for value in direction.get("risk_flags", ()))
    preset = validate_depthflow_controls(
        preset_name,
        intensity=intensity,
        direction=motion_direction,
        confidence=confidence,
        risk_flags=risk_flags,
    )
    params["preset"] = preset.name
    params["preset_library_version"] = DEPTHFLOW_PRESET_LIBRARY_VERSION
    params["move_progress_mode"] = DEPTHFLOW_MOVE_PROGRESS_MODE
    params["intensity"] = intensity
    params["direction"] = motion_direction
    params["confidence"] = confidence
    params["risk_flags"] = risk_flags
    if preset.camera:
        params["camera"] = dict(preset.camera)
    params["preset_description"] = preset.description
    if preset.scene_name:
        params["depthflow_scene"] = preset.scene_name
    render_settings = preset.render_settings
    if render_settings:
        params["preset_render"] = dict(render_settings)
        for key, value in render_settings.items():
            if key not in params:
                params[key] = value
    _apply_output_dimensions(params, output_spec=output_spec, asset=asset)
    return params


def _apply_output_dimensions(
    params: dict[str, Any],
    *,
    output_spec: dict[str, Any] | None,
    asset: AssetRef | None,
) -> None:
    output_width, output_height = _output_dimensions(output_spec)
    if output_width is not None and output_height is not None:
        params["width"] = output_width
        params["height"] = output_height
        params["output_size_source"] = "output_spec"
        output_aspect = output_spec.get("aspect") if output_spec else None
        output_quality = output_spec.get("quality") if output_spec else None
        if output_aspect:
            params["output_aspect"] = output_aspect
        if output_quality:
            params["output_quality"] = output_quality
        output_fps = output_spec.get("fps") if output_spec else None
        if (
            isinstance(output_fps, int)
            and not isinstance(output_fps, bool)
            and output_fps > 0
            and "fps" not in params
        ):
            params["fps"] = output_fps
        return
    source_width, source_height = _asset_dimensions(asset)
    if source_width is not None and source_height is not None:
        params["width"] = source_width
        params["height"] = source_height
        params["output_size_source"] = "asset"


def _output_spec_payload(context: PipelineContext) -> dict[str, Any] | None:
    value = context.settings.get("output_spec")
    if not isinstance(value, dict):
        return None
    width = value.get("width")
    height = value.get("height")
    if not (
        isinstance(width, int)
        and not isinstance(width, bool)
        and width > 0
        and isinstance(height, int)
        and not isinstance(height, bool)
        and height > 0
    ):
        return None
    payload: dict[str, Any] = {"width": width, "height": height}
    for key in ("aspect", "quality", "fps"):
        item = value.get(key)
        if item not in (None, "", (), {}):
            payload[key] = item
    return payload


def _output_dimensions(output_spec: dict[str, Any] | None) -> tuple[int | None, int | None]:
    if not output_spec:
        return None, None
    width = output_spec.get("width")
    height = output_spec.get("height")
    if (
        isinstance(width, int)
        and not isinstance(width, bool)
        and width > 0
        and isinstance(height, int)
        and not isinstance(height, bool)
        and height > 0
    ):
        return width, height
    return None, None


def _asset_dimensions(asset: AssetRef | None) -> tuple[int | None, int | None]:
    if asset is None:
        return None, None
    width = (
        asset.width if isinstance(asset.width, int) and not isinstance(asset.width, bool) else None
    )
    height = (
        asset.height
        if isinstance(asset.height, int) and not isinstance(asset.height, bool)
        else None
    )
    if width is None or height is None or width <= 0 or height <= 0:
        return None, None
    return width, height


def _negative_prompt(
    context: PipelineContext, capabilities: MotionProviderCapabilities
) -> str | None:
    if not capabilities.supports_negative_prompts:
        return None
    motion_config = (
        context.settings.get("motion") if isinstance(context.settings.get("motion"), dict) else {}
    )
    provider_config = (
        motion_config.get(capabilities.provider_id)
        if isinstance(motion_config.get(capabilities.provider_id), dict)
        else {}
    )
    configured = provider_config.get("negative_prompt")
    if isinstance(configured, str) and configured.strip():
        return configured.strip()
    fallback = capabilities.guidance.get("negative_prompt")
    return str(fallback) if fallback else None


def _capability_payload(capabilities: MotionProviderCapabilities) -> dict[str, Any]:
    return {
        "provider_id": capabilities.provider_id,
        "display_name": capabilities.display_name,
        "supports_prompts": capabilities.supports_prompts,
        "supports_negative_prompts": capabilities.supports_negative_prompts,
        "supports_first_frame": capabilities.supports_first_frame,
        "supports_last_frame": capabilities.supports_last_frame,
        "supports_video_extension": capabilities.supports_video_extension,
        "supports_reference_images": capabilities.supports_reference_images,
        "supports_action_generation": capabilities.supports_action_generation,
        "supports_final_frame_extraction": capabilities.supports_final_frame_extraction,
        "runs_locally": capabilities.runs_locally,
        "source_asset_kinds": capabilities.source_asset_kinds,
        "duration": {
            "min_sec": capabilities.duration.min_sec,
            "typical_sec": capabilities.duration.typical_sec,
            "max_sec": capabilities.duration.max_sec,
            "split_longer_clips": capabilities.duration.split_longer_clips,
            "trim_to_requested_duration": capabilities.duration.trim_to_requested_duration,
        },
        "output_format": capabilities.output_format,
        "guidance": capabilities.guidance,
    }
