from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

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


def inspect_video(video_dir: Path) -> InspectReport:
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
    overlay_count = 0
    for scene in scenes:
        scene_id = scene.get("id", "<unknown>")
        if "pace" in scene:
            issues.append(InspectIssue(
                "error",
                f"{scene_id}: pace field has been removed; use visual clip anchors or duration_sec timing",
            ))
        vo = scene.get("voiceover")
        if isinstance(vo, dict):
            vo_output = vo.get("output")
            if vo.get("type") != "generated":
                issues.append(InspectIssue("error", f"{scene_id}: unsupported voiceover mapping"))
            elif vo_output:
                referenced += 1
                if not (video_dir / vo_output).exists():
                    issues.append(InspectIssue(
                        "error",
                        f"{scene_id}: missing generated voiceover {vo_output}; "
                        "run obify generate voiceover",
                    ))
            else:
                issues.append(InspectIssue("error", f"{scene_id}: generated voiceover missing output"))
        elif vo:
            referenced += 1
            if not (video_dir / vo).exists():
                issues.append(InspectIssue("error", f"{scene_id}: missing voiceover {vo}"))
        elif vo is None:
            pass
        else:
            issues.append(InspectIssue("error", f"{scene_id}: unsupported voiceover field"))

        still = scene.get("still")
        if isinstance(still, dict):
            still_output = still.get("output")
            if still.get("type") != "generated":
                issues.append(InspectIssue("error", f"{scene_id}: unsupported still mapping"))
            elif still_output:
                referenced += 1
                if not (video_dir / still_output).exists():
                    issues.append(InspectIssue(
                        "error",
                        f"{scene_id}: missing generated still {still_output}; "
                        "run obify generate stills",
                    ))
            else:
                issues.append(InspectIssue("error", f"{scene_id}: generated still missing output"))

        visuals = scene.get("visuals") or ([scene["visual"]] if scene.get("visual") else [])
        if not visuals:
            issues.append(InspectIssue("error", f"{scene_id}: no visual or visuals"))
        elif len(visuals) > 1 and any(not visual.get("anchor") for visual in visuals):
            issues.append(InspectIssue(
                "warning",
                f"{scene_id}: some visual clips have no anchors; obify will infer timing",
            ))
        for visual in visuals:
            if "cue" in visual:
                issues.append(InspectIssue(
                    "error",
                    f"{scene_id}: visual cue is not supported; use anchors",
                ))
            vtype = visual.get("type")
            if vtype == "generated_still":
                output_path = visual.get("output")
                if output_path:
                    referenced += 1
                    asset_path = video_dir / output_path
                    if not asset_path.exists():
                        issues.append(InspectIssue(
                            "error",
                            f"{scene_id}: missing generated still visual {output_path}; "
                            "run obify generate stills",
                        ))
                        continue
                    if asset_path.suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp"}:
                        issues.append(InspectIssue(
                            "warning",
                            f"{scene_id}: generated still visual is not an image: {output_path}",
                        ))
                else:
                    issues.append(InspectIssue(
                        "error",
                        f"{scene_id}: generated still visual missing output",
                    ))
                continue
            if vtype == "generated_motion":
                source = visual.get("source")
                output_path = visual.get("output")
                if source:
                    referenced += 1
                    if not (video_dir / source).exists():
                        issues.append(InspectIssue(
                            "error",
                            f"{scene_id}: missing generated motion source {source}",
                        ))
                else:
                    issues.append(InspectIssue(
                        "error",
                        f"{scene_id}: generated motion missing source",
                    ))
                if output_path:
                    referenced += 1
                    asset_path = video_dir / output_path
                    if not asset_path.exists():
                        issues.append(InspectIssue(
                            "error",
                            f"{scene_id}: missing generated motion {output_path}; "
                            "run obify generate motion",
                        ))
                        continue
                    if asset_path.suffix.lower() not in {".mp4", ".mov", ".mkv", ".webm"}:
                        issues.append(InspectIssue(
                            "warning",
                            f"{scene_id}: generated motion is not a video: {output_path}",
                        ))
                else:
                    issues.append(InspectIssue(
                        "error",
                        f"{scene_id}: generated motion missing output",
                    ))
                continue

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

    if overlay_count == 0:
        issues.append(InspectIssue("warning", "no title_card or text_overlays configured"))
    if not (video_dir / "output").exists():
        issues.append(InspectIssue("warning", "output directory does not exist yet"))

    return InspectReport(video_dir, issues, len(scenes), referenced)
