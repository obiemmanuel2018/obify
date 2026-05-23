from __future__ import annotations

from obify.core.settings import PlanningSettings
from obify.planning.development.agent.base import (
    StoryDevelopmentAgentError,
    StoryDevelopmentProvider,
    StoryDevelopmentReadinessIssue,
)
from obify.planning.development.agent.providers import (
    AnthropicStoryDevelopmentProvider,
    check_anthropic_story_development_readiness,
)


def build_story_development_provider(settings: PlanningSettings) -> StoryDevelopmentProvider:
    if settings.provider == "anthropic":
        return AnthropicStoryDevelopmentProvider(settings)
    raise StoryDevelopmentAgentError(
        f"unsupported planning provider for script development: {settings.provider}"
    )


def check_story_development_readiness(
    settings: PlanningSettings,
) -> list[StoryDevelopmentReadinessIssue]:
    if settings.provider == "anthropic":
        return check_anthropic_story_development_readiness(settings)
    return [
        StoryDevelopmentReadinessIssue(
            "error",
            f"unsupported planning provider for script development: {settings.provider}",
        )
    ]
