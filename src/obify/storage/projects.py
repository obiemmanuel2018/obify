from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class ProjectRef:
    """Filesystem reference to an Obify project or episode folder."""

    root: Path
    episode_id: str

    @property
    def cache_dir(self) -> Path:
        return self.root / "cache"

    @property
    def pipeline_dir(self) -> Path:
        return self.cache_dir / "pipeline"

    @property
    def plans_dir(self) -> Path:
        return self.cache_dir / "plans"

    @property
    def reviews_dir(self) -> Path:
        return self.cache_dir / "reviews"

    @property
    def renders_dir(self) -> Path:
        return self.cache_dir / "renders"

    @property
    def assets_dir(self) -> Path:
        return self.cache_dir / "assets"

    @property
    def manifests_dir(self) -> Path:
        return self.cache_dir / "manifests"

    @property
    def logs_dir(self) -> Path:
        return self.cache_dir / "logs"

    @property
    def dist_dir(self) -> Path:
        return self.root / "dist"

    @property
    def final_output_path(self) -> Path:
        return self.dist_dir / "final.mp4"

    def resolve(self, *parts: str) -> Path:
        if len(parts) == 1:
            candidate = Path(parts[0])
            if candidate.is_absolute():
                return candidate
        return self.root.joinpath(*parts)

    def cache_path(self, *parts: str) -> Path:
        return self.cache_dir.joinpath(*parts)

    def manifest_path(self, name: str) -> Path:
        filename = name if name.endswith(".json") else f"{name}.json"
        return self.manifests_dir / filename

    def relative_path(self, path: Path) -> str:
        try:
            return path.relative_to(self.root).as_posix()
        except ValueError:
            return path.as_posix()

    def ensure_structure(self) -> None:
        for directory in (
            self.cache_dir,
            self.pipeline_dir,
            self.plans_dir,
            self.reviews_dir,
            self.renders_dir,
            self.assets_dir,
            self.manifests_dir,
            self.logs_dir,
            self.dist_dir,
        ):
            directory.mkdir(parents=True, exist_ok=True)
