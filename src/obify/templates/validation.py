from __future__ import annotations

from pathlib import Path
from typing import Iterable

import yaml
from pydantic import ValidationError

from obify.templates.models import TemplateManifest, TemplatePackage


TEMPLATE_MANIFEST_NAME = "template.obify.yaml"


class TemplateValidationError(ValueError):
    """Raised when an After Effects template package is malformed."""


def load_template_package(path: Path) -> TemplatePackage:
    root = path.resolve()
    if root.is_file():
        root = root.parent
    manifest_path = root / TEMPLATE_MANIFEST_NAME
    if not manifest_path.exists():
        raise TemplateValidationError(f"template manifest not found: {manifest_path}")
    if not manifest_path.is_file():
        raise TemplateValidationError(f"template manifest is not a file: {manifest_path}")

    try:
        raw = yaml.safe_load(manifest_path.read_text(encoding="utf-8")) or {}
        manifest = TemplateManifest.model_validate(raw)
    except (OSError, yaml.YAMLError, ValidationError, ValueError) as exc:
        raise TemplateValidationError(f"invalid template manifest {manifest_path}: {exc}") from exc

    package = TemplatePackage(root=root, manifest_path=manifest_path, manifest=manifest)
    _validate_package_files(package)
    return package


def _validate_package_files(package: TemplatePackage) -> None:
    _require_relative_file(package.root, package.manifest.ae_project, label="ae_project")
    if Path(package.manifest.ae_project).suffix.lower() not in {".aep", ".aet"}:
        raise TemplateValidationError("ae_project must reference an .aep or .aet file")
    if package.manifest.preview:
        _require_relative_file(package.root, package.manifest.preview, label="preview")
    for doc in package.manifest.docs:
        _require_relative_file(package.root, doc, label="docs")
    if package.manifest.fonts_dir:
        _require_relative_dir(package.root, package.manifest.fonts_dir, label="fonts_dir")
    if package.manifest.assets_dir:
        _require_relative_dir(package.root, package.manifest.assets_dir, label="assets_dir")


def _require_relative_file(root: Path, rel: str, *, label: str) -> Path:
    path = _safe_package_path(root, rel, label=label)
    if not path.exists():
        raise TemplateValidationError(f"{label} file not found: {path}")
    if not path.is_file():
        raise TemplateValidationError(f"{label} is not a file: {path}")
    return path


def _require_relative_dir(root: Path, rel: str, *, label: str) -> Path:
    path = _safe_package_path(root, rel, label=label)
    if not path.exists():
        raise TemplateValidationError(f"{label} directory not found: {path}")
    if not path.is_dir():
        raise TemplateValidationError(f"{label} is not a directory: {path}")
    return path


def _safe_package_path(root: Path, rel: str, *, label: str) -> Path:
    candidate = Path(rel)
    if candidate.is_absolute():
        raise TemplateValidationError(f"{label} must be relative to the template package")
    resolved = (root / candidate).resolve()
    try:
        resolved.relative_to(root.resolve())
    except ValueError as exc:
        raise TemplateValidationError(f"{label} must stay inside the template package") from exc
    return resolved


def iter_template_package_dirs(search_path: Path) -> Iterable[Path]:
    if not search_path.exists() or not search_path.is_dir():
        return ()
    if (search_path / TEMPLATE_MANIFEST_NAME).is_file():
        return (search_path,)
    return tuple(
        child for child in sorted(search_path.iterdir())
        if child.is_dir() and (child / TEMPLATE_MANIFEST_NAME).is_file()
    )
