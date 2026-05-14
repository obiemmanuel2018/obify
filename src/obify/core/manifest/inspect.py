from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from obify.core.manifest.context import build_manifest_context
from obify.core.manifest.model import load_manifest


@dataclass(frozen=True)
class ReusedVisual:
    path: str
    count: int


@dataclass(frozen=True)
class LowFitShot:
    scene_id: str
    asset_path: str
    fit_score: float
    reason: str


@dataclass(frozen=True)
class SceneTimingSummary:
    scene_id: str
    visual_duration_sec: float
    expected_duration_sec: float | None
    delta_sec: float | None


@dataclass(frozen=True)
class MusicTimingSummary:
    path: str
    start_sec: float
    duration_sec: float | None
    end_sec: float | None
    ends_at_final_shot_start: bool = False


@dataclass(frozen=True)
class ManifestInspectReport:
    video_dir: Path
    manifest_path: Path
    scene_count: int
    visual_count: int
    local_visual_assets: int
    used_local_visual_assets: int
    omitted_local_visual_assets: list[str]
    reused_visuals: list[ReusedVisual] = field(default_factory=list)
    low_fit_shots: list[LowFitShot] = field(default_factory=list)
    scene_timings: list[SceneTimingSummary] = field(default_factory=list)
    music_timings: list[MusicTimingSummary] = field(default_factory=list)
    cache_warnings: list[str] = field(default_factory=list)

    @property
    def coverage_label(self) -> str:
        return f"{self.used_local_visual_assets}/{self.local_visual_assets}"

    @property
    def has_quality_warnings(self) -> bool:
        return bool(
            self.omitted_local_visual_assets
            or self.reused_visuals
            or self.low_fit_shots
            or self.cache_warnings
            or [
                timing for timing in self.scene_timings
                if timing.delta_sec is not None and abs(timing.delta_sec) > 0.05
            ]
        )


def inspect_manifest(
    video_dir: Path,
    *,
    manifest_name: str = "manifest.yaml",
    low_fit_threshold: float = 0.8,
    reuse_threshold: int = 4,
) -> ManifestInspectReport:
    video_dir = Path(video_dir)
    manifest_path = video_dir / manifest_name
    manifest = load_manifest(manifest_path)
    context = build_manifest_context(video_dir)
    analysis = _load_json(video_dir / "cache" / "manifest" / "episode-analysis.json")
    shot_plan = _load_json(video_dir / "cache" / "manifest" / "shot-plan.json")

    visual_paths = [
        visual.path
        for scene in manifest.scenes
        for visual in scene.visuals
    ]
    local_visual_assets = sorted(
        asset.path
        for asset in context.assets
        if asset.kind in {"stills", "motion"}
    )
    used_local_visual_assets = sorted(
        path for path in set(visual_paths)
        if path.startswith("assets/stills/") or path.startswith("assets/motion/")
    )
    omitted = sorted(set(local_visual_assets) - set(used_local_visual_assets))

    counts = Counter(visual_paths)
    reused = [
        ReusedVisual(path=path, count=count)
        for path, count in counts.most_common()
        if count >= reuse_threshold
    ]

    cache_warnings: list[str] = []
    low_fit: list[LowFitShot] = []
    if shot_plan is None:
        cache_warnings.append("cache/manifest/shot-plan.json missing or unreadable")
    else:
        low_fit = _low_fit_shots(shot_plan, threshold=low_fit_threshold)

    scene_timings = _scene_timings(manifest, analysis, cache_warnings)
    music_timings = _music_timings(manifest)

    return ManifestInspectReport(
        video_dir=video_dir,
        manifest_path=manifest_path,
        scene_count=len(manifest.scenes),
        visual_count=len(visual_paths),
        local_visual_assets=len(local_visual_assets),
        used_local_visual_assets=len(used_local_visual_assets),
        omitted_local_visual_assets=omitted,
        reused_visuals=reused,
        low_fit_shots=low_fit,
        scene_timings=scene_timings,
        music_timings=music_timings,
        cache_warnings=cache_warnings,
    )


def _load_json(path: Path) -> dict[str, Any] | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _low_fit_shots(payload: dict[str, Any], *, threshold: float) -> list[LowFitShot]:
    records: list[LowFitShot] = []
    for scene in payload.get("scenes", []):
        scene_id = str(scene.get("scene_id", ""))
        for shot in scene.get("shots", []):
            fit_score = shot.get("fit_score")
            if not isinstance(fit_score, int | float) or fit_score >= threshold:
                continue
            records.append(LowFitShot(
                scene_id=scene_id,
                asset_path=str(shot.get("asset_path", "")),
                fit_score=float(fit_score),
                reason=str(shot.get("reason", "")),
            ))
    return sorted(records, key=lambda item: item.fit_score)


def _scene_timings(
    manifest,
    analysis: dict[str, Any] | None,
    cache_warnings: list[str],
) -> list[SceneTimingSummary]:
    expected: dict[str, float] = {}
    if analysis is None:
        cache_warnings.append("cache/manifest/episode-analysis.json missing or unreadable")
    else:
        expected = {
            str(scene.get("id")): float(scene["duration_sec"])
            for scene in analysis.get("scenes", [])
            if isinstance(scene.get("duration_sec"), int | float)
        }

    records: list[SceneTimingSummary] = []
    for scene in manifest.scenes:
        visual_duration = round(sum(float(visual.duration_sec or 0.0) for visual in scene.visuals), 2)
        expected_duration = expected.get(scene.id)
        delta = (
            round(visual_duration - expected_duration, 2)
            if expected_duration is not None
            else None
        )
        records.append(SceneTimingSummary(
            scene_id=scene.id,
            visual_duration_sec=visual_duration,
            expected_duration_sec=expected_duration,
            delta_sec=delta,
        ))
    return records


def _music_timings(manifest) -> list[MusicTimingSummary]:
    final_shot_start = _final_shot_start_sec(manifest)
    records: list[MusicTimingSummary] = []
    for cue in manifest.audio.music:
        duration = cue.duration_sec
        end_sec = round(cue.start_sec + duration, 2) if duration is not None else None
        records.append(MusicTimingSummary(
            path=cue.path,
            start_sec=cue.start_sec,
            duration_sec=duration,
            end_sec=end_sec,
            ends_at_final_shot_start=(
                final_shot_start is not None
                and end_sec is not None
                and abs(end_sec - final_shot_start) <= 0.05
            ),
        ))
    return records


def _final_shot_start_sec(manifest) -> float | None:
    if not manifest.scenes:
        return None
    total_before_final_scene = sum(
        sum(float(visual.duration_sec or 0.0) for visual in scene.visuals)
        for scene in manifest.scenes[:-1]
    )
    final_visuals = manifest.scenes[-1].visuals
    if len(final_visuals) < 2:
        return None
    start_in_final_scene = sum(float(visual.duration_sec or 0.0) for visual in final_visuals[:-1])
    return round(total_before_final_scene + start_in_final_scene, 2)
