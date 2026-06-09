from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal


SHORTS_PLAN_VERSION = 1
ShortsStrategy = Literal["deterministic", "ai"]


@dataclass(frozen=True)
class ShortScore:
    hook_strength: int
    completeness: int
    pacing: int
    visual_quality: int
    total: int

    def to_dict(self) -> dict[str, int]:
        return asdict(self)


@dataclass(frozen=True)
class ShortCandidate:
    id: str
    source_video_slug: str
    source_scenes: tuple[str, ...]
    start_sec: float
    end_sec: float
    duration_sec: float
    hook: str
    reason: str
    score: ShortScore
    title: str | None = None
    title_options: tuple[str, ...] = ()
    cut_notes: tuple[str, ...] = ()
    ai_score: int | None = None
    ai_reason: str | None = None
    ai_hook: str | None = None
    start_adjustment_sec: float = 0.0
    end_adjustment_sec: float = 0.0
    selected: bool = True
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["source_scenes"] = list(self.source_scenes)
        payload["title_options"] = list(self.title_options)
        payload["cut_notes"] = list(self.cut_notes)
        return payload


@dataclass(frozen=True)
class ShortsPlan:
    video_dir: Path
    source_title: str
    source_slug: str
    strategy: ShortsStrategy
    max_duration_sec: float
    candidates: tuple[ShortCandidate, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": SHORTS_PLAN_VERSION,
            "video_dir": str(self.video_dir),
            "source_title": self.source_title,
            "source_slug": self.source_slug,
            "strategy": self.strategy,
            "max_duration_sec": self.max_duration_sec,
            "candidates": [candidate.to_dict() for candidate in self.candidates],
        }


@dataclass(frozen=True)
class ShortsPlanResult:
    plan: ShortsPlan
    json_path: Path
    markdown_path: Path


@dataclass(frozen=True)
class ShortManifestResult:
    candidate: ShortCandidate
    short_dir: Path
    manifest_path: Path
    copied_assets: tuple[Path, ...] = ()


@dataclass(frozen=True)
class ShortsCompileResult:
    video_dir: Path
    outputs: tuple[ShortManifestResult, ...]


@dataclass(frozen=True)
class ShortsQAIssue:
    level: Literal["error", "warning"]
    message: str
    short_id: str

    def to_dict(self) -> dict[str, str]:
        return asdict(self)


@dataclass(frozen=True)
class ShortsQAResult:
    video_dir: Path
    issues: tuple[ShortsQAIssue, ...]
    report_path: Path

    @property
    def errors(self) -> tuple[ShortsQAIssue, ...]:
        return tuple(issue for issue in self.issues if issue.level == "error")

    @property
    def ok(self) -> bool:
        return not self.errors


@dataclass(frozen=True)
class ShortPackageResult:
    short_id: str
    package_json_path: Path
    package_markdown_path: Path


@dataclass(frozen=True)
class ShortsPackageResult:
    video_dir: Path
    packages: tuple[ShortPackageResult, ...]
