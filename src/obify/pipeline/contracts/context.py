from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from obify.progress import EventProgressReporter
from obify.storage import CachePaths, ManifestStore, ProjectRef


@dataclass(frozen=True)
class PipelineContext:
    """Stable inputs and filesystem roots for one pipeline run."""

    project_root: Path
    episode_id: str
    settings: dict[str, Any] = field(default_factory=dict)
    project: ProjectRef | None = None
    cache: CachePaths | None = None
    manifests: ManifestStore | None = None
    progress: EventProgressReporter | None = None

    def __post_init__(self) -> None:
        project = self.project or ProjectRef(
            root=self.project_root,
            episode_id=self.episode_id,
        )
        object.__setattr__(self, "project", project)
        object.__setattr__(self, "cache", self.cache or CachePaths(project))
        object.__setattr__(self, "manifests", self.manifests or ManifestStore())

    @classmethod
    def for_project(
        cls,
        project: ProjectRef,
        settings: dict[str, Any] | None = None,
    ) -> "PipelineContext":
        return cls(
            project_root=project.root,
            episode_id=project.episode_id,
            settings=settings or {},
            project=project,
        )

    def ensure_structure(self) -> None:
        self.project.ensure_structure()
