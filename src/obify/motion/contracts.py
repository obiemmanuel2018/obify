from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

from obify.domain.motion import MotionProviderKind, MotionProviderRequest, MotionProviderResult


MotionSourceKind = Literal["image", "video"]


@dataclass(frozen=True)
class MotionDurationCapabilities:
    """Internal duration limits for a motion provider."""

    min_sec: float
    typical_sec: float
    max_sec: float
    split_longer_clips: bool
    trim_to_requested_duration: bool


@dataclass(frozen=True)
class MotionProviderCapabilities:
    """Provider facts used by planning and validation, not creator-facing config."""

    provider_id: MotionProviderKind
    display_name: str
    supports_prompts: bool
    supports_negative_prompts: bool
    source_asset_kinds: tuple[MotionSourceKind, ...]
    duration: MotionDurationCapabilities
    output_format: str
    runs_locally: bool = False
    supports_first_frame: bool = True
    supports_last_frame: bool = False
    supports_video_extension: bool = False
    supports_reference_images: bool = False
    supports_action_generation: bool = False
    supports_final_frame_extraction: bool = True
    guidance: dict[str, Any] = field(default_factory=dict)
    notes: tuple[str, ...] = ()


class MotionProvider(Protocol):
    """Execution boundary for a motion provider implementation."""

    @property
    def capabilities(self) -> MotionProviderCapabilities:
        ...

    def render(self, request: MotionProviderRequest) -> MotionProviderResult:
        ...
