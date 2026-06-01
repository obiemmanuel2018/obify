from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from obify.core.models import KEN_BURNS_VARIANTS


@dataclass(frozen=True)
class MotionIntent:
    source: str
    move: str
    direction: str
    intensity: str
    anchor: str = "center"
    settle_last_sec: float = 0.0
    zoom_scale: float = 1.0
    parallax_strength: float = 0.45

    def to_params(self) -> dict[str, object]:
        return asdict(self)


_INTENSITY_ZOOM = {
    "subtle": 1.08,
    "normal": 1.20,
    "dramatic": 1.35,
}

_INTENSITY_PARALLAX = {
    "subtle": 0.35,
    "normal": 0.55,
    "dramatic": 0.75,
}

_KEN_BURNS_INTENT: dict[str, MotionIntent] = {
    "slow_zoom_in": MotionIntent(
        "ken_burns", "push", "in", "normal", zoom_scale=1.20, parallax_strength=0.55
    ),
    "slow_zoom_out": MotionIntent(
        "ken_burns", "pull", "out", "normal", zoom_scale=1.20, parallax_strength=0.55
    ),
    "subtle_zoom_in": MotionIntent(
        "ken_burns", "push", "in", "subtle", zoom_scale=1.08, parallax_strength=0.35
    ),
    "dramatic_zoom_in": MotionIntent(
        "ken_burns", "push", "in", "dramatic", zoom_scale=1.35, parallax_strength=0.75
    ),
    "subtle_zoom_out": MotionIntent(
        "ken_burns", "pull", "out", "subtle", zoom_scale=1.08, parallax_strength=0.35
    ),
    "dramatic_zoom_out": MotionIntent(
        "ken_burns", "pull", "out", "dramatic", zoom_scale=1.35, parallax_strength=0.75
    ),
    "pan_left": MotionIntent(
        "ken_burns", "pan", "left", "normal", zoom_scale=1.10, parallax_strength=0.55
    ),
    "pan_right": MotionIntent(
        "ken_burns", "pan", "right", "normal", zoom_scale=1.10, parallax_strength=0.55
    ),
    "subtle_pan_left": MotionIntent(
        "ken_burns", "pan", "left", "subtle", zoom_scale=1.10, parallax_strength=0.35
    ),
    "dramatic_pan_left": MotionIntent(
        "ken_burns", "pan", "left", "dramatic", zoom_scale=1.20, parallax_strength=0.75
    ),
    "subtle_pan_right": MotionIntent(
        "ken_burns", "pan", "right", "subtle", zoom_scale=1.10, parallax_strength=0.35
    ),
    "dramatic_pan_right": MotionIntent(
        "ken_burns", "pan", "right", "dramatic", zoom_scale=1.20, parallax_strength=0.75
    ),
    "subtle_pan_up": MotionIntent(
        "ken_burns", "pan", "up", "subtle", zoom_scale=1.10, parallax_strength=0.35
    ),
    "dramatic_pan_up": MotionIntent(
        "ken_burns", "pan", "up", "dramatic", zoom_scale=1.20, parallax_strength=0.75
    ),
    "subtle_pan_down": MotionIntent(
        "ken_burns", "pan", "down", "subtle", zoom_scale=1.10, parallax_strength=0.35
    ),
    "dramatic_pan_down": MotionIntent(
        "ken_burns", "pan", "down", "dramatic", zoom_scale=1.20, parallax_strength=0.75
    ),
    "pan_up_left": MotionIntent(
        "ken_burns", "diagonal_pan", "up_left", "normal", zoom_scale=1.20, parallax_strength=0.55
    ),
    "pan_up_right": MotionIntent(
        "ken_burns", "diagonal_pan", "up_right", "normal", zoom_scale=1.20, parallax_strength=0.55
    ),
    "pan_down_left": MotionIntent(
        "ken_burns", "diagonal_pan", "down_left", "normal", zoom_scale=1.20, parallax_strength=0.55
    ),
    "pan_down_right": MotionIntent(
        "ken_burns", "diagonal_pan", "down_right", "normal", zoom_scale=1.20, parallax_strength=0.55
    ),
    "push_pan_left": MotionIntent(
        "ken_burns", "push_pan", "left", "subtle", zoom_scale=1.08, parallax_strength=0.35
    ),
    "push_pan_right": MotionIntent(
        "ken_burns", "push_pan", "right", "subtle", zoom_scale=1.08, parallax_strength=0.35
    ),
    "push_pan_up": MotionIntent(
        "ken_burns", "push_pan", "up", "subtle", zoom_scale=1.08, parallax_strength=0.35
    ),
    "push_pan_down": MotionIntent(
        "ken_burns", "push_pan", "down", "subtle", zoom_scale=1.08, parallax_strength=0.35
    ),
    "zoom_in_hold": MotionIntent(
        "ken_burns",
        "push",
        "in",
        "normal",
        settle_last_sec=1.0,
        zoom_scale=1.20,
        parallax_strength=0.55,
    ),
    "zoom_out_hold": MotionIntent(
        "ken_burns",
        "pull",
        "out",
        "normal",
        settle_last_sec=1.0,
        zoom_scale=1.20,
        parallax_strength=0.55,
    ),
    "pan_left_settle": MotionIntent(
        "ken_burns",
        "pan",
        "left",
        "normal",
        settle_last_sec=1.0,
        zoom_scale=1.10,
        parallax_strength=0.55,
    ),
    "pan_right_settle": MotionIntent(
        "ken_burns",
        "pan",
        "right",
        "normal",
        settle_last_sec=1.0,
        zoom_scale=1.10,
        parallax_strength=0.55,
    ),
    "pan_up": MotionIntent(
        "ken_burns", "pan", "up", "normal", zoom_scale=1.10, parallax_strength=0.55
    ),
    "pan_down": MotionIntent(
        "ken_burns", "pan", "down", "normal", zoom_scale=1.10, parallax_strength=0.55
    ),
    "hold": MotionIntent(
        "ken_burns", "locked", "center", "subtle", zoom_scale=1.0, parallax_strength=0.0
    ),
}


def motion_intent_from_ken_burns(variant: str | None) -> MotionIntent | None:
    if variant is None:
        return None
    if variant not in KEN_BURNS_VARIANTS:
        return None
    return _KEN_BURNS_INTENT[variant]


def motion_intent_from_camera(camera: Any | None) -> MotionIntent | None:
    if camera is None:
        return None
    move = str(getattr(camera, "move", "slow_push"))
    intensity = str(getattr(camera, "intensity", "subtle"))
    anchor = str(getattr(camera, "anchor", "center"))
    settle_last_sec = float(getattr(camera, "settle_last_sec", 0.0) or 0.0)
    return MotionIntent(
        source="camera",
        move=_camera_move(move),
        direction=_camera_direction(move, anchor),
        intensity=intensity,
        anchor=anchor,
        settle_last_sec=settle_last_sec,
        zoom_scale=_INTENSITY_ZOOM.get(intensity, _INTENSITY_ZOOM["subtle"]),
        parallax_strength=_INTENSITY_PARALLAX.get(intensity, _INTENSITY_PARALLAX["subtle"]),
    )


def depthflow_motion_intent(
    *,
    camera: Any | None = None,
    preset: str | None = None,
) -> MotionIntent:
    return (
        motion_intent_from_camera(camera)
        or motion_intent_from_ken_burns(preset)
        or MotionIntent(
            "default", "push", "in", "subtle", zoom_scale=1.08, parallax_strength=0.35
        )
    )


def _camera_move(move: str) -> str:
    if move == "slow_push":
        return "push"
    if move == "pull_back":
        return "pull"
    return move


def _camera_direction(move: str, anchor: str) -> str:
    if move == "slow_push":
        return "in"
    if move == "pull_back":
        return "out"
    if move in {"locked", "settle", "orbit", "dolly_zoom", "rack_focus"}:
        return "center"
    if move == "drift":
        return "right" if anchor in {"object_right", "horizon"} else "left"
    if move == "pan":
        if anchor == "horizon":
            return "down"
        return "right" if anchor == "object_right" else "left"
    return "center"
