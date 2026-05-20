from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from obify.core.quality import default_quality_report_path
from obify.core.render_summary import (
    RenderSummaryError,
    assert_render_summary_current,
)
from obify.core.run_context import utc_now_iso
from obify.generation.report import generation_summary_path
from obify.planning.review import PlanStatus, inspect_plan_status


@dataclass(frozen=True)
class ProductionCheck:
    name: str
    ok: bool
    detail: str
    next_command: str | None = None

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "name": self.name,
            "ok": self.ok,
            "detail": self.detail,
        }
        if self.next_command:
            data["next_command"] = self.next_command
        return data


@dataclass(frozen=True)
class ProductionStatus:
    video_dir: Path
    ok: bool
    checks: tuple[ProductionCheck, ...]
    artifacts: dict[str, Any]

    @property
    def next_command(self) -> str | None:
        for check in self.checks:
            if not check.ok and check.next_command:
                return check.next_command
        return None

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": 1,
            "created_at": utc_now_iso(),
            "video_dir": str(self.video_dir),
            "ok": self.ok,
            "next_command": self.next_command,
            "checks": [check.to_dict() for check in self.checks],
            "artifacts": self.artifacts,
        }


def default_production_report_path(video_dir: Path) -> Path:
    return Path(video_dir) / "cache" / "production" / "report.json"


def inspect_production_status(video_dir: Path) -> ProductionStatus:
    video_dir = Path(video_dir)
    checks: list[ProductionCheck] = []
    artifacts: dict[str, Any] = {
        "script_path": "script.md",
        "plan_path": "cache/planning/plan.json",
        "approval_path": "cache/planning/approved.json",
        "manifest_path": "manifest.yaml",
        "generation_summary_path": "cache/generation/summary.json",
        "render_summary_path": "cache/render/summary.json",
        "qa_report_path": "cache/qa/report.json",
    }

    plan_status = inspect_plan_status(video_dir)
    checks.extend(_plan_checks(plan_status))

    generation_summary = _load_json(generation_summary_path(video_dir))
    checks.extend(_generation_checks(video_dir, generation_summary))
    artifacts["generation"] = _generation_artifacts(generation_summary)

    render_summary, render_error = _load_current_render_summary(video_dir)
    if render_summary is None:
        checks.append(ProductionCheck(
            "render_current",
            False,
            render_error or "render summary is missing or stale",
            f"obify build {video_dir}",
        ))
    else:
        checks.append(ProductionCheck(
            "render_current",
            True,
            _render_detail(render_summary),
        ))
    artifacts["render"] = _render_artifacts(render_summary)

    qa_report = _load_json(default_quality_report_path(video_dir))
    checks.extend(_qa_checks(video_dir, qa_report, render_summary))
    artifacts["qa"] = _qa_artifacts(qa_report)

    output_ok, output_detail = _output_status(video_dir, render_summary)
    checks.append(ProductionCheck(
        "final_output",
        output_ok,
        output_detail,
        f"obify build {video_dir}" if not output_ok else None,
    ))

    ok = all(check.ok for check in checks)
    return ProductionStatus(
        video_dir=video_dir,
        ok=ok,
        checks=tuple(checks),
        artifacts=artifacts,
    )


def write_production_report(status: ProductionStatus, path: Path | None = None) -> Path:
    path = path or default_production_report_path(status.video_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(status.to_dict(), indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def _plan_checks(status: PlanStatus) -> list[ProductionCheck]:
    video_dir = status.video_dir
    checks = [
        ProductionCheck(
            "script",
            status.script_exists,
            "script.md found" if status.script_exists else "script.md is missing",
            f"obify create video <channel> {video_dir.name}" if not status.script_exists else None,
        ),
        ProductionCheck(
            "plan_approved",
            status.plan_exists and status.approved,
            (
                "current approved plan found"
                if status.plan_exists and status.approved
                else "plan is missing, unapproved, or approval is stale"
            ),
            f"obify plan {video_dir}" if not status.plan_exists else f"obify plan approve {video_dir}",
        ),
        ProductionCheck(
            "manifest_provenance",
            status.ok_for_generation,
            (
                "manifest was compiled from the approved plan"
                if status.ok_for_generation
                else "; ".join(issue.message for issue in status.issues if issue.level == "error")
            ),
            f"obify manifest compile {video_dir} --force" if not status.ok_for_generation else None,
        ),
    ]
    return checks


def _generation_checks(video_dir: Path, summary: dict[str, Any] | None) -> list[ProductionCheck]:
    if summary is None:
        return [ProductionCheck(
            "generation",
            False,
            "generation summary is missing",
            f"obify generate all {video_dir}",
        )]
    if not bool(summary.get("ok")):
        return [ProductionCheck(
            "generation",
            False,
            "generation summary reports failed jobs",
            f"obify generate all {video_dir}",
        )]
    jobs = summary.get("jobs") or summary.get("outputs") or []
    missing = _missing_generated_outputs(video_dir, jobs)
    if missing:
        return [ProductionCheck(
            "generation",
            False,
            f"missing generated output(s): {', '.join(missing[:3])}",
            f"obify generate all {video_dir}",
        )]
    return [ProductionCheck(
        "generation",
        True,
        f"{int(summary.get('total_jobs') or len(jobs))} job(s), ${float(summary.get('estimated_total_usd') or 0.0):.4f} estimated",
    )]


def _qa_checks(
    video_dir: Path,
    report: dict[str, Any] | None,
    render_summary: dict[str, Any] | None,
) -> list[ProductionCheck]:
    if report is None:
        return [ProductionCheck(
            "qa",
            False,
            "QA report is missing",
            f"obify qa {video_dir}",
        )]
    if not bool(report.get("ok")):
        return [ProductionCheck(
            "qa",
            False,
            report.get("summary") or "QA report has blocking failures",
            f"obify qa {video_dir}",
        )]
    production = report.get("production")
    if render_summary and isinstance(production, dict):
        if production.get("manifest_hash") != render_summary.get("manifest_hash"):
            return [ProductionCheck(
                "qa",
                False,
                "QA report is stale for the current render summary",
                f"obify qa {video_dir}",
            )]
    return [ProductionCheck(
        "qa",
        True,
        report.get("summary") or "QA report passed",
    )]


def _load_current_render_summary(video_dir: Path) -> tuple[dict[str, Any] | None, str | None]:
    try:
        return assert_render_summary_current(video_dir), None
    except RenderSummaryError as exc:
        return None, str(exc)


def _output_status(video_dir: Path, render_summary: dict[str, Any] | None) -> tuple[bool, str]:
    if not render_summary:
        return False, "final output cannot be verified without a current render summary"
    output_path = _resolve_video_relative(video_dir, render_summary.get("output_path"))
    if output_path is None:
        return False, "render summary has no output_path"
    if not output_path.exists():
        return False, f"missing: {_relative_to_video(output_path, video_dir)}"
    return True, f"{_relative_to_video(output_path, video_dir)} ({output_path.stat().st_size} bytes)"


def _missing_generated_outputs(video_dir: Path, jobs: list[Any]) -> list[str]:
    missing: list[str] = []
    for job in jobs:
        if not isinstance(job, dict):
            continue
        if job.get("status") not in {"succeeded", "cached"}:
            continue
        path = _resolve_video_relative(video_dir, job.get("output_path"))
        if path is not None and not path.exists():
            missing.append(_relative_to_video(path, video_dir))
    return missing


def _generation_artifacts(summary: dict[str, Any] | None) -> dict[str, Any] | None:
    if summary is None:
        return None
    return {
        "run_id": summary.get("run_id"),
        "generated_at": summary.get("generated_at"),
        "ok": bool(summary.get("ok")),
        "total_jobs": summary.get("total_jobs"),
        "counts": summary.get("counts"),
        "estimated_total_usd": summary.get("estimated_total_usd"),
    }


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
        "output_size_bytes": summary.get("output_size_bytes"),
        "output_duration_sec": summary.get("output_duration_sec"),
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


def _render_detail(summary: dict[str, Any]) -> str:
    output = summary.get("output_path") or "unknown output"
    renderer = summary.get("renderer") or "unknown renderer"
    return f"{output} via {renderer}"


def _load_json(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def _resolve_video_relative(video_dir: Path, raw: Any) -> Path | None:
    if not isinstance(raw, str) or not raw:
        return None
    path = Path(raw)
    return path if path.is_absolute() else video_dir / path


def _relative_to_video(path: Path, video_dir: Path) -> str:
    try:
        return path.resolve().relative_to(video_dir.resolve()).as_posix()
    except ValueError:
        return str(path)
