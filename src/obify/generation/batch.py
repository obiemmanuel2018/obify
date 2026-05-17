from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from obify.generation.cost import CostEstimate, CostLine, estimate_plan_cost
from obify.generation.errors import GenerationCostError
from obify.generation.jobs import GenerationPipelineResult
from obify.generation.models import AssetType
from obify.generation.pipeline import generate_all_assets
from obify.generation.planner import plan_generation
from obify.generation.providers import ProviderRegistry


@dataclass(frozen=True)
class BatchGenerationItem:
    video_dir: Path
    result: GenerationPipelineResult | None = None
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None and (self.result.ok if self.result else True)


@dataclass(frozen=True)
class BatchGenerationResult:
    channel_dir: Path
    items: list[BatchGenerationItem]
    estimate: CostEstimate

    @property
    def failed(self) -> list[BatchGenerationItem]:
        return [item for item in self.items if not item.ok]

    @property
    def ok(self) -> bool:
        return not self.failed


def generate_channel_assets(
    channel_dir: Path,
    *,
    force: bool = False,
    dry_run: bool = False,
    providers: ProviderRegistry | None = None,
    provider_override: str | None = None,
    max_cost_usd: float | None = None,
    fail_fast: bool = False,
) -> BatchGenerationResult:
    video_dirs = _video_dirs(channel_dir)
    estimate = estimate_channel_generation_cost(video_dirs, force=force)
    if max_cost_usd is not None and estimate.total_usd > max_cost_usd:
        raise GenerationCostError(
            f"estimated batch generation cost ${estimate.total_usd:.2f} exceeds "
            f"limit ${max_cost_usd:.2f}"
        )

    items: list[BatchGenerationItem] = []
    for video_dir in video_dirs:
        try:
            result = generate_all_assets(
                video_dir,
                force=force,
                dry_run=dry_run,
                providers=providers,
                provider_override=provider_override,
            )
            item = BatchGenerationItem(video_dir=video_dir, result=result)
        except Exception as exc:
            item = BatchGenerationItem(
                video_dir=video_dir,
                error=f"{type(exc).__name__}: {exc}",
            )
        items.append(item)
        if fail_fast and not item.ok:
            break

    return BatchGenerationResult(channel_dir=channel_dir, items=items, estimate=estimate)


def estimate_channel_generation_cost(video_dirs: list[Path], *, force: bool = False) -> CostEstimate:
    counts = {asset_type: 0 for asset_type in AssetType}
    unit_costs: dict[AssetType, float] = {}
    for video_dir in video_dirs:
        estimate = estimate_plan_cost(plan_generation(video_dir, include_existing=not force))
        for line in estimate.lines:
            counts[line.asset_type] += line.count
            unit_costs[line.asset_type] = line.unit_cost_usd

    lines = [
        CostLine(asset_type=asset_type, count=count, unit_cost_usd=unit_costs[asset_type])
        for asset_type, count in counts.items()
        if count
    ]
    return CostEstimate(lines=lines)


def _video_dirs(channel_dir: Path) -> list[Path]:
    videos_dir = channel_dir / "videos"
    if not videos_dir.exists():
        raise FileNotFoundError(f"no videos/ directory under {channel_dir}")
    return sorted(
        path for path in videos_dir.iterdir()
        if path.is_dir() and (path / "manifest.yaml").exists()
    )
