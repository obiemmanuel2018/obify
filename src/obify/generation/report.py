from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from obify.generation.cost import timing_mode_from_sources


@dataclass(frozen=True)
class ProviderUsage:
    provider: str | None
    model: str | None
    asset_type: str
    jobs: int
    succeeded: int
    failed: int
    estimated_total_usd: float
    timing_mode: str = "not_applicable"

    @property
    def label(self) -> str:
        if self.provider and self.model:
            return f"{self.provider}/{self.model}"
        return self.provider or self.model or "unknown-provider"


@dataclass(frozen=True)
class CharacterLockUsage:
    scene_id: str
    asset_type: str
    characters: tuple[str, ...]
    lock_strength: str | None
    reference_image_count: int
    approved: bool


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
    character_locks: list[CharacterLockUsage]
    timing_mode: str = "not_applicable"
    timing_sources: tuple[str, ...] = ()


def generation_summary_path(video_dir: Path) -> Path:
    return video_dir / "cache" / "generation" / "summary.json"


def load_generation_usage_report(video_dir: Path) -> GenerationUsageReport:
    path = generation_summary_path(video_dir)
    if not path.exists():
        raise FileNotFoundError(f"no generation summary found at {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    jobs = data.get("jobs") or data.get("outputs") or []
    grouped: dict[tuple[str | None, str | None, str], dict[str, Any]] = {}
    timing_sources: set[str] = set()
    character_locks: list[CharacterLockUsage] = []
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
                "timing_sources": set(),
            },
        )
        bucket["jobs"] += 1
        if job.get("status") == "succeeded":
            bucket["succeeded"] += 1
        if job.get("status") == "failed":
            bucket["failed"] += 1
        cost = job.get("cost") or {}
        bucket["estimated_total_usd"] += float(cost.get("estimated_total_usd") or 0.0)
        timing_source = _timing_source(job)
        if timing_source:
            bucket["timing_sources"].add(timing_source)
            timing_sources.add(timing_source)
        lock = _character_lock_usage(job)
        if lock is not None:
            character_locks.append(lock)

    providers = [
        ProviderUsage(
            provider=item["provider"],
            model=item["model"],
            asset_type=item["asset_type"],
            jobs=item["jobs"],
            succeeded=item["succeeded"],
            failed=item["failed"],
            estimated_total_usd=round(item["estimated_total_usd"], 6),
            timing_mode=timing_mode_from_sources(item["timing_sources"]),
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
        character_locks=character_locks,
        timing_mode=timing_mode_from_sources(timing_sources),
        timing_sources=tuple(sorted(timing_sources)),
    )


def _timing_source(job: dict[str, Any]) -> str | None:
    value = job.get("timing_source")
    if value is None:
        params = job.get("params")
        if isinstance(params, dict):
            value = params.get("timing_source")
    return str(value) if value is not None else None


def _character_lock_usage(job: dict[str, Any]) -> CharacterLockUsage | None:
    raw = job.get("character_lock")
    if not isinstance(raw, dict):
        return None
    characters = raw.get("characters") or []
    if not isinstance(characters, list):
        return None
    return CharacterLockUsage(
        scene_id=str(job.get("scene_id") or ""),
        asset_type=str(job.get("asset_type") or "unknown"),
        characters=tuple(str(character) for character in characters),
        lock_strength=(
            str(raw.get("lock_strength"))
            if raw.get("lock_strength") is not None
            else None
        ),
        reference_image_count=int(raw.get("reference_image_count") or 0),
        approved=bool(raw.get("approved")),
    )
