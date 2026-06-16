from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from obify.templates.mapping import TemplateMappingValidationReport, validate_template_mapping
from obify.templates.models import TemplatePackage


CompatibilityClass = Literal["A", "B", "C", "D", "E"]
RecommendedRenderMode = Literal[
    "after_effects",
    "hybrid",
    "overlay",
    "intro_outro_only",
    "unsupported",
]


@dataclass(frozen=True)
class CompatibilityIssue:
    level: Literal["blocking", "warning"]
    code: str
    message: str


@dataclass(frozen=True)
class TemplateCompatibilityReport:
    package: TemplatePackage
    class_id: CompatibilityClass
    class_label: str
    recommended_render_mode: RecommendedRenderMode
    confidence: float
    issues: tuple[CompatibilityIssue, ...]
    report_path: Path

    @property
    def blocking_issues(self) -> tuple[CompatibilityIssue, ...]:
        return tuple(issue for issue in self.issues if issue.level == "blocking")

    @property
    def warnings(self) -> tuple[CompatibilityIssue, ...]:
        return tuple(issue for issue in self.issues if issue.level == "warning")


def analyze_template_compatibility(package: TemplatePackage) -> TemplateCompatibilityReport:
    mapping_report = validate_template_mapping(package)
    inspection = _load_inspection(package)
    class_id, class_label, render_mode = _classify(package, mapping_report, inspection)
    issues = _compatibility_issues(package, mapping_report, inspection, class_id)
    confidence = _confidence(mapping_report, inspection, issues)
    report_path = package.root / "cache" / "compatibility-report.md"
    report = TemplateCompatibilityReport(
        package=package,
        class_id=class_id,
        class_label=class_label,
        recommended_render_mode=render_mode,
        confidence=confidence,
        issues=tuple(issues),
        report_path=report_path,
    )
    write_compatibility_report(report)
    return report


def write_compatibility_report(report: TemplateCompatibilityReport) -> Path:
    lines = [
        f"# Compatibility Report: {report.package.manifest.name}",
        "",
        f"- Template ID: `{report.package.id}`",
        f"- Class: `{report.class_id}` - {report.class_label}",
        f"- Recommended render mode: `{report.recommended_render_mode}`",
        f"- Confidence: `{report.confidence:.2f}`",
        "",
        "## Issues",
        "",
    ]
    if not report.issues:
        lines.append("No blocking issues or warnings detected.")
    else:
        for issue in report.issues:
            lines.append(f"- {issue.level.upper()} `{issue.code}`: {issue.message}")
    lines.extend(
        [
            "",
            "## Inputs",
            "",
            f"- Manifest: `{report.package.manifest_path.name}`",
            "- Mapping: `template.mapping.yaml`",
            "- Inspection: `cache/inspection.json`",
            "",
        ]
    )
    report.report_path.parent.mkdir(parents=True, exist_ok=True)
    report.report_path.write_text("\n".join(lines), encoding="utf-8")
    return report.report_path


def _classify(
    package: TemplatePackage,
    mapping_report: TemplateMappingValidationReport,
    inspection: dict | None,
) -> tuple[CompatibilityClass, str, RecommendedRenderMode]:
    if not mapping_report.ok or inspection is None or inspection.get("status") == "dry_run":
        return "E", "Unsupported or manual setup required", "unsupported"

    slot_kinds = {slot.kind for slot in package.manifest.slots}
    text_count = sum(1 for slot in package.manifest.slots if slot.kind == "text")
    media_count = sum(1 for slot in package.manifest.slots if slot.kind in {"image", "video"})
    audio_count = sum(1 for slot in package.manifest.slots if slot.kind == "audio")
    text = " ".join(
        [
            package.id,
            package.manifest.name,
            " ".join(package.manifest.tags),
            package.manifest.description or "",
        ]
    ).lower()

    if any(term in text for term in ("intro", "outro", "logo")):
        return "D", "Intro, outro, or logo pack", "intro_outro_only"
    if package.manifest.render_mode == "overlay" or (
        text_count > 0 and media_count == 0 and audio_count == 0
    ):
        return "C", "Title, lower-third, or overlay pack", "overlay"
    if media_count >= 1 and audio_count >= 1 and package.manifest.render_mode == "after_effects":
        return "A", "Full episode template", "after_effects"
    if media_count >= 1 or "composition" in slot_kinds:
        return "B", "Scene or slideshow template", "hybrid"
    return "E", "Unsupported or manual setup required", "unsupported"


def _compatibility_issues(
    package: TemplatePackage,
    mapping_report: TemplateMappingValidationReport,
    inspection: dict | None,
    class_id: CompatibilityClass,
) -> list[CompatibilityIssue]:
    issues: list[CompatibilityIssue] = []
    for issue in mapping_report.errors:
        issues.append(CompatibilityIssue("blocking", issue.code, issue.message))
    for issue in mapping_report.warnings:
        issues.append(CompatibilityIssue("warning", issue.code, issue.message))

    if inspection is None:
        issues.append(
            CompatibilityIssue(
                "blocking",
                "inspection_missing",
                "No inspection cache is available.",
            )
        )
    elif inspection.get("status") == "dry_run":
        issues.append(
            CompatibilityIssue(
                "blocking",
                "inspection_dry_run",
                "Inspection cache is dry-run only.",
            )
        )
    else:
        issues.extend(_inspection_warnings(package, inspection))

    slot_kinds = {slot.kind for slot in package.manifest.slots}
    if "audio" not in slot_kinds and class_id in {"A", "B"}:
        issues.append(
            CompatibilityIssue(
                "warning",
                "missing_audio_support",
                "Template has no declared audio slot; Obify may need hybrid audio finishing.",
            )
        )
    if not {"image", "video"} & slot_kinds and class_id in {"A", "B"}:
        issues.append(
            CompatibilityIssue(
                "warning",
                "missing_media_placeholders",
                "Template has no declared image or video placeholders.",
            )
        )
    mapping = mapping_report.mapping
    if mapping is not None and mapping.duration_behavior == "fixed":
        issues.append(
            CompatibilityIssue(
                "warning",
                "fixed_duration_template",
                "Mapping uses fixed duration behavior; episode timing may need trimming or hybrid assembly.",
            )
        )
    return _dedupe_issues(issues)


def _inspection_warnings(package: TemplatePackage, inspection: dict) -> list[CompatibilityIssue]:
    warnings: list[CompatibilityIssue] = []
    comps = inspection.get("compositions") or []
    entry = next(
        (comp for comp in comps if comp.get("name") == package.manifest.entry_comp),
        comps[0] if comps else None,
    )
    if entry is None:
        warnings.append(
            CompatibilityIssue(
                "warning",
                "no_render_comp",
                "Inspection contains no compositions.",
            )
        )
        return warnings
    width = int(entry.get("width") or 0)
    height = int(entry.get("height") or 0)
    if (width, height) and (width, height) != (1920, 1080):
        warnings.append(
            CompatibilityIssue(
                "warning",
                "resolution_mismatch",
                f"Entry comp is {width}x{height}; Obify default output is 1920x1080.",
            )
        )
    missing = inspection.get("missing_footage") or []
    if missing:
        warnings.append(
            CompatibilityIssue(
                "warning",
                "missing_footage",
                "Inspection reports missing footage: " + ", ".join(map(str, missing[:5])),
            )
        )
    return warnings


def _confidence(
    mapping_report: TemplateMappingValidationReport,
    inspection: dict | None,
    issues: list[CompatibilityIssue],
) -> float:
    score = 0.95
    if inspection is None or inspection.get("status") == "dry_run":
        score -= 0.45
    score -= 0.2 * len([issue for issue in issues if issue.level == "blocking"])
    score -= 0.05 * len([issue for issue in issues if issue.level == "warning"])
    if not mapping_report.ok:
        score -= 0.2
    return max(0.0, min(1.0, round(score, 2)))


def _load_inspection(package: TemplatePackage) -> dict | None:
    path = package.root / "cache" / "inspection.json"
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _dedupe_issues(issues: list[CompatibilityIssue]) -> list[CompatibilityIssue]:
    seen: set[tuple[str, str, str]] = set()
    deduped: list[CompatibilityIssue] = []
    for issue in issues:
        key = (issue.level, issue.code, issue.message)
        if key in seen:
            continue
        seen.add(key)
        deduped.append(issue)
    return deduped
