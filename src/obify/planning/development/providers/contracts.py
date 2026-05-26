from __future__ import annotations

from dataclasses import dataclass


class StoryDevelopmentAgentError(RuntimeError):
    pass


@dataclass(frozen=True)
class StoryDevelopmentReadinessIssue:
    level: str
    message: str


