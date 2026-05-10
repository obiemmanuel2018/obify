from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any
import re

import yaml

from obify.core.channel import load_channel_defaults, merge_manifest_with_channel_defaults


@dataclass(frozen=True)
class InspectIssue:
    level: str
    message: str


@dataclass(frozen=True)
class InspectReport:
    video_dir: Path
    issues: list[InspectIssue]
    scenes: int
    referenced_assets: int

    @property
    def ok(self) -> bool:
        return not any(issue.level == "error" for issue in self.issues)


def _load_raw_manifest(path: Path) -> dict[str, Any]:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ValueError("manifest top-level must be a mapping")
    return merge_manifest_with_channel_defaults(data, load_channel_defaults(path.parent))


def _description_quality_issue(description: Any) -> str | None:
    if not isinstance(description, str) or not description.strip():
        return "missing description"
    words = [word for word in description.strip().split() if word]
    if len(words) < 4 or len(description.strip()) < 24:
        return "description is too short to guide semantic pacing"
    generic = {"image", "picture", "photo", "scene", "visual", "shot"}
    meaningful = [word.strip(".,;:!?\"'()[]{}").lower() for word in words]
    if meaningful and all(word in generic for word in meaningful):
        return "description is too generic to guide semantic pacing"
    if re.search(r"'[^']{4,}'", description) is None:
        return "description has no quoted transcript anchor"
    return None


def inspect_video(video_dir: Path, *, agent_available: bool = False) -> InspectReport:
    video_dir = Path(video_dir)
    issues: list[InspectIssue] = []
    manifest_path = video_dir / "manifest.yaml"
    if not manifest_path.exists():
        return InspectReport(video_dir, [InspectIssue("error", "missing manifest.yaml")], 0, 0)

    try:
        data = _load_raw_manifest(manifest_path)
    except Exception as exc:
        return InspectReport(video_dir, [InspectIssue("error", f"cannot read manifest: {exc}")], 0, 0)

    output = data.get("output", {}) or {}
    if output.get("format") != "mp4":
        issues.append(InspectIssue("error", f"output.format must be mp4, got {output.get('format')!r}"))
    if not output.get("resolution"):
        issues.append(InspectIssue("error", "output.resolution is missing"))

    scenes = data.get("scenes", []) or []
    if not scenes:
        issues.append(InspectIssue("error", "manifest has no scenes"))

    referenced = 0
    pace_agent_count = 0
    overlay_count = 0
    for scene in scenes:
        scene_id = scene.get("id", "<unknown>")
        vo = scene.get("voiceover")
        if vo:
            referenced += 1
            if not (video_dir / vo).exists():
                issues.append(InspectIssue("error", f"{scene_id}: missing voiceover {vo}"))
        else:
            issues.append(InspectIssue("error", f"{scene_id}: missing voiceover field"))

        if scene.get("pace") == "agent":
            pace_agent_count += 1
            visuals_for_desc = scene.get("visuals") or ([scene["visual"]] if scene.get("visual") else [])
            if len(visuals_for_desc) <= 1:
                issues.append(InspectIssue(
                    "warning",
                    f"{scene_id}: pace agent is unnecessary with only one visual",
                ))
            for visual in visuals_for_desc:
                issue = _description_quality_issue(visual.get("description"))
                if visual.get("duration_sec") is None and issue:
                    issues.append(InspectIssue(
                        "warning",
                        f"{scene_id}: pace agent visual {issue}: {visual.get('path')}",
                    ))

        visuals = scene.get("visuals") or ([scene["visual"]] if scene.get("visual") else [])
        if not visuals:
            issues.append(InspectIssue("error", f"{scene_id}: no visual or visuals"))
        elif (
            len(visuals) > 1
            and scene.get("pace") is None
            and all(visual.get("duration_sec") is None for visual in visuals)
        ):
            issues.append(InspectIssue(
                "warning",
                f"{scene_id}: multiple visuals have no pace; obify will use sentence pacing",
            ))
        for visual in visuals:
            path = visual.get("path")
            if not path:
                issues.append(InspectIssue("error", f"{scene_id}: visual missing path"))
                continue
            referenced += 1
            asset_path = video_dir / path
            if not asset_path.exists():
                issues.append(InspectIssue("error", f"{scene_id}: missing visual {path}"))
                continue
            suffix = asset_path.suffix.lower()
            vtype = visual.get("type")
            if vtype == "still" and suffix not in {".png", ".jpg", ".jpeg", ".webp"}:
                issues.append(InspectIssue("warning", f"{scene_id}: still visual is not an image: {path}"))
            if vtype == "motion" and suffix not in {".mp4", ".mov", ".mkv", ".webm"}:
                issues.append(InspectIssue("warning", f"{scene_id}: motion visual is not a video: {path}"))

        if scene.get("title_card"):
            overlay_count += 1
        overlay_count += len(scene.get("text_overlays") or [])

    audio = data.get("audio", {}) or {}
    for cue in audio.get("music") or []:
        path = cue.get("path")
        if path:
            referenced += 1
            if not (video_dir / path).exists():
                issues.append(InspectIssue("error", f"missing music cue {path}"))

    if pace_agent_count and not agent_available:
        issues.append(InspectIssue(
            "warning",
            f"{pace_agent_count} scenes use pace: agent; configure agent.api_key or rely on cache",
        ))
    if overlay_count == 0:
        issues.append(InspectIssue("warning", "no title_card or text_overlays configured"))
    if not (video_dir / "output").exists():
        issues.append(InspectIssue("warning", "output directory does not exist yet"))

    return InspectReport(video_dir, issues, len(scenes), referenced)
