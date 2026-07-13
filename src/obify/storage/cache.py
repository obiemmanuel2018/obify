from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from obify.storage.projects import ProjectRef


@dataclass(frozen=True)
class CachePaths:
    """Named cache paths for generated media, plans, renders, and reviews."""

    project: ProjectRef

    def pipeline_artifact(self, stage: str, filename: str = "state.json") -> Path:
        return self.project.pipeline_dir / stage / filename

    def plan_artifact(self, name: str) -> Path:
        filename = name if name.endswith(".json") else f"{name}.json"
        return self.project.plans_dir / filename

    def review_artifact(self, name: str) -> Path:
        filename = name if name.endswith(".json") else f"{name}.json"
        return self.project.reviews_dir / filename

    def asset_artifact(self, kind: str, filename: str) -> Path:
        return self.project.assets_dir / kind / filename

    def render_artifact(self, filename: str) -> Path:
        return self.project.renders_dir / filename

    def provider_artifact(self, provider: str, filename: str) -> Path:
        return self.project.cache_dir / "providers" / provider / filename
