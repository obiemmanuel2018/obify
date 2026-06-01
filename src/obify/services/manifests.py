from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from obify.core.manifest import ManifestModel
from obify.core.settings import Settings
from obify.planning import (
    load_plan_json,
    manifest_from_plan,
    provenance_for_plan,
    write_manifest_from_plan,
)
from obify.planning.models import ProductionPlan
from obify.services.projects import resolve_plan_path, resolve_video_path


@dataclass(frozen=True)
class ManifestCompileResult:
    video_dir: Path
    plan_path: Path
    output_path: Path
    plan: ProductionPlan
    manifest: ManifestModel
    wrote: bool = False


def compile_manifest(
    video_dir: Path,
    *,
    settings: Settings,
    plan_path: Path | None = None,
    output_path: Path | None = None,
    force: bool = False,
    dry_run: bool = False,
) -> ManifestCompileResult:
    video_dir = resolve_video_path(video_dir, settings)
    if not video_dir.exists():
        raise FileNotFoundError(f"video folder not found: {video_dir}")

    plan_file = resolve_plan_path(video_dir, plan_path)
    if not plan_file.exists():
        raise FileNotFoundError(f"no plan JSON at {plan_file}")

    manifest_file = output_path or Path("manifest.yaml")
    if not manifest_file.is_absolute():
        manifest_file = video_dir / manifest_file
    if manifest_file.exists() and not force and not dry_run:
        raise FileExistsError(f"{manifest_file} already exists; pass --force to overwrite")

    provenance = None
    if not dry_run:
        provenance = provenance_for_plan(
            plan_file,
            source_plan=_relative_to_video(plan_file, video_dir),
        )
    plan = load_plan_json(plan_file)
    manifest = manifest_from_plan(
        plan,
        provenance=provenance,
        audio_mix_floors=settings.generation.audio_mix_floors,
    )

    wrote = False
    if not dry_run:
        write_manifest_from_plan(
            plan,
            manifest_file,
            provenance=provenance,
            audio_mix_floors=settings.generation.audio_mix_floors,
        )
        wrote = True

    return ManifestCompileResult(
        video_dir=video_dir,
        plan_path=plan_file,
        output_path=manifest_file,
        plan=plan,
        manifest=manifest,
        wrote=wrote,
    )


def _relative_to_video(path: Path, video_dir: Path) -> str:
    try:
        return path.resolve().relative_to(video_dir.resolve()).as_posix()
    except ValueError:
        return path.as_posix()
