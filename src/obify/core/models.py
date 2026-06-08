from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal


KEN_BURNS_VARIANTS = (
    "slow_zoom_in", "slow_zoom_out", "pan_left", "pan_right",
    "subtle_zoom_in", "dramatic_zoom_in", "subtle_zoom_out", "dramatic_zoom_out",
    "subtle_pan_left", "dramatic_pan_left", "subtle_pan_right", "dramatic_pan_right",
    "subtle_pan_up", "dramatic_pan_up", "subtle_pan_down", "dramatic_pan_down",
    "pan_up_left", "pan_up_right", "pan_down_left", "pan_down_right",
    "push_pan_left", "push_pan_right", "push_pan_up", "push_pan_down",
    "zoom_in_hold", "zoom_out_hold", "pan_left_settle", "pan_right_settle",
    "pan_up", "pan_down", "hold",
)
KenBurns = Literal[
    "slow_zoom_in", "slow_zoom_out", "pan_left", "pan_right",
    "subtle_zoom_in", "dramatic_zoom_in", "subtle_zoom_out", "dramatic_zoom_out",
    "subtle_pan_left", "dramatic_pan_left", "subtle_pan_right", "dramatic_pan_right",
    "subtle_pan_up", "dramatic_pan_up", "subtle_pan_down", "dramatic_pan_down",
    "pan_up_left", "pan_up_right", "pan_down_left", "pan_down_right",
    "push_pan_left", "push_pan_right", "push_pan_up", "push_pan_down",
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
KenBurnsQuality = Literal["standard", "premium"]
RenderQuality = Literal["draft", "balanced", "premium", "master"]
TextKind = Literal["title", "caption", "label"]
TextPosition = Literal["center", "lower", "upper"]
ShotType = Literal["establishing", "medium", "closeup", "insert", "reaction", "detail", "final_hold"]
EditEmphasis = Literal["low", "medium", "high"]
EditCutStyle = Literal["normal", "hard", "soft", "delayed", "audio_first", "picture_first"]
CameraMove = Literal[
    "slow_push", "pull_back", "pan", "drift", "locked", "settle",
    "orbit", "dolly_zoom", "rack_focus",
]
CameraIntensity = Literal["subtle", "normal", "dramatic"]
CameraAnchor = Literal["center", "face_left_third", "object_right", "horizon"]
GradeTemperature = Literal["neutral", "warm", "cool"]
GradeContrast = Literal["soft", "normal", "strong"]
GradeSaturation = Literal["restrained", "normal", "rich"]
GradeVignette = Literal["none", "subtle", "strong"]
GradeGrain = Literal["none", "fine", "visible"]


@dataclass(frozen=True)
class EditSettings:
    emphasis: EditEmphasis = "medium"
    hold_after_sec: float = 0.0
    silence_after_sec: float = 0.0
    cut_style: EditCutStyle = "normal"


@dataclass(frozen=True)
class CameraSettings:
    move: CameraMove = "slow_push"
    intensity: CameraIntensity = "subtle"
    anchor: CameraAnchor = "center"
    settle_last_sec: float = 0.0


@dataclass(frozen=True)
class GradeSettings:
    temperature: GradeTemperature = "neutral"
    contrast: GradeContrast = "normal"
    saturation: GradeSaturation = "normal"
    vignette: GradeVignette = "none"
    grain: GradeGrain = "none"


@dataclass(frozen=True)
class StillVisual:
    path: Path
    ken_burns: KenBurns | None = None
    fit: StillFit = "cover"


@dataclass(frozen=True)
class MotionVisual:
    path: Path
    fit: MotionFit = "loop"


@dataclass(frozen=True)
class VideoVisual:
    path: Path
    fit: MotionFit = "trim"


Visual = StillVisual | MotionVisual | VideoVisual


@dataclass(frozen=True)
class VisualClip:
    """A visual paired with an optional explicit display duration.

    duration_sec=None means "fill the remaining scene duration after all
    explicit clips have been subtracted" (implicit duration).
    """
    visual: Visual
    duration_sec: float | None = None
    id: str | None = None
    shot_type: ShotType | None = None
    edit: EditSettings | None = None
    camera: CameraSettings | None = None
    grade: GradeSettings | None = None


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
    voiceover_path: Path | None
    visuals: list[VisualClip]
    transition_in: TransitionIn | None
    text_overlays: list[TextOverlay] = field(default_factory=list)


@dataclass(frozen=True)
class AudioMixSettings:
    role: str
    base_gain_db: float
    duck_under_voiceover: bool = True
    ducked_gain_db: float | None = None
    fade_in_sec: float = 0.0
    fade_out_sec: float = 0.0
    priority: str = "background"


@dataclass(frozen=True, init=False)
class MusicSettings:
    path: Path
    mix: AudioMixSettings
    start_scene_id: str | None = None
    end_scene_id: str | None = None
    timing_source: str | None = None
    loop: bool = False
    start_sec: float = 0.0
    duration_sec: float = 0.01
    source_offset_sec: float = 0.0

    def __init__(
        self,
        path: Path,
        mix: AudioMixSettings | None = None,
        start_scene_id: str | None = None,
        end_scene_id: str | None = None,
        timing_source: str | None = None,
        loop: bool = False,
        start_sec: float = 0.0,
        duration_sec: float = 0.01,
        source_offset_sec: float = 0.0,
        volume_db: float | None = None,
    ):
        if mix is None:
            mix = AudioMixSettings(
                role="score",
                base_gain_db=-16.0 if volume_db is None else float(volume_db),
                duck_under_voiceover=True,
                ducked_gain_db=None,
                fade_in_sec=0.0,
                fade_out_sec=0.0,
                priority="background",
            )
        object.__setattr__(self, "path", path)
        object.__setattr__(self, "mix", mix)
        object.__setattr__(self, "start_scene_id", start_scene_id)
        object.__setattr__(self, "end_scene_id", end_scene_id)
        object.__setattr__(self, "timing_source", timing_source)
        object.__setattr__(self, "loop", loop)
        object.__setattr__(self, "start_sec", start_sec)
        object.__setattr__(self, "duration_sec", duration_sec)
        object.__setattr__(self, "source_offset_sec", source_offset_sec)

    @property
    def volume_db(self) -> float:
        return self.mix.base_gain_db


@dataclass(frozen=True, init=False)
class SoundEffectSettings:
    path: Path
    mix: AudioMixSettings
    start_clip_id: str | None = None
    end_clip_id: str | None = None
    timing_source: str | None = None
    loop: bool = False
    start_sec: float = 0.0
    duration_sec: float = 0.01
    source_offset_sec: float = 0.0

    def __init__(
        self,
        path: Path,
        mix: AudioMixSettings | None = None,
        start_clip_id: str | None = None,
        end_clip_id: str | None = None,
        timing_source: str | None = None,
        loop: bool = False,
        start_sec: float = 0.0,
        duration_sec: float = 0.01,
        source_offset_sec: float = 0.0,
        volume_db: float | None = None,
    ):
        if mix is None:
            mix = AudioMixSettings(
                role="ambient",
                base_gain_db=-12.0 if volume_db is None else float(volume_db),
                duck_under_voiceover=True,
                ducked_gain_db=None,
                fade_in_sec=0.0,
                fade_out_sec=0.0,
                priority="background",
            )
        object.__setattr__(self, "path", path)
        object.__setattr__(self, "mix", mix)
        object.__setattr__(self, "start_clip_id", start_clip_id)
        object.__setattr__(self, "end_clip_id", end_clip_id)
        object.__setattr__(self, "timing_source", timing_source)
        object.__setattr__(self, "loop", loop)
        object.__setattr__(self, "start_sec", start_sec)
        object.__setattr__(self, "duration_sec", duration_sec)
        object.__setattr__(self, "source_offset_sec", source_offset_sec)

    @property
    def volume_db(self) -> float:
        return self.mix.base_gain_db


@dataclass(frozen=True, init=False)
class AmbienceSettings:
    path: Path
    mix: AudioMixSettings
    start_scene_id: str | None = None
    end_scene_id: str | None = None
    timing_source: str | None = None
    loop: bool = True
    start_sec: float = 0.0
    duration_sec: float = 0.01
    starts_before_scene_sec: float = 0.0
    ends_after_scene_sec: float = 0.0
    source_offset_sec: float = 0.0

    def __init__(
        self,
        path: Path,
        mix: AudioMixSettings | None = None,
        start_scene_id: str | None = None,
        end_scene_id: str | None = None,
        timing_source: str | None = None,
        loop: bool = True,
        start_sec: float = 0.0,
        duration_sec: float = 0.01,
        starts_before_scene_sec: float = 0.0,
        ends_after_scene_sec: float = 0.0,
        source_offset_sec: float = 0.0,
        volume_db: float | None = None,
    ):
        if mix is None:
            mix = AudioMixSettings(
                role="ambient",
                base_gain_db=-18.0 if volume_db is None else float(volume_db),
                duck_under_voiceover=True,
                ducked_gain_db=-28.0,
                fade_in_sec=1.0,
                fade_out_sec=1.5,
                priority="background",
            )
        object.__setattr__(self, "path", path)
        object.__setattr__(self, "mix", mix)
        object.__setattr__(self, "start_scene_id", start_scene_id)
        object.__setattr__(self, "end_scene_id", end_scene_id)
        object.__setattr__(self, "timing_source", timing_source)
        object.__setattr__(self, "loop", loop)
        object.__setattr__(self, "start_sec", start_sec)
        object.__setattr__(self, "duration_sec", duration_sec)
        object.__setattr__(self, "starts_before_scene_sec", starts_before_scene_sec)
        object.__setattr__(self, "ends_after_scene_sec", ends_after_scene_sec)
        object.__setattr__(self, "source_offset_sec", source_offset_sec)

    @property
    def volume_db(self) -> float:
        return self.mix.base_gain_db


@dataclass(frozen=True)
class VoiceoverCleanupSettings:
    enabled: bool = False
    highpass_hz: float = 80.0
    noise_floor_db: float = -25.0


@dataclass(frozen=True)
class AudioSettings:
    music: list[MusicSettings] = field(default_factory=list)
    sound_effects: list[SoundEffectSettings] = field(default_factory=list)
    ambience: list[AmbienceSettings] = field(default_factory=list)
    voiceover_gain_db: float = 0.0
    voiceover_cleanup: VoiceoverCleanupSettings = field(default_factory=VoiceoverCleanupSettings)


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
    ken_burns_quality: KenBurnsQuality = "standard"
    render_quality: RenderQuality = "premium"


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
