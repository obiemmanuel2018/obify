from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

from obify.planning.development.models import StoryDevelopmentRequest


class StoryDevelopmentAgentError(RuntimeError):
    pass


@dataclass(frozen=True)
class StoryDevelopmentReadinessIssue:
    level: str
    message: str


class StoryDevelopmentProvider(Protocol):
    def invoke(self, current_input: dict[str, Any], request: StoryDevelopmentRequest) -> Any:
        ...

