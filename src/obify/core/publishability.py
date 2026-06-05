from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import yaml

from obify.core.quality import default_quality_report_path
from obify.core.render_summary import (
    RenderSummaryError,
    assert_render_summary_current,
    default_render_summary_path,
)
from obify.core.run_context import utc_now_iso


@dataclass(frozen=True)
class PublishabilityIssue:
    level: str
    check: str
    message: str
    next_command: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {key: value for key, value in asdict(self).items() if value is not None}


@dataclass(frozen=True)
class PublishabilityReport:
    video_dir: Path
    content_mode: str
    format_profile: str
    issues: tuple[PublishabilityIssue, ...] = ()
    artifacts: dict[str, Any] = field(default_factory=dict)

    @property
    def errors(self) -> tuple[PublishabilityIssue, ...]:
        return tuple(item for item in self.issues if item.level == "error")

    @property
    def warnings(self) -> tuple[PublishabilityIssue, ...]:
        return tuple(item for item in self.issues if item.level == "warning")

    @property
    def ok(self) -> bool:
        return not self.errors

    @property
    def next_command(self) -> str | None:
        for issue in self.errors:
            if issue.next_command:
                return issue.next_command
        return None

    def summary(self) -> str:
        if self.ok and not self.warnings:
            return f"publishable for {self.content_mode}"
        if self.ok:
            return (
                f"publishable for {self.content_mode} with "
                f"{len(self.warnings)} warning(s)"
            )
        return (
            f"not publishable for {self.content_mode}: "
            f"{len(self.errors)} error(s), {len(self.warnings)} warning(s)"
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": 1,
            "created_at": utc_now_iso(),
            "video_dir": str(self.video_dir),
            "content_mode": self.content_mode,
            "format_profile": self.format_profile,
            "ok": self.ok,
            "summary": self.summary(),
            "next_command": self.next_command,
            "errors": len(self.errors),
            "warnings": len(self.warnings),
            "artifacts": self.artifacts,
            "issues": [issue.to_dict() for issue in self.issues],
        }


def default_publishability_report_path(video_dir: Path) -> Path:
    return Path(video_dir) / "cache" / "qa" / "publishability.json"


def inspect_publishability(video_dir: Path) -> PublishabilityReport:
    video_dir = Path(video_dir)
    frontmatter = _script_frontmatter(video_dir / "script.md")
    content_mode = _text(frontmatter.get("content_mode")) or "documentary"
    format_profile = _text(frontmatter.get("format_profile")) or "long_form_narrative"
    issues: list[PublishabilityIssue] = []
    artifacts = _artifact_paths(video_dir)

    _check_required_artifacts(video_dir, issues)
    render_summary = _check_render_provenance(video_dir, issues)
    qa_report = _check_quality_report(video_dir, render_summary, issues)
    _check_generation_outputs(video_dir, issues)
    _check_presentation_profile(video_dir, content_mode, issues)
    _check_timeline_alignment(video_dir, render_summary, issues)

    if content_mode == "news":
        _check_news_publishability(video_dir, frontmatter, issues)
    else:
        _check_narrative_publishability(video_dir, issues)

    artifacts.update(
        {
            "render": _render_artifacts(render_summary),
            "qa": _qa_artifacts(qa_report),
            "profile": {
                "content_mode": content_mode,
                "format_profile": format_profile,
            },
        }
    )
    return PublishabilityReport(
        video_dir=video_dir,
        content_mode=content_mode,
        format_profile=format_profile,
        issues=tuple(issues),
        artifacts=artifacts,
    )


def write_publishability_report(
    report: PublishabilityReport,
    path: Path | None = None,
) -> Path:
    path = path or default_publishability_report_path(report.video_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(report.to_dict(), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return path


def _artifact_paths(video_dir: Path) -> dict[str, Any]:
    return {
        "script_path": "script.md",
        "plan_path": "cache/planning/plan.json",
        "manifest_path": "manifest.yaml",
        "presentation_plan_path": "cache/presentation/plan.json",
        "timeline_path": "cache/timeline/timeline.json",
        "render_summary_path": "cache/render/summary.json",
        "qa_report_path": "cache/qa/report.json",
        "publishability_report_path": "cache/qa/publishability.json",
        "editorial_verification_path": "cache/editorial/verification.json",
        "media_resolution_path": "cache/media/resolution.json",
        "generation_summary_path": "cache/generation/summary.json",
    }


def _check_required_artifacts(video_dir: Path, issues: list[PublishabilityIssue]) -> None:
    required = {
        "script": "script.md",
        "plan": "cache/planning/plan.json",
        "manifest": "manifest.yaml",
        "presentation_plan": "cache/presentation/plan.json",
        "timeline": "cache/timeline/timeline.json",
        "render_provenance": "cache/render/summary.json",
        "technical_qa": "cache/qa/report.json",
    }
    commands = {
        "script": f"obify create video <channel> {video_dir.name}",
        "plan": f"obify plan {video_dir}",
        "manifest": f"obify manifest compile {video_dir} --force",
        "presentation_plan": f"obify presentation compile {video_dir}",
        "timeline": f"obify timeline compile {video_dir}",
        "render_provenance": f"obify build {video_dir}",
        "technical_qa": f"obify qa {video_dir}",
    }
    for check, relative in required.items():
        if not (video_dir / relative).exists():
            _issue(
                issues,
                "error",
                check,
                f"{relative} is missing",
                next_command=commands.get(check),
            )


def _check_render_provenance(
    video_dir: Path,
    issues: list[PublishabilityIssue],
) -> dict[str, Any] | None:
    try:
        return assert_render_summary_current(video_dir)
    except RenderSummaryError as exc:
        _issue(
            issues,
            "error",
            "render_provenance",
            str(exc),
            next_command=f"obify build {video_dir}",
        )
        return _load_json(default_render_summary_path(video_dir))


def _check_quality_report(
    video_dir: Path,
    render_summary: dict[str, Any] | None,
    issues: list[PublishabilityIssue],
) -> dict[str, Any] | None:
    report = _load_json(default_quality_report_path(video_dir))
    if report is None:
        return None
    if not bool(report.get("ok")):
        _issue(
            issues,
            "error",
            "technical_qa",
            report.get("summary") or "technical QA has blocking failures",
            next_command=f"obify qa {video_dir}",
        )
    production = report.get("production")
    if render_summary and isinstance(production, dict):
        if production.get("manifest_hash") != render_summary.get("manifest_hash"):
            _issue(
                issues,
                "error",
                "technical_qa",
                "technical QA report is stale for the current render",
                next_command=f"obify qa {video_dir}",
            )
    return report


def _check_generation_outputs(video_dir: Path, issues: list[PublishabilityIssue]) -> None:
    summary = _load_json(video_dir / "cache" / "generation" / "summary.json")
    if summary is None:
        _issue(
            issues,
            "error",
            "generated_assets",
            "cache/generation/summary.json is missing",
            next_command=f"obify generate all {video_dir}",
        )
        return
    if not bool(summary.get("ok")):
        _issue(
            issues,
            "error",
            "generated_assets",
            "generation summary reports failed jobs",
            next_command=f"obify generate all {video_dir}",
        )
    missing: list[str] = []
    for job in summary.get("jobs") or summary.get("outputs") or []:
        if not isinstance(job, dict):
            continue
        if job.get("status") not in {"succeeded", "cached"}:
            continue
        output_path = _resolve_video_relative(video_dir, job.get("output_path"))
        if output_path is not None and not output_path.exists():
            missing.append(_relative_to_video(output_path, video_dir))
    if missing:
        _issue(
            issues,
            "error",
            "generated_assets",
            "missing generated output(s): " + ", ".join(missing[:3]),
            next_command=f"obify generate all {video_dir}",
        )


def _check_presentation_profile(
    video_dir: Path,
    content_mode: str,
    issues: list[PublishabilityIssue],
) -> None:
    plan = _load_json(video_dir / "cache" / "presentation" / "plan.json")
    if plan is None:
        return
    family = _text(plan.get("template_family"))
    expected = "news" if content_mode == "news" else "documentary"
    if family and family != expected:
        _issue(
            issues,
            "error",
            "presentation_profile",
            f"presentation template_family {family!r} does not match {content_mode!r}",
            next_command=f"obify presentation compile {video_dir}",
        )


def _check_timeline_alignment(
    video_dir: Path,
    render_summary: dict[str, Any] | None,
    issues: list[PublishabilityIssue],
) -> None:
    timeline = _load_json(video_dir / "cache" / "timeline" / "timeline.json")
    if timeline is None:
        return
    if render_summary is None:
        return
    timeline_duration = _float_or_none(timeline.get("duration_sec"))
    render_duration = _float_or_none(render_summary.get("output_duration_sec"))
    if (
        timeline_duration is not None
        and render_duration is not None
        and abs(timeline_duration - render_duration) > 0.5
    ):
        _issue(
            issues,
            "error",
            "timeline_alignment",
            (
                f"timeline duration {timeline_duration:.3f}s does not align with "
                f"render duration {render_duration:.3f}s"
            ),
            next_command=f"obify timeline compile {video_dir}",
        )


def _check_news_publishability(
    video_dir: Path,
    frontmatter: dict[str, Any],
    issues: list[PublishabilityIssue],
) -> None:
    verification = _load_json(video_dir / "cache" / "editorial" / "verification.json")
    if verification is None:
        _issue(
            issues,
            "error",
            "editorial_verification",
            "cache/editorial/verification.json is missing for news",
            next_command=f"obify develop {video_dir / 'script.md'}",
        )
    elif not bool(verification.get("ok")):
        _issue(
            issues,
            "error",
            "editorial_verification",
            "editorial verification did not pass",
            next_command=f"obify develop {video_dir / 'script.md'}",
        )
    elif not verification.get("checked_claim_ids"):
        _issue(
            issues,
            "error",
            "citations",
            "news verification did not preserve checked claim ids",
            next_command=f"obify develop {video_dir / 'script.md'}",
        )

    if not _text(frontmatter.get("reporting_cutoff")):
        _issue(
            issues,
            "error",
            "reporting_cutoff",
            "news publishability requires reporting_cutoff in script.md frontmatter",
        )

    media = _load_json(video_dir / "cache" / "media" / "resolution.json")
    if media is None:
        _issue(
            issues,
            "error",
            "media_rights",
            "cache/media/resolution.json is missing for news",
            next_command=f"obify develop {video_dir / 'script.md'}",
        )
    else:
        if not bool(media.get("ok")):
            _issue(issues, "error", "media_rights", "media resolution did not pass")
        unresolved = [
            item.get("id")
            for item in media.get("candidates") or []
            if isinstance(item, dict) and item.get("decision") == "review_required"
        ]
        if unresolved:
            _issue(
                issues,
                "error",
                "media_rights",
                "media candidates still require usage decisions: "
                + ", ".join(str(item) for item in unresolved[:3]),
            )

    _check_news_visual_labels(video_dir, issues)
    _check_news_source_overlays(video_dir, issues)


def _check_news_visual_labels(
    video_dir: Path,
    issues: list[PublishabilityIssue],
) -> None:
    plan = _load_json(video_dir / "cache" / "planning" / "plan.json")
    if plan is None:
        return
    unlabeled: list[str] = []
    for scene in plan.get("scenes") or []:
        if not isinstance(scene, dict):
            continue
        scene_id = _text(scene.get("id")) or "unknown"
        for index, clip in enumerate(scene.get("visual_clips") or [], start=1):
            if not isinstance(clip, dict):
                continue
            if clip.get("source_path"):
                continue
            media_usage = _text(clip.get("media_usage"))
            if media_usage and media_usage != "illustrative_generation":
                unlabeled.append(f"{scene_id} clip {index}")
    if unlabeled:
        _issue(
            issues,
            "error",
            "generated_visual_labeling",
            "generated news visuals must be labeled illustrative_generation: "
            + ", ".join(unlabeled[:3]),
        )


def _check_news_source_overlays(
    video_dir: Path,
    issues: list[PublishabilityIssue],
) -> None:
    plan = _load_json(video_dir / "cache" / "presentation" / "plan.json")
    if plan is None:
        return
    events = [item for item in plan.get("events") or [] if isinstance(item, dict)]
    if not any(item.get("component") == "source_lower_third" for item in events):
        _issue(
            issues,
            "error",
            "source_overlays",
            "news presentation requires at least one source_lower_third event",
            next_command=f"obify presentation compile {video_dir}",
        )


def _check_narrative_publishability(
    video_dir: Path,
    issues: list[PublishabilityIssue],
) -> None:
    development_qa = _load_json(video_dir / "cache" / "planning" / "development.qa.json")
    if development_qa is not None and development_qa.get("errors"):
        _issue(
            issues,
            "error",
            "development_qa",
            "development QA has unresolved errors",
            next_command=f"obify develop {video_dir / 'script.md'}",
        )
    presentation_qa = _load_json(video_dir / "cache" / "presentation" / "qa.json")
    if presentation_qa is not None and not bool(presentation_qa.get("ok")):
        _issue(
            issues,
            "error",
            "presentation_qa",
            presentation_qa.get("summary") or "presentation QA did not pass",
            next_command=f"obify presentation compile {video_dir}",
        )


def _script_frontmatter(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    lines = path.read_text(encoding="utf-8").splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    for index, line in enumerate(lines[1:], start=1):
        if line.strip() == "---":
            try:
                parsed = yaml.safe_load("\n".join(lines[1:index])) or {}
            except yaml.YAMLError:
                return {}
            return parsed if isinstance(parsed, dict) else {}
    return {}


def _load_json(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def _render_artifacts(summary: dict[str, Any] | None) -> dict[str, Any] | None:
    if summary is None:
        return None
    return {
        "run_id": summary.get("run_id"),
        "renderer": summary.get("renderer"),
        "rendered_at": summary.get("rendered_at"),
        "manifest_hash": summary.get("manifest_hash"),
        "plan_hash": summary.get("plan_hash"),
        "output_path": summary.get("output_path"),
    }


def _qa_artifacts(report: dict[str, Any] | None) -> dict[str, Any] | None:
    if report is None:
        return None
    return {
        "ok": bool(report.get("ok")),
        "summary": report.get("summary"),
        "created_at": report.get("created_at"),
        "output_path": report.get("output_path"),
    }


def _resolve_video_relative(video_dir: Path, value: Any) -> Path | None:
    if not isinstance(value, str) or not value.strip():
        return None
    path = Path(value)
    return path if path.is_absolute() else video_dir / path


def _relative_to_video(path: Path, video_dir: Path) -> str:
    try:
        return path.resolve().relative_to(video_dir.resolve()).as_posix()
    except ValueError:
        return str(path)


def _float_or_none(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _text(value: Any) -> str | None:
    if isinstance(value, str):
        return value.strip() or None
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return None


def _issue(
    issues: list[PublishabilityIssue],
    level: str,
    check: str,
    message: str,
    *,
    next_command: str | None = None,
) -> None:
    issues.append(
        PublishabilityIssue(
            level=level,
            check=check,
            message=message,
            next_command=next_command,
        )
    )
