from pathlib import Path, PurePosixPath


class AssetResolutionError(Exception):
    """Raised when a manifest asset path cannot be resolved or is invalid."""


def resolve_asset(rel_path: str, *, base: Path) -> Path:
    """Resolve a manifest-relative asset path against `base`.

    - Rejects absolute paths in manifests.
    - Rejects paths that escape `base` via `..` traversal.
    - Verifies the resolved file exists.
    """
    p = PurePosixPath(rel_path)
    if p.is_absolute() or rel_path.startswith("\\") or (len(rel_path) > 1 and rel_path[1] == ":"):
        raise AssetResolutionError(
            f"absolute asset paths are not allowed in manifests: {rel_path!r}"
        )

    base_resolved = base.resolve()
    candidate = (base_resolved / rel_path).resolve()
    try:
        candidate.relative_to(base_resolved)
    except ValueError:
        raise AssetResolutionError(
            f"asset path {rel_path!r} escapes the video folder ({base_resolved})"
        )

    if not candidate.exists():
        raise AssetResolutionError(f"asset not found: {candidate}")
    if not candidate.is_file():
        raise AssetResolutionError(f"asset is not a file: {candidate}")

    return candidate
