from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Protocol

from obify.core.models import KEN_BURNS_VARIANTS
from obify.core.settings import PlanningSettings
from obify.core.models import MotionFit, StillFit, TransitionIn

from obify.planning.development.pipeline.context import DevelopmentChainContext, StageResult
from obify.planning.development.validation.parser import agent_response_text, extract_json_object_text
from typing import get_args

SUPPORTED_TRANSITIONS = tuple(get_args(TransitionIn))
SUPPORTED_STILL_FITS = tuple(get_args(StillFit))
SUPPORTED_MOTION_FITS = tuple(get_args(MotionFit))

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
        "settings": {
            "provider": settings.provider,
            "model": settings.model,
        },
        "production_constraints": _production_constraints(settings, spec.role),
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
        ],
    }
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


def _public_data(data: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in data.items() if not key.startswith("_")}


def _production_constraints(settings: PlanningSettings, role: str) -> dict[str, Any]:
    budgets = settings.development.budgets
    motion_budget = budgets.motion_scenes
    constraints: dict[str, Any] = {
        "budgets": {
            "motion_scenes": {
                "mode": motion_budget.mode,
                "count": motion_budget.count,
                "strategy": motion_budget.strategy,
            },
            "music_tracks": {
                "mode": budgets.music_tracks.mode,
                "count": budgets.music_tracks.count,
                "strategy": budgets.music_tracks.strategy,
            },
            "sfx_cues": {
                "mode": budgets.sfx_cues.mode,
                "count": budgets.sfx_cues.count,
                "strategy": budgets.sfx_cues.strategy,
            },
        }
    }
    if role == "visual_director":
        max_motion_clips = motion_budget.count if motion_budget.mode in {"max", "exact"} else None
        constraints["visuals"] = {
            "allowed_clip_types": ["still"] if motion_budget.mode == "max" and motion_budget.count <= 0 else ["still", "motion"],
            "max_motion_clips": max_motion_clips,
            "max_visual_clips_per_scene": 3,
            "motion_selection_strategy": motion_budget.strategy,
            "supported_transitions": list(SUPPORTED_TRANSITIONS),
            "supported_ken_burns": list(KEN_BURNS_VARIANTS),
            "supported_still_fits": list(SUPPORTED_STILL_FITS),
            "supported_motion_fits": list(SUPPORTED_MOTION_FITS),
            "rules": [
                "Use type='still' for ordinary generated images.",
                "Use type='motion' only when the motion budget allows it.",
                "When motion is not allowed, express camera movement through ken_burns on still clips.",
                "Do not exceed max_visual_clips_per_scene.",
            ],
        }
    return constraints
