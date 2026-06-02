from __future__ import annotations

from pathlib import Path

from obify.generation.models import AssetType, GenerationPlan, JobStatus
from obify.generation.planner import plan_generation
from obify.generation.providers import ProviderRegistry
from obify.generation.providers.base import ProgressCallback
from obify.generation.qa import inspect_generated_output
from obify.generation.runner import RetryPolicy, run_generation_plan
from obify.generation.timing import (
    VoiceoverAlignmentEntry,
    VoiceoverTimingEntry,
    load_voiceover_sidecar_alignment,
    transcription_from_elevenlabs_forced_alignment,
    probe_media_duration_sec,
    transcription_from_elevenlabs_alignment,
    write_voiceover_alignment_cache,
    write_voiceover_timing_cache,
)
from obify.generation.voiceover.models import VoiceoverBuildResult
from obify.generation.voiceover.validation import (
    validate_voiceover_job,
    validate_voiceover_output,
)


def build_voiceovers(
    video_dir: Path,
    *,
    force: bool = False,
    dry_run: bool = False,
    providers: ProviderRegistry | None = None,
    provider_override: str | None = None,
    retry_policy: RetryPolicy | None = None,
    run_id: str | None = None,
    progress_callback: ProgressCallback | None = None,
    scene_ids: set[str] | None = None,
) -> VoiceoverBuildResult:
    full_plan = plan_generation(video_dir, include_existing=not force, scene_ids=scene_ids)
    voiceover_jobs = full_plan.jobs_for(AssetType.VOICEOVER)
    for job in voiceover_jobs:
        validate_voiceover_job(job)

    plan = GenerationPlan(video_dir=full_plan.video_dir, jobs=voiceover_jobs)
    run = run_generation_plan(
        plan,
        force=force,
        dry_run=dry_run,
        providers=providers,
        provider_override=provider_override,
        retry_policy=retry_policy,
        run_id=run_id,
        progress_callback=progress_callback,
    )

    if not dry_run:
        for result in run.results:
            if result.status in {JobStatus.SUCCEEDED, JobStatus.CACHED, JobStatus.SKIPPED}:
                inspect_generated_output(result.job)
                validate_voiceover_output(result.job)
        _write_voiceover_timing_cache(
            video_dir,
            run.results,
            merge_existing=scene_ids is not None,
            providers=providers,
            provider_override=provider_override,
            progress_callback=progress_callback,
        )

    return VoiceoverBuildResult(plan=plan, run=run)


def _write_voiceover_timing_cache(
    video_dir: Path,
    results,
    *,
    merge_existing: bool = False,
    providers: ProviderRegistry | None = None,
    provider_override: str | None = None,
    progress_callback: ProgressCallback | None = None,
) -> None:
    entries: list[VoiceoverTimingEntry] = []
    alignment_entries: list[VoiceoverAlignmentEntry] = []
    for result in results:
        if result.status not in {JobStatus.SUCCEEDED, JobStatus.CACHED, JobStatus.SKIPPED}:
            return
        try:
            duration_sec = probe_media_duration_sec(result.job.output_path)
        except Exception:
            return
        entries.append(
            VoiceoverTimingEntry(
                scene_id=result.job.scene_id,
                voiceover=_relative_to(video_dir, result.job.output_path),
                duration_sec=duration_sec,
            )
        )
        transcription = _result_alignment(
            result,
            providers=providers,
            provider_override=provider_override,
            progress_callback=progress_callback,
        )
        if transcription is not None:
            alignment_entries.append(
                VoiceoverAlignmentEntry(
                    scene_id=result.job.scene_id,
                    voiceover=_relative_to(video_dir, result.job.output_path),
                    duration_sec=duration_sec,
                    words=tuple(transcription.words),
                )
            )
    if entries:
        write_voiceover_timing_cache(video_dir, entries, merge_existing=merge_existing)
        write_voiceover_alignment_cache(
            video_dir,
            alignment_entries,
            merge_existing=merge_existing,
        )


def _result_alignment(
    result,
    *,
    providers: ProviderRegistry | None = None,
    provider_override: str | None = None,
    progress_callback: ProgressCallback | None = None,
):
    metadata = result.provider_metadata or {}
    transcription = transcription_from_elevenlabs_forced_alignment(
        metadata.get("forced_alignment")
    )
    if transcription is not None:
        return transcription
    transcription = transcription_from_elevenlabs_alignment(metadata.get("alignment"))
    if transcription is not None:
        return transcription
    transcription = load_voiceover_sidecar_alignment(result.job.output_path)
    if transcription is not None:
        return transcription
    if providers is None:
        return None
    provider = providers.provider_for(result.job, override=provider_override)
    align_voiceover = getattr(provider, "align_voiceover", None)
    if not callable(align_voiceover):
        return None
    forced_alignment = align_voiceover(result.job)
    return transcription_from_elevenlabs_forced_alignment(forced_alignment)


def _relative_to(base: Path, path: Path) -> str:
    try:
        return path.resolve().relative_to(base.resolve()).as_posix()
    except ValueError:
        return str(path)
