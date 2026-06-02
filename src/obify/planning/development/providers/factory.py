from __future__ import annotations

from typing import Any

from obify.core.settings import PlanningSettings
from obify.planning.development.agents import RoleAgentProvider
from obify.planning.development.pipeline.context import DevelopmentChainContext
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


class RoutedStoryDevelopmentProvider:
    def __init__(self, settings: PlanningSettings):
        self.settings = settings
        self._providers: dict[str, RoleAgentProvider] = {
            "anthropic": AnthropicStoryDevelopmentProvider(settings),
            "openai": OpenAIStoryDevelopmentProvider(settings),
        }

    def invoke_stage(self, agent_input: dict[str, Any], context: DevelopmentChainContext) -> Any:
        provider_name = _effective_provider(self.settings, agent_input)
        provider = self._providers.get(provider_name)
        if provider is None:
            raise StoryDevelopmentAgentError(
                f"unsupported planning provider for script development: {provider_name}"
            )
        return provider.invoke_stage(agent_input, context)


def build_story_development_provider(settings: PlanningSettings) -> RoleAgentProvider:
    return RoutedStoryDevelopmentProvider(settings)


def check_story_development_readiness(
    settings: PlanningSettings,
) -> list[StoryDevelopmentReadinessIssue]:
    issues: list[StoryDevelopmentReadinessIssue] = []
    for provider in _referenced_providers(settings):
        if provider == "anthropic":
            issues.extend(check_anthropic_story_development_readiness(settings))
        elif provider == "openai":
            issues.extend(check_openai_story_development_readiness(settings))
        else:
            issues.append(
                StoryDevelopmentReadinessIssue(
                    "error",
                    f"unsupported planning provider for script development: {provider}",
                )
            )
    return issues


def _effective_provider(settings: PlanningSettings, agent_input: dict[str, Any]) -> str:
    value = agent_input.get("settings", {}).get("provider")
    if isinstance(value, str) and value.strip():
        return value.strip()
    stage = agent_input.get("stage")
    if isinstance(stage, str):
        return settings.provider_for_stage(stage)
    return settings.provider


def _referenced_providers(settings: PlanningSettings) -> list[str]:
    providers = {settings.provider}
    for stage in settings.development.models:
        providers.add(settings.provider_for_stage(stage))
    return sorted(providers)
