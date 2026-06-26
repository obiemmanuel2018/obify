from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from obify.domain import TemplateSlot
from obify.templates.abstraction import (
    TemplateCompatibilityIssue,
    TemplateCompatibilityReport,
    TemplateSpec,
)


@dataclass(frozen=True)
class AfterEffectsEnvironment:
    """Optional After Effects executable configuration for v2 adapters."""

    app_exe: Path | None = None
    aerender_exe: Path | None = None

    @property
    def app_available(self) -> bool:
        return self.app_exe is not None and self.app_exe.exists()

    @property
    def aerender_available(self) -> bool:
        if self.aerender_exe is not None:
            return self.aerender_exe.exists()
        if self.app_exe is not None:
            return (self.app_exe.parent / "aerender.exe").exists()
        return False


@dataclass(frozen=True)
class AfterEffectsTemplateAdapter:
    """V2 template adapter for After Effects packages.

    This adapter describes and validates AE template metadata. It does not
    import, script, or render After Effects projects.
    """

    environment: AfterEffectsEnvironment = AfterEffectsEnvironment()
    require_installed: bool = False
    renderer: str = "after_effects"

    def inspect(self, template_id: str) -> TemplateSpec:
        return TemplateSpec(
            template_id=template_id,
            name=template_id.replace("-", " ").title(),
            renderer="after_effects",
            slots=(
                TemplateSlot(slot_id="title", kind="text", label="Title", required=False),
                TemplateSlot(slot_id="image", kind="image", label="Image or video placeholder"),
                TemplateSlot(slot_id="voiceover", kind="audio", label="Voiceover", required=False),
            ),
            tags=("after-effects", "template"),
            supports_scene=True,
            supports_episode=True,
            metadata={"adapter": "after_effects", "requires_external_app": True},
        )

    def check_compatibility(self, spec: TemplateSpec) -> TemplateCompatibilityReport:
        issues: list[TemplateCompatibilityIssue] = []
        if spec.renderer != "after_effects":
            issues.append(
                TemplateCompatibilityIssue(
                    level="error",
                    code="renderer_mismatch",
                    message=f"After Effects adapter cannot render {spec.renderer!r} templates.",
                )
            )
        if not spec.slots_by_kind("image") and not spec.slots_by_kind("video"):
            issues.append(
                TemplateCompatibilityIssue(
                    level="error",
                    code="missing_visual_slot",
                    message="After Effects template needs at least one image or video slot.",
                )
            )
        if self.require_installed and not self.environment.app_available:
            issues.append(
                TemplateCompatibilityIssue(
                    level="error",
                    code="after_effects_app_missing",
                    message="After Effects application path is required but unavailable.",
                )
            )
        elif not self.environment.app_available:
            issues.append(
                TemplateCompatibilityIssue(
                    level="warning",
                    code="after_effects_app_not_configured",
                    message="After Effects is not configured; template can be planned but not rendered.",
                )
            )
        if self.require_installed and not self.environment.aerender_available:
            issues.append(
                TemplateCompatibilityIssue(
                    level="error",
                    code="aerender_missing",
                    message="aerender.exe is required but unavailable.",
                )
            )
        elif self.environment.app_available and not self.environment.aerender_available:
            issues.append(
                TemplateCompatibilityIssue(
                    level="warning",
                    code="aerender_not_found",
                    message="aerender.exe was not found beside the configured After Effects app.",
                )
            )
        return TemplateCompatibilityReport(
            template_id=spec.template_id,
            compatible=not any(issue.level == "error" for issue in issues),
            issues=tuple(issues),
        )
