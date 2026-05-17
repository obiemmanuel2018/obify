from __future__ import annotations

from dataclasses import dataclass

from obify.generation.models import AssetType, GenerationPlan, JobStatus


PLACEHOLDER_UNIT_COST = {
    AssetType.STILL: 0.05,
    AssetType.MOTION: 0.50,
    AssetType.VOICEOVER: 0.10,
}


@dataclass(frozen=True)
class CostLine:
    asset_type: AssetType
    count: int
    unit_cost_usd: float

    @property
    def total_usd(self) -> float:
        return self.count * self.unit_cost_usd


@dataclass(frozen=True)
class CostEstimate:
    lines: list[CostLine]

    @property
    def total_usd(self) -> float:
        return sum(line.total_usd for line in self.lines)


def estimate_plan_cost(plan: GenerationPlan) -> CostEstimate:
    lines: list[CostLine] = []
    for asset_type in AssetType:
        count = sum(
            1
            for job in plan.jobs
            if job.asset_type == asset_type and job.status == JobStatus.PENDING
        )
        if count:
            lines.append(
                CostLine(
                    asset_type=asset_type,
                    count=count,
                    unit_cost_usd=PLACEHOLDER_UNIT_COST[asset_type],
                )
            )
    return CostEstimate(lines=lines)
