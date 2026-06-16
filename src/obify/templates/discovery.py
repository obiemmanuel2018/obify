from __future__ import annotations

from pathlib import Path

from obify.core.settings import Settings
from obify.templates.models import TemplatePackage
from obify.templates.validation import (
    TemplateValidationError,
    iter_template_package_dirs,
    load_template_package,
)


class TemplateDiscoveryError(ValueError):
    """Raised when template discovery or ID resolution fails."""


def template_search_paths(
    *,
    settings: Settings,
    project_dir: Path | None = None,
) -> tuple[Path, ...]:
    paths: list[Path] = []
    if project_dir is not None:
        episode_dir = project_dir.resolve()
        paths.append(episode_dir / "templates")
        paths.append(episode_dir / "templates" / "vendor")
        channel_dir = _channel_dir_for_episode(episode_dir)
        if channel_dir is not None:
            paths.append(channel_dir / "templates")
            paths.append(channel_dir / "templates" / "vendor")
    paths.append(settings.content_root / "templates")
    paths.append(settings.content_root / "templates" / "vendor")
    paths.append(settings.after_effects.templates_dir)
    paths.append(settings.after_effects.templates_dir / "vendor")
    return _dedupe_paths(paths)


def discover_template_packages(
    *,
    settings: Settings,
    project_dir: Path | None = None,
    include_invalid: bool = False,
) -> tuple[TemplatePackage, ...]:
    packages: list[TemplatePackage] = []
    seen_ids: set[str] = set()
    errors: list[str] = []
    for search_path in template_search_paths(settings=settings, project_dir=project_dir):
        for package_dir in iter_template_package_dirs(search_path):
            try:
                package = load_template_package(package_dir)
            except TemplateValidationError as exc:
                if include_invalid:
                    errors.append(str(exc))
                    continue
                raise TemplateDiscoveryError(str(exc)) from exc
            if package.id in seen_ids:
                continue
            seen_ids.add(package.id)
            packages.append(package)
    if errors and not packages:
        raise TemplateDiscoveryError("; ".join(errors))
    return tuple(packages)


def resolve_template_package(
    template_id: str,
    *,
    settings: Settings,
    project_dir: Path | None = None,
) -> TemplatePackage:
    normalized = template_id.strip()
    for package in discover_template_packages(settings=settings, project_dir=project_dir):
        if package.id == normalized or package.root.name == normalized:
            return package
    raise TemplateDiscoveryError(f"template not found: {template_id}")


def _channel_dir_for_episode(episode_dir: Path) -> Path | None:
    if episode_dir.parent.name == "videos":
        return episode_dir.parent.parent
    return None


def _dedupe_paths(paths: list[Path]) -> tuple[Path, ...]:
    seen: set[Path] = set()
    unique: list[Path] = []
    for path in paths:
        resolved = path.resolve()
        if resolved in seen:
            continue
        seen.add(resolved)
        unique.append(path)
    return tuple(unique)
