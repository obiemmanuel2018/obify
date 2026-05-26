from __future__ import annotations

from obify.core.settings import PlanningSettings
from obify.planning.development.agents import RoleAgentProvider
from obify.planning.development.providers.contracts import (
    StoryDevelopmentAgentError,
    StoryDevelopmentReadinessIssue,
)
from obify.planning.development.providers import (
    AnthropicStoryDevelopmentProvider,
    OpenAIStoryDevelopmentProvider,
    check_anthropic_story_development_readiness,
    check_openai_story_development_readiness,
)


def build_story_development_provider(settings: PlanningSettings) -> RoleAgentProvider:
    if settings.provider == "anthropic":
        return AnthropicStoryDevelopmentProvider(settings)
    if settings.provider == "openai":
        return OpenAIStoryDevelopmentProvider(settings)
    raise StoryDevelopmentAgentError(
        f"unsupported planning provider for script development: {settings.provider}"
    )


def check_story_development_readiness(
    settings: PlanningSettings,
) -> list[StoryDevelopmentReadinessIssue]:
    if settings.provider == "anthropic":
        return check_anthropic_story_development_readiness(settings)
    if settings.provider == "openai":
        return check_openai_story_development_readiness(settings)
    return [
        StoryDevelopmentReadinessIssue(
            "error",
            f"unsupported planning provider for script development: {settings.provider}",
        )
    ]
