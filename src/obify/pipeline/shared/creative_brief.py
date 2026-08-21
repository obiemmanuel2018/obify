from __future__ import annotations

import hashlib
from collections.abc import Mapping
from dataclasses import asdict
from typing import Any

from obify.agents import (
    MODEL_BACKED_AGENT_ROLES,
    AgentCreativeBrief,
    AgentRole,
    build_agent_creative_brief,
    creative_brief_from_mapping,
)
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.contracts.state import PipelineState
from obify.pipeline.stages.plan.strategy.handoff import episode_strategy_from_state, episode_strategy_payload


CREATIVE_BRIEF_ARTIFACT = "agent_creative_brief"
CREATIVE_BRIEF_PLAN = "agent-creative-brief"
CREATIVE_BRIEF_KEYS = (
    "viewer_promise",
    "click_trigger",
    "title_angle",
    "thumbnail_angle",
    "visual_click_object",
    "retention_promise",
    "opening_contract",
    "payoff",
)


def production_creative_brief(brief: Any) -> dict[str, str]:
    if brief is None or not isinstance(getattr(brief, "metadata", None), dict):
        return {}
    value = brief.metadata.get("creative_brief")
    if not isinstance(value, dict):
        return {}
    return {
        key: cleaned
        for key, raw in value.items()
        if key in CREATIVE_BRIEF_KEYS
        for cleaned in (_clean_text(raw),)
        if cleaned
    }


def promise_alignment_payload(brief: Any) -> dict[str, str]:
    creative = production_creative_brief(brief)
    if not creative:
        return {}
    return {key: creative.get(key, "") for key in CREATIVE_BRIEF_KEYS}


def promise_alignment_metadata(brief: Any) -> dict[str, Any]:
    payload = promise_alignment_payload(brief)
    return {"promise_alignment": payload} if payload else {}


def build_pipeline_creative_briefs(
    context: PipelineContext,
    state: PipelineState,
) -> dict[AgentRole, AgentCreativeBrief]:
    """Resolve one role-sized brief for every model-backed Obify agent."""

    projection = _mapping(state.artifacts.get("channel_memory_projection"))
    channel = _mapping(projection.get("channel"))
    if not channel and projection:
        channel = {
            "channel_id": projection.get("channel_id"),
            "promise": projection.get("channel_promise"),
        }
    channel = {key: value for key, value in channel.items() if value not in (None, "")}
    channel = {**_fallback_channel(context), **channel}
    lessons = {
        key: projection[key]
        for key in (
            "packaging_patterns",
            "retention_lessons",
            "audience_questions",
            "learned_lessons",
        )
        if projection.get(key) not in (None, "", (), [], {})
    }
    episode, episode_provenance = _episode_direction(context)
    strategy = episode_strategy_payload(episode_strategy_from_state(state))
    channel_overrides, episode_overrides = _role_override_sources(context.settings)
    provenance = {
        "authority_order": (
            "fixed_boundaries",
            "selected_episode_strategy",
            "episode_input_and_override",
            "channel_strategy_and_override",
            "bundled_role_defaults",
        ),
        "channel_memory": _mapping(projection.get("provenance")),
        "selected_opportunity_id": strategy.get("opportunity_id"),
        **episode_provenance,
    }
    return {
        role: build_agent_creative_brief(
            role=role,
            channel=channel,
            episode=episode,
            strategy=strategy,
            lessons=lessons,
            episode_role_direction=_text(episode_overrides.get(role)),
            channel_role_direction=_text(channel_overrides.get(role)),
            provenance=provenance,
        )
        for role in sorted(MODEL_BACKED_AGENT_ROLES)
    }


def creative_brief_artifact_payload(
    briefs: Mapping[AgentRole, AgentCreativeBrief],
) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "roles": {role: asdict(brief) for role, brief in sorted(briefs.items())},
    }


def creative_brief_for_role(
    context: PipelineContext,
    state: PipelineState,
    role: AgentRole,
) -> AgentCreativeBrief:
    artifact = _mapping(state.artifacts.get(CREATIVE_BRIEF_ARTIFACT))
    roles = _mapping(artifact.get("roles"))
    stored = roles.get(role)
    if isinstance(stored, Mapping):
        return creative_brief_from_mapping(stored)
    return build_pipeline_creative_briefs(context, state)[role]


def _episode_direction(context: PipelineContext) -> tuple[dict[str, Any], dict[str, Any]]:
    settings = context.settings
    prompt = _text(settings.get("prompt") or settings.get("source_prompt")) or ""
    episode = {
        key: settings[key]
        for key in (
            "title",
            "audience",
            "tone",
            "language",
            "target_duration_sec",
            "visual_identity",
            "source_constraints",
        )
        if settings.get(key) not in (None, "", (), [], {})
    }
    if prompt:
        if len(prompt) <= 1_200:
            episode["input_direction"] = prompt
        else:
            episode["input_reference"] = "Use the full episode input in context.settings.prompt."
    digest = hashlib.sha256(prompt.encode("utf-8")).hexdigest() if prompt else None
    return episode, {
        "episode_input": {
            "source": str(settings.get("source_file") or "input.md/settings.prompt"),
            "sha256": digest,
            "character_count": len(prompt),
            "included_in_brief": bool(prompt) and len(prompt) <= 1_200,
        }
    }


def _fallback_channel(context: PipelineContext) -> dict[str, Any]:
    settings = context.settings
    return {
        key: value
        for key, value in {
            "channel_id": settings.get("channel_id")
            or getattr(context.project, "channel_id", None),
            "promise": settings.get("channel_promise"),
            "target_audience": settings.get("audience"),
            "voice_principles": (settings.get("tone"),) if settings.get("tone") else (),
            "visual_principles": settings.get("visual_identity"),
            "exclusions": settings.get("source_constraints"),
        }.items()
        if value not in (None, "", (), [], {})
    }


def _role_override_sources(
    settings: Mapping[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    sources = _mapping(settings.get("_creative_prompt_sources"))
    channel = _mapping(sources.get("channel_role_overrides"))
    episode = _mapping(sources.get("episode_role_overrides"))
    if channel or episode:
        return channel, episode
    agents = _mapping(settings.get("agents"))
    return {}, _mapping(agents.get("prompt_overrides"))


def _mapping(value: Any) -> dict[str, Any]:
    return dict(value) if isinstance(value, Mapping) else {}


def _text(value: Any) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _clean_text(value: Any) -> str:
    return " ".join(str(value or "").split()).strip()
