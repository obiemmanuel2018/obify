from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from obify.templates.models import TemplatePackage

ADAPTER_FILE_NAME = "adapter.obify.yaml"
ADAPTER_SNAPSHOT_NAME = "compatibility.snapshot.json"

AdapterRenderMode = Literal["after_effects", "hybrid", "overlay", "intro_outro_only"]


class TemplateAdapterError(ValueError):
    """Raised when a template adapter cannot be loaded or validated."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class AdapterSlotRequirement(_Strict):
    kind: Literal["text", "image", "video", "audio", "color", "composition"]
    min_count: int = Field(default=1, ge=0)
    recommended_ids: list[str] = Field(default_factory=list)
    notes: str | None = None

    @field_validator("recommended_ids")
    @classmethod
    def _strip_ids(cls, values: list[str]) -> list[str]:
        return [item.strip() for item in values if item.strip()]


class TemplateAdapter(_Strict):
    version: Literal[1]
    adapter_id: str
    adapter_version: str
    label: str
    family: Literal[
        "cinematic_documentary",
        "news_explainer",
        "kinetic_shorts",
        "lower_third_pack",
        "intro_outro_pack",
    ]
    recommended_render_mode: AdapterRenderMode
    allowed_render_modes: list[AdapterRenderMode] = Field(min_length=1)
    description: str
    required_slots: list[AdapterSlotRequirement] = Field(min_length=1)
    style_profile: dict[str, Any] = Field(default_factory=dict)
    mapping_guidance: dict[str, Any] = Field(default_factory=dict)
    smoke_policy: dict[str, Any] = Field(default_factory=dict)
    compatibility_snapshot: dict[str, Any] = Field(default_factory=dict)
    licensing: dict[str, Any] = Field(default_factory=dict)
    notes: list[str] = Field(default_factory=list)

    @field_validator("adapter_id", "adapter_version", "label", "description")
    @classmethod
    def _required_text(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("value must not be empty")
        return stripped

    @field_validator("notes")
    @classmethod
    def _strip_notes(cls, values: list[str]) -> list[str]:
        return [item.strip() for item in values if item.strip()]

    @model_validator(mode="after")
    def _recommended_mode_is_allowed(self):
        if self.recommended_render_mode not in self.allowed_render_modes:
            raise ValueError("recommended_render_mode must be listed in allowed_render_modes")
        return self


@dataclass(frozen=True)
class AdapterCompatibilityIssue:
    level: Literal["error", "warning"]
    code: str
    message: str

    def to_dict(self) -> dict[str, Any]:
        return {"level": self.level, "code": self.code, "message": self.message}


@dataclass(frozen=True)
class AdapterCompatibilityReport:
    adapter: TemplateAdapter
    package_id: str
    ok: bool
    issues: list[AdapterCompatibilityIssue]
    snapshot: dict[str, Any]

    @property
    def errors(self) -> list[AdapterCompatibilityIssue]:
        return [issue for issue in self.issues if issue.level == "error"]

    def to_dict(self) -> dict[str, Any]:
        return {
            "adapter_id": self.adapter.adapter_id,
            "adapter_version": self.adapter.adapter_version,
            "package_id": self.package_id,
            "ok": self.ok,
            "issues": [issue.to_dict() for issue in self.issues],
            "snapshot": self.snapshot,
            "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }


def list_template_adapters() -> tuple[TemplateAdapter, ...]:
    return tuple(TemplateAdapter.model_validate(raw) for raw in _BUILTIN_ADAPTERS)


def resolve_template_adapter(adapter_id: str) -> TemplateAdapter:
    normalized = adapter_id.strip()
    for adapter in list_template_adapters():
        if adapter.adapter_id == normalized or adapter.family == normalized:
            return adapter
    raise TemplateAdapterError(f"template adapter not found: {adapter_id}")


def write_template_adapter(adapter: TemplateAdapter, destination: Path) -> tuple[Path, Path]:
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    adapter_path = destination / ADAPTER_FILE_NAME
    snapshot_path = destination / ADAPTER_SNAPSHOT_NAME
    adapter_path.write_text(
        yaml.safe_dump(adapter.model_dump(mode="json"), sort_keys=False),
        encoding="utf-8",
    )
    snapshot_path.write_text(
        json.dumps(adapter.compatibility_snapshot, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return adapter_path, snapshot_path


def validate_adapter_against_template(
    adapter: TemplateAdapter,
    package: TemplatePackage,
) -> AdapterCompatibilityReport:
    issues: list[AdapterCompatibilityIssue] = []
    package_mode = package.manifest.render_mode
    if package_mode not in adapter.allowed_render_modes:
        issues.append(
            AdapterCompatibilityIssue(
                "error",
                "render_mode_mismatch",
                (
                    f"Template render_mode {package_mode!r} is not allowed by "
                    f"adapter {adapter.adapter_id!r}."
                ),
            )
        )
    slot_counts: dict[str, int] = {}
    for slot in package.manifest.slots:
        slot_counts[slot.kind] = slot_counts.get(slot.kind, 0) + 1
    for requirement in adapter.required_slots:
        actual = slot_counts.get(requirement.kind, 0)
        if actual < requirement.min_count:
            issues.append(
                AdapterCompatibilityIssue(
                    "error",
                    "missing_required_slot_kind",
                    (
                        f"Adapter requires at least {requirement.min_count} "
                        f"{requirement.kind} slot(s), found {actual}."
                    ),
                )
            )
    package_tags = set(package.manifest.tags)
    family_tag = adapter.family.replace("_", "-")
    if package_tags and family_tag not in package_tags and adapter.adapter_id not in package_tags:
        issues.append(
            AdapterCompatibilityIssue(
                "warning",
                "family_tag_not_declared",
                f"Template tags do not declare adapter family {family_tag!r}.",
            )
        )
    snapshot = compatibility_snapshot_for_adapter(adapter, package=package, issues=issues)
    return AdapterCompatibilityReport(
        adapter=adapter,
        package_id=package.id,
        ok=not any(issue.level == "error" for issue in issues),
        issues=issues,
        snapshot=snapshot,
    )


def compatibility_snapshot_for_adapter(
    adapter: TemplateAdapter,
    *,
    package: TemplatePackage | None = None,
    issues: list[AdapterCompatibilityIssue] | None = None,
) -> dict[str, Any]:
    issue_payload = [issue.to_dict() for issue in issues or []]
    return {
        "version": 1,
        "adapter_id": adapter.adapter_id,
        "adapter_version": adapter.adapter_version,
        "family": adapter.family,
        "recommended_render_mode": adapter.recommended_render_mode,
        "allowed_render_modes": list(adapter.allowed_render_modes),
        "required_slots": [slot.model_dump(mode="json") for slot in adapter.required_slots],
        "smoke_policy": adapter.smoke_policy,
        "package_id": package.id if package else None,
        "package_render_mode": package.manifest.render_mode if package else None,
        "issues": issue_payload,
        "status": "compatible" if not any(item["level"] == "error" for item in issue_payload) else "blocked",
    }


_BUILTIN_ADAPTERS: tuple[dict[str, Any], ...] = (
    {
        "version": 1,
        "adapter_id": "cinematic-documentary",
        "adapter_version": "1.0.0",
        "label": "Cinematic Documentary",
        "family": "cinematic_documentary",
        "recommended_render_mode": "after_effects",
        "allowed_render_modes": ["after_effects", "hybrid"],
        "description": "Full-episode editorial documentary templates with title cards, hero visuals, and narration-led pacing.",
        "required_slots": [
            {"kind": "text", "min_count": 1, "recommended_ids": ["title", "subtitle"]},
            {"kind": "image", "min_count": 1, "recommended_ids": ["hero-image", "scene-image"]},
            {"kind": "audio", "min_count": 0, "recommended_ids": ["voiceover"]},
        ],
        "style_profile": {
            "visual_style": "cinematic documentary",
            "typography": "editorial title hierarchy",
            "motion_pace": "moderate",
        },
        "mapping_guidance": {
            "preferred_duration_behavior": "fit_scene",
            "safe_area_required_for_visuals": True,
            "text_policy": "short title phrases with script-backed claims only",
        },
        "smoke_policy": {"required": True, "minimum_duration_sec": 5.0},
        "compatibility_snapshot": {
            "class_id": "A",
            "class_label": "Full episode template",
            "recommended_render_mode": "after_effects",
            "confidence": 0.92,
        },
        "licensing": {
            "redistributes_template_assets": False,
            "user_must_supply_licensed_template": True,
        },
        "notes": ["Use for polished narrative videos where AE owns the final look."],
    },
    {
        "version": 1,
        "adapter_id": "news-explainer",
        "adapter_version": "1.0.0",
        "label": "News Explainer",
        "family": "news_explainer",
        "recommended_render_mode": "hybrid",
        "allowed_render_modes": ["hybrid", "after_effects"],
        "description": "News-style explainers with lower-thirds, concise headings, and frequent visual substitutions.",
        "required_slots": [
            {"kind": "text", "min_count": 2, "recommended_ids": ["headline", "lower-third"]},
            {"kind": "image", "min_count": 1, "recommended_ids": ["visual", "map", "photo"]},
        ],
        "style_profile": {
            "visual_style": "clear news explainer",
            "typography": "high-legibility broadcast text",
            "motion_pace": "fast",
        },
        "mapping_guidance": {
            "preferred_duration_behavior": "fit_scene",
            "safe_area_required_for_visuals": True,
            "text_policy": "avoid unsupported claims and keep lower-thirds under one line",
        },
        "smoke_policy": {"required": True, "minimum_duration_sec": 4.0},
        "compatibility_snapshot": {
            "class_id": "B",
            "class_label": "Scene or slideshow template",
            "recommended_render_mode": "hybrid",
            "confidence": 0.88,
        },
        "licensing": {
            "redistributes_template_assets": False,
            "user_must_supply_licensed_template": True,
        },
    },
    {
        "version": 1,
        "adapter_id": "kinetic-shorts",
        "adapter_version": "1.0.0",
        "label": "Kinetic Shorts",
        "family": "kinetic_shorts",
        "recommended_render_mode": "after_effects",
        "allowed_render_modes": ["after_effects", "hybrid"],
        "description": "Vertical Shorts templates with high-energy typography and image/video punch-ins.",
        "required_slots": [
            {"kind": "text", "min_count": 2, "recommended_ids": ["hook", "caption"]},
            {"kind": "image", "min_count": 1, "recommended_ids": ["background", "cutaway"]},
        ],
        "style_profile": {
            "visual_style": "kinetic vertical short",
            "typography": "large punchy kinetic captions",
            "motion_pace": "fast",
        },
        "mapping_guidance": {
            "preferred_duration_behavior": "fit_scene",
            "safe_area_required_for_visuals": True,
            "text_policy": "very short phrases, no paragraphs",
        },
        "smoke_policy": {"required": True, "minimum_duration_sec": 3.0},
        "compatibility_snapshot": {
            "class_id": "B",
            "class_label": "Scene or slideshow template",
            "recommended_render_mode": "after_effects",
            "confidence": 0.86,
        },
        "licensing": {
            "redistributes_template_assets": False,
            "user_must_supply_licensed_template": True,
        },
    },
    {
        "version": 1,
        "adapter_id": "lower-third-pack",
        "adapter_version": "1.0.0",
        "label": "Lower-Third Pack",
        "family": "lower_third_pack",
        "recommended_render_mode": "overlay",
        "allowed_render_modes": ["overlay", "hybrid"],
        "description": "Reusable lower-third and title overlay packs applied on top of an Obify base render.",
        "required_slots": [
            {"kind": "text", "min_count": 1, "recommended_ids": ["name", "label", "lower-third"]},
        ],
        "style_profile": {
            "visual_style": "clean overlay graphics",
            "typography": "compact lower-third hierarchy",
            "motion_pace": "moderate",
        },
        "mapping_guidance": {
            "preferred_duration_behavior": "fixed",
            "safe_area_required_for_visuals": False,
            "text_policy": "lower-third text must be script-backed and compact",
        },
        "smoke_policy": {"required": True, "minimum_duration_sec": 2.0},
        "compatibility_snapshot": {
            "class_id": "C",
            "class_label": "Title, lower-third, or overlay pack",
            "recommended_render_mode": "overlay",
            "confidence": 0.9,
        },
        "licensing": {
            "redistributes_template_assets": False,
            "user_must_supply_licensed_template": True,
        },
    },
    {
        "version": 1,
        "adapter_id": "intro-outro-pack",
        "adapter_version": "1.0.0",
        "label": "Intro/Outro Pack",
        "family": "intro_outro_pack",
        "recommended_render_mode": "intro_outro_only",
        "allowed_render_modes": ["intro_outro_only", "hybrid", "after_effects"],
        "description": "Brand intro and outro templates stitched around Obify's main program render.",
        "required_slots": [
            {"kind": "text", "min_count": 1, "recommended_ids": ["title", "logo-text"]},
            {"kind": "image", "min_count": 0, "recommended_ids": ["logo"]},
        ],
        "style_profile": {
            "visual_style": "brand open and close",
            "typography": "logo-safe title treatment",
            "motion_pace": "moderate",
        },
        "mapping_guidance": {
            "preferred_duration_behavior": "fixed",
            "safe_area_required_for_visuals": False,
            "text_policy": "brand or episode title only",
        },
        "smoke_policy": {"required": True, "minimum_duration_sec": 2.0},
        "compatibility_snapshot": {
            "class_id": "D",
            "class_label": "Intro, outro, or logo pack",
            "recommended_render_mode": "intro_outro_only",
            "confidence": 0.84,
        },
        "licensing": {
            "redistributes_template_assets": False,
            "user_must_supply_licensed_template": True,
        },
    },
)
