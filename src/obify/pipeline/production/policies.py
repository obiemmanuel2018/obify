"""Renderer and readiness policies for production pipeline assembly."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from obify.renderers.ffmpeg import FFmpegV2Renderer
from obify.renderers.v2 import V2Renderer

ProductionMode = Literal["ffmpeg"]


@dataclass(frozen=True)
class ProductionModePolicy:
    """Renderer policy for one production mode."""

    mode: ProductionMode
    available_renderers: tuple[str, ...]
    unavailable_renderer_policy: Literal["block", "fallback"]


@dataclass(frozen=True)
class ProductionPipelineOptions:
    """Configuration for the standard V2 production pipeline."""

    production_mode: ProductionMode | None = None
    execute_render: bool = False
    require_rendered_assembly: bool = False
    include_review: bool = True
    renderers: dict[str, V2Renderer] | None = None
    asset_provider: Any | None = None
    research_provider: Any | None = None
    voiceover_provider: Any | None = None
    motion_providers: dict[str, Any] | None = None
    agents: Any | None = None
    use_default_ffmpeg_renderer: bool = True
    readiness_policy: Any | None = None
    progress: Any | None = None
    progress_label: str = "run"


def renderers_for_options(options: Any) -> dict[str, V2Renderer]:
    """Build the configured renderer registry, including the default FFmpeg renderer."""

    renderers = dict(options.renderers or {})
    if options.use_default_ffmpeg_renderer and "ffmpeg" not in renderers:
        renderers["ffmpeg"] = FFmpegV2Renderer()
    return renderers


def production_policy_for_options(
    options: Any, renderers: dict[str, V2Renderer]
) -> ProductionModePolicy:
    """Resolve the renderer policy for the requested production mode."""

    mode = options.production_mode or "ffmpeg"
    explicit_renderers = tuple(renderers.keys())
    if mode == "ffmpeg":
        return ProductionModePolicy(
            mode=mode,
            available_renderers=_unique(("ffmpeg", *explicit_renderers)),
            unavailable_renderer_policy="fallback",
        )
    return ProductionModePolicy(
        mode="ffmpeg",
        available_renderers=_unique(("ffmpeg", *explicit_renderers)),
        unavailable_renderer_policy="fallback",
    )


def policy_for_options(options: Any, renderers: dict[str, V2Renderer]) -> ProductionModePolicy:
    """Resolve the active renderer policy."""

    return production_policy_for_options(options, renderers)


def _unique(values: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(values))
