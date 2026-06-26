from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from obify.domain import TemplateRenderer, TemplateSlot, TemplateSlotKind
from obify.templates.abstraction import TemplateRegistry, TemplateSpec


DEFAULT_LIBRARY_FILENAMES = ("template.library.yaml", "templates.yaml", "templates.yml")


class TemplateLibraryLoadError(ValueError):
    """Raised when a v2 template library file cannot be loaded."""


def load_template_registry(paths: tuple[Path | str, ...]) -> TemplateRegistry:
    """Load a v2 template registry from one or more files or directories."""

    registry = TemplateRegistry()
    for path in _expand_paths(paths):
        for spec in _load_specs(path):
            registry = registry.add(spec)
    return registry


def register_template_spec(library_path: Path, spec: TemplateSpec) -> Path:
    """Insert or replace one template spec in a v2 template library file."""

    data = _library_mapping(library_path)
    templates = data.setdefault("templates", [])
    if not isinstance(templates, list):
        raise TemplateLibraryLoadError(f"Template library {library_path} field 'templates' must be a list.")
    updated = [
        item
        for item in templates
        if not isinstance(item, dict) or (item.get("id") or item.get("template_id")) != spec.template_id
    ]
    updated.append(_mapping_from_spec(spec))
    data["templates"] = updated
    library_path.parent.mkdir(parents=True, exist_ok=True)
    library_path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return library_path


def discover_template_library_paths(project_root: Path) -> tuple[Path, ...]:
    """Return conventional v2 template library files under an episode/project root."""

    paths: list[Path] = []
    if project_root.parent.name == "videos":
        paths.extend(_library_paths_for_templates_dir(project_root.parent.parent / "templates"))
    paths.extend(_library_paths_for_templates_dir(project_root / "templates"))
    return tuple(dict.fromkeys(path for path in paths if path.exists()))


def default_template_library_path(project_root: Path) -> Path:
    """Return the default writable v2 template library path for a project root."""

    return project_root / "templates" / "template.library.yaml"


def _library_paths_for_templates_dir(templates_dir: Path) -> tuple[Path, ...]:
    candidates = tuple(templates_dir / filename for filename in DEFAULT_LIBRARY_FILENAMES)
    package_files = tuple(sorted(templates_dir.glob("*.template.yaml"))) if templates_dir.exists() else ()
    return (*candidates, *package_files)


def _expand_paths(paths: tuple[Path | str, ...]) -> tuple[Path, ...]:
    expanded: list[Path] = []
    for raw_path in paths:
        path = Path(raw_path)
        if path.is_dir():
            expanded.extend(path / filename for filename in DEFAULT_LIBRARY_FILENAMES if (path / filename).exists())
            expanded.extend(sorted(path.glob("*.template.yaml")))
        elif path.exists():
            expanded.append(path)
    return tuple(dict.fromkeys(expanded))


def _load_specs(path: Path) -> tuple[TemplateSpec, ...]:
    data = _library_mapping(path)
    templates = data.get("templates")
    if templates is None:
        templates = (data,)
    if not isinstance(templates, list | tuple):
        raise TemplateLibraryLoadError(f"Template library {path} field 'templates' must be a list.")
    return tuple(_spec_from_mapping(item, path=path) for item in templates)


def _library_mapping(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"templates": []}
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise TemplateLibraryLoadError(f"Template library {path} must contain a mapping.")
    return data


def _spec_from_mapping(data: Any, *, path: Path) -> TemplateSpec:
    if not isinstance(data, dict):
        raise TemplateLibraryLoadError(f"Template entry in {path} must be a mapping.")
    template_id = _required_str(data, "template_id", "id", path=path)
    renderer = _required_str(data, "renderer", path=path)
    return TemplateSpec(
        template_id=template_id,
        name=str(data.get("name") or template_id.replace("-", " ").title()),
        renderer=_renderer(renderer, path=path),
        slots=tuple(_slot_from_mapping(slot, path=path) for slot in data.get("slots", ()) or ()),
        tags=tuple(str(tag) for tag in data.get("tags", ()) or ()),
        duration_sec=float(data["duration_sec"]) if data.get("duration_sec") is not None else None,
        supports_scene=bool(data.get("supports_scene", True)),
        supports_episode=bool(data.get("supports_episode", False)),
        metadata=dict(data.get("metadata", {}) or {}),
    )


def _slot_from_mapping(data: Any, *, path: Path) -> TemplateSlot:
    if not isinstance(data, dict):
        raise TemplateLibraryLoadError(f"Template slot in {path} must be a mapping.")
    slot_id = _required_str(data, "slot_id", "id", path=path)
    kind = _required_str(data, "kind", path=path)
    return TemplateSlot(
        slot_id=slot_id,
        kind=_slot_kind(kind, path=path),
        label=str(data["label"]) if data.get("label") is not None else None,
        required=bool(data.get("required", True)),
        metadata=dict(data.get("metadata", {}) or {}),
    )


def _required_str(data: dict[str, Any], *names: str, path: Path) -> str:
    for name in names:
        value = data.get(name)
        if value:
            return str(value)
    raise TemplateLibraryLoadError(f"Template library {path} is missing required field {names[0]!r}.")


def _renderer(value: str, *, path: Path) -> TemplateRenderer:
    allowed = {"ffmpeg", "after_effects", "remotion", "static"}
    if value not in allowed:
        raise TemplateLibraryLoadError(f"Template library {path} has unsupported renderer {value!r}.")
    return value  # type: ignore[return-value]


def _slot_kind(value: str, *, path: Path) -> TemplateSlotKind:
    allowed = {"text", "image", "video", "audio", "color", "data"}
    if value not in allowed:
        raise TemplateLibraryLoadError(f"Template library {path} has unsupported slot kind {value!r}.")
    return value  # type: ignore[return-value]


def _mapping_from_spec(spec: TemplateSpec) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": spec.template_id,
        "name": spec.name,
        "renderer": spec.renderer,
        "tags": list(spec.tags),
        "supports_scene": spec.supports_scene,
        "supports_episode": spec.supports_episode,
        "slots": [
            {
                "id": slot.slot_id,
                "kind": slot.kind,
                **({"label": slot.label} if slot.label else {}),
                "required": slot.required,
                **({"metadata": slot.metadata} if slot.metadata else {}),
            }
            for slot in spec.slots
        ],
    }
    if spec.duration_sec is not None:
        data["duration_sec"] = spec.duration_sec
    if spec.metadata:
        data["metadata"] = spec.metadata
    return data
