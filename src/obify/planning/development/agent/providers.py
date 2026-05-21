from __future__ import annotations

import importlib.metadata
import importlib.util
import os
import re
from dataclasses import dataclass

from obify.core.settings import PlanningSettings


class StoryDevelopmentLangChainError(RuntimeError):
    pass


@dataclass(frozen=True)
class StoryDevelopmentReadinessIssue:
    level: str
    message: str


def build_story_development_chat_model(settings: PlanningSettings):
    errors = check_story_development_readiness(settings)
    fatal = [issue for issue in errors if issue.level == "error"]
    if fatal:
        raise StoryDevelopmentLangChainError("; ".join(issue.message for issue in fatal))
    api_key = os.environ.get(settings.api_key_env)
    if settings.provider == "openai":
        from langchain_openai import ChatOpenAI

        kwargs = {
            "model": settings.model,
            "temperature": settings.temperature,
            "api_key": api_key,
        }
        if settings.max_tokens is not None:
            kwargs["max_tokens"] = settings.max_tokens
        return ChatOpenAI(**kwargs)
    if settings.provider == "anthropic":
        from langchain_anthropic import ChatAnthropic

        kwargs = {
            "model": settings.model,
            "temperature": settings.temperature,
            "api_key": api_key,
        }
        if settings.max_tokens is not None:
            kwargs["max_tokens"] = settings.max_tokens
        return ChatAnthropic(**kwargs)
    raise StoryDevelopmentLangChainError(f"unsupported planning provider: {settings.provider}")


def check_story_development_readiness(
    settings: PlanningSettings,
) -> list[StoryDevelopmentReadinessIssue]:
    issues: list[StoryDevelopmentReadinessIssue] = []
    if not os.environ.get(settings.api_key_env):
        issues.append(
            StoryDevelopmentReadinessIssue(
                "error",
                f"missing {settings.api_key_env}; configure planning.api_key_env or set the environment variable",
            )
        )
    langchain_version = _package_version("langchain")
    if langchain_version is None:
        issues.append(StoryDevelopmentReadinessIssue("error", "langchain>=1.0 is required"))
    elif not _version_at_least(langchain_version, 1, 0):
        issues.append(
            StoryDevelopmentReadinessIssue(
                "error",
                f"langchain>=1.0 is required; installed langchain=={langchain_version}",
            )
        )
    try:
        from langchain.agents import create_agent  # noqa: F401
    except ImportError:
        issues.append(
            StoryDevelopmentReadinessIssue(
                "error",
                "LangChain create_agent is required for story development; install langchain>=1.0",
            )
        )
    provider_package = {
        "openai": "langchain_openai",
        "anthropic": "langchain_anthropic",
    }.get(settings.provider)
    if provider_package is None:
        issues.append(
            StoryDevelopmentReadinessIssue(
                "error",
                f"unsupported planning provider: {settings.provider}",
            )
        )
    elif importlib.util.find_spec(provider_package) is None:
        package_name = provider_package.replace("_", "-")
        issues.append(
            StoryDevelopmentReadinessIssue(
                "error",
                f"{package_name} is required for planning.provider={settings.provider}",
            )
        )
    return issues


def _package_version(name: str) -> str | None:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None


def _version_at_least(version: str, major: int, minor: int) -> bool:
    match = re.match(r"^(\d+)\.(\d+)", version)
    if not match:
        return False
    return (int(match.group(1)), int(match.group(2))) >= (major, minor)
