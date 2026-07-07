from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from obify.agents import AgentContractError, AgentInput, AgentRegistry, validated_intent
from obify.domain import AssetRef, Clip
from obify.domain.motion import MotionClip, MotionPlan, MotionProviderRequest
from obify.motion import (
    MotionProviderCapabilities,
    motion_provider_capabilities_from_config,
    validate_motion_director_intent,
)
from obify.motion.validation import MotionDirectionValidationError
from obify.pipeline.context import PipelineContext
from obify.pipeline.state import PipelineState


class MotionStageError(ValueError):
    """Raised when motion planning cannot produce trusted requests."""


@dataclass(frozen=True)
class MotionStage:
    """Create provider-ready motion requests from voice-timed clips and resolved assets."""

    agents: AgentRegistry | None = None
    name: str = "motion"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        if state.motion is not None and state.motion.clips:
            return state
        capabilities = motion_provider_capabilities_from_config(context.settings)
        if capabilities is None:
            return state.with_motion(
                MotionPlan(
                    provider="fal",
                    metadata={"stage": self.name, "enabled": False, "request_count": 0, "clip_count": 0},
                )
            )

        clips = tuple(state.clips.clips if state.clips is not None else ())
        if not clips or state.assets is None:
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
        image_clips = tuple(clip for clip in clips if _asset_for_clip(clip, assets_by_clip, kind="image") is not None)
        skipped = tuple(_skip_payload(clip, assets_by_clip) for clip in clips if clip not in image_clips)
        directions = _motion_directions(
            context,
            self.agents,
            image_clips=image_clips,
            assets_by_clip=assets_by_clip,
            capabilities=capabilities,
        )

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
            output_path = context.project.relative_path(
                context.project.cache_path("motion", "clips", f"{clip.clip_id}.motion.mp4")
            )
            params = _motion_params(context, direction=direction, capabilities=capabilities)
            motion_clip = MotionClip(
                clip_id=clip.clip_id,
                source_asset_id=asset.asset_id,
                provider=capabilities.provider_id,
                output_path=output_path,
                start_sec=round(float(clip.start_sec), 3),
                end_sec=round(float(clip.end_sec), 3),
                duration_sec=round(float(clip.duration_sec), 3),
                motion_intent=str(direction.get("motion_intent") or clip.motion_style or "subtle documentary motion"),
                params=params,
                metadata={
                    "stage": self.name,
                    "scene_id": clip.scene_id,
                    "asset_path": asset.path,
                    "source_asset_kind": asset.kind,
                    "direction_source": direction.get("_source", "agent"),
                    "camera_behavior": direction.get("camera_behavior"),
                    "action_constraints": tuple(direction.get("action_constraints") or ()),
                    "continuity_notes": tuple(direction.get("continuity_notes") or ()),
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
                    },
                )
            )

        return state.with_motion(
            MotionPlan(
                provider=capabilities.provider_id,
                clips=tuple(motion_clips),
                requests=tuple(requests),
                metadata={
                    "stage": self.name,
                    "enabled": True,
                    "provider": capabilities.provider_id,
                    "request_count": len(requests),
                    "clip_count": len(motion_clips),
                    "skipped_clip_count": len(skipped),
                    "skipped_clips": skipped,
                    "provider_capabilities": _capability_payload(capabilities),
                },
            )
        )


def _assets_by_clip(assets: tuple[AssetRef, ...]) -> dict[str, tuple[AssetRef, ...]]:
    grouped: dict[str, list[AssetRef]] = {}
    for asset in assets:
        clip_id = asset.metadata.get("clip_id") if isinstance(asset.metadata.get("clip_id"), str) else asset.beat_id
        if clip_id:
            grouped.setdefault(str(clip_id), []).append(asset)
    return {clip_id: tuple(values) for clip_id, values in grouped.items()}


def _asset_for_clip(clip: Clip, assets_by_clip: dict[str, tuple[AssetRef, ...]], *, kind: str) -> AssetRef | None:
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
    agents: AgentRegistry | None,
    *,
    image_clips: tuple[Clip, ...],
    assets_by_clip: dict[str, tuple[AssetRef, ...]],
    capabilities: MotionProviderCapabilities,
) -> dict[str, dict[str, Any]]:
    if not image_clips or agents is None or agents.get("motion_director") is None:
        return {}
    result = agents.run(
        AgentInput(
            role="motion_director",
            task="Create provider-aware motion direction for voice-timed visual clips.",
            context={
                "provider": capabilities.provider_id,
                "provider_capabilities": _capability_payload(capabilities),
                "provider_guidance": capabilities.guidance,
                "visual_identity": context.settings.get("visual_identity", {}),
                "clips": tuple(_clip_context(clip, assets_by_clip) for clip in image_clips),
            },
            constraints=(
                "do not change the selected provider",
                "match each supplied clip_id exactly once",
                "do not invent durations",
                "preserve visual continuity and source image identity",
            ),
        )
    )
    try:
        intent = validated_intent(result, role="motion_director")
        validate_motion_director_intent(
            intent,
            capabilities=capabilities,
            expected_clip_ids=tuple(clip.clip_id for clip in image_clips),
        )
    except (AgentContractError, MotionDirectionValidationError) as exc:
        raise MotionStageError(f"motion_director returned unusable motion direction: {exc}") from exc
    return {
        str(item["clip_id"]): {**item, "_source": "motion_director"}
        for item in intent.get("clip_directions", ())
        if isinstance(item, dict) and item.get("clip_id")
    }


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
    provider_params: dict[str, Any] = {}
    if capabilities.provider_id == "depthflow":
        provider_params = {
            "camera": {
                "zoom_start": 1.0,
                "zoom_end": 1.1,
                "offset_x": 0.0,
                "offset_y": 0.0,
                "steady": 0.75,
                "focus": "subject",
            }
        }
    return {
        "_source": "deterministic",
        "clip_id": clip.clip_id,
        "provider": capabilities.provider_id,
        "motion_intent": clip.motion_style or "subtle documentary motion",
        "prompt": ", ".join(part for part in prompt_parts if part),
        "negative_prompt": _negative_prompt(context, capabilities),
        "camera_behavior": clip.motion_style or "subtle documentary movement",
        "action_constraints": ("no new story events", "preserve faces and hands", "no readable text"),
        "continuity_notes": (f"source asset: {asset.asset_id}",),
        "provider_params": provider_params,
    }


def _motion_params(
    context: PipelineContext,
    *,
    direction: dict[str, Any],
    capabilities: MotionProviderCapabilities,
) -> dict[str, Any]:
    motion_config = context.settings.get("motion") if isinstance(context.settings.get("motion"), dict) else {}
    provider_config = motion_config.get(capabilities.provider_id) if isinstance(motion_config.get(capabilities.provider_id), dict) else {}
    provider_params = direction.get("provider_params") if isinstance(direction.get("provider_params"), dict) else {}
    params: dict[str, Any] = {**provider_config, **provider_params}
    if capabilities.supports_prompts:
        params["prompt"] = direction.get("prompt")
    if capabilities.supports_negative_prompts:
        params["negative_prompt"] = direction.get("negative_prompt") or _negative_prompt(context, capabilities)
    if direction.get("camera_behavior"):
        params["camera_behavior"] = direction.get("camera_behavior")
    return {key: value for key, value in params.items() if value not in (None, "", ())}


def _negative_prompt(context: PipelineContext, capabilities: MotionProviderCapabilities) -> str | None:
    if not capabilities.supports_negative_prompts:
        return None
    motion_config = context.settings.get("motion") if isinstance(context.settings.get("motion"), dict) else {}
    provider_config = motion_config.get(capabilities.provider_id) if isinstance(motion_config.get(capabilities.provider_id), dict) else {}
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
