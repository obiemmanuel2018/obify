from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from obify.core.asset_resolver import AssetResolutionError, resolve_asset
from obify.core.duration import FFprobeError, probe_duration_sec
from obify.core.manifest.model import ManifestModel, MusicSpec, load_manifest


@dataclass(frozen=True)
class ManifestAuditIssue:
    level: str
    message: str


@dataclass(frozen=True)
class MusicCueRecord:
    path: str
    start_sec: float
    duration_sec: float
    end_sec: float
    loop: bool


@dataclass(frozen=True)
class ManifestAuditReport:
    video_dir: Path
    manifest_path: Path
    total_duration_sec: float
    issues: list[ManifestAuditIssue] = field(default_factory=list)
    music_cues: list[MusicCueRecord] = field(default_factory=list)
    agent_cache_files: int = 0

    @property
    def ok(self) -> bool:
        return all(issue.level != "error" for issue in self.issues)

    def to_markdown(self) -> str:
        status = "OK" if self.ok else "FAILED"
        lines = [
            f"# Manifest Audit: {self.video_dir.name}",
            "",
            f"- Status: {status}",
            f"- Manifest: `{self.manifest_path.name}`",
            f"- Estimated duration: {self.total_duration_sec:.2f}s",
            f"- Music cues checked: {len(self.music_cues)}",
            f"- Agent cache files: {self.agent_cache_files}",
            "",
            "## Issues",
            "",
        ]
        if self.issues:
            for issue in self.issues:
                lines.append(f"- {issue.level.upper()}: {issue.message}")
        else:
            lines.append("- None")

        lines.extend(["", "## Music", ""])
        if self.music_cues:
            for cue in self.music_cues:
                lines.append(
                    f"- `{cue.path}` start={cue.start_sec:.2f}s, "
                    f"duration={cue.duration_sec:.2f}s, end={cue.end_sec:.2f}s, "
                    f"loop={cue.loop}"
                )
        else:
            lines.append("- None")
        lines.append("")
        return "\n".join(lines)


def audit_manifest(manifest_path: Path) -> ManifestAuditReport:
    manifest_path = Path(manifest_path)
    video_dir = manifest_path.parent
    issues: list[ManifestAuditIssue] = []

    try:
        manifest = load_manifest(manifest_path)
    except Exception as exc:
        return ManifestAuditReport(
            video_dir=video_dir,
            manifest_path=manifest_path,
            total_duration_sec=0.0,
            issues=[ManifestAuditIssue("error", f"manifest validation failed: {exc}")],
        )

    asset_root = _asset_root_for_manifest_base(video_dir)
    total_duration_sec = _estimate_total_duration(manifest, video_dir, asset_root, issues)
    scene_durations = _probe_scene_durations(manifest, video_dir, asset_root, issues)
    _audit_explicit_visual_durations(manifest, scene_durations, issues)
    _audit_visual_assets(manifest, video_dir, asset_root, issues)
    music_records = _audit_music(manifest, video_dir, asset_root, total_duration_sec, issues)
    agent_cache_files = len(list((video_dir / "cache" / "agent").glob("*.agent-*.json")))

    if agent_cache_files and any(issue.level == "error" for issue in issues):
        issues.append(ManifestAuditIssue(
            "warning",
            "agent cache exists; rebuild with --reagent after fixing manifest timing errors",
        ))

    return ManifestAuditReport(
        video_dir=video_dir,
        manifest_path=manifest_path,
        total_duration_sec=total_duration_sec,
        issues=issues,
        music_cues=music_records,
        agent_cache_files=agent_cache_files,
    )


def _asset_root_for_manifest_base(base: Path) -> Path:
    if base.parent.name == "videos":
        return base.parent.parent
    return base


def _resolve_asset(rel_path: str, *, base: Path, asset_root: Path) -> Path | None:
    try:
        return resolve_asset(rel_path, base=base, allowed_base=asset_root)
    except AssetResolutionError:
        return None


def _resolve_or_issue(
    rel_path: str,
    *,
    base: Path,
    asset_root: Path,
    issues: list[ManifestAuditIssue],
    label: str,
) -> Path | None:
    try:
        return resolve_asset(rel_path, base=base, allowed_base=asset_root)
    except AssetResolutionError as exc:
        issues.append(ManifestAuditIssue("error", f"{label}: {exc}"))
        return None


def _estimate_total_duration(
    manifest: ManifestModel,
    base: Path,
    asset_root: Path,
    issues: list[ManifestAuditIssue],
) -> float:
    total = 0.0
    if manifest.intro:
        total += manifest.intro.duration_sec
        _resolve_or_issue(
            manifest.intro.visual,
            base=base,
            asset_root=asset_root,
            issues=issues,
            label="intro visual",
        )
        if manifest.intro.voiceover:
            _resolve_or_issue(
                manifest.intro.voiceover,
                base=base,
                asset_root=asset_root,
                issues=issues,
                label="intro voiceover",
            )

    for scene in manifest.scenes:
        vo_path = _resolve_or_issue(
            scene.voiceover,
            base=base,
            asset_root=asset_root,
            issues=issues,
            label=f"scene {scene.id} voiceover",
        )
        if vo_path is None:
            continue
        try:
            total += probe_duration_sec(vo_path)
        except FFprobeError as exc:
            issues.append(ManifestAuditIssue(
                "error", f"scene {scene.id} voiceover duration unavailable: {exc}"
            ))

    if manifest.outro:
        total += manifest.outro.duration_sec
        _resolve_or_issue(
            manifest.outro.visual,
            base=base,
            asset_root=asset_root,
            issues=issues,
            label="outro visual",
        )
        if manifest.outro.voiceover:
            _resolve_or_issue(
                manifest.outro.voiceover,
                base=base,
                asset_root=asset_root,
                issues=issues,
                label="outro voiceover",
            )
    return total


def _probe_scene_durations(
    manifest: ManifestModel,
    base: Path,
    asset_root: Path,
    issues: list[ManifestAuditIssue],
) -> dict[str, float]:
    durations: dict[str, float] = {}
    for scene in manifest.scenes:
        vo_path = _resolve_asset(scene.voiceover, base=base, asset_root=asset_root)
        if vo_path is None:
            continue
        try:
            durations[scene.id] = probe_duration_sec(vo_path)
        except FFprobeError:
            continue
    return durations


def _audit_explicit_visual_durations(
    manifest: ManifestModel,
    scene_durations: dict[str, float],
    issues: list[ManifestAuditIssue],
) -> None:
    for scene in manifest.scenes:
        if any(visual.duration_sec is None for visual in scene.visuals):
            continue
        scene_duration = scene_durations.get(scene.id)
        if scene_duration is None:
            continue
        visual_total = sum(float(visual.duration_sec or 0.0) for visual in scene.visuals)
        if abs(visual_total - scene_duration) > 0.05:
            issues.append(ManifestAuditIssue(
                "error",
                f"scene {scene.id} visual durations total {visual_total:.2f}s, "
                f"but voiceover is {scene_duration:.2f}s",
            ))


def _audit_visual_assets(
    manifest: ManifestModel,
    base: Path,
    asset_root: Path,
    issues: list[ManifestAuditIssue],
) -> None:
    """Make sure every visual path resolves to a real file under the asset root."""
    for scene in manifest.scenes:
        for visual in scene.visuals:
            _resolve_or_issue(
                visual.path,
                base=base,
                asset_root=asset_root,
                issues=issues,
                label=f"scene {scene.id} visual {visual.path}",
            )


def _audit_music(
    manifest: ManifestModel,
    base: Path,
    asset_root: Path,
    total_duration_sec: float,
    issues: list[ManifestAuditIssue],
) -> list[MusicCueRecord]:
    records: list[MusicCueRecord] = []
    for cue in manifest.audio.music:
        path = _resolve_or_issue(
            cue.path,
            base=base,
            asset_root=asset_root,
            issues=issues,
            label=f"music cue {cue.path}",
        )
        source_media_duration: float | None = None
        if path is not None:
            source_media_duration = _probe_music_duration(path, cue, issues)
        start_sec = cue.start_sec
        playback_duration = min(cue.duration_sec, max(0.0, total_duration_sec - start_sec))
        end_sec = start_sec + playback_duration
        if (
            not cue.loop
            and source_media_duration is not None
            and source_media_duration + 0.01 < playback_duration
        ):
            issues.append(ManifestAuditIssue(
                "warning",
                f"music cue {cue.path} source is shorter than the requested "
                f"window ({source_media_duration:.2f}s < {playback_duration:.2f}s); "
                f"set loop: true",
            ))
        records.append(MusicCueRecord(
            path=cue.path,
            start_sec=start_sec,
            duration_sec=playback_duration,
            end_sec=end_sec,
            loop=cue.loop,
        ))
    return records


def _probe_music_duration(
    path: Path,
    cue: MusicSpec,
    issues: list[ManifestAuditIssue],
) -> float | None:
    try:
        return probe_duration_sec(path)
    except FFprobeError as exc:
        issues.append(ManifestAuditIssue(
            "error", f"music cue {cue.path} duration unavailable: {exc}"
        ))
        return None
