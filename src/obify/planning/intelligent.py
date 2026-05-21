from __future__ import annotations

from obify.core.settings import PlanningSettings
from obify.planning.context import PlannerMode, PlanningContext
from obify.planning.intelligence import (
    production_plan_from_intelligence,
    write_character_registry_from_intelligence,
)
from obify.planning.intelligence.agent import (
    IntelligenceAgentError,
    LangChainIntelligenceAgent,
)
from obify.planning.models import ProductionPlan


class IntelligentPlanner:
    mode: PlannerMode = "intelligent"

    def __init__(
        self,
        settings: PlanningSettings | None = None,
        agent: LangChainIntelligenceAgent | None = None,
    ):
        self.settings = settings or PlanningSettings()
        self.agent = agent or LangChainIntelligenceAgent(self.settings)

    def plan(self, context: PlanningContext) -> ProductionPlan:
        result = self.agent.create_result(context)
        try:
            plan = production_plan_from_intelligence(context, result)
            write_character_registry_from_intelligence(context, result)
            return plan
        except ValueError as exc:
            raise IntelligenceAgentError(str(exc)) from exc
