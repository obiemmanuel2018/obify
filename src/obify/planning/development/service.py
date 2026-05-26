from __future__ import annotations

from typing import Any

from obify.core.settings import PlanningSettings
from obify.planning.development.agents import RoleAgentProvider
from obify.planning.development.providers.contracts import StoryDevelopmentAgentError
from obify.planning.development.pipeline import run_development_pipeline
from obify.planning.development.pipeline.runner import DEFAULT_AGENTIC_STAGE_NAMES
from obify.planning.development.models import DevelopedScript, StoryDevelopmentRequest


class StoryDevelopmentService:
    """Develops raw story files into Obify scripts through the production pipeline."""

    def __init__(
        self,
        settings: PlanningSettings,
        provider: RoleAgentProvider | None = None,
        stream_callback: Any | None = None,
    ):
        self.settings = settings
        self._provider = provider
        self._stream_callback = stream_callback

    def develop(self, request: StoryDevelopmentRequest) -> DevelopedScript:
        return run_development_pipeline(
            request,
            settings=self.settings,
            stream_callback=self._stream_callback,
            stage_provider=self._provider,
            agentic_stages=DEFAULT_AGENTIC_STAGE_NAMES if self._provider is not None else None,
        )


__all__ = [
    "StoryDevelopmentService",
    "StoryDevelopmentAgentError",
]
