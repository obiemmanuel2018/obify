"""V2-owned Adobe After Effects package contract for Nexrender."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from obify.app.settings import Settings


class AETemplateError(ValueError):
    """Raised when a V2 AE package cannot be loaded or validated."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Trust(_Strict):
    reviewed: bool = False
    license_confirmed: bool = False
    source: str | None = None
    notes: str | None = None
    user_supplied: bool = True


class NexrenderConfig(_Strict):
    output_module: str | None = None
    output_ext: str | None = None

    @model_validator(mode="after")
    def output_module_requires_extension(self):
        if self.output_module and not self.output_ext:
            raise ValueError("nexrender.output_ext is required when output_module is set")
        return self


class Manifest(_Strict):
    version: Literal[1]
    id: str
    name: str
    ae_project: str
    entry_comp: str
    render_mode: Literal["after_effects", "hybrid", "overlay"] = "after_effects"
    nexrender: NexrenderConfig = Field(default_factory=NexrenderConfig)
    slots: list[dict] = Field(default_factory=list)
    trust: Trust = Field(default_factory=Trust)

    @field_validator("id", "name", "ae_project", "entry_comp")
    @classmethod
    def required_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("value must not be empty")
        return value


class SlotMapping(_Strict):
    slot_id: str
    kind: Literal["text", "image", "video", "audio", "color", "composition"]
    comp: str | None = None
    layer: str | None = None
    layer_path: str | None = None
    required: bool = True
    asset_treatment: Literal["full_color", "alpha_mask"] = "full_color"

    @model_validator(mode="after")
    def target_required(self):
        if self.kind != "composition" and not (self.layer or self.layer_path):
            raise ValueError(f"slot {self.slot_id!r} requires layer or layer_path")
        return self


class Mapping(_Strict):
    version: Literal[1]
    template_id: str
    render_comp: str | None = None
    render_modes: list[Literal["after_effects", "hybrid", "overlay"]] = Field(default_factory=list)
    slots: list[SlotMapping] = Field(min_length=1)

    @model_validator(mode="after")
    def valid_mapping(self):
        if not self.render_comp:
            raise ValueError("mapping requires render_comp")
        slot_ids = [slot.slot_id for slot in self.slots]
        if len(slot_ids) != len(set(slot_ids)):
            raise ValueError("mapping has duplicate slot ids")
        return self


@dataclass(frozen=True)
class Package:
    root: Path
    manifest_path: Path
    manifest: Manifest

    @property
    def id(self) -> str:
        return self.manifest.id

    @property
    def ae_project_path(self) -> Path:
        return self.root / self.manifest.ae_project


@dataclass(frozen=True)
class MappingReport:
    package: Package
    mapping_path: Path
    mapping: Mapping | None
    errors: tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        return not self.errors and self.mapping is not None


@dataclass(frozen=True)
class SecurityIssue:
    code: str
    message: str


@dataclass(frozen=True)
class SecurityReport:
    warnings: tuple[SecurityIssue, ...]


def resolve_package(template_id: str, *, settings: Settings, project_dir: Path) -> Package:
    normalized = template_id.strip()
    for root in _search_paths(settings=settings, project_dir=project_dir):
        if not root.exists():
            continue
        for candidate in root.iterdir():
            if not candidate.is_dir():
                continue
            try:
                package = load_package(candidate)
            except AETemplateError:
                continue
            if package.id == normalized or package.root.name == normalized:
                return package
    raise AETemplateError(f"template not found: {template_id}")


def load_package(root: Path) -> Package:
    root = Path(root)
    path = root / "template.obify.yaml"
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        manifest = Manifest.model_validate(raw)
    except (OSError, yaml.YAMLError, ValidationError) as exc:
        raise AETemplateError(f"invalid AE template package {root}: {exc}") from exc
    project = root / manifest.ae_project
    if not project.exists():
        raise AETemplateError(f"AE project is missing: {project}")
    return Package(root=root, manifest_path=path, manifest=manifest)


def validate_mapping(package: Package) -> MappingReport:
    path = package.root / "template.mapping.yaml"
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        mapping = Mapping.model_validate(raw)
    except (OSError, yaml.YAMLError, ValidationError) as exc:
        return MappingReport(package, path, None, (str(exc),))
    if mapping.template_id != package.id:
        return MappingReport(package, path, None, ("mapping.template_id does not match package id",))
    return MappingReport(package, path, mapping)


def assess_security(package: Package) -> SecurityReport:
    warnings: list[SecurityIssue] = []
    if not package.manifest.trust.reviewed:
        warnings.append(SecurityIssue("template_not_reviewed", "template has not been reviewed"))
    if not package.manifest.trust.license_confirmed:
        warnings.append(SecurityIssue("template_license_not_confirmed", "template licence is not confirmed"))
    return SecurityReport(tuple(warnings))


def approve_trust(root: Path) -> Package:
    """Record an operator's explicit review and licence confirmation."""
    path = Path(root) / "template.obify.yaml"
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as exc:
        raise AETemplateError(f"could not read template manifest {path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise AETemplateError(f"invalid template manifest {path}")
    trust = raw.get("trust") if isinstance(raw.get("trust"), dict) else {}
    raw["trust"] = {**trust, "reviewed": True, "license_confirmed": True}
    path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    return load_package(Path(root))


def _search_paths(*, settings: Settings, project_dir: Path) -> tuple[Path, ...]:
    episode = project_dir.resolve()
    channel = episode.parent.parent if episode.parent.name == "videos" else None
    paths = [episode / "templates", episode / "templates" / "vendor"]
    if channel is not None:
        paths.extend((channel / "templates", channel / "templates" / "vendor"))
    paths.extend((settings.content_root / "templates", settings.content_root / "templates" / "vendor"))
    paths.extend((settings.after_effects.templates_dir, settings.after_effects.templates_dir / "vendor"))
    unique: list[Path] = []
    for path in paths:
        if path not in unique:
            unique.append(path)
    return tuple(unique)
