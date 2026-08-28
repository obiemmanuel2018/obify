from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Literal


DEPTHFLOW_PRESET_LIBRARY_VERSION = 3
# Kept as a compatibility import for integrations that displayed the former cap. Camera moves now
# span their complete clip, so no active-motion cap is applied.
DEPTHFLOW_MAX_ACTIVE_MOVE_SEC: float | None = None
DEPTHFLOW_MOVE_PROGRESS_MODE = "full_duration"

DepthFlowRenderMode = Literal["depth_scene", "cli_camera"]
DepthFlowTreatment = Literal["still", "depthflow"]
DepthFlowIntensity = Literal["micro", "subtle", "expressive"]
DepthFlowDirection = Literal["centered", "left", "right", "up", "down"]
DepthFlowRiskFlag = Literal[
    "face",
    "hands",
    "readable_text",
    "ui_or_document",
    "fragile_geometry",
    "tight_crop",
    "weak_depth_separation",
    "unsafe_edges",
]
DepthFlowPresetName = Literal[
    "subject_focus_push",
    "horizontal_parallax",
    "slow_reveal_push",
    "ambient_depth_drift",
    "pressure_drift_push",
    "micro_push_in",
    "micro_pull_out",
    "soft_depth_float",
]

DEPTHFLOW_RISK_FLAGS: tuple[str, ...] = (
    "face",
    "hands",
    "readable_text",
    "ui_or_document",
    "fragile_geometry",
    "tight_crop",
    "weak_depth_separation",
    "unsafe_edges",
)

DEPTHFLOW_RENDER_DEFAULTS: dict[str, float | str] = {
    "ssaa": 1.5,
    "quality": 0.65,
    "encoder_preset": "slow",
}


class DepthFlowPresetError(ValueError):
    """Raised when a DepthFlow preset or bounded camera control is invalid."""


@dataclass(frozen=True)
class DepthFlowEnvelope:
    max_offset_x: float
    max_offset_y: float
    max_height: float
    max_zoom_change: float


DEPTHFLOW_INTENSITY_ENVELOPES: dict[DepthFlowIntensity, DepthFlowEnvelope] = {
    "micro": DepthFlowEnvelope(0.025, 0.018, 0.22, 0.025),
    "subtle": DepthFlowEnvelope(0.09, 0.06, 0.34, 0.10),
    "expressive": DepthFlowEnvelope(0.14, 0.09, 0.44, 0.14),
}


@dataclass(frozen=True)
class DepthFlowPreset:
    """Validated DepthFlow camera move and its supported controls."""

    name: str
    description: str
    supported_directions: tuple[DepthFlowDirection, ...]
    supported_intensities: tuple[DepthFlowIntensity, ...]
    expressive_allowed: bool = False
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


_CENTERED = ("centered",)
_HORIZONTAL = ("left", "right")
_DRIFT = ("centered", "left", "right", "up", "down")
_PRESSURE = ("centered", "left", "right")
_MICRO_SUBTLE = ("micro", "subtle")

_DEPTHFLOW_PRESET_LIST = (
    DepthFlowPreset(
        name="subject_focus_push",
        description="Restrained centered depth push for a stable subject with safe surrounding detail.",
        supported_directions=_CENTERED,
        supported_intensities=_MICRO_SUBTLE,
    ),
    DepthFlowPreset(
        name="horizontal_parallax",
        description="Bounded side parallax for wide layered environments with clean margins.",
        supported_directions=_HORIZONTAL,
        supported_intensities=("subtle", "expressive"),
        expressive_allowed=True,
    ),
    DepthFlowPreset(
        name="slow_reveal_push",
        description="Centered, duration-aware reveal for an important narration or scene turn.",
        supported_directions=_CENTERED,
        supported_intensities=("subtle", "expressive"),
        expressive_allowed=True,
    ),
    DepthFlowPreset(
        name="ambient_depth_drift",
        description="Low-amplitude atmospheric movement for images with reliable depth separation.",
        supported_directions=_DRIFT,
        supported_intensities=_MICRO_SUBTLE,
    ),
    DepthFlowPreset(
        name="pressure_drift_push",
        description="Bounded forward pressure with optional lateral bias for urgent story beats.",
        supported_directions=_PRESSURE,
        supported_intensities=("subtle", "expressive"),
        expressive_allowed=True,
    ),
    DepthFlowPreset(
        name="micro_push_in",
        description="Minimal centered push for fragile compositions that can tolerate only micro motion.",
        supported_directions=_CENTERED,
        supported_intensities=("micro",),
    ),
    DepthFlowPreset(
        name="micro_pull_out",
        description="Minimal centered pullback for reflective, resolving, or contextual beats.",
        supported_directions=_CENTERED,
        supported_intensities=("micro",),
    ),
    DepthFlowPreset(
        name="soft_depth_float",
        description="Safest depth treatment with nearly static framing and a slight directional float.",
        supported_directions=_DRIFT,
        supported_intensities=_MICRO_SUBTLE,
    ),
)

DEPTHFLOW_PRESETS: dict[str, DepthFlowPreset] = {
    preset.name: preset for preset in _DEPTHFLOW_PRESET_LIST
}


def depthflow_preset_names() -> tuple[str, ...]:
    return tuple(DEPTHFLOW_PRESETS)


def depthflow_preset_guidance() -> tuple[dict[str, object], ...]:
    return tuple(
        {
            "name": preset.name,
            "description": preset.description,
            "render_mode": preset.render_mode,
            "supported_directions": preset.supported_directions,
            "supported_intensities": preset.supported_intensities,
            "expressive_allowed": preset.expressive_allowed,
        }
        for preset in DEPTHFLOW_PRESETS.values()
    )


def resolve_depthflow_preset(name: object) -> DepthFlowPreset:
    if not isinstance(name, str) or not name.strip():
        raise DepthFlowPresetError("DepthFlow preset must be a non-empty string")
    preset_name = name.strip()
    try:
        return DEPTHFLOW_PRESETS[preset_name]
    except KeyError as exc:
        supported = ", ".join(depthflow_preset_names())
        raise DepthFlowPresetError(
            f"DepthFlow preset must be one of: {supported}. Got {preset_name!r}."
        ) from exc


def resolve_depthflow_preset_camera(name: object) -> dict[str, float]:
    return dict(resolve_depthflow_preset(name).camera)


def validate_depthflow_controls(
    preset_name: object,
    *,
    intensity: object,
    direction: object,
    confidence: float | None = None,
    risk_flags: tuple[str, ...] = (),
) -> DepthFlowPreset:
    preset = resolve_depthflow_preset(preset_name)
    unknown_risks = tuple(flag for flag in risk_flags if flag not in DEPTHFLOW_RISK_FLAGS)
    if unknown_risks:
        raise DepthFlowPresetError(
            "Unknown DepthFlow risk flags: " + ", ".join(unknown_risks)
        )
    if confidence is not None and not 0 <= confidence <= 1:
        raise DepthFlowPresetError("DepthFlow confidence must be between 0 and 1")
    if intensity not in DEPTHFLOW_INTENSITY_ENVELOPES:
        raise DepthFlowPresetError("DepthFlow intensity must be micro, subtle, or expressive")
    if direction not in {"centered", "left", "right", "up", "down"}:
        raise DepthFlowPresetError(
            "DepthFlow direction must be centered, left, right, up, or down"
        )
    if intensity not in preset.supported_intensities:
        raise DepthFlowPresetError(
            f"{preset.name} does not support intensity {intensity!r}; "
            f"choose one of: {', '.join(preset.supported_intensities)}"
        )
    if direction not in preset.supported_directions:
        raise DepthFlowPresetError(
            f"{preset.name} does not support direction {direction!r}; "
            f"choose one of: {', '.join(preset.supported_directions)}"
        )
    if intensity == "expressive" and (
        not preset.expressive_allowed
        or confidence is None
        or confidence < 0.85
        or risk_flags
    ):
        raise DepthFlowPresetError(
            "Expressive DepthFlow requires an expressive-safe preset, confidence >= 0.85, "
            "and no risk flags"
        )
    validate_depthflow_camera_envelope(
        preset.name,
        intensity=intensity,
        direction=direction,
    )
    return preset


def depthflow_camera_state(
    preset_name: object,
    *,
    intensity: DepthFlowIntensity,
    direction: DepthFlowDirection,
    progress: float,
) -> dict[str, object]:
    """Return a pure, bounded camera state for one normalized point in a move."""

    preset = resolve_depthflow_preset(preset_name)
    if intensity not in preset.supported_intensities or direction not in preset.supported_directions:
        raise DepthFlowPresetError(
            f"Unsupported controls for {preset.name}: intensity={intensity!r}, direction={direction!r}"
        )
    envelope = DEPTHFLOW_INTENSITY_ENVELOPES[intensity]
    t = _smoothstep(progress)
    direction_x, direction_y = _direction_vector(direction)
    state: dict[str, object] = {
        "height": min(envelope.max_height, 0.10 + envelope.max_height * 0.35),
        "zoom": 1.0,
        "offset": (0.0, 0.0),
        "focus": 0.40,
        "steady": 0.55,
        "isometric": 0.55,
    }

    if preset.name in {"subject_focus_push", "micro_push_in"}:
        state.update(
            height=0.10 + (envelope.max_height - 0.10) * t,
            zoom=1.0 - envelope.max_zoom_change * t,
            focus=0.42,
            steady=0.65,
            isometric=0.48,
        )
    elif preset.name == "micro_pull_out":
        state.update(
            height=envelope.max_height - (envelope.max_height - 0.10) * t,
            zoom=1.0 - envelope.max_zoom_change * (1.0 - t),
            focus=0.42,
            steady=0.68,
            isometric=0.50,
        )
    elif preset.name == "horizontal_parallax":
        sign = -1.0 if direction == "left" else 1.0
        state.update(
            height=min(envelope.max_height, 0.26),
            zoom=1.0 - envelope.max_zoom_change * 0.55,
            offset=(sign * envelope.max_offset_x * (2.0 * t - 1.0), 0.0),
            focus=0.38,
            steady=0.58,
            isometric=0.64,
        )
    elif preset.name == "slow_reveal_push":
        state.update(
            height=0.10 + (envelope.max_height - 0.10) * t,
            zoom=1.0 - envelope.max_zoom_change * t,
            focus=0.42,
            steady=0.62,
            isometric=0.50,
        )
    elif preset.name == "pressure_drift_push":
        state.update(
            height=0.12 + (envelope.max_height - 0.12) * t,
            zoom=1.0 - envelope.max_zoom_change * t,
            offset=(direction_x * envelope.max_offset_x * t, 0.0),
            focus=0.40,
            steady=0.60,
            isometric=0.52,
        )
    elif preset.name in {"ambient_depth_drift", "soft_depth_float"}:
        amplitude = 0.55 if preset.name == "ambient_depth_drift" else 0.30
        if direction == "centered":
            offset = (
                envelope.max_offset_x * amplitude * (2.0 * t - 1.0),
                envelope.max_offset_y * amplitude * (1.0 - 2.0 * t),
            )
        else:
            offset = (
                direction_x * envelope.max_offset_x * amplitude * t,
                direction_y * envelope.max_offset_y * amplitude * t,
            )
        state.update(
            height=min(envelope.max_height, 0.22 if amplitude > 0.3 else 0.18),
            zoom=1.0 - envelope.max_zoom_change * (0.40 if amplitude > 0.3 else 0.20),
            offset=offset,
            focus=0.42,
            steady=0.66 if amplitude > 0.3 else 0.72,
            isometric=0.58,
        )
    return state


def depthflow_move_progress(*, tau: float, duration_sec: float) -> float:
    """Normalize one camera move across the full rendered clip duration."""

    # Keep duration_sec in the public helper signature for compatibility with existing callers.
    # DepthFlow's tau is already normalized across the requested render duration.
    del duration_sec
    return max(0.0, min(1.0, float(tau)))


def validate_depthflow_camera_envelope(
    preset_name: object,
    *,
    intensity: object,
    direction: object,
) -> None:
    if intensity not in DEPTHFLOW_INTENSITY_ENVELOPES:
        raise DepthFlowPresetError(f"Unknown DepthFlow intensity: {intensity!r}")
    envelope = DEPTHFLOW_INTENSITY_ENVELOPES[intensity]
    for progress in (0.0, 0.25, 0.5, 0.75, 1.0):
        state = depthflow_camera_state(
            preset_name,
            intensity=intensity,
            direction=direction,
            progress=progress,
        )
        offset_x, offset_y = state["offset"]
        if abs(float(offset_x)) > envelope.max_offset_x + 1e-9:
            raise DepthFlowPresetError(f"{preset_name} exceeds the {intensity} X offset envelope")
        if abs(float(offset_y)) > envelope.max_offset_y + 1e-9:
            raise DepthFlowPresetError(f"{preset_name} exceeds the {intensity} Y offset envelope")
        if float(state["height"]) > envelope.max_height + 1e-9:
            raise DepthFlowPresetError(f"{preset_name} exceeds the {intensity} height envelope")
        if abs(float(state["zoom"]) - 1.0) > envelope.max_zoom_change + 1e-9:
            raise DepthFlowPresetError(f"{preset_name} exceeds the {intensity} zoom envelope")


def _smoothstep(value: float) -> float:
    t = max(0.0, min(1.0, float(value)))
    return t * t * (3.0 - 2.0 * t)


def _direction_vector(direction: DepthFlowDirection) -> tuple[float, float]:
    return {
        "centered": (0.0, 0.0),
        "left": (-1.0, 0.0),
        "right": (1.0, 0.0),
        "up": (0.0, 1.0),
        "down": (0.0, -1.0),
    }[direction]
