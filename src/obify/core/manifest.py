import re
from pathlib import Path
from typing import Literal, Annotated, Union

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator


_RESOLUTION_RE = re.compile(r"^\d{3,5}x\d{3,5}$")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class StillVisualSpec(_Strict):
    type: Literal["still"]
    path: str
    ken_burns: Literal["slow_zoom_in", "slow_zoom_out", "pan_left", "pan_right"] | None = None


class MotionVisualSpec(_Strict):
    type: Literal["motion"]
    path: str
    fit: Literal["loop", "trim", "stretch"] = "loop"


VisualSpec = Annotated[
    Union[StillVisualSpec, MotionVisualSpec],
    Field(discriminator="type"),
]


class SceneSpec(_Strict):
    id: str
    voiceover: str
    visual: VisualSpec
    transition_in: Literal["cut", "fade", "dissolve"] | None = None


class MusicSpec(_Strict):
    path: str
    volume_db: float
    fade_in_sec: float = 0.0
    fade_out_sec: float = 0.0


class AudioSpec(_Strict):
    music: MusicSpec | None = None
    voiceover_gain_db: float = 0.0


class IntroOutroSpec(_Strict):
    visual: str
    duration_sec: float
    voiceover: str | None = None


class OutputSpec(_Strict):
    resolution: str
    framerate: int
    format: Literal["mp4"]
    codec: Literal["h264"]

    @field_validator("resolution")
    @classmethod
    def _check_resolution(cls, v: str) -> str:
        if not _RESOLUTION_RE.match(v):
            raise ValueError(f"resolution must match WxH (e.g., 1920x1080), got {v!r}")
        return v


class ManifestModel(_Strict):
    version: Literal[1]
    title: str
    slug: str
    output: OutputSpec
    scenes: list[SceneSpec] = Field(min_length=1)
    audio: AudioSpec = AudioSpec()
    intro: IntroOutroSpec | None = None
    outro: IntroOutroSpec | None = None

    @field_validator("slug")
    @classmethod
    def _check_slug(cls, v: str) -> str:
        if not re.match(r"^[a-z0-9][a-z0-9-]*$", v):
            raise ValueError(f"slug must be lowercase-kebab-case, got {v!r}")
        return v


def load_manifest(path: Path) -> ManifestModel:
    """Load and validate a manifest YAML file. Raises ValidationError on invalid input."""
    with path.open("r", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    return ManifestModel.model_validate(data)
