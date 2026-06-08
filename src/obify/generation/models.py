from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any


class AssetType(str, Enum):
    STILL = "still"
    MOTION = "motion"
    VIDEO = "video"
    VOICEOVER = "voiceover"
    MUSIC = "music"
    SFX = "sfx"


class JobStatus(str, Enum):
    CACHED = "cached"
    FAILED = "failed"
    PENDING = "pending"
    RUNNING = "running"
    SKIPPED = "skipped"
    SUCCEEDED = "succeeded"


@dataclass(frozen=True)
class GenerationJob:
    scene_id: str
    asset_type: AssetType
    output_path: Path
    provider: str | None = None
    model: str | None = None
    preset: str | None = None
    source_path: Path | None = None
    prompt: str | None = None
    status: JobStatus = JobStatus.PENDING
    reason: str = ""
    params: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class GenerationPlan:
    video_dir: Path
    jobs: list[GenerationJob]

    @property
    def pending_jobs(self) -> list[GenerationJob]:
        return [job for job in self.jobs if job.status == JobStatus.PENDING]

    @property
    def skipped_jobs(self) -> list[GenerationJob]:
        return [job for job in self.jobs if job.status == JobStatus.SKIPPED]

    def jobs_for(self, asset_type: AssetType) -> list[GenerationJob]:
        return [job for job in self.jobs if job.asset_type == asset_type]
