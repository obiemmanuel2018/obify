from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal


KenBurns = Literal["slow_zoom_in", "slow_zoom_out", "pan_left", "pan_right"]
TransitionIn = Literal["cut", "fade", "dissolve"]
MotionFit = Literal["loop", "trim", "stretch"]


@dataclass(frozen=True)
class StillVisual:
    path: Path
    ken_burns: KenBurns | None = None


@dataclass(frozen=True)
class MotionVisual:
    path: Path
    fit: MotionFit = "loop"


Visual = StillVisual | MotionVisual


@dataclass(frozen=True)
class VisualClip:
    """A visual paired with an optional explicit display duration.

    duration_sec=None means "fill the remaining scene duration after all
    explicit clips have been subtracted" (implicit duration).
    """
    visual: Visual
    duration_sec: float | None


@dataclass(frozen=True)
class Scene:
    id: str
    start_sec: float
    duration_sec: float
    voiceover_path: Path
    visuals: list[VisualClip]
    transition_in: TransitionIn | None

    @property
    def visual(self) -> Visual:
        # Backward-compat shim. The filtergraph still reads `scene.visual`;
        # Task 4 of the multi-visuals plan migrates it to iterate `scene.visuals`,
        # at which point this property can be removed.
        return self.visuals[0].visual


@dataclass(frozen=True)
class MusicSettings:
    path: Path
    volume_db: float
    fade_in_sec: float
    fade_out_sec: float
    start_sec: float = 0.0


@dataclass(frozen=True)
class AudioSettings:
    music: list[MusicSettings] = field(default_factory=list)
    voiceover_gain_db: float = 0.0


@dataclass(frozen=True)
class IntroOutro:
    visual_path: Path
    duration_sec: float
    voiceover_path: Path | None


@dataclass(frozen=True)
class OutputSettings:
    width: int
    height: int
    framerate: int
    codec: str  # "h264" for now; future: "h265", "prores"


@dataclass(frozen=True)
class SceneList:
    title: str
    slug: str
    output: OutputSettings
    scenes: list[Scene]
    audio: AudioSettings
    intro: IntroOutro | None
    outro: IntroOutro | None

    @property
    def total_duration_sec(self) -> float:
        intro = self.intro.duration_sec if self.intro else 0.0
        outro = self.outro.duration_sec if self.outro else 0.0
        scenes = sum(s.duration_sec for s in self.scenes)
        return intro + scenes + outro
