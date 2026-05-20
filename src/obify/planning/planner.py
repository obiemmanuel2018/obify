from __future__ import annotations

from pathlib import Path

from obify.core.settings import PlanningSettings
from obify.core.project import ProjectConfig, load_project_config
from obify.planning.context import Planner, PlannerMode, PlanningContext
from obify.planning.deterministic import DeterministicPlanner, plan_from_script
from obify.planning.intelligence.agent import IntelligenceAgentError
from obify.planning.intelligent import IntelligentPlanner
from obify.planning.models import ProductionPlan
from obify.planning.script import parse_script_file, validate_script


class PlanningError(ValueError):
    pass


class IntelligentPlannerUnavailable(PlanningError):
    pass


def build_production_plan(
    video_dir: Path,
    *,
    planner: PlannerMode = "intelligent",
    planning_settings: PlanningSettings | None = None,
) -> ProductionPlan:
    video_dir = Path(video_dir).resolve()
    context = build_planning_context(video_dir)
    effective_settings = planning_settings or PlanningSettings()
    try:
        return planner_for_mode(planner, planning_settings=effective_settings).plan(context)
    except IntelligenceAgentError as exc:
        if effective_settings.fallback == "deterministic":
            plan = DeterministicPlanner().plan(context)
            plan.metadata["requested_planner"] = planner
            plan.metadata["fallback_reason"] = str(exc)
            return plan
        raise PlanningError(str(exc)) from exc


def build_planning_context(video_dir: Path) -> PlanningContext:
    video_dir = Path(video_dir).resolve()
    document = parse_script_file(video_dir / "script.md")
    _validate_script_for_planning(document)
    project_config = load_project_config(video_dir)
    return PlanningContext(
        video_dir=video_dir,
        script=document,
        project_config=project_config,
    )


def planner_for_mode(
    mode: PlannerMode,
    planning_settings: PlanningSettings | None = None,
) -> Planner:
    if mode == "deterministic":
        return DeterministicPlanner()
    if mode == "intelligent":
        return IntelligentPlanner(planning_settings)
    raise PlanningError(f"unsupported planner mode: {mode}")


def _validate_script_for_planning(document) -> None:
    issues = validate_script(document)
    errors = [issue for issue in issues if issue.level == "error"]
    if errors:
        messages = "; ".join(issue.message for issue in errors)
        raise PlanningError(f"script is not ready for planning: {messages}")
