from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

from obify.core.settings import PlanningSettings
from obify.editorial.contracts import role_editorial_policy, role_research_context
from obify.media.resolution import media_context_for_role

from obify.planning.development.pipeline.context import DevelopmentChainContext, StageResult
from obify.planning.development.validation.parser import agent_response_text, extract_json_object_text

class RoleAgentError(RuntimeError):
    pass


class RoleAgentProvider(Protocol):
    def invoke_stage(self, agent_input: dict[str, Any], context: DevelopmentChainContext) -> Any:
        ...


@dataclass(frozen=True)
class RoleSpec:
    role: str
    title: str
    instructions: str
    expected_data: dict[str, Any] = field(default_factory=dict)
    constraints_factory: Callable[[PlanningSettings], dict[str, Any]] | None = None
    contextual_constraints_factory: (
        Callable[[PlanningSettings, DevelopmentChainContext], dict[str, Any]] | None
    ) = None


def run_role_agent(
    spec: RoleSpec,
    context: DevelopmentChainContext,
    settings: PlanningSettings,
    provider: RoleAgentProvider | None,
    fallback,
    stream_callback=None,
    allow_fallback: bool = False,
) -> StageResult:
    if provider is None:
        if allow_fallback:
            return fallback(context, settings)
        raise RoleAgentError(f"{spec.role} requires an agent provider; deterministic fallback is disabled")
    agent_input = build_role_agent_input(spec, context, settings)
    if stream_callback is not None:
        agent_input["_stream_callback"] = stream_callback
    response = provider.invoke_stage(agent_input, context)
    artifact = parse_role_response(spec.role, response)
    validate_role_response_size(spec.role, artifact, settings)
    if not artifact.data:
        if allow_fallback:
            return fallback(context, settings)
        raise RoleAgentError(f"{spec.role} agent returned empty data")
    return artifact


def build_role_agent_input(
    spec: RoleSpec,
    context: DevelopmentChainContext,
    settings: PlanningSettings,
) -> dict[str, Any]:
    payload = {
        "task": {
            "role": spec.role,
            "title": spec.title,
            "instructions": spec.instructions,
            "expected_response": {
                "stage": spec.role,
                "summary": "short production summary",
                "data": spec.expected_data,
            },
        },
        "story": {
            "path": str(context.request.path),
            "title": context.request.title,
            "frontmatter": context.request.frontmatter,
            "target_duration": context.request.target_duration,
            "tone": context.request.tone,
            "visual_style": context.request.visual_style,
            "audience": context.request.audience,
            "constraints": list(context.request.constraints),
            "body": context.request.body,
        },
        "content": {
            "mode": context.request.content_mode,
            "format_profile": context.request.format_profile,
            "topic": context.request.topic,
            "source_material": context.request.source_material,
            "reporting_cutoff": context.request.reporting_cutoff,
            "metadata": context.request.metadata,
        },
        "editorial_policy": role_editorial_policy(spec.role, context.request),
        "channel": {
            "name": context.request.channel_name,
            "opening": context.request.channel_opening,
        },
        "production_constraints": _production_constraints(settings, spec, context),
        "locked_artifacts": [
            {
                "stage": artifact.stage,
                "summary": artifact.summary,
                "data": _public_data(artifact.data),
            }
            for artifact in context.artifacts
        ],
        "response_rules": [
            "Return only valid JSON.",
            "Return an object with stage, summary, and data keys.",
            f"The stage field must be {spec.role!r}.",
            "Keep the summary to at most two short sentences.",
            "Do not repeat the full source story or locked artifacts.",
            "Do not include explanatory prose outside the requested JSON fields.",
        ],
    }
    research_context = role_research_context(spec.role, context.request)
    if research_context is not None:
        payload["research_dossier"] = research_context
    media_context = media_context_for_role(spec.role, context.artifacts)
    if media_context is not None:
        payload["media_context"] = media_context
    system = (
        f"You are Obify's {spec.title}. {spec.instructions} "
        "Use locked artifacts as the source of truth. Return only the requested JSON object."
    )
    return {
        "stage": spec.role,
        "system": system,
        "input": json.dumps(payload, indent=2, ensure_ascii=False),
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": json.dumps(payload, indent=2, ensure_ascii=False)},
        ],
    }


def parse_role_response(role: str, response: Any) -> StageResult:
    if isinstance(response, dict) and "structured_response" in response:
        structured = response["structured_response"]
        if hasattr(structured, "model_dump"):
            payload = structured.model_dump()
        else:
            payload = structured
    else:
        text = agent_response_text(response)
        try:
            payload = json.loads(extract_json_object_text(text))
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            raise RoleAgentError(f"{role} agent returned invalid JSON") from exc
    if not isinstance(payload, dict):
        raise RoleAgentError(f"{role} agent response must be a JSON object")
    response_role = payload.get("stage") or payload.get("role") or role
    if response_role != role:
        raise RoleAgentError(f"{role} agent returned stage {response_role!r}")
    summary = payload.get("summary")
    data = payload.get("data")
    if not isinstance(summary, str) or not summary.strip():
        raise RoleAgentError(f"{role} agent response missing summary")
    if not isinstance(data, dict):
        raise RoleAgentError(f"{role} agent response missing data object")
    return StageResult(stage=role, summary=summary.strip(), data=data)


def validate_role_response_size(
    role: str,
    artifact: StageResult,
    settings: PlanningSettings,
) -> None:
    max_tokens = settings.max_tokens
    if max_tokens is None:
        return
    serialized = json.dumps(
        {"stage": artifact.stage, "summary": artifact.summary, "data": artifact.data},
        ensure_ascii=False,
        separators=(",", ":"),
    )
    max_chars = max(1200, max_tokens * 6)
    if len(serialized) > max_chars:
        raise RoleAgentError(
            f"{role} agent response is too large for its output budget "
            f"({len(serialized)} chars > {max_chars} chars; max_tokens={max_tokens})"
        )
    if len(artifact.summary) > 600:
        raise RoleAgentError(f"{role} agent response summary is too long")
    max_string_chars = max(1200, max_tokens * 3)
    large_field = _first_oversized_string(artifact.data, max_string_chars)
    if large_field is not None:
        path, length = large_field
        raise RoleAgentError(
            f"{role} agent response field {path} is too large "
            f"({length} chars > {max_string_chars} chars)"
        )


def _first_oversized_string(value: Any, max_chars: int, path: str = "data") -> tuple[str, int] | None:
    if isinstance(value, str):
        return (path, len(value)) if len(value) > max_chars else None
    if isinstance(value, dict):
        for key, item in value.items():
            result = _first_oversized_string(item, max_chars, f"{path}.{key}")
            if result is not None:
                return result
    elif isinstance(value, list):
        for index, item in enumerate(value):
            result = _first_oversized_string(item, max_chars, f"{path}[{index}]")
            if result is not None:
                return result
    return None


def _public_data(data: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in data.items() if not key.startswith("_")}


def _production_constraints(
    settings: PlanningSettings,
    spec: RoleSpec,
    context: DevelopmentChainContext,
) -> dict[str, Any]:
    if spec.contextual_constraints_factory is not None:
        return spec.contextual_constraints_factory(settings, context)
    if spec.constraints_factory is None:
        return {}
    return spec.constraints_factory(settings)
