from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from obify.core.assembler import assemble
from obify.core.manifest import load_manifest
from obify.core.quality import inspect_output
from obify.core.settings import Settings
from obify.shorts.manifest_builder import SHORTS_ROOT
from obify.shorts.models import ShortsQAIssue, ShortsQAResult


class ShortsQAError(ValueError):
    pass


def qa_shorts(
    video_dir: Path,
    *,
    settings: Settings | None = None,
    selected: list[str] | None = None,
) -> ShortsQAResult:
    video_dir = Path(video_dir)
    short_dirs = _short_dirs(video_dir, selected=selected)
    issues: list[ShortsQAIssue] = []
    for short_dir in short_dirs:
        short_id = short_dir.name
        manifest_path = short_dir / "manifest.yaml"
        if not manifest_path.exists():
            issues.append(ShortsQAIssue("error", f"missing manifest.yaml at {manifest_path}", short_id))
            continue
        try:
            manifest = load_manifest(manifest_path)
        except Exception as exc:
            issues.append(ShortsQAIssue("error", f"invalid manifest: {exc}", short_id))
            continue
        issues.extend(_manifest_checks(short_id, manifest))
        try:
            scene_list = assemble(manifest_path, settings=settings)
        except Exception as exc:
            issues.append(ShortsQAIssue("error", f"cannot assemble short: {exc}", short_id))
            continue
        issues.extend(_scene_list_checks(short_id, scene_list))
        output_path = short_dir / "output" / f"{manifest.slug}.mp4"
        if not output_path.exists():
            issues.append(ShortsQAIssue("error", f"rendered short is missing: {output_path}", short_id))
            continue
        try:
            report = inspect_output(output_path, scene_list)
        except Exception as exc:
            issues.append(ShortsQAIssue("error", f"output QA failed: {exc}", short_id))
            continue
        for check in report.checks:
            if not check.ok:
                level = "error" if check.blocks_release else "warning"
                issues.append(ShortsQAIssue(level, f"{check.name}: {check.detail}", short_id))

    report_path = default_shorts_qa_path(video_dir)
    _write_report(report_path, video_dir=video_dir, issues=issues)
    return ShortsQAResult(video_dir=video_dir, issues=tuple(issues), report_path=report_path)


def default_shorts_qa_path(video_dir: Path) -> Path:
    return Path(video_dir) / "cache" / "shorts" / "qa.json"


def _short_dirs(video_dir: Path, *, selected: list[str] | None) -> list[Path]:
    root = video_dir / SHORTS_ROOT
    if selected:
        return [root / short_id for short_id in selected]
    if not root.exists():
        raise ShortsQAError(f"missing shorts folder: {root}")
    dirs = sorted(path for path in root.iterdir() if path.is_dir())
    if not dirs:
        raise ShortsQAError(f"no compiled shorts found under {root}")
    return dirs


def _manifest_checks(short_id: str, manifest: Any) -> list[ShortsQAIssue]:
    issues: list[ShortsQAIssue] = []
    width_text, _, height_text = manifest.output.resolution.partition("x")
    width = int(width_text)
    height = int(height_text)
    if height <= width:
        issues.append(ShortsQAIssue("error", "short output must be vertical", short_id))
    if manifest.output.resolution != "1080x1920":
        issues.append(
            ShortsQAIssue(
                "warning",
                f"preferred Shorts resolution is 1080x1920, got {manifest.output.resolution}",
                short_id,
            )
        )
    if manifest.output.style != "shorts":
        issues.append(ShortsQAIssue("warning", f"output style should be shorts, got {manifest.output.style}", short_id))
    if manifest.intro is not None or manifest.outro is not None:
        issues.append(ShortsQAIssue("warning", "shorts should not carry long-form intro/outro segments", short_id))
    first = manifest.scenes[0]
    has_hook = first.title_card is not None or any(
        overlay.kind in {"title", "caption"} and overlay.start_sec <= 1.5
        for overlay in first.text_overlays
    )
    if not has_hook:
        issues.append(ShortsQAIssue("error", "first scene needs a hook/title/caption in the first 1.5s", short_id))
    return issues


def _scene_list_checks(short_id: str, scene_list: Any) -> list[ShortsQAIssue]:
    issues: list[ShortsQAIssue] = []
    duration = scene_list.total_duration_sec
    if duration > 60.0:
        issues.append(ShortsQAIssue("error", f"short duration exceeds 60s: {duration:.2f}s", short_id))
    if duration < 15.0:
        issues.append(ShortsQAIssue("warning", f"short is very brief: {duration:.2f}s", short_id))
    if not any(scene.voiceover_path is not None for scene in scene_list.scenes):
        issues.append(ShortsQAIssue("warning", "short has no scene voiceover", short_id))
    if not all(scene.visuals for scene in scene_list.scenes):
        issues.append(ShortsQAIssue("error", "every short scene needs at least one visual", short_id))
    return issues


def _write_report(path: Path, *, video_dir: Path, issues: list[ShortsQAIssue]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload: dict[str, Any] = {
        "video_dir": str(video_dir),
        "ok": not any(issue.level == "error" for issue in issues),
        "errors": sum(1 for issue in issues if issue.level == "error"),
        "warnings": sum(1 for issue in issues if issue.level == "warning"),
        "issues": [issue.to_dict() for issue in issues],
    }
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
