from __future__ import annotations

import importlib.metadata
import importlib.util
import json
import os
import re
from dataclasses import dataclass
from typing import Any

from obify.core.settings import PlanningSettings
from obify.planning.context import PlanningContext
from obify.planning.intelligence.models import IntelligenceResult, intelligence_result_from_dict
from obify.planning.intelligence.validation import IntelligenceIssue, validate_intelligence_result


class IntelligenceAgentError(RuntimeError):
    pass


@dataclass(frozen=True)
class IntelligenceReadinessIssue:
    level: str
    message: str


class LangChainIntelligenceAgent:
    """Runs Obify production intelligence through a LangChain agent."""

    def __init__(
        self,
        settings: PlanningSettings,
        chat_model: Any | None = None,
        agent: Any | None = None,
    ):
        self.settings = settings
        self._chat_model = chat_model
        self._agent = agent

    def create_result(self, context: PlanningContext) -> IntelligenceResult:
        input_payload = _agent_input(context)
        attempts: list[dict[str, Any]] = []
        _write_agent_input(context, self.settings, input_payload)

        errors = check_intelligent_planning_readiness(self.settings)
        if errors and self._agent is None and self._chat_model is None:
            message = "; ".join(issue.message for issue in errors if issue.level == "error")
            _write_agent_error(context, self.settings, attempts, message)
            raise IntelligenceAgentError(message)

        agent_input = input_payload
        max_attempts = self.settings.max_repair_attempts + 1
        for attempt_number in range(max_attempts):
            response = self._invoke(agent_input, context)
            payload = _agent_response_text(response)
            attempt = {
                "attempt": attempt_number,
                "kind": "initial" if attempt_number == 0 else "repair",
                "response_text": payload,
            }
            attempts.append(attempt)
            try:
                result = self._result_from_payload(payload)
            except (TypeError, ValueError, json.JSONDecodeError) as exc:
                attempt["status"] = "invalid_json"
                attempt["error"] = str(exc)
                if attempt_number + 1 < max_attempts:
                    agent_input = _repair_agent_input(
                        context,
                        payload=payload,
                        errors=[f"invalid JSON: {exc}"],
                    )
                    continue
                message = "LLM planner returned invalid JSON for the production intelligence schema"
                _write_agent_error(context, self.settings, attempts, message)
                raise IntelligenceAgentError(message) from exc

            issues = validate_intelligence_result(context, result)
            validation_errors = [issue for issue in issues if issue.level == "error"]
            if validation_errors:
                attempt["status"] = "invalid_schema"
                attempt["issues"] = [_issue_dict(issue) for issue in validation_errors]
                if attempt_number + 1 < max_attempts:
                    agent_input = _repair_agent_input(
                        context,
                        payload=payload,
                        errors=[issue.message for issue in validation_errors],
                    )
                    continue
                message = "; ".join(issue.message for issue in validation_errors)
                _write_agent_error(context, self.settings, attempts, message)
                raise IntelligenceAgentError(message)

            attempt["status"] = "ok"
            _write_agent_raw(context, self.settings, attempts)
            return result

        message = "intelligent planning exhausted repair attempts"
        _write_agent_error(context, self.settings, attempts, message)
        raise IntelligenceAgentError(message)

    def _result_from_payload(self, payload: str) -> IntelligenceResult:
        data = _json_object(payload)
        result = intelligence_result_from_dict(data)
        metadata = result.metadata
        if metadata.provider or metadata.model:
            return result
        enriched = dict(data)
        enriched["metadata"] = {
            **(enriched.get("metadata") if isinstance(enriched.get("metadata"), dict) else {}),
            "provider": self.settings.provider,
            "model": self.settings.model,
        }
        return intelligence_result_from_dict(enriched)

    def _invoke(self, agent_input: dict[str, Any], context: PlanningContext) -> Any:
        if self._agent is not None:
            return self._agent.invoke(agent_input)
        agent = build_planning_agent(self._model(), context)
        return agent.invoke(agent_input)

    def _model(self):
        if self._chat_model is not None:
            return self._chat_model
        return build_chat_model(self.settings)


def build_chat_model(settings: PlanningSettings):
    errors = check_intelligent_planning_readiness(settings)
    fatal = [issue for issue in errors if issue.level == "error"]
    if fatal:
        raise IntelligenceAgentError("; ".join(issue.message for issue in fatal))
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
    raise IntelligenceAgentError(f"unsupported planning provider: {settings.provider}")


def check_intelligent_planning_readiness(
    settings: PlanningSettings,
) -> list[IntelligenceReadinessIssue]:
    issues: list[IntelligenceReadinessIssue] = []
    if not os.environ.get(settings.api_key_env):
        issues.append(
            IntelligenceReadinessIssue(
                "error",
                f"missing {settings.api_key_env}; configure planning.api_key_env or set the environment variable",
            )
        )
    langchain_version = _package_version("langchain")
    if langchain_version is None:
        issues.append(IntelligenceReadinessIssue("error", "langchain>=1.0 is required"))
    elif not _version_at_least(langchain_version, 1, 0):
        issues.append(
            IntelligenceReadinessIssue(
                "error",
                f"langchain>=1.0 is required; installed langchain=={langchain_version}",
            )
        )
    try:
        from langchain.agents import create_agent  # noqa: F401
    except ImportError:
        issues.append(
            IntelligenceReadinessIssue(
                "error",
                "LangChain create_agent is required for intelligent planning; install langchain>=1.0",
            )
        )
    if importlib.util.find_spec("langchain.tools") is None:
        issues.append(
            IntelligenceReadinessIssue("error", "langchain tools are required for intelligent planning")
        )
    provider_package = {
        "openai": "langchain_openai",
        "anthropic": "langchain_anthropic",
    }.get(settings.provider)
    if provider_package is None:
        issues.append(
            IntelligenceReadinessIssue("error", f"unsupported planning provider: {settings.provider}")
        )
    elif importlib.util.find_spec(provider_package) is None:
        package_name = provider_package.replace("_", "-")
        issues.append(
            IntelligenceReadinessIssue(
                "error",
                f"{package_name} is required for planning.provider={settings.provider}",
            )
        )
    return issues


def build_planning_agent(model: Any, context: PlanningContext) -> Any:
    tools = build_planning_tools(context)
    try:
        from langchain.agents import create_agent
    except ImportError as exc:
        raise IntelligenceAgentError(
            "LangChain create_agent is required for intelligent planning; install langchain>=1.0"
        ) from exc
    agent = create_agent(
        model=model,
        tools=tools,
        system_prompt=_system_prompt(),
    )
    return _AgentRuntime(agent)


class _AgentRuntime:
    def __init__(self, agent: Any):
        self.agent = agent

    def invoke(self, agent_input: dict[str, Any]) -> Any:
        return self.agent.invoke({"messages": agent_input["messages"]})


def build_planning_tools(context: PlanningContext) -> list[Any]:
    try:
        from langchain.tools import tool
    except ImportError as exc:
        raise IntelligenceAgentError("langchain tools are required for intelligent planning") from exc

    @tool
    def get_script_context() -> str:
        """Return the source script scenes that must be preserved in the plan."""
        return json.dumps(_script_payload(context), indent=2, ensure_ascii=False)

    @tool
    def get_project_defaults() -> str:
        """Return merged channel/video defaults for generation style and providers."""
        return json.dumps(
            {
                "video_dir_name": context.video_dir.name,
                "channel_config": context.project_config.channel_config,
                "video_config": context.project_config.video_config,
                "effective_config": context.project_config.effective_config,
            },
            indent=2,
            ensure_ascii=False,
        )

    @tool
    def get_output_schema() -> str:
        """Return the exact JSON schema shape expected from the production director."""
        return json.dumps(_expected_schema(), indent=2, ensure_ascii=False)

    return [get_script_context, get_project_defaults, get_output_schema]


def build_planning_messages(context: PlanningContext) -> list[tuple[str, str]]:
    return [
        ("system", _system_prompt()),
        ("human", json.dumps(_planning_payload(context), indent=2, ensure_ascii=False)),
    ]


def _system_prompt() -> str:
    return (
        "You are Obify's production director agent. Use your tools to inspect the source "
        "script, project defaults, and required output schema before producing the final "
        "answer. Return only valid JSON. Do not use markdown. Preserve every scene id "
        "exactly. Do not add, remove, or rename scenes. Do not include output paths. "
        "Obify owns paths and manifest structure. "
        "Extract recurring characters into top-level characters with stable lowercase-kebab-case ids. "
        "For each scene, provide voiceover.text, still.prompt, motion.prompt when motion is "
        "useful, characters, and optional music.prompt, sfx.prompt, duration, notes, and continuity. "
        "Use cinematic, specific prompts suitable for high-quality generated video."
    )


def _planning_payload(context: PlanningContext) -> dict[str, Any]:
    return {
        "task": "Use the available tools, then return the production intelligence JSON only.",
        "expected_schema": _expected_schema(),
        "project": {
            "video_dir_name": context.video_dir.name,
            "channel_config": context.project_config.channel_config,
            "video_config": context.project_config.video_config,
            "effective_config": context.project_config.effective_config,
        },
        "script": _script_payload(context),
    }


def _expected_schema() -> dict[str, Any]:
    return {
        "title": "string",
        "slug": "string",
        "production_style": "string",
        "characters": [
            {
                "id": "stable lowercase-kebab-case character id",
                "name": "display name",
                "role": "story role",
                "description": "concise identity description",
                "visual_traits": {"face": "text", "hair": "text", "wardrobe": "text"},
                "reference_prompt": "prompt for generating the character reference image",
                "lock_strength": "low|medium|high",
            }
        ],
        "scenes": [
            {
                "id": "existing scene id",
                "title": "scene title",
                "duration": "duration hint such as 25s",
                "characters": ["top-level character ids present in the scene"],
                "voiceover": {"text": "narration text"},
                "still": {"prompt": "image generation prompt"},
                "motion": {"prompt": "image-to-video motion prompt"},
                "music": {"prompt": "music generation prompt"},
                "sfx": {"prompt": "sound effect prompt"},
                "notes": "production notes",
                "continuity": "cross-scene continuity notes",
            }
        ],
    }


def _script_payload(context: PlanningContext) -> dict[str, Any]:
    script = context.script
    return {
        "title": script.title,
        "frontmatter": script.frontmatter,
        "scenes": [
            {
                "id": scene.id,
                "title": scene.title,
                "heading": scene.heading,
                "voiceover": scene.voiceover,
                "visual": scene.visual,
                "motion": scene.motion,
                "music": scene.music,
                "sfx": scene.sfx,
                "characters": list(scene.characters),
                "duration": scene.duration,
                "notes": scene.notes,
                "metadata": scene.metadata,
            }
            for scene in script.scenes
        ],
    }


def _agent_input(context: PlanningContext) -> dict[str, Any]:
    content = json.dumps(_planning_payload(context), indent=2, ensure_ascii=False)
    return {
        "messages": [{"role": "user", "content": content}],
        "input": content,
    }


def _repair_agent_input(
    context: PlanningContext,
    *,
    payload: str,
    errors: list[str],
) -> dict[str, Any]:
    content = json.dumps(
        {
            "task": "Repair the previous production intelligence response. Return valid JSON only.",
            "errors": errors,
            "expected_schema": _expected_schema(),
            "script": _script_payload(context),
            "previous_response": payload,
            "rules": [
                "Preserve every source scene id exactly.",
                "Do not add, remove, or rename scenes.",
                "Do not include output paths.",
                "Return only the corrected production intelligence JSON object.",
            ],
        },
        indent=2,
        ensure_ascii=False,
    )
    return {
        "messages": [{"role": "user", "content": content}],
        "input": content,
    }


def _agent_response_text(response: Any) -> str:
    if isinstance(response, dict):
        structured = response.get("structured_response")
        if structured is not None:
            if hasattr(structured, "model_dump_json"):
                return structured.model_dump_json()
            if hasattr(structured, "json"):
                return structured.json()
            if isinstance(structured, dict):
                return json.dumps(structured, ensure_ascii=False)
        if isinstance(response.get("output"), str):
            return response["output"]
        messages = response.get("messages")
        if isinstance(messages, list) and messages:
            return _message_content(messages[-1])
    return _message_content(response)


def _message_content(response: Any) -> str:
    content = getattr(response, "content", response)
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and isinstance(item.get("text"), str):
                parts.append(item["text"])
        return "\n".join(parts)
    return str(content)


def _json_object(payload: str) -> dict[str, Any]:
    text = payload.strip()
    if text.startswith("```"):
        text = text.removeprefix("```json").removeprefix("```").strip()
        text = text.removesuffix("```").strip()
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("LLM planner JSON must be an object")
    return data


def _planning_cache_dir(context: PlanningContext):
    return context.video_dir / "cache" / "planning"


def _write_agent_input(
    context: PlanningContext,
    settings: PlanningSettings,
    agent_input: dict[str, Any],
) -> None:
    _write_diagnostic(
        context,
        "intelligence.input.json",
        {
            "settings": _safe_settings(settings),
            "input": agent_input,
        },
    )


def _write_agent_raw(
    context: PlanningContext,
    settings: PlanningSettings,
    attempts: list[dict[str, Any]],
) -> None:
    _write_diagnostic(
        context,
        "intelligence.raw.json",
        {
            "settings": _safe_settings(settings),
            "attempts": attempts,
        },
    )


def _write_agent_error(
    context: PlanningContext,
    settings: PlanningSettings,
    attempts: list[dict[str, Any]],
    message: str,
) -> None:
    _write_diagnostic(
        context,
        "intelligence.error.json",
        {
            "settings": _safe_settings(settings),
            "error": message,
            "attempts": attempts,
        },
    )


def _write_diagnostic(context: PlanningContext, filename: str, payload: dict[str, Any]) -> None:
    cache_dir = _planning_cache_dir(context)
    cache_dir.mkdir(parents=True, exist_ok=True)
    path = cache_dir / filename
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")


def _safe_settings(settings: PlanningSettings) -> dict[str, Any]:
    return {
        "planner": settings.planner,
        "fallback": settings.fallback,
        "provider": settings.provider,
        "model": settings.model,
        "api_key_env": settings.api_key_env,
        "temperature": settings.temperature,
        "max_tokens": settings.max_tokens,
        "max_repair_attempts": settings.max_repair_attempts,
    }


def _issue_dict(issue: IntelligenceIssue) -> dict[str, Any]:
    return {
        "level": issue.level,
        "message": issue.message,
        "scene_id": issue.scene_id,
    }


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
