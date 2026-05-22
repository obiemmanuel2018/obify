from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from obify.core.settings import Settings
from obify.planning import ProductionPlan, build_production_plan, write_plan_json
from obify.services.projects import resolve_plan_path, resolve_video_path


@dataclass(frozen=True)
class PlanBuildResult:
    video_dir: Path
    output_path: Path
    plan: ProductionPlan
    wrote: bool = False


def build_plan(
    video_dir: Path,
    *,
    settings: Settings,
    output_path: Path | None = None,
    dry_run: bool = False,
) -> PlanBuildResult:
    video_dir = resolve_video_path(video_dir, settings)
    if not video_dir.exists():
        raise FileNotFoundError(f"video folder not found: {video_dir}")

    plan = build_production_plan(video_dir, planning_settings=settings.planning)
    target = resolve_plan_path(video_dir, output_path)
    wrote = False
    if not dry_run:
        write_plan_json(plan, target)
        wrote = True
    return PlanBuildResult(video_dir=video_dir, output_path=target, plan=plan, wrote=wrote)
