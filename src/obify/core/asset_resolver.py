from pathlib import Path, PurePosixPath


class AssetResolutionError(Exception):
    """Raised when a manifest asset path cannot be resolved or is invalid."""


def resolve_asset(rel_path: str, *, base: Path, allowed_base: Path | None = None) -> Path:
    """Resolve a manifest-relative asset path against `base`.

    - Rejects absolute paths in manifests.
    - Rejects paths that escape `allowed_base` via `..` traversal.
    - Verifies the resolved file exists.

    `allowed_base` defaults to `base`. Callers with a larger trusted content
    root, such as a channel directory containing shared brand assets, can pass
    that root explicitly.
    """
    p = PurePosixPath(rel_path)
    if p.is_absolute() or rel_path.startswith("\\") or (len(rel_path) > 1 and rel_path[1] == ":"):
        raise AssetResolutionError(
            f"absolute asset paths are not allowed in manifests: {rel_path!r}"
        )

    base_resolved = base.resolve()
    allowed_resolved = (allowed_base or base).resolve()
    candidate = (base_resolved / rel_path).resolve()
    try:
        candidate.relative_to(allowed_resolved)
    except ValueError:
        raise AssetResolutionError(
            f"asset path {rel_path!r} escapes the allowed asset root ({allowed_resolved})"
        )

    if not candidate.exists():
        raise AssetResolutionError(f"asset not found: {candidate}")
    if not candidate.is_file():
        raise AssetResolutionError(f"asset is not a file: {candidate}")

    return candidate
