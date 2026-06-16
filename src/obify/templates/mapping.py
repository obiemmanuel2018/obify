from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from obify.templates.models import TemplatePackage, TemplateSafeArea


TEMPLATE_MAPPING_NAME = "template.mapping.yaml"


class TemplateMappingError(ValueError):
    """Raised when a template mapping file is missing or malformed."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class TemplateSlotMapping(_Strict):
    slot_id: str
    kind: Literal["text", "image", "video", "audio", "color", "composition"]
    comp: str | None = None
    comp_pattern: str | None = None
    layer: str | None = None
    layer_path: str | None = None
    required: bool = True
    duration_behavior: Literal["fixed", "stretch", "trim", "loop", "fit_scene"] = "fit_scene"
    min_duration_sec: float | None = Field(default=None, gt=0)
    safe_area: TemplateSafeArea | None = None
    notes: str | None = None

    @field_validator("slot_id")
    @classmethod
    def _slot_id_not_empty(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("slot_id must not be empty")
        return stripped

    @field_validator("comp", "comp_pattern", "layer", "layer_path", "notes")
    @classmethod
    def _strip_optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None

    @model_validator(mode="after")
    def _layer_path_or_comp_layer(self):
        if self.layer_path:
            return self
        if self.kind != "composition" and not (self.comp and self.layer):
            raise ValueError(f"slot {self.slot_id!r} requires layer_path or comp + layer")
        if self.kind == "composition" and not (self.comp or self.comp_pattern):
            raise ValueError(f"composition slot {self.slot_id!r} requires comp or comp_pattern")
        return self


class TemplateMapping(_Strict):
    version: Literal[1]
    template_id: str
    render_comp: str | None = None
    render_comp_pattern: str | None = None
    render_modes: list[Literal["after_effects", "hybrid", "overlay"]] = Field(
        default_factory=lambda: ["after_effects"]
    )
    duration_behavior: Literal["fixed", "stretch", "trim", "loop", "fit_scene"] = "fit_scene"
    min_duration_sec: float | None = Field(default=None, gt=0)
    slots: list[TemplateSlotMapping] = Field(min_length=1)
    notes: list[str] = Field(default_factory=list)

    @field_validator("template_id", "render_comp", "render_comp_pattern")
    @classmethod
    def _strip_optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None

    @field_validator("notes")
    @classmethod
    def _strip_notes(cls, values: list[str]) -> list[str]:
        return [value.strip() for value in values if value.strip()]

    @model_validator(mode="after")
    def _render_comp_required(self):
        if not self.render_comp and not self.render_comp_pattern:
            raise ValueError("mapping requires render_comp or render_comp_pattern")
        seen: set[str] = set()
        duplicates: list[str] = []
        for slot in self.slots:
            if slot.slot_id in seen:
                duplicates.append(slot.slot_id)
            seen.add(slot.slot_id)
        if duplicates:
            raise ValueError("duplicate slot mapping(s): " + ", ".join(sorted(set(duplicates))))
        return self


@dataclass(frozen=True)
class MappingIssue:
    level: Literal["error", "warning"]
    code: str
    message: str
    slot_id: str | None = None


@dataclass(frozen=True)
class TemplateMappingValidationReport:
    package: TemplatePackage
    mapping_path: Path
    mapping: TemplateMapping | None
    issues: tuple[MappingIssue, ...]

    @property
    def ok(self) -> bool:
        return not any(issue.level == "error" for issue in self.issues)

    @property
    def errors(self) -> tuple[MappingIssue, ...]:
        return tuple(issue for issue in self.issues if issue.level == "error")

    @property
    def warnings(self) -> tuple[MappingIssue, ...]:
        return tuple(issue for issue in self.issues if issue.level == "warning")


def load_template_mapping(package: TemplatePackage) -> tuple[Path, TemplateMapping]:
    mapping_path = package.root / TEMPLATE_MAPPING_NAME
    if not mapping_path.exists():
        raise TemplateMappingError(f"template mapping not found: {mapping_path}")
    if not mapping_path.is_file():
        raise TemplateMappingError(f"template mapping is not a file: {mapping_path}")
    try:
        raw = yaml.safe_load(mapping_path.read_text(encoding="utf-8")) or {}
        mapping = TemplateMapping.model_validate(raw)
    except (OSError, yaml.YAMLError, ValidationError, ValueError) as exc:
        raise TemplateMappingError(f"invalid template mapping {mapping_path}: {exc}") from exc
    return mapping_path, mapping


def validate_template_mapping(package: TemplatePackage) -> TemplateMappingValidationReport:
    mapping_path = package.root / TEMPLATE_MAPPING_NAME
    try:
        mapping_path, mapping = load_template_mapping(package)
    except TemplateMappingError as exc:
        return TemplateMappingValidationReport(
            package=package,
            mapping_path=mapping_path,
            mapping=None,
            issues=(MappingIssue("error", "mapping_invalid", str(exc)),),
        )

    issues: list[MappingIssue] = []
    if mapping.template_id != package.id:
        issues.append(
            MappingIssue(
                "error",
                "template_id_mismatch",
                f"mapping template_id {mapping.template_id!r} does not match package id {package.id!r}",
            )
        )
    if package.manifest.render_mode not in mapping.render_modes:
        issues.append(
            MappingIssue(
                "error",
                "render_mode_unsupported",
                f"mapping does not support package render mode {package.manifest.render_mode!r}",
            )
        )

    inspection = _load_inspection(package)
    if inspection is None:
        issues.append(
            MappingIssue(
                "error",
                "inspection_missing",
                "inspection cache missing; run `obify ae template inspect <template>` first",
            )
        )
    elif inspection.get("status") == "dry_run":
        issues.append(
            MappingIssue(
                "error",
                "inspection_dry_run",
                "inspection cache is dry-run only; run real inspection before validating mapping",
            )
        )
    else:
        issues.extend(_validate_against_inspection(package, mapping, inspection))

    mapped_required = {slot.slot_id for slot in mapping.slots}
    for slot in package.manifest.slots:
        if slot.required and slot.id not in mapped_required:
            issues.append(
                MappingIssue(
                    "error",
                    "required_slot_unmapped",
                    f"required template slot {slot.id!r} is not mapped",
                    slot_id=slot.id,
                )
            )
    manifest_slots = {slot.id: slot for slot in package.manifest.slots}
    for slot in mapping.slots:
        manifest_slot = manifest_slots.get(slot.slot_id)
        if manifest_slot is None:
            issues.append(
                MappingIssue(
                    "error",
                    "unknown_slot",
                    f"mapping references unknown template slot {slot.slot_id!r}",
                    slot_id=slot.slot_id,
                )
            )
            continue
        if manifest_slot.kind != slot.kind:
            issues.append(
                MappingIssue(
                    "error",
                    "slot_kind_mismatch",
                    f"slot {slot.slot_id!r} maps as {slot.kind!r}, manifest declares {manifest_slot.kind!r}",
                    slot_id=slot.slot_id,
                )
            )

    return TemplateMappingValidationReport(
        package=package,
        mapping_path=mapping_path,
        mapping=mapping,
        issues=tuple(issues),
    )


def _validate_against_inspection(
    package: TemplatePackage,
    mapping: TemplateMapping,
    inspection: dict[str, Any],
) -> list[MappingIssue]:
    issues: list[MappingIssue] = []
    comps = _inspection_comps(inspection)
    render_comp = _resolve_comp(mapping.render_comp, mapping.render_comp_pattern, comps)
    if render_comp is None:
        issues.append(
            MappingIssue(
                "error",
                "render_comp_not_found",
                "render comp not found: "
                + (mapping.render_comp or mapping.render_comp_pattern or "<missing>"),
            )
        )
    elif mapping.min_duration_sec is not None:
        duration = float(render_comp.get("duration_sec") or 0.0)
        if duration < mapping.min_duration_sec:
            issues.append(
                MappingIssue(
                    "error",
                    "render_comp_too_short",
                    f"render comp {render_comp.get('name')!r} duration {duration:g}s is shorter than required {mapping.min_duration_sec:g}s",
                )
            )

    for slot in mapping.slots:
        comp_name, layer_name = _slot_target(slot)
        comp = _resolve_comp(comp_name, slot.comp_pattern, comps)
        if comp is None:
            issues.append(
                MappingIssue(
                    "error",
                    "comp_not_found",
                    f"slot {slot.slot_id!r} references missing comp {comp_name or slot.comp_pattern!r}",
                    slot_id=slot.slot_id,
                )
            )
            continue
        if slot.kind == "composition":
            continue
        layer = _find_layer(comp, layer_name)
        if layer is None:
            issues.append(
                MappingIssue(
                    "error",
                    "layer_not_found",
                    f"slot {slot.slot_id!r} references missing layer {layer_name!r} in comp {comp.get('name')!r}",
                    slot_id=slot.slot_id,
                )
            )
            continue
        expected = _expected_layer_types(slot.kind)
        layer_type = str(layer.get("type") or "unknown")
        if expected and layer_type not in expected:
            issues.append(
                MappingIssue(
                    "error",
                    "layer_type_mismatch",
                    f"slot {slot.slot_id!r} expects {slot.kind} layer, got {layer_type!r}",
                    slot_id=slot.slot_id,
                )
            )
        if slot.min_duration_sec is not None:
            duration = float(comp.get("duration_sec") or 0.0)
            if duration < slot.min_duration_sec:
                issues.append(
                    MappingIssue(
                        "error",
                        "slot_comp_too_short",
                        f"slot {slot.slot_id!r} comp {comp.get('name')!r} duration {duration:g}s is shorter than required {slot.min_duration_sec:g}s",
                        slot_id=slot.slot_id,
                    )
                )

    if not comps:
        issues.append(
            MappingIssue(
                "error",
                "no_compositions",
                f"inspection for template {package.id!r} contains no compositions",
            )
        )
    return issues


def _load_inspection(package: TemplatePackage) -> dict[str, Any] | None:
    path = package.root / "cache" / "inspection.json"
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise TemplateMappingError(f"invalid inspection cache {path}: {exc}") from exc


def _inspection_comps(inspection: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {
        str(comp.get("name")): comp
        for comp in inspection.get("compositions") or []
        if comp.get("name")
    }


def _resolve_comp(
    comp_name: str | None,
    comp_pattern: str | None,
    comps: dict[str, dict[str, Any]],
) -> dict[str, Any] | None:
    if comp_name:
        return comps.get(comp_name)
    if comp_pattern:
        pattern = re.compile(comp_pattern)
        for name, comp in comps.items():
            if pattern.search(name):
                return comp
    return None


def _slot_target(slot: TemplateSlotMapping) -> tuple[str | None, str | None]:
    if slot.layer_path:
        parts = [part.strip() for part in slot.layer_path.split("/") if part.strip()]
        if len(parts) >= 2:
            return "/".join(parts[:-1]), parts[-1]
        return slot.comp, parts[0] if parts else slot.layer
    return slot.comp, slot.layer


def _find_layer(comp: dict[str, Any], layer_name: str | None) -> dict[str, Any] | None:
    if not layer_name:
        return None
    for layer in comp.get("layers") or []:
        if layer.get("name") == layer_name:
            return layer
    return None


def _expected_layer_types(kind: str) -> set[str]:
    if kind == "text":
        return {"text"}
    if kind in {"image", "video", "audio"}:
        return {"footage", "placeholder", "solid"}
    if kind == "color":
        return {"solid"}
    return set()
