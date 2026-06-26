from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal


EpisodeFormat = Literal["short", "standard", "longform"]
ProductionMode = Literal["ffmpeg", "template", "after_effects", "hybrid"]


@dataclass(frozen=True)
class EpisodePlan:
    """Top-level creative plan for one final video."""

    episode_id: str
    title: str
    channel_id: str | None = None
    source_prompt: str | None = None
    target_duration_sec: float | None = None
    format: EpisodeFormat = "standard"
    production_mode: ProductionMode = "ffmpeg"
    audience: str | None = None
    tone: str | None = None
    language: str = "en"
    constraints: tuple[str, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)
