from __future__ import annotations

import argparse
import math
from pathlib import Path
import sys

from depthflow.scene import DepthScene

SRC_ROOT = Path(__file__).resolve().parents[4]
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))

from obify.motion.providers.depthflow.presets import DEPTHFLOW_PRESETS  # noqa: E402

_DEFAULT_RENDER_DURATION_SEC = 3.0
_RENDER_DURATION_SEC = _DEFAULT_RENDER_DURATION_SEC


def _smoothstep(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return t * t * (3.0 - 2.0 * t)


def _faststep(t: float, speed: float = 1.35) -> float:
    return _smoothstep(t * speed)


def _duration_sec() -> float:
    return max(0.1, float(_RENDER_DURATION_SEC))


def _elapsed_sec(scene: DepthScene) -> float:
    return _smoothstep(scene.tau) * _duration_sec()


def _move_t(scene: DepthScene, *, window_sec: float = 4.0, speed: float = 1.0) -> float:
    window = min(_duration_sec(), max(0.1, float(window_sec)))
    return _smoothstep((_elapsed_sec(scene) / window) * speed)


def _settle_wave(scene: DepthScene, *, after_sec: float = 4.0, rate: float = 0.10) -> float:
    elapsed = _elapsed_sec(scene)
    after = min(_duration_sec(), max(0.1, float(after_sec)))
    if elapsed <= after:
        return 0.0
    fade = _smoothstep((elapsed - after) / 1.5)
    return fade * math.sin((elapsed - after) * math.tau * rate)


class SubjectFocusPush(DepthScene):
    def update(self) -> None:
        t = _move_t(self, window_sec=4.0)
        settle = _settle_wave(self, after_sec=4.0, rate=0.10)
        self.state.height = 0.16 + 0.24 * t + 0.010 * settle
        self.state.zoom = 0.84 - 0.06 * t - 0.003 * settle
        self.state.offset = (0.0, 0.012 * settle)
        self.state.focus = 0.36
        self.state.steady = 0.35
        self.state.isometric = 0.22 + 0.30 * t


class HorizontalParallax(DepthScene):
    def update(self) -> None:
        t = _move_t(self, window_sec=4.2)
        settle = _settle_wave(self, after_sec=4.2, rate=0.09)
        self.state.height = 0.46
        self.state.zoom = 0.86
        self.state.offset = (0.78 * (2.0 * t - 1.0) + 0.035 * settle, 0.0)
        self.state.focus = 0.34
        self.state.steady = 0.28
        self.state.isometric = 0.62


class VerticalParallax(DepthScene):
    def update(self) -> None:
        t = _move_t(self, window_sec=4.0, speed=1.35)
        settle = _settle_wave(self, after_sec=4.0, rate=0.09)
        self.state.height = 0.42
        self.state.zoom = 0.88
        self.state.offset = (0.0, 0.62 * (2.0 * t - 1.0) + 0.030 * settle)
        self.state.focus = 0.34
        self.state.steady = 0.28
        self.state.isometric = 0.62


class SlowRevealPush(DepthScene):
    def update(self) -> None:
        t = _move_t(self, window_sec=4.0, speed=1.45)
        settle = _settle_wave(self, after_sec=4.0, rate=0.10)
        self.state.height = 0.12 + 0.36 * t + 0.012 * settle
        self.state.zoom = 0.90 - 0.095 * t - 0.004 * settle
        self.state.offset = (0.0, -0.12 * t + 0.012 * settle)
        self.state.focus = 0.40
        self.state.steady = 0.36
        self.state.isometric = 0.18 + 0.30 * t


class AmbientDepthDrift(DepthScene):
    def update(self) -> None:
        t = _move_t(self, window_sec=4.5, speed=1.40)
        angle = (t - 0.5) * math.pi * 0.85 + 0.20 * _settle_wave(self, after_sec=4.5, rate=0.08)
        self.state.height = 0.24
        self.state.zoom = 0.91
        self.state.offset = (0.30 * math.sin(angle), 0.14 * math.cos(angle))
        self.state.focus = 0.42
        self.state.steady = 0.48
        self.state.isometric = 0.50


class DiagonalParallax(DepthScene):
    def update(self) -> None:
        t = _move_t(self, window_sec=4.2, speed=1.35)
        sweep = 2.0 * t - 1.0
        settle = _settle_wave(self, after_sec=4.2, rate=0.09)
        self.state.height = 0.42
        self.state.zoom = 0.87
        self.state.offset = (0.48 * sweep + 0.025 * settle, -0.34 * sweep - 0.018 * settle)
        self.state.focus = 0.36
        self.state.steady = 0.30
        self.state.isometric = 0.60


class PressureDriftPush(DepthScene):
    def update(self) -> None:
        t = _move_t(self, window_sec=4.0, speed=1.45)
        settle = _settle_wave(self, after_sec=4.0, rate=0.10)
        self.state.height = 0.14 + 0.38 * t + 0.014 * settle
        self.state.zoom = 0.90 - 0.10 * t - 0.004 * settle
        self.state.offset = (0.16 * t + 0.018 * settle, -0.08 * t + 0.010 * settle)
        self.state.focus = 0.38
        self.state.steady = 0.34
        self.state.isometric = 0.20 + 0.34 * t


class BreathingDepthSway(DepthScene):
    def update(self) -> None:
        t = _move_t(self, window_sec=4.2, speed=1.30)
        breath = _settle_wave(self, after_sec=4.2, rate=0.12)
        angle = (t - 0.5) * math.pi * 0.95 + 0.16 * breath
        self.state.height = 0.26 + 0.08 * math.sin(t * math.pi) + 0.018 * breath
        self.state.zoom = 0.90 - 0.025 * t
        self.state.offset = (0.24 * math.sin(angle), -0.16 * math.cos(angle))
        self.state.focus = 0.40
        self.state.steady = 0.46
        self.state.isometric = 0.48 + 0.08 * math.sin(t * math.pi) + 0.010 * breath


class OrbitalParallax(DepthScene):
    def update(self) -> None:
        t = _move_t(self, window_sec=4.8)
        angle = (t - 0.5) * math.pi + 0.18 * _settle_wave(self, after_sec=4.8, rate=0.08)
        self.state.height = 0.42
        self.state.zoom = 0.86
        self.state.offset = (0.55 * math.sin(angle), 0.26 * math.cos(angle))
        self.state.focus = 0.34
        self.state.steady = 0.25
        self.state.isometric = 0.65 + 0.18 * math.cos(angle)


_SCENE_IMPLEMENTATIONS: tuple[type[DepthScene], ...] = (
    SubjectFocusPush,
    HorizontalParallax,
    VerticalParallax,
    SlowRevealPush,
    AmbientDepthDrift,
    DiagonalParallax,
    PressureDriftPush,
    BreathingDepthSway,
    OrbitalParallax,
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
    parser.add_argument("--width", type=int)
    parser.add_argument("--height", type=int)
    parser.add_argument("--fps", type=float)
    parser.add_argument("--ssaa", type=float)
    parser.add_argument("--quality", type=float)
    args = parser.parse_args()

    global _RENDER_DURATION_SEC
    _RENDER_DURATION_SEC = max(0.1, float(args.duration))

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
