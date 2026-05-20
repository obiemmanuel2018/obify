from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol

from obify.core.project import ProjectConfig
from obify.planning.models import ProductionPlan
from obify.planning.script import ScriptDocument


PlannerMode = Literal["deterministic", "intelligent"]


@dataclass(frozen=True)
class PlanningContext:
    video_dir: Path
    script: ScriptDocument
    project_config: ProjectConfig


class Planner(Protocol):
    mode: PlannerMode

    def plan(self, context: PlanningContext) -> ProductionPlan:
        ...

