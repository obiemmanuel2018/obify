from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


_TEMPLATE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class TemplateSafeArea(_Strict):
    left: float = Field(default=0.0, ge=0.0, le=1.0)
    top: float = Field(default=0.0, ge=0.0, le=1.0)
    right: float = Field(default=1.0, ge=0.0, le=1.0)
    bottom: float = Field(default=1.0, ge=0.0, le=1.0)

    @model_validator(mode="after")
    def _bounds_are_ordered(self):
        if self.left >= self.right:
            raise ValueError("safe_area.left must be less than safe_area.right")
        if self.top >= self.bottom:
            raise ValueError("safe_area.top must be less than safe_area.bottom")
        return self


class TemplateSlot(_Strict):
    id: str
    kind: Literal["text", "image", "video", "audio", "color", "composition"]
    layer: str | None = None
    comp: str | None = None
    required: bool = True
    purpose: str | None = None
    max_chars: int | None = Field(default=None, gt=0)
    duration_sec: float | None = Field(default=None, gt=0)
    width: int | None = Field(default=None, gt=0)
    height: int | None = Field(default=None, gt=0)
    safe_area: TemplateSafeArea | None = None

    @field_validator("id")
    @classmethod
    def _id_not_empty(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("slot id must not be empty")
        return value

    @field_validator("layer", "comp", "purpose")
    @classmethod
    def _strip_optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None

    @model_validator(mode="after")
    def _layer_or_comp_required_for_technical_slots(self):
        if self.kind in {"text", "image", "video", "audio", "color"} and not self.layer:
            raise ValueError(f"{self.kind} slot {self.id!r} requires layer")
        return self


class TemplateStyleProfile(_Strict):
    visual_style: str | None = None
    typography: str | None = None
    palette: list[str] = Field(default_factory=list)
    motion_pace: Literal["slow", "moderate", "fast", "mixed"] | None = None
    safe_area_notes: str | None = None

    @field_validator("visual_style", "typography", "safe_area_notes")
    @classmethod
    def _strip_optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None


class TemplateTrust(_Strict):
    reviewed: bool = False
    source: str | None = None
    notes: str | None = None
    license_confirmed: bool = False
    user_supplied: bool = True

    @field_validator("source", "notes")
    @classmethod
    def _strip_optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None


class TemplateManifest(_Strict):
    version: Literal[1]
    id: str
    name: str
    ae_project: str
    entry_comp: str
    render_mode: Literal["after_effects", "hybrid", "overlay"] = "after_effects"
    description: str | None = None
    preview: str | None = "preview.png"
    docs: list[str] = Field(default_factory=list)
    fonts_dir: str | None = "fonts"
    assets_dir: str | None = "assets"
    slots: list[TemplateSlot] = Field(min_length=1)
    style_profile: TemplateStyleProfile = Field(default_factory=TemplateStyleProfile)
    trust: TemplateTrust = Field(default_factory=TemplateTrust)
    tags: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)

    @field_validator("id")
    @classmethod
    def _check_id(cls, value: str) -> str:
        value = value.strip()
        if not _TEMPLATE_ID_RE.match(value):
            raise ValueError(f"id must be lowercase-kebab-case, got {value!r}")
        return value

    @field_validator("name", "ae_project", "entry_comp")
    @classmethod
    def _required_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("value must not be empty")
        return value

    @field_validator("description", "preview", "fonts_dir", "assets_dir")
    @classmethod
    def _optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None

    @field_validator("docs", "tags", "notes")
    @classmethod
    def _strip_list(cls, values: list[str]) -> list[str]:
        stripped = [item.strip() for item in values if item.strip()]
        return stripped

    @model_validator(mode="after")
    def _slot_ids_are_unique(self):
        seen: set[str] = set()
        duplicates: list[str] = []
        for slot in self.slots:
            if slot.id in seen:
                duplicates.append(slot.id)
            seen.add(slot.id)
        if duplicates:
            raise ValueError("duplicate slot id(s): " + ", ".join(sorted(set(duplicates))))
        return self


@dataclass(frozen=True)
class TemplatePackage:
    root: Path
    manifest_path: Path
    manifest: TemplateManifest

    @property
    def id(self) -> str:
        return self.manifest.id

    @property
    def ae_project_path(self) -> Path:
        return self.root / self.manifest.ae_project

    @property
    def preview_path(self) -> Path | None:
        return self._optional_path(self.manifest.preview)

    @property
    def docs_paths(self) -> tuple[Path, ...]:
        return tuple(self.root / path for path in self.manifest.docs)

    @property
    def fonts_path(self) -> Path | None:
        return self._optional_path(self.manifest.fonts_dir)

    @property
    def assets_path(self) -> Path | None:
        return self._optional_path(self.manifest.assets_dir)

    def _optional_path(self, rel: str | None) -> Path | None:
        return self.root / rel if rel else None
