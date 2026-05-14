from __future__ import annotations

from difflib import get_close_matches
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from obify.core.models import KEN_BURNS_VARIANTS, KenBurns, MotionFit, StillFit, TransitionIn


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class SentenceBeat(_Strict):
    start_sec: float = Field(ge=0)
    end_sec: float = Field(gt=0)
    text: str
    narrative_role: str = ""
    visual_intent: str = ""

    @field_validator("text")
    @classmethod
    def _text_not_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("sentence text must not be empty")
        return value.strip()

    @model_validator(mode="after")
    def _end_after_start(self):
        if self.end_sec <= self.start_sec:
            raise ValueError("sentence end_sec must be greater than start_sec")
        return self


class SceneAnalysis(_Strict):
    id: str
    voiceover: str
    duration_sec: float = Field(gt=0)
    summary: str = ""
    emotional_beat: str = ""
    transition_hint: TransitionIn | None = None
    sentences: list[SentenceBeat] = Field(default_factory=list)

    @field_validator("id", "voiceover")
    @classmethod
    def _required_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("value must not be empty")
        return value.strip()


class EpisodeAnalysis(_Strict):
    title: str
    slug: str
    story_arc: str = ""
    scenes: list[SceneAnalysis] = Field(min_length=1)

    @field_validator("title", "slug")
    @classmethod
    def _required_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("value must not be empty")
        return value.strip()


class PlannedShot(_Strict):
    asset_path: str
    start_sec: float = Field(ge=0)
    end_sec: float = Field(gt=0)
    reason: str = ""
    fit_score: float | None = Field(default=None, ge=0, le=1)
    ken_burns_hint: KenBurns | None = None
    still_fit: StillFit = "cover"
    motion_fit: MotionFit = "loop"

    @field_validator("asset_path")
    @classmethod
    def _asset_path_not_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("asset_path must not be empty")
        return value.strip()

    @field_validator("still_fit", mode="before")
    @classmethod
    def _normalise_still_fit(cls, value):
        if not isinstance(value, str):
            return value
        candidate = value.strip().lower()
        if candidate in {"cover", "contain"}:
            return candidate
        if candidate in {"loop", "trim", "stretch"}:
            return "cover"
        return candidate

    @field_validator("motion_fit", mode="before")
    @classmethod
    def _normalise_motion_fit(cls, value):
        if not isinstance(value, str):
            return value
        candidate = value.strip().lower()
        if candidate in {"loop", "trim", "stretch"}:
            return candidate
        if candidate in {"cover", "contain"}:
            return "loop"
        return candidate

    @field_validator("ken_burns_hint", mode="before")
    @classmethod
    def _normalise_ken_burns_hint(cls, value):
        if value is None:
            return None
        if not isinstance(value, str):
            return value

        candidate = value.strip().lower().replace("-", "_").replace(" ", "_")
        if candidate in KEN_BURNS_VARIANTS:
            return candidate

        matches = get_close_matches(candidate, KEN_BURNS_VARIANTS, n=1, cutoff=0.86)
        if matches:
            return matches[0]
        return candidate

    @model_validator(mode="after")
    def _end_after_start(self):
        if self.end_sec <= self.start_sec:
            raise ValueError("shot end_sec must be greater than start_sec")
        return self


class SceneShotPlan(_Strict):
    scene_id: str
    shots: list[PlannedShot] = Field(min_length=1)


class ShotPlan(_Strict):
    scenes: list[SceneShotPlan] = Field(min_length=1)


class PlannedMusicCue(_Strict):
    path: str
    volume_db: float = -14.0
    fade_in_sec: float = Field(default=1.0, ge=0)
    fade_out_sec: float = Field(default=2.0, ge=0)
    align: Literal["start", "end"] = "start"
    extend_to: Literal["duration", "end"] = "duration"
    loop: bool = False
    loop_count: int | None = Field(default=None, gt=0)
    start_sec: float = Field(default=0.0, ge=0)
    end_offset_sec: float = Field(default=0.0, ge=0)
    duration_sec: float | None = Field(default=None, gt=0)
    reason: str = ""

    @field_validator("path")
    @classmethod
    def _path_not_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("music path must not be empty")
        return value.strip()


class MusicPlan(_Strict):
    cues: list[PlannedMusicCue] = Field(default_factory=list)
