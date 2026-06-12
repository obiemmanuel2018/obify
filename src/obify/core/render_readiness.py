from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from obify.core.anchor_validation import validate_manifest_anchors
from obify.core.assembler import assemble
from obify.core.asset_quality import file_fingerprint, inspect_still_quality
from obify.core.models import MotionVisual, SceneList, StillVisual, VideoVisual
from obify.core.settings import Settings


@dataclass(frozen=True)
class RenderReadinessIssue:
    level: str
    message: str
    scene_id: str | None = None


@dataclass(frozen=True)
class RenderReadinessReport:
    video_dir: Path
    output_path: Path | None
    scene_list: SceneList | None
    issues: list[RenderReadinessIssue]

    @property
    def errors(self) -> list[RenderReadinessIssue]:
        return [issue for issue in self.issues if issue.level == "error"]

    @property
    def warnings(self) -> list[RenderReadinessIssue]:
        return [issue for issue in self.issues if issue.level == "warning"]

    @property
    def ok(self) -> bool:
        return not self.errors


def check_render_readiness(
    video_dir: Path,
    *,
    settings: Settings | None = None,
    status_cb=None,
    strict_still_quality: bool = True,
) -> RenderReadinessReport:
    video_dir = Path(video_dir)
    manifest_path = video_dir / "manifest.yaml"
    issues: list[RenderReadinessIssue] = []
    if not manifest_path.exists():
        return RenderReadinessReport(
            video_dir=video_dir,
            output_path=None,
            scene_list=None,
            issues=[RenderReadinessIssue("error", f"missing manifest.yaml at {manifest_path}")],
        )

    anchor_issues = _check_anchor_timing(manifest_path, settings=settings, status_cb=status_cb)
    if any(issue.level == "error" for issue in anchor_issues):
        return RenderReadinessReport(
            video_dir=video_dir,
            output_path=None,
            scene_list=None,
            issues=anchor_issues,
        )
    issues.extend(anchor_issues)

    try:
        scene_list = assemble(manifest_path, settings=settings, status_cb=status_cb)
    except Exception as exc:
        return RenderReadinessReport(
            video_dir=video_dir,
            output_path=None,
            scene_list=None,
            issues=[RenderReadinessIssue("error", f"cannot assemble manifest: {exc}")],
        )

    output_path = video_dir / "output" / f"{scene_list.slug}.mp4"
    _check_output(scene_list, output_path, issues)
    _check_scenes(scene_list, issues, strict_still_quality=strict_still_quality)
    _check_audio(scene_list, issues)
    return RenderReadinessReport(
        video_dir=video_dir,
        output_path=output_path,
        scene_list=scene_list,
        issues=issues,
    )


def _check_anchor_timing(
    manifest_path: Path,
    *,
    settings: Settings | None,
    status_cb=None,
) -> list[RenderReadinessIssue]:
    report = validate_manifest_anchors(manifest_path, settings=settings, status_cb=status_cb)
    issues: list[RenderReadinessIssue] = []
    for scene in report.scenes:
        if scene.report.ok:
            continue
        for issue in scene.report.issues:
            clip = f"{issue.clip_id}: " if issue.clip_id else ""
            anchor = f" anchor={issue.anchor!r}" if issue.anchor else ""
            level = "error" if scene.source == "missing_voiceover" else "warning"
            issues.append(
                RenderReadinessIssue(
                    level,
                    f"visual anchor timing failed: {clip}{issue.message}{anchor}",
                    scene.scene_id,
                )
            )
    return issues


def render_readiness_error_summary(report: RenderReadinessReport) -> str:
    first = report.errors[0].message if report.errors else "unknown render readiness error"
    count = len(report.errors)
    suffix = "" if count == 1 else f" and {count - 1} more error(s)"
    return f"render readiness failed: {first}{suffix}. Run `obify render readiness`."


def _check_output(
    scene_list: SceneList,
    output_path: Path,
    issues: list[RenderReadinessIssue],
) -> None:
    output = scene_list.output
    if output.width <= 0 or output.height <= 0:
        issues.append(RenderReadinessIssue("error", "output resolution must be positive"))
    if output.width % 2 or output.height % 2:
        issues.append(
            RenderReadinessIssue(
                "warning",
                "output resolution has odd dimensions; h264 encoders prefer even sizes",
            )
        )
    if output.framerate <= 0:
        issues.append(RenderReadinessIssue("error", "output framerate must be positive"))
    if output.codec not in {"h264", "h265", "prores"}:
        issues.append(RenderReadinessIssue("error", f"unsupported output codec: {output.codec}"))
    if not output_path.parent.exists():
        issues.append(
            RenderReadinessIssue("warning", f"output folder will be created: {output_path.parent}")
        )


def _check_scenes(
    scene_list: SceneList,
    issues: list[RenderReadinessIssue],
    *,
    strict_still_quality: bool,
) -> None:
    if not scene_list.scenes:
        issues.append(RenderReadinessIssue("error", "manifest has no renderable scenes"))
        return

    seen_stills: dict[str, tuple[Path, str]] = {}
    for scene in scene_list.scenes:
        if scene.duration_sec <= 0:
            _issue(issues, "error", "scene duration must be positive", scene.id)
        if scene.voiceover_path is not None:
            _check_file(scene.voiceover_path, "voiceover", scene.id, issues)
        if not scene.visuals:
            _issue(issues, "error", "scene has no visuals", scene.id)
        visual_total = 0.0
        for index, clip in enumerate(scene.visuals, start=1):
            if clip.duration_sec is None or clip.duration_sec <= 0:
                _issue(issues, "error", f"visual {index} duration must be positive", scene.id)
            else:
                visual_total += clip.duration_sec
            visual = clip.visual
            if isinstance(visual, StillVisual):
                _check_file(visual.path, "still visual", scene.id, issues)
                _check_still_quality(
                    visual.path,
                    scene.id,
                    scene_list,
                    seen_stills,
                    issues,
                    strict_still_quality=strict_still_quality,
                )
            elif isinstance(visual, MotionVisual):
                _check_file(visual.path, "motion visual", scene.id, issues)
            elif isinstance(visual, VideoVisual):
                _check_file(visual.path, "video visual", scene.id, issues)
        if scene.visuals and abs(visual_total - scene.duration_sec) > 0.1:
            _issue(
                issues,
                "warning",
                (
                    f"visual durations total {visual_total:.2f}s but scene duration is "
                    f"{scene.duration_sec:.2f}s"
                ),
                scene.id,
        )


def _check_still_quality(
    path: Path,
    scene_id: str,
    scene_list: SceneList,
    seen_stills: dict[str, tuple[Path, str]],
    issues: list[RenderReadinessIssue],
    *,
    strict_still_quality: bool,
) -> None:
    if not path.exists() or not path.is_file() or path.stat().st_size <= 0:
        return

    for issue in inspect_still_quality(
        path,
        output_width=scene_list.output.width,
        output_height=scene_list.output.height,
        min_usable_side=min(320, scene_list.output.width, scene_list.output.height),
    ):
        level = issue.level
        if not strict_still_quality and level == "error":
            level = "warning"
        _issue(issues, level, issue.message, scene_id)

    fingerprint = file_fingerprint(path)
    if fingerprint is None:
        return
    previous = seen_stills.get(fingerprint)
    if previous is None:
        seen_stills[fingerprint] = (path, scene_id)
        return
    previous_path, previous_scene_id = previous
    if path == previous_path and scene_id == previous_scene_id:
        return
    _issue(
        issues,
        "warning",
        (
            f"still visual repeats an existing image: {path} "
            f"(also used by {previous_scene_id}: {previous_path})"
        ),
        scene_id,
    )


def _check_audio(scene_list: SceneList, issues: list[RenderReadinessIssue]) -> None:
    total = scene_list.total_duration_sec
    for cue in scene_list.audio.music:
        _check_file(cue.path, "music arc", None, issues)
        _check_timed_audio(cue.path, cue.start_sec, cue.duration_sec, total, issues)
    for cue in scene_list.audio.sound_effects:
        _check_file(cue.path, "sound effect", None, issues)
        _check_timed_audio(cue.path, cue.start_sec, cue.duration_sec, total, issues)
    for cue in scene_list.audio.ambience:
        _check_file(cue.path, "ambience", None, issues)
        _check_timed_audio(cue.path, cue.start_sec, cue.duration_sec, total, issues)
    for segment in (scene_list.intro, scene_list.outro):
        if segment is None:
            continue
        if segment.duration_sec <= 0:
            issues.append(RenderReadinessIssue("error", "intro/outro duration must be positive"))
        _check_file(segment.visual_path, "intro/outro visual", None, issues)
        if segment.voiceover_path is not None:
            _check_file(segment.voiceover_path, "intro/outro voiceover", None, issues)


def _check_timed_audio(
    path: Path,
    start_sec: float,
    duration_sec: float,
    total_duration_sec: float,
    issues: list[RenderReadinessIssue],
) -> None:
    if start_sec < 0:
        issues.append(RenderReadinessIssue("error", f"audio starts before 0s: {path}"))
    if duration_sec <= 0:
        issues.append(RenderReadinessIssue("error", f"audio duration must be positive: {path}"))
    if start_sec + duration_sec > total_duration_sec + 0.1:
        issues.append(
            RenderReadinessIssue(
                "warning",
                (
                    f"audio cue extends past final frame: {path} "
                    f"ends at {start_sec + duration_sec:.2f}s, render is "
                    f"{total_duration_sec:.2f}s"
                ),
            )
        )


def _check_file(
    path: Path,
    label: str,
    scene_id: str | None,
    issues: list[RenderReadinessIssue],
) -> None:
    if not path.exists():
        _issue(issues, "error", f"missing {label}: {path}", scene_id)
        return
    if not path.is_file():
        _issue(issues, "error", f"{label} is not a file: {path}", scene_id)
        return
    if path.stat().st_size <= 0:
        _issue(issues, "error", f"{label} is empty: {path}", scene_id)


def _issue(
    issues: list[RenderReadinessIssue],
    level: str,
    message: str,
    scene_id: str | None,
) -> None:
    issues.append(RenderReadinessIssue(level=level, message=message, scene_id=scene_id))
