from __future__ import annotations

from dataclasses import dataclass

from obify.generation.jobs import GenerationRunResult
from obify.generation.models import GenerationPlan


@dataclass(frozen=True)
class StillsBuildResult:
    plan: GenerationPlan
    run: GenerationRunResult
