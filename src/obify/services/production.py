from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from obify.core.assembler import assemble
from obify.core.production_status import (
    ProductionStatus,
    inspect_production_status,
    write_production_report,
)
from obify.core.quality import QualityReport, default_quality_report_path, write_quality_report
from obify.core.render_summary import (
    assert_render_summary_current,
    load_render_summary,
    production_metadata_from_render_summary,
)
from obify.core.settings import Settings
from obify.services.projects import resolve_video_path


@dataclass(frozen=True)
class QualityCheckResult:
    video_dir: Path
    report: QualityReport
    report_path: Path


@dataclass(frozen=True)
class ProductionStatusResult:
    video_dir: Path
    status: ProductionStatus
    report_path: Path | None = None


def run_quality_check(
    project: Path,
    *,
    settings: Settings,
    allow_stale_render: bool = False,
) -> QualityCheckResult:
    from obify.core import quality as quality_module

    video_dir = _resolve_production_project(project, settings=settings)
    manifest_path = video_dir / "manifest.yaml"
    if allow_stale_render:
        try:
            render_summary = load_render_summary(video_dir)
        except Exception:
            render_summary = {}
    else:
        render_summary = assert_render_summary_current(video_dir)

    scene_list = assemble(manifest_path, settings=settings)
    output_path = video_dir / "output" / f"{scene_list.slug}.mp4"
    report = quality_module.inspect_output(output_path, scene_list)
    report = type(report)(
        output_path=report.output_path,
        checks=report.checks,
        expected_duration_sec=report.expected_duration_sec,
        actual_duration_sec=report.actual_duration_sec,
        production=(
            production_metadata_from_render_summary(render_summary)
            if render_summary
            else None
        ),
    )
    report_path = write_quality_report(report, default_quality_report_path(video_dir))
    return QualityCheckResult(video_dir=video_dir, report=report, report_path=report_path)


def inspect_final_production_status(
    project: Path,
    *,
    settings: Settings,
) -> ProductionStatusResult:
    video_dir = _resolve_production_project(project, settings=settings)
    status = inspect_production_status(video_dir)
    return ProductionStatusResult(video_dir=video_dir, status=status)


def write_final_production_report(
    project: Path,
    *,
    settings: Settings,
    output_path: Path | None = None,
) -> ProductionStatusResult:
    video_dir = _resolve_production_project(project, settings=settings)
    status = inspect_production_status(video_dir)
    report_path = write_production_report(status, output_path)
    return ProductionStatusResult(video_dir=video_dir, status=status, report_path=report_path)


def _resolve_production_project(project: Path, *, settings: Settings) -> Path:
    video_dir = resolve_video_path(project, settings)
    manifest_path = video_dir / "manifest.yaml"
    if not manifest_path.exists():
        raise FileNotFoundError(f"manifest not found: {manifest_path}")
    return video_dir
