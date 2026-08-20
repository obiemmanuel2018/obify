from __future__ import annotations

import argparse
from pathlib import Path
import sys

from depthflow.scene import DepthScene

SRC_ROOT = Path(__file__).resolve().parents[4]
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))

from obify.motion.providers.depthflow.presets import (  # noqa: E402
    DEPTHFLOW_PRESETS,
    DepthFlowDirection,
    DepthFlowIntensity,
    depthflow_camera_state,
    depthflow_move_progress,
    validate_depthflow_controls,
)

_DEFAULT_RENDER_DURATION_SEC = 3.0
_RENDER_DURATION_SEC = _DEFAULT_RENDER_DURATION_SEC
_INTENSITY: DepthFlowIntensity = "subtle"
_DIRECTION: DepthFlowDirection = "centered"


def _move_progress(scene: DepthScene) -> float:
    return depthflow_move_progress(tau=scene.tau, duration_sec=_RENDER_DURATION_SEC)


class _BoundedPresetScene(DepthScene):
    preset_name: str

    def update(self) -> None:
        state = depthflow_camera_state(
            self.preset_name,
            intensity=_INTENSITY,
            direction=_DIRECTION,
            progress=_move_progress(self),
        )
        self.state.height = float(state["height"])
        self.state.zoom = float(state["zoom"])
        self.state.offset = tuple(state["offset"])
        self.state.focus = float(state["focus"])
        self.state.steady = float(state["steady"])
        self.state.isometric = float(state["isometric"])


class SubjectFocusPush(_BoundedPresetScene):
    preset_name = "subject_focus_push"


class HorizontalParallax(_BoundedPresetScene):
    preset_name = "horizontal_parallax"


class SlowRevealPush(_BoundedPresetScene):
    preset_name = "slow_reveal_push"


class AmbientDepthDrift(_BoundedPresetScene):
    preset_name = "ambient_depth_drift"


class PressureDriftPush(_BoundedPresetScene):
    preset_name = "pressure_drift_push"


class MicroPushIn(_BoundedPresetScene):
    preset_name = "micro_push_in"


class MicroPullOut(_BoundedPresetScene):
    preset_name = "micro_pull_out"


class SoftDepthFloat(_BoundedPresetScene):
    preset_name = "soft_depth_float"


_SCENE_IMPLEMENTATIONS: tuple[type[DepthScene], ...] = (
    SubjectFocusPush,
    HorizontalParallax,
    SlowRevealPush,
    AmbientDepthDrift,
    PressureDriftPush,
    MicroPushIn,
    MicroPullOut,
    SoftDepthFloat,
)

SCENES: dict[str, type[DepthScene]] = {
    preset.scene_name: scene_class
    for preset, scene_class in zip(DEPTHFLOW_PRESETS.values(), _SCENE_IMPLEMENTATIONS, strict=True)
    if preset.scene_name
}


def main() -> int:
    parser = argparse.ArgumentParser(description="Render an Obify DepthFlow DepthScene preset.")
    parser.add_argument("--image", required=True, type=Path)
    parser.add_argument("--depth", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--scene", required=True, choices=sorted(SCENES))
    parser.add_argument("--duration", type=float, required=True)
    parser.add_argument("--intensity", choices=("micro", "subtle", "expressive"), required=True)
    parser.add_argument(
        "--direction",
        choices=("centered", "left", "right", "up", "down"),
        required=True,
    )
    parser.add_argument("--confidence", type=float, required=True)
    parser.add_argument("--risk-flag", action="append", default=[])
    parser.add_argument("--width", type=int)
    parser.add_argument("--height", type=int)
    parser.add_argument("--fps", type=float)
    parser.add_argument("--ssaa", type=float)
    parser.add_argument("--quality", type=float)
    args = parser.parse_args()

    global _RENDER_DURATION_SEC, _INTENSITY, _DIRECTION
    _RENDER_DURATION_SEC = max(0.1, float(args.duration))
    _INTENSITY = args.intensity
    _DIRECTION = args.direction
    validate_depthflow_controls(
        args.scene,
        intensity=_INTENSITY,
        direction=_DIRECTION,
        confidence=args.confidence,
        risk_flags=tuple(args.risk_flag),
    )

    args.output.parent.mkdir(parents=True, exist_ok=True)
    scene = SCENES[args.scene](backend="headless")
    scene.input(
        image=[args.image.as_posix()],
        depth=[args.depth.as_posix()] if args.depth else None,
    )
    render_args: dict[str, object] = {
        "output": args.output.as_posix(),
        "time": f"{args.duration:.3f}",
        "turbo": False,
    }
    for key in ("width", "height", "fps", "ssaa", "quality"):
        value = getattr(args, key)
        if value is not None:
            render_args[key] = value
    outputs = scene.main(**render_args)
    if not args.output.exists() or args.output.stat().st_size <= 0:
        raise RuntimeError(f"DepthScene did not write output: {args.output}; outputs={outputs}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
