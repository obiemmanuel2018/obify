"""Artifact, manifest, project, and cache storage for v2."""

from obify.storage.artifacts import ArtifactRef, ArtifactRegistry
from obify.storage.cache import CachePaths
from obify.storage.manifests import ManifestStore
from obify.storage.projects import ProjectRef

__all__ = ["ArtifactRef", "ArtifactRegistry", "CachePaths", "ManifestStore", "ProjectRef"]
