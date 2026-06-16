from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from obify.templates.models import TemplatePackage


SECURITY_REPORT_NAME = "security-report.json"
SCRIPT_SUFFIXES = {".jsx", ".jsxbin", ".js", ".mjs", ".cjs", ".bat", ".cmd", ".ps1", ".sh"}
IGNORED_DIRS = {"cache", ".git", "__pycache__"}


@dataclass(frozen=True)
class TemplateSecurityIssue:
    level: Literal["warning", "info"]
    code: str
    message: str
    path: str | None = None

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "level": self.level,
            "code": self.code,
            "message": self.message,
        }
        if self.path:
            data["path"] = self.path
        return data


@dataclass(frozen=True)
class TemplateSecurityReport:
    package_id: str
    report_path: Path
    trust: dict[str, Any]
    script_files: tuple[Path, ...]
    expression_layers: tuple[dict[str, Any], ...]
    issues: tuple[TemplateSecurityIssue, ...]

    @property
    def warnings(self) -> tuple[TemplateSecurityIssue, ...]:
        return tuple(issue for issue in self.issues if issue.level == "warning")

    @property
    def ok(self) -> bool:
        return not self.warnings

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": 1,
            "package_id": self.package_id,
            "ok": self.ok,
            "trust": self.trust,
            "script_files": [str(path) for path in self.script_files],
            "expression_layers": list(self.expression_layers),
            "issues": [issue.to_dict() for issue in self.issues],
        }


def assess_template_security(package: TemplatePackage, *, write_report: bool = True) -> TemplateSecurityReport:
    trust = package.manifest.trust.model_dump()
    script_files = tuple(_iter_script_files(package.root))
    expression_layers = tuple(_load_expression_layers(package.root))
    issues: list[TemplateSecurityIssue] = []

    if not package.manifest.trust.reviewed:
        issues.append(
            TemplateSecurityIssue(
                level="warning",
                code="template_not_reviewed",
                message="Template trust.reviewed is false; review the downloaded AE project before rendering.",
            )
        )
    if not package.manifest.trust.source:
        issues.append(
            TemplateSecurityIssue(
                level="warning",
                code="template_source_missing",
                message="Template trust.source is missing; record where the template came from.",
            )
        )
    if not package.manifest.trust.license_confirmed:
        issues.append(
            TemplateSecurityIssue(
                level="warning",
                code="license_not_confirmed",
                message="Template trust.license_confirmed is false; confirm your right to use the AE project, fonts, media, and plugins.",
            )
        )
    if not package.manifest.trust.user_supplied:
        issues.append(
            TemplateSecurityIssue(
                level="warning",
                code="template_not_user_supplied",
                message="Template trust.user_supplied is false; Obify should not redistribute third-party AE template assets.",
            )
        )

    for path in script_files:
        issues.append(
            TemplateSecurityIssue(
                level="warning",
                code="script_file_present",
                message="Template package contains a script-like file. Do not execute external scripts outside AE without explicit review.",
                path=str(path.relative_to(package.root)),
            )
        )

    for layer in expression_layers:
        layer_path = "/".join(
            str(part)
            for part in (layer.get("comp"), layer.get("name"))
            if part is not None and str(part)
        )
        issues.append(
            TemplateSecurityIssue(
                level="warning",
                code="expression_layer_present",
                message="Template inspection found AE expressions; verify plugin and script behavior before production rendering.",
                path=layer_path or None,
            )
        )

    if not (package.root / "cache" / "layer-index.json").exists():
        issues.append(
            TemplateSecurityIssue(
                level="info",
                code="inspection_not_run",
                message="No layer-index cache was found; run `obify ae template inspect <template>` to detect expression layers.",
            )
        )

    report_path = package.root / "cache" / SECURITY_REPORT_NAME
    report = TemplateSecurityReport(
        package_id=package.id,
        report_path=report_path,
        trust=trust,
        script_files=script_files,
        expression_layers=expression_layers,
        issues=tuple(issues),
    )
    if write_report:
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(report.to_dict(), indent=2), encoding="utf-8")
    return report


def _iter_script_files(root: Path) -> list[Path]:
    files: list[Path] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        try:
            rel_parts = path.relative_to(root).parts
        except ValueError:
            continue
        if any(part in IGNORED_DIRS for part in rel_parts[:-1]):
            continue
        if path.suffix.lower() in SCRIPT_SUFFIXES:
            files.append(path)
    return files


def _load_expression_layers(root: Path) -> list[dict[str, Any]]:
    layer_index_path = root / "cache" / "layer-index.json"
    if not layer_index_path.exists():
        return []
    try:
        data = json.loads(layer_index_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    layers = data.get("expression_layers") or []
    return [layer for layer in layers if isinstance(layer, dict)]
