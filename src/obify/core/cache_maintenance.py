from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path


CACHE_AREAS = {
    "development": Path("cache/development"),
    "editorial": Path("cache/editorial"),
    "media": Path("cache/media"),
    "planning": Path("cache/planning"),
    "presentation": Path("cache/presentation"),
    "generation": Path("cache/generation"),
    "research": Path("cache/research"),
    "render": Path("cache/render"),
    "qa": Path("cache/qa"),
    "ops": Path("cache/ops"),
    "stages": Path("cache/stages"),
    "timeline": Path("cache/timeline"),
}


@dataclass(frozen=True)
class CacheCleanResult:
    video_dir: Path
    targets: list[Path]
    removed_files: int
    removed_dirs: int
    dry_run: bool

    @property
    def total(self) -> int:
        return self.removed_files + self.removed_dirs


def clean_video_cache(
    video_dir: Path,
    *,
    areas: set[str] | None = None,
    all_areas: bool = False,
    dry_run: bool = False,
) -> CacheCleanResult:
    selected = set(CACHE_AREAS) if all_areas or not areas else areas
    unknown = sorted(selected - set(CACHE_AREAS))
    if unknown:
        raise ValueError(f"unknown cache area(s): {', '.join(unknown)}")

    cache_root = (video_dir / "cache").resolve()
    targets = [_safe_cache_target(video_dir, CACHE_AREAS[name]) for name in sorted(selected)]
    existing = [target for target in targets if target.exists()]

    removed_files = 0
    removed_dirs = 0
    for target in existing:
        target_resolved = target.resolve()
        if target_resolved != cache_root and cache_root not in target_resolved.parents:
            raise ValueError(f"refusing to clean outside cache: {target}")
        files, dirs = _count_tree(target)
        removed_files += files
        removed_dirs += dirs
        if not dry_run:
            if target.is_dir():
                shutil.rmtree(target)
            else:
                target.unlink()

    return CacheCleanResult(
        video_dir=video_dir,
        targets=targets,
        removed_files=removed_files,
        removed_dirs=removed_dirs,
        dry_run=dry_run,
    )


def _safe_cache_target(video_dir: Path, relative: Path) -> Path:
    if relative.is_absolute() or relative.parts[0] != "cache":
        raise ValueError(f"cache target must be under cache/: {relative}")
    return video_dir / relative


def _count_tree(path: Path) -> tuple[int, int]:
    if path.is_file():
        return 1, 0
    files = 0
    dirs = 1
    for child in path.rglob("*"):
        if child.is_file():
            files += 1
        elif child.is_dir():
            dirs += 1
    return files, dirs
