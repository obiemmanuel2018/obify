from __future__ import annotations

from typing import Any

from obify.domain.motion import MotionProviderKind
from obify.motion.contracts import MotionDurationCapabilities, MotionProviderCapabilities


class MotionProviderRegistryError(ValueError):
    """Raised when a configured motion provider is unavailable or invalid."""


FAL_MOTION_CAPABILITIES = MotionProviderCapabilities(
    provider_id="fal",
    display_name="Fal image-to-video",
    supports_prompts=True,
    supports_negative_prompts=True,
    source_asset_kinds=("image",),
    duration=MotionDurationCapabilities(
        min_sec=1.0,
        typical_sec=5.0,
        max_sec=10.0,
        split_longer_clips=True,
        trim_to_requested_duration=True,
    ),
    output_format="mp4",
    guidance={
        "prompt": (
            "Describe subtle camera movement, subject behavior, atmosphere, continuity constraints, "
            "and the narration-aligned purpose of the clip."
        ),
        "negative_prompt": "distorted hands, extra fingers, readable text, watermark, logo, duplicated limbs",
        "provider_params": ("model",),
    },
    notes=(
        "Fal image-to-video requests are planned from voiceover-timed clips.",
        "Longer clips should be split or trimmed by Obify, not by creator config.",
    ),
)


DEPTHFLOW_MOTION_CAPABILITIES = MotionProviderCapabilities(
    provider_id="depthflow",
    display_name="DepthFlow local motion",
    supports_prompts=False,
    supports_negative_prompts=False,
    source_asset_kinds=("image",),
    duration=MotionDurationCapabilities(
        min_sec=0.5,
        typical_sec=6.0,
        max_sec=120.0,
        split_longer_clips=False,
        trim_to_requested_duration=True,
    ),
    output_format="mp4",
    runs_locally=True,
    guidance={
        "provider_params": (
            "preset",
            "camera.zoom_start",
            "camera.zoom_end",
            "camera.offset_x",
            "camera.offset_y",
            "camera.steady",
            "camera.focus",
            "render.fps",
            "render.width",
            "render.height",
            "render.ssaa",
        ),
        "camera_behavior": (
            "Describe the intended camera movement in production language, such as slow push-in, "
            "documentary pull-back, investigative dolly, or subtle parallax hold."
        ),
    },
    notes=(
        "DepthFlow is Obify's default local 2.5D motion provider for still images.",
        "DepthFlow requests use structured camera/depth params, not text-to-video prompts.",
        "Obify fits rendered output to voiceover-derived clip duration.",
    ),
)


_BUILT_IN_CAPABILITIES: dict[str, MotionProviderCapabilities] = {
    DEPTHFLOW_MOTION_CAPABILITIES.provider_id: DEPTHFLOW_MOTION_CAPABILITIES,
    FAL_MOTION_CAPABILITIES.provider_id: FAL_MOTION_CAPABILITIES,
}


def available_motion_provider_ids() -> tuple[str, ...]:
    return tuple(sorted(_BUILT_IN_CAPABILITIES))


def resolve_motion_provider_capabilities(provider: object) -> MotionProviderCapabilities:
    provider_id = _provider_id(provider)
    try:
        return _BUILT_IN_CAPABILITIES[provider_id]
    except KeyError as exc:
        supported = ", ".join(available_motion_provider_ids())
        raise MotionProviderRegistryError(
            f"motion.provider must be one of: {supported}. Got {provider_id!r}."
        ) from exc


def motion_provider_capabilities_from_config(config: dict[str, Any]) -> MotionProviderCapabilities | None:
    if "motion" not in config:
        return None
    motion = config.get("motion") if isinstance(config.get("motion"), dict) else {}
    enabled = motion.get("enabled", True)
    if not isinstance(enabled, bool):
        raise MotionProviderRegistryError("motion.enabled must be true or false")
    if not enabled:
        return None
    return resolve_motion_provider_capabilities(motion.get("provider", "depthflow"))


def _provider_id(provider: object) -> MotionProviderKind:
    if provider is None:
        return "depthflow"
    if not isinstance(provider, str) or not provider.strip():
        raise MotionProviderRegistryError("motion.provider must be a non-empty string")
    normalized = provider.strip().lower()
    if normalized in {"fal", "depthflow", "ffmpeg"}:
        return normalized  # type: ignore[return-value]
    return normalized  # type: ignore[return-value]
