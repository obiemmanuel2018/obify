"""Deterministic FFmpeg transition presets for timed scene visuals."""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256


TRANSITION_PRESET_NAMES = ("cut", "soft", "dark", "story")
TRANSITION_PRESET_LIBRARY_VERSION = 1


@dataclass(frozen=True)
class TransitionPresetResolution:
    """A safe transition-preset choice ready to store in render provenance."""

    requested: object
    name: str
    fallback_reason: str | None = None

    @property
    def warning(self) -> str | None:
        if self.fallback_reason is None:
            return None
        if self.fallback_reason == "missing":
            return "render.transition_preset is missing; using dark"
        if self.fallback_reason == "invalid_type":
            return "render.transition_preset must be a string; using dark"
        return f"unknown render.transition_preset {self.requested!r}; using dark"


def resolve_transition_preset(value: object) -> TransitionPresetResolution:
    """Resolve a config value while preserving legacy dark fades by default."""

    if value is None:
        return TransitionPresetResolution(value, "dark", "missing")
    if not isinstance(value, str):
        return TransitionPresetResolution(value, "dark", "invalid_type")
    name = value.strip().lower().replace("-", "_")
    if name not in TRANSITION_PRESET_NAMES:
        return TransitionPresetResolution(value, "dark", "unknown")
    return TransitionPresetResolution(value, name)


def transition_for_timed_boundary(
    resolution: TransitionPresetResolution,
    *,
    scene_id: str,
    left_clip_id: object,
    right_clip_id: object,
) -> str:
    """Choose one stable concrete transition for a timed visual boundary."""

    if resolution.name != "story":
        return resolution.name
    key = f"{scene_id}\x1f{left_clip_id}\x1f{right_clip_id}".encode("utf-8")
    bucket = int.from_bytes(sha256(key).digest()[:8], "big") % 20
    if bucket == 0:
        return "dark"
    if bucket <= 5:
        return "soft"
    return "cut"
