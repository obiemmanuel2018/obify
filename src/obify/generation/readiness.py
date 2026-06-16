from __future__ import annotations

import os
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from obify.core.settings import Settings
from obify.generation.adaptation import template_adaptation_metadata
from obify.generation.models import AssetType, GenerationJob, GenerationPlan, JobStatus
from obify.generation.planner import plan_generation
from obify.generation.providers import ProviderRegistry


@dataclass(frozen=True)
class GenerationReadinessIssue:
    level: str
    message: str
    scene_id: str | None = None
    asset_type: AssetType | None = None


@dataclass(frozen=True)
class GenerationReadinessReport:
    video_dir: Path
    plan: GenerationPlan
    issues: list[GenerationReadinessIssue]

    @property
    def errors(self) -> list[GenerationReadinessIssue]:
        return [issue for issue in self.issues if issue.level == "error"]

    @property
    def warnings(self) -> list[GenerationReadinessIssue]:
        return [issue for issue in self.issues if issue.level == "warning"]

    @property
    def ok(self) -> bool:
        return not self.errors

    @property
    def status_counts(self) -> dict[str, int]:
        counts = Counter(job.status.value for job in self.plan.jobs)
        return dict(sorted(counts.items()))

    @property
    def asset_counts(self) -> dict[str, int]:
        counts = Counter(job.asset_type.value for job in self.plan.jobs)
        return dict(sorted(counts.items()))


def check_generation_readiness(
    video_dir: Path,
    *,
    settings: Settings,
    providers: ProviderRegistry | None = None,
    provider_override: str | None = None,
    force: bool = False,
    scene_ids: set[str] | None = None,
) -> GenerationReadinessReport:
    plan = plan_generation(video_dir, include_existing=not force, scene_ids=scene_ids)
    planned_outputs = {job.output_path.resolve() for job in plan.jobs}
    issues: list[GenerationReadinessIssue] = []

    for job in plan.jobs:
        _check_job_shape(job, provider_override=provider_override, issues=issues)
        _check_output_parent(job, issues)
        _check_video_source(job, planned_outputs, issues)
        _check_template_adaptation(job, issues)
        if job.status == JobStatus.PENDING:
            _check_character_lock(job, issues)
            _check_provider(
                job,
                settings=settings,
                providers=providers,
                provider_override=provider_override,
                issues=issues,
            )

    return GenerationReadinessReport(video_dir=video_dir, plan=plan, issues=issues)


def _check_job_shape(
    job: GenerationJob,
    *,
    provider_override: str | None,
    issues: list[GenerationReadinessIssue],
) -> None:
    if not job.output_path.name:
        _issue(issues, "error", "output path is required", job)
    provider_name = (provider_override or job.provider or "").strip().lower()
    if (
        job.asset_type == AssetType.MOTION
        and provider_name == "depthflow"
    ):
        return
    if job.asset_type in {
        AssetType.STILL,
        AssetType.MOTION,
        AssetType.VIDEO,
        AssetType.VOICEOVER,
        AssetType.MUSIC,
        AssetType.SFX,
    } and provider_name != "fake" and (job.prompt is None or not job.prompt.strip()):
        _issue(issues, "error", "generation prompt/text is required", job)


def _check_output_parent(
    job: GenerationJob,
    issues: list[GenerationReadinessIssue],
) -> None:
    if not job.output_path.parent.exists():
        _issue(
            issues,
            "warning",
            f"output folder will be created: {job.output_path.parent}",
            job,
        )


def _check_video_source(
    job: GenerationJob,
    planned_outputs: set[Path],
    issues: list[GenerationReadinessIssue],
) -> None:
    if job.asset_type not in {AssetType.MOTION, AssetType.VIDEO}:
        return
    if job.source_path is None:
        if job.asset_type == AssetType.MOTION:
            _issue(issues, "error", "motion source image is required", job)
        return
    source = job.source_path.resolve()
    if source.exists() or source in planned_outputs:
        return
    _issue(
        issues,
        "error",
        f"{job.asset_type.value} source image is missing: {job.source_path}",
        job,
    )


def _check_character_lock(
    job: GenerationJob,
    issues: list[GenerationReadinessIssue],
) -> None:
    if job.asset_type != AssetType.STILL:
        return
    characters = job.params.get("characters") or []
    if not characters:
        return
    approved = bool(job.params.get("character_references_approved"))
    references = job.params.get("character_reference_images") or []
    lock_strength = job.params.get("character_lock_strength")
    if not approved:
        _issue(
            issues,
            "error",
            "character references must be approved before paid still generation",
            job,
        )
    if lock_strength == "high" and not references:
        _issue(
            issues,
            "error",
            "high character lock requires at least one approved reference image",
            job,
        )


def _check_provider(
    job: GenerationJob,
    *,
    settings: Settings,
    providers: ProviderRegistry | None,
    provider_override: str | None,
    issues: list[GenerationReadinessIssue],
) -> None:
    provider_name = (provider_override or job.provider or "").strip().lower()
    if not provider_name:
        _issue(issues, "error", "generation provider is required", job)
        return
    if providers is not None:
        try:
            providers.provider_for(job, override=provider_override)
        except KeyError as exc:
            _issue(issues, "error", str(exc), job)
    env_var = _api_key_env(provider_name, settings)
    if env_var and not os.environ.get(env_var):
        _issue(issues, "error", f"missing API key env var {env_var}", job)


def _check_template_adaptation(
    job: GenerationJob,
    issues: list[GenerationReadinessIssue],
) -> None:
    if job.asset_type not in {AssetType.STILL, AssetType.MOTION, AssetType.VIDEO}:
        return
    if "template_direction" not in job.params:
        return
    metadata = template_adaptation_metadata(job) or job.params.get("template_adaptation") or {}
    if not isinstance(metadata, dict) or not metadata:
        _issue(issues, "warning", "template direction exists but adaptation metadata is missing", job)
        return
    if not metadata.get("script_intent"):
        _issue(issues, "warning", "template adaptation missing script intent", job)
    if not metadata.get("must_preserve"):
        _issue(issues, "warning", "template adaptation missing required story facts", job)
    if not metadata.get("safe_areas"):
        _issue(issues, "warning", "template adaptation missing safe-area constraints", job)
    if not metadata.get("palette"):
        _issue(issues, "warning", "template adaptation missing palette constraints", job)
    if not metadata.get("negative_space"):
        _issue(issues, "warning", "template adaptation missing typography-safe composition guidance", job)
    motion = metadata.get("motion")
    if job.asset_type in {AssetType.MOTION, AssetType.VIDEO}:
        if not isinstance(motion, dict) or not motion.get("generated_motion_guidance"):
            _issue(issues, "warning", "template adaptation missing motion pace guidance", job)


def _api_key_env(provider_name: str, settings: Settings) -> str | None:
    if provider_name == "fake":
        return None
    provider_settings = settings.generation.providers
    if provider_name == "elevenlabs":
        return provider_settings.elevenlabs.api_key_env
    if provider_name == "elevenlabs_music":
        return provider_settings.elevenlabs_music.api_key_env
    if provider_name == "elevenlabs_sfx":
        return provider_settings.elevenlabs_sfx.api_key_env
    if provider_name == "fal":
        return provider_settings.fal.api_key_env
    return None


def _issue(
    issues: list[GenerationReadinessIssue],
    level: str,
    message: str,
    job: GenerationJob,
) -> None:
    issues.append(
        GenerationReadinessIssue(
            level=level,
            message=message,
            scene_id=job.scene_id,
            asset_type=job.asset_type,
        )
    )
