from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from obify.generation.models import GenerationJob, JobStatus


@dataclass(frozen=True)
class GenerationJobResult:
    job: GenerationJob
    status: JobStatus
    input_hash: str | None = None
    error: str | None = None
    attempts: int = 1
    provider_job_id: str | None = None
    provider_metadata: dict[str, Any] | None = None


@dataclass(frozen=True)
class GenerationRunResult:
    results: list[GenerationJobResult]

    @property
    def failed(self) -> list[GenerationJobResult]:
        return [result for result in self.results if result.status == JobStatus.FAILED]

    @property
    def ok(self) -> bool:
        return not self.failed


@dataclass(frozen=True)
class GenerationStageResult:
    name: str
    run: GenerationRunResult


@dataclass(frozen=True)
class GenerationPipelineResult:
    stages: list[GenerationStageResult]

    @property
    def results(self) -> list[GenerationJobResult]:
        merged: list[GenerationJobResult] = []
        for stage in self.stages:
            merged.extend(stage.run.results)
        return merged

    @property
    def failed(self) -> list[GenerationJobResult]:
        return [result for result in self.results if result.status == JobStatus.FAILED]

    @property
    def ok(self) -> bool:
        return not self.failed
