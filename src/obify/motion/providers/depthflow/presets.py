from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Literal


DepthFlowRenderMode = Literal["depth_scene", "cli_camera"]
DepthFlowPresetName = Literal[
    "subject_focus_push",
    "horizontal_parallax",
    "vertical_parallax",
    "slow_reveal_push",
    "ambient_depth_drift",
    "diagonal_parallax",
    "pressure_drift_push",
    "breathing_depth_sway",
    "orbital_parallax",
]
DEPTHFLOW_RENDER_DEFAULTS: dict[str, float | str] = {
    "ssaa": 1.5,
    "quality": 0.65,
    "encoder_preset": "slow",
}


class DepthFlowPresetError(ValueError):
    """Raised when a DepthFlow preset cannot be resolved."""


@dataclass(frozen=True)
class DepthFlowPreset:
    """Validated DepthFlow camera move."""

    name: str
    description: str
    scene: str | None = None
    render_mode: DepthFlowRenderMode = "depth_scene"
    camera: dict[str, float] = field(default_factory=dict)
    render: dict[str, float | str] = field(default_factory=dict)
    notes: str = ""

    def to_dict(self) -> dict[str, object]:
        return asdict(self)

    @property
    def scene_name(self) -> str | None:
        if self.render_mode != "depth_scene":
            return None
        return self.scene or self.name

    @property
    def render_settings(self) -> dict[str, float | str]:
        return {**DEPTHFLOW_RENDER_DEFAULTS, **self.render}


_DEPTHFLOW_PRESET_LIST = (
    DepthFlowPreset(
        name="subject_focus_push",
        description="Validated DepthScene push that keeps attention on the main subject with visible depth movement and safer edge crop.",
    ),
    DepthFlowPreset(
        name="horizontal_parallax",
        description="Validated DepthScene side parallax for images with clean margins, clear foreground/background separation, and no fragile text.",
    ),
    DepthFlowPreset(
        name="vertical_parallax",
        description="Validated DepthScene vertical parallax for scenes that can support a visible up/down reveal without exposing fragile edges.",
    ),
    DepthFlowPreset(
        name="slow_reveal_push",
        description="Validated DepthScene forward reveal with a stronger, faster push for YouTube-paced emphasis while keeping the subject stable.",
    ),
    DepthFlowPreset(
        name="ambient_depth_drift",
        description="Validated DepthScene atmospheric drift for subtle unease, giving visible depth movement without a direct push or orbit.",
    ),
    DepthFlowPreset(
        name="diagonal_parallax",
        description="Validated DepthScene diagonal parallax for compositions that benefit from a stronger corner-to-corner depth reveal.",
    ),
    DepthFlowPreset(
        name="pressure_drift_push",
        description="Validated DepthScene push with side drift for urgent moments that need visible forward pressure and slight lateral movement.",
    ),
    DepthFlowPreset(
        name="breathing_depth_sway",
        description="Validated DepthScene sway with gentle depth breathing for alive, reflective movement without a straight push.",
    ),
    DepthFlowPreset(
        name="orbital_parallax",
        description="Validated DepthScene orbital parallax for cinematic depth beats when the composition has safe edges and strong spatial layers.",
    ),
)


DEPTHFLOW_PRESETS: dict[str, DepthFlowPreset] = {preset.name: preset for preset in _DEPTHFLOW_PRESET_LIST}


def depthflow_preset_names() -> tuple[str, ...]:
    return tuple(DEPTHFLOW_PRESETS)


def depthflow_preset_guidance() -> tuple[dict[str, object], ...]:
    return tuple(
        {
            "name": preset.name,
            "description": preset.description,
            "render_mode": preset.render_mode,
        }
        for preset in DEPTHFLOW_PRESETS.values()
    )


def resolve_depthflow_preset(name: object) -> DepthFlowPreset:
    if not isinstance(name, str) or not name.strip():
        raise DepthFlowPresetError("DepthFlow preset must be a non-empty string")
    preset_name = name.strip()
    try:
        preset = DEPTHFLOW_PRESETS[preset_name]
    except KeyError as exc:
        supported = ", ".join(depthflow_preset_names())
        raise DepthFlowPresetError(
            f"DepthFlow preset must be one of: {supported}. Got {preset_name!r}."
        ) from exc
    return preset


def resolve_depthflow_preset_camera(name: object) -> dict[str, float]:
    return dict(resolve_depthflow_preset(name).camera)
