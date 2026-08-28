"""Deterministic FFmpeg color-preset finishing for scene render jobs."""

from __future__ import annotations

from dataclasses import dataclass


COLOR_PRESET_NAMES = ("neutral", "warm", "cool", "vivid", "archive")
COLOR_PRESET_LIBRARY_VERSION = 1


@dataclass(frozen=True)
class ColorPresetResolution:
    """A safe color-preset choice ready to store in render provenance."""

    requested: object
    name: str
    filter_chain: str | None
    fallback_reason: str | None = None

    @property
    def warning(self) -> str | None:
        if self.fallback_reason is None:
            return None
        if self.fallback_reason == "missing":
            return "render.color_preset is missing; using neutral"
        if self.fallback_reason == "invalid_type":
            return "render.color_preset must be a string; using neutral"
        return f"unknown render.color_preset {self.requested!r}; using neutral"


_FILTERS = {
    "neutral": None,
    "warm": (
        "eq=brightness=0.005:contrast=1.04:saturation=0.93:gamma=1.01,"
        "colorbalance=rm=0.015:bm=-0.010:pl=1"
    ),
    "cool": (
        "eq=contrast=1.04:saturation=0.90,"
        "colorbalance=rm=-0.010:bm=0.015:pl=1"
    ),
    "vivid": "eq=brightness=0.005:contrast=1.07:saturation=1.10",
    "archive": (
        "eq=brightness=0.015:contrast=0.94:saturation=0.78:gamma=1.02,"
        "colorbalance=rm=0.018:gm=0.006:bm=-0.014:pl=1"
    ),
}


def resolve_color_preset(value: object) -> ColorPresetResolution:
    """Resolve a config value without allowing a typo to change the output look."""

    if value is None:
        return ColorPresetResolution(value, "neutral", _FILTERS["neutral"], "missing")
    if not isinstance(value, str):
        return ColorPresetResolution(value, "neutral", _FILTERS["neutral"], "invalid_type")
    name = value.strip().lower().replace("-", "_")
    if name not in _FILTERS:
        return ColorPresetResolution(value, "neutral", _FILTERS["neutral"], "unknown")
    return ColorPresetResolution(value, name, _FILTERS[name])
