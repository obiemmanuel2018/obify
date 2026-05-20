from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class ProviderUsage:
    provider: str | None
    model: str | None
    asset_type: str
    jobs: int
    succeeded: int
    failed: int
    estimated_total_usd: float

    @property
    def label(self) -> str:
        if self.provider and self.model:
            return f"{self.provider}/{self.model}"
        return self.provider or self.model or "unknown-provider"


@dataclass(frozen=True)
class GenerationUsageReport:
    video_dir: Path
    summary_path: Path
    run_id: str | None
    generated_at: str | None
    ok: bool
    total_jobs: int
    counts: dict[str, int]
    estimated_total_usd: float
    providers: list[ProviderUsage]


def generation_summary_path(video_dir: Path) -> Path:
    return video_dir / "cache" / "generation" / "summary.json"


def load_generation_usage_report(video_dir: Path) -> GenerationUsageReport:
    path = generation_summary_path(video_dir)
    if not path.exists():
        raise FileNotFoundError(f"no generation summary found at {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    jobs = data.get("jobs") or data.get("outputs") or []
    grouped: dict[tuple[str | None, str | None, str], dict[str, Any]] = {}
    for job in jobs:
        key = (job.get("provider"), job.get("model"), job.get("asset_type") or "unknown")
        bucket = grouped.setdefault(
            key,
            {
                "provider": key[0],
                "model": key[1],
                "asset_type": key[2],
                "jobs": 0,
                "succeeded": 0,
                "failed": 0,
                "estimated_total_usd": 0.0,
            },
        )
        bucket["jobs"] += 1
        if job.get("status") == "succeeded":
            bucket["succeeded"] += 1
        if job.get("status") == "failed":
            bucket["failed"] += 1
        cost = job.get("cost") or {}
        bucket["estimated_total_usd"] += float(cost.get("estimated_total_usd") or 0.0)

    providers = [
        ProviderUsage(
            provider=item["provider"],
            model=item["model"],
            asset_type=item["asset_type"],
            jobs=item["jobs"],
            succeeded=item["succeeded"],
            failed=item["failed"],
            estimated_total_usd=round(item["estimated_total_usd"], 6),
        )
        for item in grouped.values()
    ]
    providers.sort(key=lambda item: (item.provider or "", item.model or "", item.asset_type))

    counts = {str(k): int(v) for k, v in dict(data.get("counts") or {}).items()}
    return GenerationUsageReport(
        video_dir=video_dir,
        summary_path=path,
        run_id=data.get("run_id"),
        generated_at=data.get("generated_at"),
        ok=bool(data.get("ok")),
        total_jobs=int(data.get("total_jobs") or len(jobs)),
        counts=counts,
        estimated_total_usd=float(data.get("estimated_total_usd") or 0.0),
        providers=providers,
    )
