from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from obify.core.assembler import assemble
from obify.core.production_status import inspect_production_status, write_production_report
from obify.core.quality import (
    create_quality_preview_artifacts,
    default_quality_preview_dir,
    default_quality_report_path,
    inspect_output,
    refresh_creative_feedback,
    write_quality_report,
)
from obify.core.render_summary import (
    load_render_summary,
    production_metadata_from_render_summary,
)
from obify.core.settings import Settings
from obify.generation import (
    check_generation_readiness,
    generate_all_assets,
)
from obify.generation.providers import build_provider_registry
from obify.generation.runner import RetryPolicy
from obify.orchestration.queue import JobOutcome
from obify.planning import (
    build_production_plan,
    load_plan_json,
    manifest_from_plan,
    provenance_for_plan,
    write_manifest_from_plan,
    write_plan_json,
)
from obify.services.projects import resolve_video_path
from obify.services.rendering import build_video
from obify.templates import (
    TemplatePackage,
    analyze_template_compatibility,
    assess_template_security,
    build_template_direction,
    effective_after_effects_channel_config,
    export_ae_config,
    merge_template_review_into_quality_report,
    resolve_template_package,
    review_after_effects_episode,
    smoke_passed,
)


PRODUCE_REPORT_NAME = Path("cache") / "produce" / "report.json"
ProduceStageStatus = Literal["completed", "skipped", "failed"]


class ProduceError(RuntimeError):
    """Raised when the one-command production pipeline cannot continue."""


@dataclass(frozen=True)
class ProduceOptions:
    template_id: str | None = None
    renderer: Literal["after_effects", "ffmpeg", "fake"] = "after_effects"
    render_mode: Literal["after_effects", "hybrid", "overlay"] | None = None
    provider_override: str | None = None
    max_cost_usd: float | None = None
    force: bool = False
    skip_plan: bool = False
    skip_manifest: bool = False
    skip_generation: bool = False
    skip_render: bool = False
    skip_qa: bool = False
    skip_review: bool = False
    allow_unapproved_plan: bool = False
    approve_template_risk: bool = False


@dataclass(frozen=True)
class ProduceStage:
    name: str
    status: ProduceStageStatus
    detail: str
    artifacts: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "status": self.status,
            "detail": self.detail,
            "artifacts": self.artifacts,
        }


@dataclass(frozen=True)
class ProduceResult:
    video_dir: Path
    ok: bool
    report_path: Path
    stages: tuple[ProduceStage, ...]
    output_path: Path | None = None
    production_report_path: Path | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": 1,
            "ok": self.ok,
            "video_dir": str(self.video_dir),
            "output_path": str(self.output_path) if self.output_path else None,
            "production_report_path": (
                str(self.production_report_path) if self.production_report_path else None
            ),
            "stages": [stage.to_dict() for stage in self.stages],
        }


def produce_video(
    project: Path,
    *,
    settings: Settings,
    options: ProduceOptions | None = None,
) -> ProduceResult:
    options = options or ProduceOptions()
    video_dir = resolve_video_path(project, settings)
    if not video_dir.exists():
        raise ProduceError(f"video folder not found: {video_dir}")
    stages: list[ProduceStage] = []
    output_path: Path | None = None
    production_report_path: Path | None = None
    try:
        _plan_stage(video_dir, settings=settings, options=options, stages=stages)
        _manifest_stage(video_dir, settings=settings, options=options, stages=stages)
        package = _template_gate(video_dir, settings=settings, options=options, stages=stages)
        _direction_stage(video_dir, package=package, settings=settings, options=options, stages=stages)
        _generation_stage(video_dir, settings=settings, options=options, stages=stages)
        _export_stage(video_dir, package=package, settings=settings, stages=stages)
        output_path = _render_stage(video_dir, settings=settings, options=options, stages=stages)
        _qa_stage(video_dir, output_path=output_path, settings=settings, options=options, stages=stages)
        _ae_review_stage(video_dir, output_path=output_path, settings=settings, options=options, stages=stages)
        production_report_path = _production_stage(video_dir, options=options, stages=stages)
    except Exception as exc:
        stages.append(ProduceStage("failed", "failed", str(exc), {}))
        result = _write_result(
            video_dir,
            ok=False,
            stages=stages,
            output_path=output_path,
            production_report_path=production_report_path,
        )
        if isinstance(exc, ProduceError):
            raise exc
        raise ProduceError(str(exc)) from exc
    return _write_result(
        video_dir,
        ok=True,
        stages=stages,
        output_path=output_path,
        production_report_path=production_report_path,
    )


def _plan_stage(
    video_dir: Path,
    *,
    settings: Settings,
    options: ProduceOptions,
    stages: list[ProduceStage],
) -> None:
    script_path = video_dir / "script.md"
    plan_path = video_dir / "cache" / "planning" / "plan.json"
    if options.skip_plan:
        stages.append(ProduceStage("plan", "skipped", "planning disabled by option", {}))
        return
    if not script_path.exists():
        stages.append(ProduceStage("plan", "skipped", "script.md not found", {"plan_path": str(plan_path)}))
        return
    if plan_path.exists() and not options.force:
        stages.append(ProduceStage("plan", "skipped", "current plan artifact already exists", {"plan_path": str(plan_path)}))
        return
    plan = build_production_plan(video_dir, planning_settings=settings.planning)
    write_plan_json(plan, plan_path)
    stages.append(
        ProduceStage(
            "plan",
            "completed",
            f"planned {len(plan.scenes)} scene(s)",
            {"plan_path": str(plan_path), "title": plan.title},
        )
    )


def _manifest_stage(
    video_dir: Path,
    *,
    settings: Settings,
    options: ProduceOptions,
    stages: list[ProduceStage],
) -> None:
    manifest_path = video_dir / "manifest.yaml"
    plan_path = video_dir / "cache" / "planning" / "plan.json"
    if options.skip_manifest:
        stages.append(ProduceStage("manifest", "skipped", "manifest compile disabled by option", {}))
        return
    if manifest_path.exists() and not options.force:
        stages.append(ProduceStage("manifest", "skipped", "manifest.yaml already exists", {"manifest_path": str(manifest_path)}))
        return
    if not plan_path.exists():
        if manifest_path.exists():
            stages.append(ProduceStage("manifest", "skipped", "no plan artifact; using existing manifest", {"manifest_path": str(manifest_path)}))
            return
        raise ProduceError(f"no plan JSON at {plan_path}; cannot compile manifest")
    plan = load_plan_json(plan_path)
    manifest_from_plan(
        plan,
        provenance=provenance_for_plan(plan_path, source_plan="cache/planning/plan.json"),
        audio_mix_floors=settings.generation.audio_mix_floors,
    )
    write_manifest_from_plan(
        plan,
        manifest_path,
        provenance=provenance_for_plan(plan_path, source_plan="cache/planning/plan.json"),
        audio_mix_floors=settings.generation.audio_mix_floors,
    )
    stages.append(ProduceStage("manifest", "completed", "compiled manifest.yaml", {"manifest_path": str(manifest_path)}))


def _template_gate(
    video_dir: Path,
    *,
    settings: Settings,
    options: ProduceOptions,
    stages: list[ProduceStage],
) -> TemplatePackage:
    template_id = _effective_template_id(video_dir, settings=settings, options=options)
    if not template_id:
        raise ProduceError("no AE template selected; pass --template or configure channel/render.template")
    package = resolve_template_package(template_id, settings=settings, project_dir=video_dir)
    security = assess_template_security(package)
    compatibility = analyze_template_compatibility(package)
    smoke_ok = smoke_passed(package)
    artifacts = {
        "template_id": package.id,
        "security_report": str(security.report_path),
        "compatibility_report": str(compatibility.report_path),
        "smoke_passed": smoke_ok,
        "recommended_render_mode": compatibility.recommended_render_mode,
    }
    if security.warnings and not options.approve_template_risk:
        codes = ", ".join(issue.code for issue in security.warnings[:5])
        raise ProduceError(
            "template security needs review before produce can continue "
            f"({codes}); rerun with --approve-template-risk after review"
        )
    if compatibility.blocking_issues:
        codes = ", ".join(issue.code for issue in compatibility.blocking_issues[:5])
        raise ProduceError(f"template compatibility has blocking issues: {codes}")
    if settings.after_effects.require_smoke_render and not smoke_ok:
        raise ProduceError(
            f"template {package.id!r} has not passed smoke render; run "
            "`obify ae template smoke <template> --execute`"
        )
    stages.append(ProduceStage("template", "completed", f"selected AE template {package.id}", artifacts))
    return package


def _direction_stage(
    video_dir: Path,
    *,
    package: TemplatePackage,
    settings: Settings,
    options: ProduceOptions,
    stages: list[ProduceStage],
) -> None:
    if options.renderer != "after_effects":
        stages.append(ProduceStage("ae_direction", "skipped", "renderer is not after_effects", {}))
        return
    result = build_template_direction(
        video_dir,
        template_id=package.id,
        settings=settings,
        render_mode=options.render_mode,
    )
    stages.append(
        ProduceStage(
            "ae_direction",
            "completed",
            f"wrote template direction for {result.render_mode}",
            {"artifact_dir": str(result.artifact_dir), "paths": {key: str(path) for key, path in result.paths.items()}},
        )
    )


def _generation_stage(
    video_dir: Path,
    *,
    settings: Settings,
    options: ProduceOptions,
    stages: list[ProduceStage],
) -> None:
    if options.skip_generation:
        stages.append(ProduceStage("generation", "skipped", "generation disabled by option", {}))
        return
    providers = build_provider_registry(
        settings,
        include_fake=options.provider_override == "fake",
        include_elevenlabs=options.provider_override in {None, "elevenlabs"},
        include_elevenlabs_music=options.provider_override in {None, "elevenlabs_music"},
        include_elevenlabs_sfx=options.provider_override in {None, "elevenlabs_sfx"},
        include_fal=options.provider_override in {None, "fal"},
        include_depthflow=options.provider_override in {None, "depthflow"},
    )
    readiness = check_generation_readiness(
        video_dir,
        settings=settings,
        providers=providers,
        provider_override=options.provider_override,
        force=options.force,
    )
    if not readiness.ok:
        messages = "; ".join(issue.message for issue in readiness.errors[:5])
        raise ProduceError(f"generation readiness failed: {messages}")
    retry = settings.generation.retry
    result = generate_all_assets(
        video_dir,
        force=options.force,
        providers=providers,
        provider_override=options.provider_override,
        max_cost_usd=options.max_cost_usd,
        retry_policy=RetryPolicy(
            max_attempts=retry.max_attempts,
            initial_delay_sec=retry.initial_delay_sec,
            backoff_factor=retry.backoff_factor,
        ),
    )
    failed = len(result.failed)
    if failed:
        raise ProduceError(f"generation failed for {failed} job(s)")
    stages.append(
        ProduceStage(
            "generation",
            "completed",
            f"generated {len(result.results)} job(s)",
            {"summary_path": str(video_dir / "cache" / "generation" / "summary.json")},
        )
    )


def _export_stage(
    video_dir: Path,
    *,
    package: TemplatePackage,
    settings: Settings,
    stages: list[ProduceStage],
) -> None:
    result = export_ae_config(video_dir, template_id=package.id, settings=settings)
    stages.append(
        ProduceStage(
            "ae_export",
            "completed",
            "exported AE render config",
            {
                "config_path": str(result.config_path),
                "output_path": str((result.config.get("output") or {}).get("path")),
            },
        )
    )


def _render_stage(
    video_dir: Path,
    *,
    settings: Settings,
    options: ProduceOptions,
    stages: list[ProduceStage],
) -> Path | None:
    if options.skip_render:
        stages.append(ProduceStage("render", "skipped", "render disabled by option", {}))
        return None
    result = build_video(
        video_dir,
        settings=settings,
        renderer=options.renderer,
        force=options.force,
        allow_unapproved_plan=options.allow_unapproved_plan,
    )
    output = result.result.output_path
    if result.result.outcome != JobOutcome.RENDERED and output is None:
        raise ProduceError(f"render did not produce an output: {result.result.outcome.value}")
    stages.append(
        ProduceStage(
            "render",
            "completed",
            f"rendered with {options.renderer}",
            {"output_path": str(output) if output else None},
        )
    )
    return output


def _qa_stage(
    video_dir: Path,
    *,
    output_path: Path | None,
    settings: Settings,
    options: ProduceOptions,
    stages: list[ProduceStage],
) -> None:
    if options.skip_qa:
        stages.append(ProduceStage("qa", "skipped", "QA disabled by option", {}))
        return
    if output_path is None:
        stages.append(ProduceStage("qa", "skipped", "render output unavailable", {}))
        return
    scene_list = assemble(video_dir / "manifest.yaml", settings=settings)
    report = inspect_output(output_path, scene_list)
    preview = dict(report.preview or {})
    preview["artifacts"] = create_quality_preview_artifacts(
        output_path,
        scene_list,
        default_quality_preview_dir(video_dir),
    )
    try:
        render_summary = load_render_summary(video_dir)
    except Exception:
        render_summary = {}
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
        preview=preview,
        creative=report.creative,
    )
    report = refresh_creative_feedback(report, scene_list)
    report_path = write_quality_report(report, default_quality_report_path(video_dir))
    if not report.ok:
        raise ProduceError(f"QA failed: {report.summary()}")
    stages.append(ProduceStage("qa", "completed", report.summary(), {"report_path": str(report_path)}))


def _ae_review_stage(
    video_dir: Path,
    *,
    output_path: Path | None,
    settings: Settings,
    options: ProduceOptions,
    stages: list[ProduceStage],
) -> None:
    if options.skip_review:
        stages.append(ProduceStage("ae_review", "skipped", "AE review disabled by option", {}))
        return
    report = review_after_effects_episode(
        video_dir,
        settings=settings,
        output_path=output_path,
        extract_frames=output_path is not None,
    )
    from obify.templates import write_template_review_report

    report_path = write_template_review_report(report)
    qa_path = merge_template_review_into_quality_report(report)
    if not report.ok:
        raise ProduceError(f"AE review failed: {report.summary()}")
    stages.append(
        ProduceStage(
            "ae_review",
            "completed",
            report.summary(),
            {"report_path": str(report_path), "qa_report_path": str(qa_path) if qa_path else None},
        )
    )


def _production_stage(
    video_dir: Path,
    *,
    options: ProduceOptions,
    stages: list[ProduceStage],
) -> Path | None:
    if options.skip_render:
        stages.append(
            ProduceStage(
                "production_status",
                "skipped",
                "production status requires a render output",
                {},
            )
        )
        return None
    status = inspect_production_status(video_dir)
    report_path = write_production_report(status)
    stage_status: ProduceStageStatus = "completed" if status.ok else "failed"
    stages.append(
        ProduceStage(
            "production_status",
            stage_status,
            "ready to publish" if status.ok else "production checks need attention",
            {"report_path": str(report_path), "next_command": status.next_command},
        )
    )
    if not status.ok:
        raise ProduceError(f"production status failed; next: {status.next_command or 'review report'}")
    return report_path


def _effective_template_id(
    video_dir: Path,
    *,
    settings: Settings,
    options: ProduceOptions,
) -> str | None:
    if options.template_id:
        return options.template_id
    config = effective_after_effects_channel_config(video_dir)
    return config.get("template") or settings.after_effects.template


def _write_result(
    video_dir: Path,
    *,
    ok: bool,
    stages: list[ProduceStage],
    output_path: Path | None,
    production_report_path: Path | None,
) -> ProduceResult:
    report_path = video_dir / PRODUCE_REPORT_NAME
    result = ProduceResult(
        video_dir=video_dir,
        ok=ok,
        report_path=report_path,
        stages=tuple(stages),
        output_path=output_path,
        production_report_path=production_report_path,
    )
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(result.to_dict(), indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return result
