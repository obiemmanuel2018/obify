from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from obify.agents import (
    AgentContractError,
    AgentInput,
    AgentRegistry,
    AgentResult,
    agent_failure_diagnostic,
    agent_trace_metadata,
    validated_intent,
)
from obify.agents.runtime import agent_fallback_policy, agent_timeout_sec, run_agent_with_timeout
from obify.domain import EpisodePlan
from obify.pipeline.context import PipelineContext
from obify.pipeline.stage_activity import emit_stage_activity
from obify.pipeline.stage_cache import STAGE_INPUT_ATTRS, state_attrs_stage_cache_fingerprint
from obify.pipeline.state import PipelineState
from obify.pipeline.strategy_handoff import (
    apply_strategy_to_production_brief,
    apply_strategy_to_retention_plan,
    episode_strategy_from_state,
    episode_strategy_payload,
)
from obify.pipeline.stages.plan.editorial_stage import (
    _editorial_from_intent,
    _validate_story_editor_intent,
    _with_retention_metadata,
)
from obify.pipeline.stages.plan.production_brief_stage import (
    _brief_from_intent,
    _validate_producer_intent,
)
from obify.pipeline.stages.plan.retention_stage import (
    _retention_from_intent,
    _validate_retention_intent,
)
from obify.research.briefing import research_briefing
from obify.research.evidence import evidence_packet_for_role


class PlanningBundleStageError(RuntimeError):
    """Raised when the bundled plan director cannot be trusted."""


@dataclass(frozen=True)
class PlanningBundleStage:
    """Optional fast path that bundles Producer, Retention, and Story Editor into one agent call."""

    agents: AgentRegistry | None = None
    name: str = "planning_bundle"

    def cache_fingerprint(self, context: PipelineContext, state: PipelineState) -> str:
        return state_attrs_stage_cache_fingerprint(
            context,
            state,
            stage_name=self.name,
            input_attrs=STAGE_INPUT_ATTRS[self.name],
            extra={
                "episode_strategy": episode_strategy_payload(episode_strategy_from_state(state))
            },
        )

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        if (
            state.production_brief is not None
            and state.retention is not None
            and state.editorial is not None
        ):
            emit_stage_activity(
                context,
                stage=self.name,
                action="reusing bundled plan",
                subject="producer, retention, editorial",
                prefix="Plan Director",
            )
            return state
        agent = self.agents.get("plan_director") if self.agents is not None else None
        if agent is None:
            emit_stage_activity(
                context,
                stage=self.name,
                action="skipping bundled plan",
                subject="plan director not configured",
                prefix="Plan Director",
            )
            return state
        episode = state.episode or _episode_from_context(context)
        try:
            emit_stage_activity(
                context,
                stage=self.name,
                action="asking plan director",
                subject=episode.title,
                detail="producer, retention, editorial",
                prefix="Plan Director",
            )
            result = run_agent_with_timeout(
                agent,
                AgentInput(
                    role="plan_director",
                    task="Create the production brief, retention spine, and editorial beat plan for one Obify episode.",
                    context={
                        "episode": episode,
                        "episode_strategy": episode_strategy_payload(
                            episode_strategy_from_state(state)
                        ),
                        "research": research_briefing(state.research),
                        "research_packet": evidence_packet_for_role(
                            state.research,
                            "plan_director",
                            focus_text=_focus_text(context, state, episode),
                        ),
                        "settings": context.settings,
                    },
                    constraints=(
                        "return production_brief, retention, and editorial only",
                        "do not write the final script",
                        "create a strong viewer hook, reveal ladder, and concrete visual anchors",
                        "when episode_strategy is supplied, preserve its audience, promise, opening, payoff, evidence, visual proof, and packaging requirements",
                        "honor explicit research_need settings: never means none; always means at least standard",
                        "do not invent unsupported factual claims",
                    ),
                ),
                timeout_sec=agent_timeout_sec(context.settings),
            )
            intent = validated_intent(
                result,
                role="plan_director",
                required_keys=("production_brief", "retention", "editorial"),
            )
            updated = _state_from_plan_director_intent(
                context, state.with_episode(episode), intent, result
            )
            emit_stage_activity(
                context,
                stage=self.name,
                action="accepted bundled plan",
                subject=episode.title,
                detail=f"model={result.metadata.get('model') or 'unknown'}",
                prefix="Plan Director",
            )
            return updated.with_artifact(
                "planning_bundle",
                {
                    "status": "accepted",
                    "source": "plan_director_agent",
                    **agent_trace_metadata(
                        result,
                        role="plan_director",
                        source="plan_director_agent",
                    ),
                },
            )
        except Exception as exc:
            diagnostic = agent_failure_diagnostic(
                AgentResult(),
                role="plan_director",
                source="plan_director_agent",
                error=exc,
                stage=self.name,
                fallback="separate planning stages",
            )
            if agent_fallback_policy(
                context.settings
            ) == "block" and not _is_schema_complexity_error(exc):
                raise PlanningBundleStageError(str(diagnostic.get("reason") or exc)) from exc
            emit_stage_activity(
                context,
                stage=self.name,
                action="falling back to separate planning",
                subject=episode.title,
                detail=str(diagnostic.get("reason") or exc),
                status="failed",
                prefix="Plan Director",
            )
            return state.with_episode(episode).with_artifact("planning_bundle", diagnostic)


def _state_from_plan_director_intent(
    context: PipelineContext,
    state: PipelineState,
    intent: dict[str, Any],
    result: AgentResult,
) -> PipelineState:
    brief_intent = _dict_field(intent, "production_brief")
    retention_intent = _dict_field(intent, "retention")
    editorial_intent = _dict_field(intent, "editorial")
    _validate_producer_intent(brief_intent)
    _validate_retention_intent(retention_intent)
    # The bundled Plan Director returns the editorial shape before Obify's
    # normal research fallback mapper has a chance to infer claim/source IDs.
    # Validate the story structure here, then let _editorial_from_intent and
    # the later grounding stages bind or reject evidence.
    _validate_story_editor_intent(editorial_intent, research_supplied=False)
    trace = agent_trace_metadata(result, role="plan_director", source="plan_director_agent")
    strategy = episode_strategy_from_state(state)
    brief = apply_strategy_to_production_brief(
        _brief_from_intent(
            context,
            brief_intent,
            research=state.research,
            trace={**trace, "agent_role": "producer", "agent_source": "plan_director_agent"},
        ),
        strategy,
    )
    retention = apply_strategy_to_retention_plan(
        _retention_from_intent(
            retention_intent,
            trace={
                **trace,
                "agent_role": "retention_director",
                "agent_source": "plan_director_agent",
            },
        ),
        strategy,
    )
    editorial_state = state.with_production_brief(brief).with_retention(retention)
    editorial = _editorial_from_intent(
        state.require_episode(),
        editorial_state,
        editorial_intent,
        trace={**trace, "agent_role": "story_editor", "agent_source": "plan_director_agent"},
    )
    return editorial_state.with_editorial(_with_retention_metadata(editorial, retention))


def _dict_field(intent: dict[str, Any], key: str) -> dict[str, Any]:
    value = intent.get(key)
    if not isinstance(value, dict):
        raise AgentContractError(f"plan_director intent must include object field: {key}.")
    return dict(value)


def _episode_from_context(context: PipelineContext) -> EpisodePlan:
    title = str(context.settings.get("title") or context.episode_id).strip()
    source_prompt = context.settings.get("source_prompt") or context.settings.get("prompt")
    target_duration = context.settings.get("target_duration_sec")
    return EpisodePlan(
        episode_id=context.episode_id,
        title=title,
        channel_id=context.settings.get("channel_id"),
        source_prompt=str(source_prompt).strip() if source_prompt else None,
        target_duration_sec=float(target_duration) if target_duration is not None else None,
        production_mode=context.settings.get("production_mode", "ffmpeg"),
        audience=context.settings.get("audience"),
        tone=context.settings.get("tone"),
        language=context.settings.get("language", "en"),
    )


def _focus_text(context: PipelineContext, state: PipelineState, episode: EpisodePlan) -> str:
    return " ".join(
        str(value or "")
        for value in (
            episode.title,
            episode.source_prompt,
            context.settings.get("source_prompt"),
            context.settings.get("prompt"),
            context.settings.get("visual_identity"),
            state.research.summary if state.research is not None else None,
        )
    ).strip()


def _is_schema_complexity_error(error: Exception) -> bool:
    """Treat provider schema limits as a capability mismatch for this optional fast path."""

    reason = str(error).lower()
    return "schema is too complex" in reason or "grammar compilation timed out" in reason


def _research_has_evidence(state: PipelineState) -> bool:
    return bool(state.research and (state.research.sources or state.research.claims))
