from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Protocol

from obify.core.models import KEN_BURNS_VARIANTS
from obify.core.settings import PlanningSettings
from obify.core.models import (
    CameraAnchor,
    CameraIntensity,
    CameraMove,
    EditCutStyle,
    EditEmphasis,
    GradeContrast,
    GradeGrain,
    GradeSaturation,
    GradeTemperature,
    GradeVignette,
    MotionFit,
    ShotType,
    StillFit,
    TransitionIn,
)

from obify.planning.development.pipeline.context import DevelopmentChainContext, StageResult
from obify.planning.development.validation.parser import agent_response_text, extract_json_object_text
from typing import get_args

SUPPORTED_TRANSITIONS = tuple(get_args(TransitionIn))
SUPPORTED_STILL_FITS = tuple(get_args(StillFit))
SUPPORTED_MOTION_FITS = tuple(get_args(MotionFit))
SUPPORTED_SHOT_TYPES = tuple(get_args(ShotType))
SUPPORTED_EDIT_EMPHASIS = tuple(get_args(EditEmphasis))
SUPPORTED_EDIT_CUT_STYLES = tuple(get_args(EditCutStyle))
SUPPORTED_CAMERA_MOVES = tuple(get_args(CameraMove))
SUPPORTED_CAMERA_INTENSITIES = tuple(get_args(CameraIntensity))
SUPPORTED_CAMERA_ANCHORS = tuple(get_args(CameraAnchor))
SUPPORTED_GRADE_TEMPERATURES = tuple(get_args(GradeTemperature))
SUPPORTED_GRADE_CONTRASTS = tuple(get_args(GradeContrast))
SUPPORTED_GRADE_SATURATIONS = tuple(get_args(GradeSaturation))
SUPPORTED_GRADE_VIGNETTES = tuple(get_args(GradeVignette))
SUPPORTED_GRADE_GRAINS = tuple(get_args(GradeGrain))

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
    max_tokens = settings.max_tokens_for_stage(spec.role)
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
        "channel": {
            "name": context.request.channel_name,
            "opening": context.request.channel_opening,
        },
        "settings": {
            "provider": settings.provider,
            "model": settings.model,
            "max_tokens": max_tokens,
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
            "Keep the summary to at most two short sentences.",
            "Do not repeat the full source story or locked artifacts.",
            "Do not include explanatory prose outside the requested JSON fields.",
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


def validate_role_response_size(
    role: str,
    artifact: StageResult,
    settings: PlanningSettings,
) -> None:
    max_tokens = settings.max_tokens_for_stage(role)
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


def _production_constraints(settings: PlanningSettings, role: str) -> dict[str, Any]:
    budgets = settings.development.budgets
    motion_budget = budgets.motion_scenes
    still_clip_budget = budgets.still_clips_per_scene
    constraints: dict[str, Any] = {
        "budgets": {
            "motion_scenes": {
                "mode": motion_budget.mode,
                "count": motion_budget.count,
                "strategy": motion_budget.strategy,
            },
            "still_clips_per_scene": {
                "mode": still_clip_budget.mode,
                "count": still_clip_budget.count,
                "strategy": still_clip_budget.strategy,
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
        },
        "output_budget": {
            "max_tokens": settings.max_tokens_for_stage(role),
            "summary_max_sentences": 2,
            "max_serialized_json_chars": (
                max(1200, settings.max_tokens_for_stage(role) * 6)
                if settings.max_tokens_for_stage(role) is not None
                else None
            ),
            "rules": [
                "Prefer compact production-ready fields over long prose.",
                "Keep prompts and notes concise enough to be used directly by downstream tools.",
                "Reference locked artifacts by ids or short phrases instead of repeating them.",
            ],
        },
    }
    if role == "visual_director":
        max_motion_clips = motion_budget.count if motion_budget.mode in {"max", "exact"} else None
        constraints["visuals"] = {
            "allowed_clip_types": ["still"] if motion_budget.mode == "max" and motion_budget.count <= 0 else ["still", "motion"],
            "max_motion_clips": max_motion_clips,
            "max_visual_clips_per_scene": still_clip_budget.count,
            "motion_selection_strategy": motion_budget.strategy,
            "still_clip_density_strategy": still_clip_budget.strategy,
            "supported_transitions": list(SUPPORTED_TRANSITIONS),
            "supported_ken_burns": list(KEN_BURNS_VARIANTS),
            "supported_still_fits": list(SUPPORTED_STILL_FITS),
            "supported_motion_fits": list(SUPPORTED_MOTION_FITS),
            "directorial_metadata": {
                "shot_type": list(SUPPORTED_SHOT_TYPES),
                "edit": {
                    "emphasis": list(SUPPORTED_EDIT_EMPHASIS),
                    "cut_style": list(SUPPORTED_EDIT_CUT_STYLES),
                    "hold_after_sec": "number >= 0",
                    "silence_after_sec": "number >= 0",
                },
                "camera": {
                    "move": list(SUPPORTED_CAMERA_MOVES),
                    "intensity": list(SUPPORTED_CAMERA_INTENSITIES),
                    "anchor": list(SUPPORTED_CAMERA_ANCHORS),
                    "settle_last_sec": "number >= 0",
                },
                "grade": {
                    "temperature": list(SUPPORTED_GRADE_TEMPERATURES),
                    "contrast": list(SUPPORTED_GRADE_CONTRASTS),
                    "saturation": list(SUPPORTED_GRADE_SATURATIONS),
                    "vignette": list(SUPPORTED_GRADE_VIGNETTES),
                    "grain": list(SUPPORTED_GRADE_GRAINS),
                },
            },
            "rules": [
                "Use type='still' for ordinary generated images.",
                "Use type='motion' only when the motion budget allows it.",
                "When motion is not allowed, express camera movement through ken_burns on still clips.",
                "Do not exceed max_visual_clips_per_scene.",
                "Choose directorial metadata only from directorial_metadata.",
            ],
        }
    if role == "presentation_director":
        from obify.planning.development.agents.presentation_director.run import (
            presentation_constraints,
        )

        constraints["presentation"] = presentation_constraints(settings)
    if role == "scene_writer":
        constraints["opening"] = {
            "rules": [
                "The first scene must be a concise hook that creates immediate curiosity or stakes before any channel announcement.",
                "If channel.opening.channel_announcement.enabled is true, return data.channel_announcement.voiceover as one natural sentence after the hook.",
                "The channel announcement voiceover must mention the channel name and frame what this episode is about.",
                "Do not add a channel announcement scene to data.scenes; Obify inserts it with the configured intent image.",
            ],
            "expected_channel_announcement": {
                "voiceover": "string or null",
            },
        }
    if role == "sound_music_designer":
        constraints["audio"] = {
            "cue_layers": {
                "ambience": "Continuous location beds keyed by scene ids",
                "sfx": "Discrete motivated actions keyed by visual clip ids",
                "music_arcs": "Score or music beds keyed by scene ids",
            },
            "supported_mix_roles": [
                "score",
                "music",
                "ambience",
                "ambient",
                "foley",
                "foreground",
                "transition",
                "hit",
            ],
            "rules": [
                "Put continuous room tone, wind, crowd beds, night tone, water beds, or location texture in ambience.",
                "Put one-shot actions, handling, impacts, doors, footsteps, or object sounds in sfx.",
                "Ambience cues must use scene IDs through start_scene_id/end_scene_id, not clip ids.",
                "SFX must use start_clip_id/end_clip_id, not bare scene ids.",
                "Use starts_before_scene_sec and ends_after_scene_sec for J-cut/L-cut ambience when motivated.",
            ],
        }
    return constraints
