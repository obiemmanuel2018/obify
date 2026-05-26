from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from obify.planning.development.models import DevelopedScript, StoryDevelopmentRequest


@dataclass(frozen=True)
class StageResult:
    stage: str
    summary: str
    data: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class DevelopmentChainContext:
    request: StoryDevelopmentRequest
    artifacts: tuple[StageResult, ...] = ()
    developed_script: DevelopedScript | None = None

    def add(self, artifact: StageResult) -> "DevelopmentChainContext":
        return DevelopmentChainContext(
            request=self.request,
            artifacts=(*self.artifacts, artifact),
            developed_script=self.developed_script,
        )

    def with_script(self, script: DevelopedScript) -> "DevelopmentChainContext":
        return DevelopmentChainContext(
            request=self.request,
            artifacts=self.artifacts,
            developed_script=script,
        )


def artifact_data(context: DevelopmentChainContext, stage: str) -> dict[str, Any]:
    for artifact in reversed(context.artifacts):
        if artifact.stage == stage:
            return artifact.data
    return {}
