from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from obify.core.characters import CharacterStatusReport, inspect_character_status
from obify.core.manifest import load_manifest
from obify.core.quality import default_quality_report_path
from obify.core.publishability import (
    default_publishability_report_path,
    inspect_publishability,
    write_publishability_report,
)
from obify.core.render_summary import (
    RenderSummaryError,
    assert_render_summary_current,
)
from obify.core.run_context import utc_now_iso
from obify.generation.cost import timing_mode_from_sources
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
        "after_effects_render_report_path": "cache/ae/render-report.json",
        "qa_report_path": "cache/qa/report.json",
        "publishability_report_path": "cache/qa/publishability.json",
        "voiceover_timing_path": "cache/timing/voiceover.json",
        "character_registry_path": "inputs/references/characters.yaml",
    }

    plan_status = inspect_plan_status(video_dir)
    checks.extend(_plan_checks(plan_status))

    generation_summary = _load_json(generation_summary_path(video_dir))
    checks.extend(_generation_checks(video_dir, generation_summary))
    checks.extend(_generation_timing_checks(video_dir, generation_summary))
    artifacts["generation"] = _generation_artifacts(generation_summary)

    character_usage = _manifest_character_usage(video_dir)
    character_report, character_error = _load_character_status(video_dir)
    checks.extend(_character_reference_checks(
        video_dir,
        character_report,
        character_usage,
        registry_error=character_error,
    ))
    artifacts["character_references"] = _character_reference_artifacts(
        character_report,
        character_usage,
        registry_error=character_error,
    )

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
    checks.extend(_after_effects_render_checks(video_dir, render_summary))
    artifacts["after_effects_render"] = _after_effects_render_artifacts(
        video_dir,
        render_summary,
    )

    qa_report = _load_json(default_quality_report_path(video_dir))
    checks.extend(_qa_checks(video_dir, qa_report, render_summary))
    artifacts["qa"] = _qa_artifacts(qa_report)

    publishability = inspect_publishability(video_dir)
    write_publishability_report(publishability)
    checks.extend(_publishability_checks(video_dir, publishability.to_dict()))
    artifacts["publishability"] = _publishability_artifacts(publishability.to_dict())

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
            "plan",
            status.plan_exists,
            (
                "current plan found"
                if status.plan_exists
                else "plan is missing"
            ),
            f"obify plan {video_dir}" if not status.plan_exists else None,
        ),
        ProductionCheck(
            "manifest_provenance",
            status.ok_for_generation,
            (
                "manifest was compiled from the current plan"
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
        f"{int(summary.get('total_jobs') or len(jobs))} job(s), ~${float(summary.get('estimated_total_usd') or 0.0):.4f} estimated",
    )]


def _generation_timing_checks(video_dir: Path, summary: dict[str, Any] | None) -> list[ProductionCheck]:
    if summary is None:
        return []
    timing_sources = _generation_timing_sources(summary)
    if not timing_sources:
        return [ProductionCheck(
            "generation_timing",
            True,
            "no timed generated assets require a locked voiceover duration",
        )]
    timing_mode = timing_mode_from_sources(timing_sources)
    if timing_mode == "measured_voiceover":
        return [ProductionCheck(
            "generation_timing",
            True,
            "timed generation was locked to measured voiceover duration",
        )]
    if timing_mode == "mixed":
        detail = "timed generation mixed measured voiceover timing with hint-based durations"
    else:
        detail = f"timed generation used {timing_mode}-based durations"
    return [ProductionCheck(
        "generation_timing",
        False,
        detail,
        f"obify generate all {video_dir} --force",
    )]


def _character_reference_checks(
    video_dir: Path,
    report: CharacterStatusReport | None,
    usage: dict[str, tuple[str, ...]],
    *,
    registry_error: str | None = None,
) -> list[ProductionCheck]:
    used_ids = sorted({character for characters in usage.values() for character in characters})
    if not used_ids:
        return [ProductionCheck(
            "character_references",
            True,
            "no manifest scenes require locked character references",
        )]
    if report is None:
        return [ProductionCheck(
            "character_references",
            False,
            registry_error or "character registry could not be inspected",
            f"obify characters status {video_dir}",
        )]

    by_id = {item.id: item for item in report.characters}
    missing = [character_id for character_id in used_ids if character_id not in by_id]
    blocked = [item for item in by_id.values() if item.id in used_ids and not item.ready]
    if missing:
        return [ProductionCheck(
            "character_references",
            False,
            "missing character registry entries: " + ", ".join(missing),
            f"obify characters sync {video_dir}",
        )]
    if blocked:
        first_next = next((item.next_command for item in blocked if item.next_command), None)
        return [ProductionCheck(
            "character_references",
            False,
            "unapproved or missing character references: "
            + ", ".join(item.id for item in blocked),
            first_next or f"obify characters status {video_dir}",
        )]
    return [ProductionCheck(
        "character_references",
        True,
        f"{len(used_ids)} character reference(s) ready",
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
    timing_sources = _generation_timing_sources(summary)
    return {
        "run_id": summary.get("run_id"),
        "generated_at": summary.get("generated_at"),
        "ok": bool(summary.get("ok")),
        "total_jobs": summary.get("total_jobs"),
        "counts": summary.get("counts"),
        "estimated_total_usd": summary.get("estimated_total_usd"),
        "timing_mode": timing_mode_from_sources(timing_sources),
        "timing_sources": sorted(timing_sources),
    }


def _character_reference_artifacts(
    report: CharacterStatusReport | None,
    usage: dict[str, tuple[str, ...]],
    *,
    registry_error: str | None = None,
) -> dict[str, Any]:
    used_ids = {character for characters in usage.values() for character in characters}
    characters = []
    if report is not None:
        characters = [
            {
                "id": item.id,
                "name": item.name,
                "lock_strength": item.lock_strength,
                "approved": item.approved,
                "reference_images": list(item.reference_images),
                "missing_reference_images": list(item.missing_reference_images),
                "ready": item.ready,
                "used": item.id in used_ids,
                "next_command": item.next_command,
            }
            for item in report.characters
        ]
    used_ready = (
        report is not None
        and all(
            item.ready
            for item in report.characters
            if item.id in used_ids
        )
        and used_ids.issubset({item.id for item in report.characters})
    )
    return {
        "registry_path": (
            _relative_to_video(report.registry_path, report.video_dir)
            if report is not None
            else "inputs/references/characters.yaml"
        ),
        "ready": used_ready if used_ids else True,
        "registry_ready": report.ready if report is not None else False,
        "error": registry_error,
        "usage": [
            {"scene_id": scene_id, "characters": list(characters)}
            for scene_id, characters in sorted(usage.items())
        ],
        "characters": characters,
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
        "cue_alignment": summary.get("cue_alignment"),
    }


def _after_effects_render_checks(
    video_dir: Path,
    summary: dict[str, Any] | None,
) -> list[ProductionCheck]:
    if not summary or summary.get("renderer") not in {"after_effects", "AfterEffectsRenderer"}:
        return []
    report = _load_json(video_dir / "cache" / "ae" / "render-report.json")
    if report is None:
        return [ProductionCheck(
            "after_effects_render",
            False,
            "After Effects render report is missing",
            f"obify build {video_dir} --renderer after_effects --force",
        )]
    if report.get("status") != "succeeded":
        errors = report.get("errors") or []
        failures = report.get("failures") or []
        failure_codes = [str(item.get("code")) for item in failures[:3] if isinstance(item, dict) and item.get("code")]
        detail = (
            "After Effects render failed: " + ", ".join(failure_codes)
            if failure_codes
            else "; ".join(str(error) for error in errors[:3]) or "After Effects render failed"
        )
        return [ProductionCheck(
            "after_effects_render",
            False,
            detail,
            f"obify build {video_dir} --renderer after_effects --force",
        )]
    return [ProductionCheck(
        "after_effects_render",
        True,
        f"template {report.get('template_id') or 'unknown'} rendered through After Effects",
    )]


def _after_effects_render_artifacts(
    video_dir: Path,
    summary: dict[str, Any] | None,
) -> dict[str, Any] | None:
    if not summary or summary.get("renderer") not in {"after_effects", "AfterEffectsRenderer"}:
        return None
    report = _load_json(video_dir / "cache" / "ae" / "render-report.json")
    if report is None:
        return {"report_path": "cache/ae/render-report.json", "status": "missing"}
    return {
        "report_path": "cache/ae/render-report.json",
        "status": report.get("status"),
        "template_id": report.get("template_id"),
        "render_mode": report.get("render_mode"),
        "passes": report.get("passes") or [],
        "adapter": report.get("adapter"),
        "smoke": report.get("smoke"),
        "failures": report.get("failures") or [],
        "repair_attempts": report.get("repair_attempts") or [],
        "config_path": _relative_to_video(Path(report["config_path"]), video_dir)
        if report.get("config_path")
        else None,
        "output_path": _relative_to_video(Path(report["output_path"]), video_dir)
        if report.get("output_path")
        else None,
        "errors": report.get("errors") or [],
    }


def _qa_artifacts(report: dict[str, Any] | None) -> dict[str, Any] | None:
    if report is None:
        return None
    return {
        "ok": bool(report.get("ok")),
        "summary": report.get("summary"),
        "created_at": report.get("created_at"),
        "output_path": report.get("output_path"),
        "creative": report.get("creative"),
        "cue_alignment": (
            report.get("production", {}).get("cue_alignment")
            if isinstance(report.get("production"), dict)
            else None
        ),
    }


def _publishability_checks(
    video_dir: Path,
    report: dict[str, Any] | None,
) -> list[ProductionCheck]:
    if report is None:
        return [ProductionCheck(
            "publishability",
            False,
            "publishability report is missing",
            f"obify production report {video_dir}",
        )]
    if not bool(report.get("ok")):
        return [ProductionCheck(
            "publishability",
            False,
            report.get("summary") or "publishability has blocking failures",
            report.get("next_command") or f"obify production report {video_dir}",
        )]
    return [ProductionCheck(
        "publishability",
        True,
        report.get("summary") or "publishability passed",
    )]


def _publishability_artifacts(report: dict[str, Any] | None) -> dict[str, Any] | None:
    if report is None:
        return None
    return {
        "ok": bool(report.get("ok")),
        "summary": report.get("summary"),
        "created_at": report.get("created_at"),
        "content_mode": report.get("content_mode"),
        "format_profile": report.get("format_profile"),
        "report_path": "cache/qa/publishability.json",
        "errors": report.get("errors"),
        "warnings": report.get("warnings"),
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


def _generation_timing_sources(summary: dict[str, Any]) -> set[str]:
    sources: set[str] = set()
    for job in summary.get("jobs") or summary.get("outputs") or []:
        if not isinstance(job, dict):
            continue
        if job.get("asset_type") not in {"motion", "music", "sfx"}:
            continue
        if job.get("status") not in {"succeeded", "cached", "skipped"}:
            continue
        value = job.get("timing_source")
        if value is None:
            params = job.get("params")
            if isinstance(params, dict):
                value = params.get("timing_source")
        if value is not None:
            sources.add(str(value))
    return sources


def _load_character_status(video_dir: Path) -> tuple[CharacterStatusReport | None, str | None]:
    try:
        return inspect_character_status(video_dir), None
    except Exception as exc:
        return None, str(exc)


def _manifest_character_usage(video_dir: Path) -> dict[str, tuple[str, ...]]:
    try:
        manifest = load_manifest(video_dir / "manifest.yaml")
    except Exception:
        return {}
    usage: dict[str, tuple[str, ...]] = {}
    for scene in manifest.scenes:
        characters = _dedupe(
            list(scene.characters)
            + (list(scene.still.characters) if scene.still is not None else [])
        )
        if characters:
            usage[scene.id] = tuple(characters)
    return usage


def _dedupe(values: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if value not in seen:
            result.append(value)
            seen.add(value)
    return result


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
