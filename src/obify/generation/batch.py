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
from obify.generation.runner import RetryPolicy
from obify.planning import assert_manifest_from_approved_plan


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
    retry_policy: RetryPolicy | None = None,
    require_approved_plan: bool = False,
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
            if require_approved_plan and not dry_run:
                assert_manifest_from_approved_plan(video_dir)
            result = generate_all_assets(
                video_dir,
                force=force,
                dry_run=dry_run,
                providers=providers,
                provider_override=provider_override,
                retry_policy=retry_policy,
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
    lines: dict[tuple[AssetType, str | None, str | None, str, float], CostLine] = {}
    for video_dir in video_dirs:
        estimate = estimate_plan_cost(plan_generation(video_dir, include_existing=not force))
        for line in estimate.lines:
            key = (
                line.asset_type,
                line.provider,
                line.model,
                line.unit_label,
                line.unit_cost_usd,
            )
            previous = lines.get(key)
            if previous is None:
                lines[key] = line
                continue
            lines[key] = CostLine(
                asset_type=previous.asset_type,
                count=previous.count + line.count,
                unit_cost_usd=previous.unit_cost_usd,
                provider=previous.provider,
                model=previous.model,
                unit_label=previous.unit_label,
                quantity=(previous.quantity or previous.count) + (line.quantity or line.count),
            )

    return CostEstimate(lines=list(lines.values()))


def _video_dirs(channel_dir: Path) -> list[Path]:
    videos_dir = channel_dir / "videos"
    if not videos_dir.exists():
        raise FileNotFoundError(f"no videos/ directory under {channel_dir}")
    return sorted(
        path for path in videos_dir.iterdir()
        if path.is_dir() and (path / "manifest.yaml").exists()
    )
