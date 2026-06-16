from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

from obify.core.settings import PlanningSettings
from obify.core.story_sections import planning_story_context
from obify.editorial.contracts import role_editorial_policy, role_research_context
from obify.media.resolution import media_context_for_role
from obify.templates.direction import load_template_direction_context

from obify.planning.development.diagnostics import append_stage_telemetry
from obify.planning.development.pipeline.artifacts import default_artifact_dir
from obify.planning.development.pipeline.context import DevelopmentChainContext, StageResult
from obify.planning.development.validation.parser import agent_response_text, extract_json_object_text

class RoleAgentError(RuntimeError):
    pass


class RoleAgentProvider(Protocol):
    def invoke_stage(self, agent_input: dict[str, Any], context: DevelopmentChainContext) -> Any:
        ...


_ARTIFACT_DEPENDENCIES = {
    "producer": (),
    "story_editor": ("producer",),
    "scene_writer": ("story_editor",),
    "visual_director": ("scene_writer",),
    "sound_music_designer": ("story_editor", "scene_writer", "visual_director"),
}

_SOURCE_TEXT_ROLES = {"producer", "story_editor", "publisher"}


@dataclass(frozen=True)
class RoleSpec:
    role: str
    title: str
    instructions: str
    contextual_instructions_factory: (
        Callable[[PlanningSettings, DevelopmentChainContext], str] | None
    ) = None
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
    started_at = time.monotonic()
    telemetry = _stage_telemetry(spec.role, settings, provider, agent_input)
    try:
        response = provider.invoke_stage(agent_input, context)
    except Exception as exc:
        _write_stage_telemetry(
            context,
            telemetry,
            started_at,
            status="error",
            failure_phase="provider_invoke",
            error=exc,
        )
        raise
    telemetry.update(_response_telemetry(response))
    try:
        artifact = parse_role_response(spec.role, response)
    except Exception as exc:
        _write_stage_telemetry(
            context,
            telemetry,
            started_at,
            status="error",
            failure_phase="response_parse",
            error=exc,
        )
        raise
    telemetry.update(_artifact_telemetry(artifact))
    try:
        validate_role_response_size(spec.role, artifact, settings)
    except Exception as exc:
        _write_stage_telemetry(
            context,
            telemetry,
            started_at,
            status="error",
            failure_phase="response_size_validation",
            error=exc,
        )
        raise
    if not artifact.data:
        if allow_fallback:
            _write_stage_telemetry(
                context,
                telemetry,
                started_at,
                status="fallback",
                failure_phase="empty_data",
            )
            return fallback(context, settings)
        _write_stage_telemetry(
            context,
            telemetry,
            started_at,
            status="error",
            failure_phase="empty_data",
        )
        raise RoleAgentError(f"{spec.role} agent returned empty data")
    _write_stage_telemetry(context, telemetry, started_at, status="ok")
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
            "expected_response": {
                "stage": spec.role,
                "summary": "string",
                "data": _compact_schema(spec.expected_data),
            },
        },
        "story": _story_context(spec.role, context),
        "content": _content_context(spec.role, context),
        "editorial_policy": role_editorial_policy(spec.role, context.request),
        "channel": _without_empty(
            {
                "name": context.request.channel_name,
                "opening": context.request.channel_opening,
            }
        ),
        "production_constraints": _production_constraints(settings, spec, context),
        "locked_artifacts": _locked_artifacts_for_role(spec.role, context),
        "response_rules": [
            "Return only valid JSON.",
            "Return an object with stage, summary, and data keys.",
            f"The stage field must be {spec.role!r}.",
            "Keep the summary to at most two short sentences.",
            "Do not repeat the full source material or locked artifacts.",
            "Do not include explanatory prose outside the requested JSON fields.",
        ],
    }
    research_context = role_research_context(spec.role, context.request)
    if research_context is not None:
        payload["research_dossier"] = research_context
    media_context = media_context_for_role(spec.role, context.artifacts)
    if media_context is not None:
        payload["media_context"] = media_context
    template_direction = _template_direction_context(context)
    if template_direction is not None and spec.role in {
        "scene_writer",
        "visual_director",
        "sound_music_designer",
        "publisher",
    }:
        payload["template_direction"] = template_direction
    instructions = (
        spec.contextual_instructions_factory(settings, context)
        if spec.contextual_instructions_factory is not None
        else spec.instructions
    )
    system = (
        f"You are Obify's {spec.title}. {instructions} "
        "Use locked artifacts as the source of truth. Return only the requested JSON object."
    )
    serialized_payload = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    return {
        "stage": spec.role,
        "system": system,
        "input": serialized_payload,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": serialized_payload},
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
    return {
        key: value
        for key, value in data.items()
        if not key.startswith("_") and key != "cache_version"
    }


def _stage_telemetry(
    role: str,
    settings: PlanningSettings,
    provider: RoleAgentProvider,
    agent_input: dict[str, Any],
) -> dict[str, Any]:
    prompt = str(agent_input.get("input") or "")
    system = str(agent_input.get("system") or "")
    input_chars = len(prompt) + len(system)
    return {
        "stage": role,
        "provider": settings.provider_for_stage(role),
        "model": settings.model_for_stage(role),
        "provider_adapter": type(provider).__name__,
        "input_chars": input_chars,
        "estimated_input_tokens": _estimated_tokens(input_chars),
        "configured_max_output_tokens": settings.max_tokens,
    }


def _response_telemetry(response: Any) -> dict[str, Any]:
    text = agent_response_text(response)
    output_chars = len(text)
    telemetry = {
        "raw_output_chars": output_chars,
        "estimated_raw_output_tokens": _estimated_tokens(output_chars),
    }
    if isinstance(response, dict) and isinstance(response.get("_telemetry"), dict):
        telemetry["provider_telemetry"] = response["_telemetry"]
    return telemetry


def _artifact_telemetry(artifact: StageResult) -> dict[str, Any]:
    serialized = json.dumps(
        {"stage": artifact.stage, "summary": artifact.summary, "data": artifact.data},
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return {
        "parsed_output_chars": len(serialized),
        "estimated_parsed_output_tokens": _estimated_tokens(len(serialized)),
    }


def _write_stage_telemetry(
    context: DevelopmentChainContext,
    telemetry: dict[str, Any],
    started_at: float,
    *,
    status: str,
    failure_phase: str | None = None,
    error: Exception | None = None,
) -> None:
    payload = {
        **telemetry,
        "status": status,
        "duration_ms": round((time.monotonic() - started_at) * 1000, 3),
    }
    if failure_phase is not None:
        payload["failure_phase"] = failure_phase
    if error is not None:
        payload["error_type"] = type(error).__name__
        payload["error"] = str(error)
    append_stage_telemetry(default_artifact_dir(context.request.path), payload)


def _estimated_tokens(chars: int) -> int:
    return max(1, (chars + 3) // 4)


def _story_context(role: str, context: DevelopmentChainContext) -> dict[str, Any]:
    sectioned = planning_story_context(context.request.body, role)
    story = {
        "path": str(context.request.path),
        "title": context.request.title,
        "target_duration": context.request.target_duration,
        "tone": context.request.tone,
        "visual_style": context.request.visual_style,
        "audience": context.request.audience,
        "constraints": list(context.request.constraints),
        "sections": sectioned,
    }
    production_notes = getattr(context.request, "production_notes", None)
    if isinstance(production_notes, str) and production_notes.strip():
        story["production_notes"] = production_notes.strip()
    if role in _SOURCE_TEXT_ROLES:
        story["frontmatter"] = context.request.frontmatter
        story["body"] = sectioned.get("body") or context.request.body
    return _without_empty(story)


def _content_context(role: str, context: DevelopmentChainContext) -> dict[str, Any]:
    content = {
        "mode": context.request.content_mode,
        "format_profile": context.request.format_profile,
        "topic": context.request.topic,
        "reporting_cutoff": context.request.reporting_cutoff,
        "metadata": context.request.metadata,
    }
    if role in _SOURCE_TEXT_ROLES:
        content["source_material"] = context.request.source_material
        research_brief = getattr(context.request, "research_brief", None)
        if isinstance(research_brief, str) and research_brief.strip():
            content["research_brief"] = research_brief.strip()
    return _without_empty(content)


def _template_direction_context(context: DevelopmentChainContext) -> dict[str, Any] | None:
    video_dir = context.request.path.parent
    direction = load_template_direction_context(video_dir)
    if direction is None:
        return None
    return _without_empty(
        {
            "template_brief": direction.get("template_brief"),
            "scene_slot_plan": direction.get("scene_slot_plan"),
            "visual_style_briefs": direction.get("visual_style_briefs"),
            "typography_plan": direction.get("typography_plan"),
            "motion_plan": direction.get("motion_plan"),
        }
    )


def _compact_schema(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _compact_schema(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_compact_schema(item) for item in value]
    if not isinstance(value, str):
        return value
    lowered = value.lower()
    if "|" in value and len(value) <= 140:
        return value.split(";", 1)[0]
    if "null" in lowered:
        return "value|null"
    for hint in ("boolean", "integer", "number", "object", "timestamp", "string"):
        if hint in lowered:
            return hint
    return "value"


def _without_empty(value: dict[str, Any]) -> dict[str, Any]:
    return {
        key: item
        for key, item in value.items()
        if item is not None and item != "" and item != [] and item != {}
    }


def _locked_artifacts_for_role(
    role: str,
    context: DevelopmentChainContext,
) -> list[dict[str, Any]]:
    dependencies = _ARTIFACT_DEPENDENCIES.get(role, ())
    artifacts_by_stage = {artifact.stage: artifact for artifact in context.artifacts}
    return [
        {
            "stage": stage,
            "summary": artifacts_by_stage[stage].summary,
            "data": _project_artifact_data(
                role,
                stage,
                artifacts_by_stage[stage].data,
                request=context.request,
            ),
        }
        for stage in dependencies
        if stage in artifacts_by_stage
    ]


def _project_artifact_data(
    role: str,
    stage: str,
    data: dict[str, Any],
    *,
    request=None,
) -> dict[str, Any]:
    public_data = _public_data(data)
    if role == "scene_writer" and stage == "story_editor":
        selected = _selected_data(
            public_data,
            "core_promise",
            "narrative_beats",
            "story_contract",
            "truth_review",
            "scene_writing_guidance",
            "editorial_contract",
        )
        return _filter_story_editor_research_ids(selected, request)
    if role == "sound_music_designer" and stage == "story_editor":
        return _selected_data(public_data, "narrative_beats", "emotional_arc")
    if role == "sound_music_designer" and stage == "scene_writer":
        return _selected_data(public_data, "scenes")
    if role == "sound_music_designer" and stage == "visual_director":
        return {"visuals": _sound_visual_context(public_data.get("visuals"))}
    return public_data


def _selected_data(data: dict[str, Any], *keys: str) -> dict[str, Any]:
    return {key: data[key] for key in keys if key in data}


def _filter_story_editor_research_ids(data: dict[str, Any], request) -> dict[str, Any]:
    dossier = getattr(request, "research_dossier", None)
    if not isinstance(dossier, dict):
        return data
    valid_claim_ids = _dossier_ids(dossier.get("claims"))
    valid_source_ids = _dossier_ids(dossier.get("sources"))
    valid_quote_ids = _dossier_ids(dossier.get("quotes"))
    if not valid_claim_ids and not valid_source_ids and not valid_quote_ids:
        return data
    return _filter_research_id_fields(
        data,
        valid_claim_ids=valid_claim_ids,
        valid_source_ids=valid_source_ids,
        valid_quote_ids=valid_quote_ids,
    )


def _dossier_ids(value: Any) -> set[str]:
    if not isinstance(value, list):
        return set()
    return {
        item["id"]
        for item in value
        if isinstance(item, dict) and isinstance(item.get("id"), str) and item["id"].strip()
    }


def _filter_research_id_fields(
    value: Any,
    *,
    valid_claim_ids: set[str],
    valid_source_ids: set[str],
    valid_quote_ids: set[str],
) -> Any:
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            if key.endswith("claim_ids") and isinstance(item, list):
                result[key] = _filter_id_list(item, valid_claim_ids)
            elif key.endswith("source_ids") and isinstance(item, list):
                result[key] = _filter_id_list(item, valid_source_ids)
            elif key.endswith("quote_ids") and isinstance(item, list):
                result[key] = _filter_id_list(item, valid_quote_ids)
            else:
                result[key] = _filter_research_id_fields(
                    item,
                    valid_claim_ids=valid_claim_ids,
                    valid_source_ids=valid_source_ids,
                    valid_quote_ids=valid_quote_ids,
                )
        return result
    if isinstance(value, list):
        return [
            _filter_research_id_fields(
                item,
                valid_claim_ids=valid_claim_ids,
                valid_source_ids=valid_source_ids,
                valid_quote_ids=valid_quote_ids,
            )
            for item in value
        ]
    return value


def _filter_id_list(values: list[Any], valid_ids: set[str]) -> list[str]:
    return [
        item
        for item in values
        if isinstance(item, str) and item in valid_ids
    ]


def _sound_visual_context(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    visuals = []
    for visual in value:
        if not isinstance(visual, dict):
            continue
        clips = []
        for clip in visual.get("clips", []):
            if not isinstance(clip, dict):
                continue
            clips.append(
                _selected_data(
                    clip,
                    "id",
                    "clip_id",
                    "type",
                    "anchor_text",
                    "visual_intent",
                )
            )
        visuals.append({"scene_id": visual.get("scene_id"), "clips": clips})
    return visuals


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
