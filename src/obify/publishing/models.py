from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from obify.generation.jobs import GenerationRunResult


@dataclass(frozen=True)
class PublishPlanResult:
    video_dir: Path
    package_json_path: Path
    package_markdown_path: Path
    thumbnail_prompt_path: Path
    package: dict[str, Any]


@dataclass(frozen=True)
class ThumbnailGenerationResult:
    video_dir: Path
    package_json_path: Path
    output_paths: tuple[Path, ...]
    run: GenerationRunResult


@dataclass(frozen=True)
class PublishReviewResult:
    video_dir: Path
    review_path: Path
    issues: tuple[str, ...]


@dataclass(frozen=True)
class PublishPackageResult:
    video_dir: Path
    final_json_path: Path
    final_markdown_path: Path


class PublishAgentError(RuntimeError):
    pass
