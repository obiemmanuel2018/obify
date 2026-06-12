from __future__ import annotations

import json
from pathlib import Path
import re

from obify.core.characters import character_lock_context, load_character_registry
from obify.core.settings import Settings
from obify.generation.models import AssetType, GenerationJob, GenerationPlan, JobStatus
from obify.generation.providers import build_provider_registry
from obify.generation.providers.base import ProgressCallback, ProviderRegistry
from obify.generation.runner import RetryPolicy, run_generation_plan
from obify.publishing.files import load_publish_plan, relative_to_video
from obify.publishing.models import ThumbnailGenerationResult
from obify.publishing.package import package_markdown
from obify.publishing.thumbnails import (
    clean_text_overlay,
    thumbnail_default_count,
    thumbnail_model,
    thumbnail_variant_prompt,
)
from obify.publishing.thumbnail_quality import apply_exact_text_overlay


def generate_publish_thumbnails(
    video_dir: Path,
    *,
    settings: Settings,
    count: int | None = None,
    provider: str = "fal",
    force: bool = False,
    dry_run: bool = False,
    providers: ProviderRegistry | None = None,
    retry_policy: RetryPolicy | None = None,
    progress_callback: ProgressCallback | None = None,
) -> ThumbnailGenerationResult:
    video_dir = Path(video_dir)
    plan_result = load_publish_plan(video_dir)
    package = plan_result.package
    count = count if count is not None else thumbnail_default_count(package)
    if count < 1:
        raise ValueError("count must be at least 1")
    prompt = str(package.get("thumbnail", {}).get("prompt") or "").strip()
    if not prompt:
        raise ValueError("publish package is missing thumbnail.prompt")
    thumbnail = package.get("thumbnail") if isinstance(package.get("thumbnail"), dict) else {}
    negative_prompt = str(thumbnail.get("negative_prompt") or "").strip()
    text_overlay = clean_text_overlay(thumbnail.get("text_overlay"))
    text_layout = str(thumbnail.get("text_layout") or "").strip()
    character_params = _thumbnail_character_params(video_dir, package)

    thumbnails_dir = video_dir / "assets" / "thumbnails"
    thumbnails_dir.mkdir(parents=True, exist_ok=True)
    jobs: list[GenerationJob] = []
    for index in range(1, count + 1):
        output_path = thumbnails_dir / f"thumbnail-{index:02d}.png"
        status = JobStatus.PENDING
        if output_path.exists() and not force:
            status = JobStatus.SKIPPED
        jobs.append(
            GenerationJob(
                scene_id=f"thumbnail-{index:02d}",
                asset_type=AssetType.STILL,
                output_path=output_path,
                provider=provider,
                model=thumbnail_model(settings, provider),
                prompt=thumbnail_variant_prompt(package, index=index, count=count),
                status=status,
                params={
                    "purpose": "youtube_thumbnail",
                    "aspect_ratio": "16:9",
                    "recommended_size": "1280x720",
                    "package_path": str(plan_result.package_json_path),
                    "negative_prompt": negative_prompt,
                    "text_overlay": text_overlay,
                    "text_layout": text_layout,
                    "deterministic_text_overlay": bool(text_overlay),
                    **character_params,
                },
            )
        )
    registry = providers or build_provider_registry(
        settings,
        include_fake=provider == "fake",
        include_fal=provider == "fal",
        include_elevenlabs=False,
        include_elevenlabs_music=False,
        include_elevenlabs_sfx=False,
        include_depthflow=False,
    )
    run = run_generation_plan(
        GenerationPlan(video_dir=video_dir, jobs=jobs),
        force=force,
        dry_run=dry_run,
        providers=registry,
        retry_policy=retry_policy,
        progress_callback=progress_callback,
    )
    output_paths = tuple(job.output_path for job in jobs)
    if not dry_run:
        if text_overlay:
            for path in output_paths:
                apply_exact_text_overlay(path, text_overlay, layout=text_layout)
        package.setdefault("thumbnail", {})["generated_paths"] = [
            relative_to_video(path, video_dir) for path in output_paths if path.exists()
        ]
        plan_result.package_json_path.write_text(
            json.dumps(package, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        plan_result.package_markdown_path.write_text(package_markdown(package), encoding="utf-8")
    return ThumbnailGenerationResult(
        video_dir=video_dir,
        package_json_path=plan_result.package_json_path,
        output_paths=output_paths,
        run=run,
    )


def _thumbnail_character_params(video_dir: Path, package: dict) -> dict:
    registry = load_character_registry(video_dir)
    if not registry.characters:
        return {}
    thumbnail = package.get("thumbnail") if isinstance(package.get("thumbnail"), dict) else {}
    haystack = " ".join(
        str(value)
        for value in (
            package.get("selected_title"),
            thumbnail.get("concept"),
            thumbnail.get("brief"),
            thumbnail.get("prompt"),
            thumbnail.get("text_overlay"),
            thumbnail.get("composition_notes"),
        )
        if value
    )
    matched: list[str] = []
    for character in registry.characters:
        names = [character.id.replace("-", " ")]
        if character.name:
            names.append(character.name)
        if any(_contains_character_name(haystack, name) for name in names):
            matched.append(character.id)
    if not matched:
        return {}
    lock = character_lock_context(video_dir, tuple(matched), registry=registry)
    if not lock.approved or not lock.reference_images:
        return {}
    return lock.to_params()


def _contains_character_name(text: str, name: str) -> bool:
    needle = " ".join(name.lower().replace("-", " ").split())
    if not needle:
        return False
    haystack = " ".join(text.lower().replace("-", " ").split())
    return re.search(rf"(?<!\w){re.escape(needle)}(?!\w)", haystack) is not None
