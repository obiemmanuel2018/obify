from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal


KEN_BURNS_VARIANTS = (
    "slow_zoom_in", "slow_zoom_out", "pan_left", "pan_right",
    "subtle_zoom_in", "dramatic_zoom_in", "subtle_zoom_out", "dramatic_zoom_out",
    "subtle_pan_left", "dramatic_pan_left", "subtle_pan_right", "dramatic_pan_right",
    "zoom_in_hold", "zoom_out_hold", "pan_left_settle", "pan_right_settle",
    "pan_up", "pan_down", "hold",
)
KenBurns = Literal[
    "slow_zoom_in", "slow_zoom_out", "pan_left", "pan_right",
    "subtle_zoom_in", "dramatic_zoom_in", "subtle_zoom_out", "dramatic_zoom_out",
    "subtle_pan_left", "dramatic_pan_left", "subtle_pan_right", "dramatic_pan_right",
    "zoom_in_hold", "zoom_out_hold", "pan_left_settle", "pan_right_settle",
    "pan_up", "pan_down", "hold",
]
TransitionIn = Literal[
    "cut", "fade", "dissolve",
    "wipe_left", "wipe_right", "slide_left", "slide_right",
]
MotionFit = Literal["loop", "trim", "stretch"]
StillFit = Literal["cover", "contain"]
RenderStyle = Literal["standard", "cinematic", "documentary", "shorts"]
TextKind = Literal["title", "caption", "label"]
TextPosition = Literal["center", "lower", "upper"]


@dataclass(frozen=True)
class StillVisual:
    path: Path
    ken_burns: KenBurns | None = None
    fit: StillFit = "cover"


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

    description is a human-readable note about the clip's content,
    required when the parent Scene uses pace="agent".
    """
    visual: Visual
    duration_sec: float | None = None
    description: str | None = None


PaceMode = Literal["sentences", "agent"]


@dataclass(frozen=True)
class TextOverlay:
    text: str
    start_sec: float = 0.0
    duration_sec: float | None = None
    kind: TextKind = "caption"
    position: TextPosition = "lower"


@dataclass(frozen=True)
class Scene:
    id: str
    start_sec: float
    duration_sec: float
    voiceover_path: Path
    visuals: list[VisualClip]
    transition_in: TransitionIn | None
    pace: PaceMode | None = None
    text_overlays: list[TextOverlay] = field(default_factory=list)


@dataclass(frozen=True)
class MusicSettings:
    path: Path
    volume_db: float
    fade_in_sec: float
    fade_out_sec: float
    start_sec: float = 0.0
    duration_sec: float | None = None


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
    transition_dur_sec: float = 0.3
    style: RenderStyle = "standard"
    default_ken_burns: KenBurns | None = None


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
