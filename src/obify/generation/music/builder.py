from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from obify.core.manifest import load_manifest
from obify.generation.models import AssetType, GenerationPlan, JobStatus
from obify.generation.music.models import MusicBuildResult
from obify.generation.music.validation import validate_music_job, validate_music_output
from obify.generation.planner import plan_generation
from obify.generation.providers import ProviderRegistry
from obify.generation.providers.base import ProgressCallback
from obify.generation.qa import inspect_generated_output
from obify.generation.runner import RetryPolicy, run_generation_plan
from obify.generation.timing import refresh_voiceover_timing_cache


def build_music(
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
) -> MusicBuildResult:
    voiceover_durations = None
    if not dry_run:
        voiceover_durations = refresh_voiceover_timing_cache(
            video_dir,
            require_complete=scene_ids is None,
        )
    full_plan = plan_generation(
        video_dir,
        include_existing=not force,
        voiceover_durations=voiceover_durations,
        scene_ids=scene_ids,
    )
    music_jobs = full_plan.jobs_for(AssetType.MUSIC)
    if not dry_run:
        music_jobs = _resolve_music_timing(
            video_dir,
            music_jobs,
            voiceover_durations=voiceover_durations or {},
        )
    for job in music_jobs:
        validate_music_job(job)

    plan = GenerationPlan(video_dir=full_plan.video_dir, jobs=music_jobs)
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
                validate_music_output(result.job)

    return MusicBuildResult(plan=plan, run=run)


def _resolve_music_timing(
    video_dir: Path,
    jobs: list,
    *,
    voiceover_durations: dict[str, float],
) -> list:
    if not jobs:
        return jobs
    manifest = load_manifest(video_dir / "manifest.yaml")
    scene_ids = [scene.id for scene in manifest.scenes]
    scene_windows = _scene_windows_from_voiceover(scene_ids, voiceover_durations)
    return [_resolve_music_job_timing(job, scene_windows) for job in jobs]


def _resolve_music_job_timing(
    job,
    scene_windows: dict[str, tuple[float, float]],
):
    start_scene_id = job.params.get("start_scene_id")
    if not start_scene_id:
        return job

    end_scene_id = job.params.get("end_scene_id") or start_scene_id
    start_window = scene_windows.get(start_scene_id)
    end_window = scene_windows.get(end_scene_id)
    if start_window is None:
        raise ValueError(
            f"music job {job.scene_id!r} references unknown or unmeasured start_scene_id {start_scene_id!r}"
        )
    if end_window is None:
        raise ValueError(
            f"music job {job.scene_id!r} references unknown or unmeasured end_scene_id {end_scene_id!r}"
        )
    if end_window[0] < start_window[0]:
        raise ValueError(
            f"music job {job.scene_id!r} ends before it starts: "
            f"{start_scene_id!r} -> {end_scene_id!r}"
        )
    duration_sec = round(end_window[0] + end_window[1] - start_window[0], 2)
    params = {
        **job.params,
        "start_sec": start_window[0],
        "duration_sec": duration_sec,
        "timing_source": "measured_voiceover",
    }
    return replace(job, params=params)


def _scene_windows_from_voiceover(
    scene_ids: list[str],
    voiceover_durations: dict[str, float],
) -> dict[str, tuple[float, float]]:
    windows: dict[str, tuple[float, float]] = {}
    cursor = 0.0
    for scene_id in scene_ids:
        duration = voiceover_durations.get(scene_id)
        if duration is None:
            break
        windows[scene_id] = (round(cursor, 2), round(float(duration), 2))
        cursor += float(duration)
    return windows
