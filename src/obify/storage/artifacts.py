from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class ArtifactRef:
    """Stable reference to a generated or cached artifact."""

    artifact_id: str
    path: Path
    kind: str
    stage: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def with_path(self, path: Path) -> "ArtifactRef":
        return replace(self, path=path)

    def as_manifest(self, root: Path | None = None) -> dict[str, Any]:
        path = self.path
        if root is not None:
            try:
                path_value = path.relative_to(root).as_posix()
            except ValueError:
                path_value = path.as_posix()
        else:
            path_value = path.as_posix()
        return {
            "artifact_id": self.artifact_id,
            "path": path_value,
            "kind": self.kind,
            "stage": self.stage,
            "metadata": dict(self.metadata),
        }

    @classmethod
    def from_manifest(cls, data: dict[str, Any], root: Path | None = None) -> "ArtifactRef":
        path = Path(str(data["path"]))
        if root is not None and not path.is_absolute():
            path = root / path
        return cls(
            artifact_id=str(data["artifact_id"]),
            path=path,
            kind=str(data["kind"]),
            stage=data.get("stage"),
            metadata=dict(data.get("metadata") or {}),
        )


@dataclass(frozen=True)
class ArtifactRegistry:
    """Immutable collection of generated artifacts for one pipeline run."""

    artifacts: tuple[ArtifactRef, ...] = ()

    def add(self, artifact: ArtifactRef) -> "ArtifactRegistry":
        remaining = tuple(item for item in self.artifacts if item.artifact_id != artifact.artifact_id)
        return ArtifactRegistry(artifacts=(*remaining, artifact))

    def get(self, artifact_id: str) -> ArtifactRef | None:
        for artifact in self.artifacts:
            if artifact.artifact_id == artifact_id:
                return artifact
        return None

    def by_kind(self, kind: str) -> tuple[ArtifactRef, ...]:
        return tuple(artifact for artifact in self.artifacts if artifact.kind == kind)

    def as_manifest(self, root: Path | None = None) -> list[dict[str, Any]]:
        return [artifact.as_manifest(root=root) for artifact in self.artifacts]

    @classmethod
    def from_manifest(cls, items: list[dict[str, Any]], root: Path | None = None) -> "ArtifactRegistry":
        return cls(artifacts=tuple(ArtifactRef.from_manifest(item, root=root) for item in items))
