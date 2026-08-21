from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from obify.agents import AgentRegistry
from obify.domain import ProductionBrief
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.contracts.state import PipelineState
from obify.pipeline.runtime.cache import STAGE_INPUT_ATTRS, state_attrs_stage_cache_fingerprint
from obify.pipeline.stages.plan.foundation.production_brief_agent import agent_brief
from obify.pipeline.stages.plan.foundation.production_brief_defaults import default_brief
from obify.pipeline.stages.plan.foundation.production_brief_research import (
    research_dossier_from_settings,
    research_required_dossier,
)
from obify.pipeline.stages.plan.strategy.handoff import (
    apply_strategy_to_production_brief,
    episode_strategy_from_state,
    episode_strategy_payload,
)


@dataclass(frozen=True)
class ProductionBriefStage:
    """Turn idea/source settings into a producer-level video strategy."""

    agents: AgentRegistry | None = None
    name: str = "production_brief"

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
        strategy = episode_strategy_from_state(state)
        if state.production_brief is not None:
            return state.with_production_brief(
                apply_strategy_to_production_brief(state.production_brief, strategy)
            )
        brief, diagnostic = (
            self._agent_brief(context, state)
            if self.agents and self.agents.get("producer")
            else (None, None)
        )
        brief = brief or default_brief(context, diagnostics=(diagnostic,) if diagnostic else ())
        brief = apply_strategy_to_production_brief(brief, strategy)
        updated = state.with_production_brief(brief)
        if state.research is None:
            supplied_research = research_dossier_from_settings(
                context.settings.get("research_dossier")
            )
            if supplied_research is not None:
                updated = updated.with_research(supplied_research)
            elif brief.research_need != "none":
                updated = updated.with_research(research_required_dossier(brief))
        return updated

    def _agent_brief(
        self, context: PipelineContext, state: PipelineState
    ) -> tuple[ProductionBrief | None, dict[str, Any] | None]:
        assert self.agents is not None
        return agent_brief(context, state, self.agents, stage_name=self.name)
