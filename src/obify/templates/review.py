from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from obify.core.assembler import assemble
from obify.core.quality import default_quality_report_path
from obify.core.settings import Settings
from obify.templates.direction import (
    MOTION_PLAN_NAME,
    SCENE_SLOT_PLAN_NAME,
    TEMPLATE_BRIEF_NAME,
    TEMPLATE_DIRECTION_DIR,
    TYPOGRAPHY_PLAN_NAME,
    VISUAL_STYLE_BRIEFS_NAME,
    load_template_direction_context,
)

AE_REVIEW_DIR = Path("cache") / "ae"
AE_REVIEW_REPORT_NAME = "review.json"
AE_REVIEW_FRAMES_DIR = Path("cache") / "ae" / "review-frames"

ReviewLevel = Literal["error", "warning", "info"]


class TemplateReviewError(RuntimeError):
    """Raised when AE template review artifacts cannot be produced."""


@dataclass(frozen=True)
class TemplateReviewIssue:
    level: ReviewLevel
    code: str
    message: str
    scene_id: str | None = None
    slot_id: str | None = None
    timestamp_sec: float | None = None

    @property
    def blocks_release(self) -> bool:
        return self.level == "error"

    def to_dict(self) -> dict[str, Any]:
        return {
            "level": self.level,
            "code": self.code,
            "message": self.message,
            "scene_id": self.scene_id,
            "slot_id": self.slot_id,
            "timestamp_sec": self.timestamp_sec,
        }


@dataclass(frozen=True)
class TemplateReviewReport:
    video_dir: Path
    output_path: Path | None
    frame_dir: Path
    template_id: str | None
    render_mode: str | None
    checks: list[dict[str, Any]]
    issues: list[TemplateReviewIssue]
    artifacts: dict[str, Any]

    @property
    def ok(self) -> bool:
        return all(not issue.blocks_release for issue in self.issues)

    @property
    def warnings(self) -> list[TemplateReviewIssue]:
        return [issue for issue in self.issues if issue.level == "warning"]

    @property
    def errors(self) -> list[TemplateReviewIssue]:
        return [issue for issue in self.issues if issue.level == "error"]

    def summary(self) -> str:
        passed = sum(1 for check in self.checks if check.get("ok"))
        return (
            f"{passed}/{len(self.checks)} AE template checks passed, "
            f"{len(self.errors)} error(s), {len(self.warnings)} warning(s)"
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "summary": self.summary(),
            "video_dir": str(self.video_dir),
            "output_path": str(self.output_path) if self.output_path else None,
            "frame_dir": str(self.frame_dir),
            "template_id": self.template_id,
            "render_mode": self.render_mode,
            "checks": self.checks,
            "issues": [issue.to_dict() for issue in self.issues],
            "artifacts": self.artifacts,
            "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }


def review_after_effects_episode(
    video_dir: Path,
    *,
    settings: Settings,
    output_path: Path | None = None,
    extract_frames: bool = True,
) -> TemplateReviewReport:
    video_dir = Path(video_dir).resolve()
    manifest_path = video_dir / "manifest.yaml"
    if not manifest_path.exists():
        raise TemplateReviewError(f"manifest not found: {manifest_path}")
    context = load_template_direction_context(video_dir)
    if context is None:
        raise TemplateReviewError(
            "template direction artifacts are missing; run `obify ae direct <episode> --template <id>` first"
        )

    scene_list = assemble(manifest_path, settings=settings)
    frame_dir = video_dir / AE_REVIEW_FRAMES_DIR
    resolved_output = _resolve_output_path(video_dir, output_path)
    checks: list[dict[str, Any]] = []
    issues: list[TemplateReviewIssue] = []

    _check_direction_artifacts(video_dir, checks, issues)
    _check_typography(context, checks, issues)
    _check_visual_safe_areas(context, checks, issues)
    _check_script_fidelity(context, checks, issues)
    frame_artifacts = _review_frames(
        output_path=resolved_output,
        scene_list=scene_list,
        frame_dir=frame_dir,
        enabled=extract_frames,
    )
    _check_frame_artifacts(frame_artifacts, checks, issues)

    template_brief = context.get("template_brief") or {}
    template = template_brief.get("template") or {}
    artifacts = {
        "direction": {
            "template_brief": str(video_dir / TEMPLATE_DIRECTION_DIR / TEMPLATE_BRIEF_NAME),
            "scene_slot_plan": str(video_dir / TEMPLATE_DIRECTION_DIR / SCENE_SLOT_PLAN_NAME),
            "visual_style_briefs": str(video_dir / TEMPLATE_DIRECTION_DIR / VISUAL_STYLE_BRIEFS_NAME),
            "typography_plan": str(video_dir / TEMPLATE_DIRECTION_DIR / TYPOGRAPHY_PLAN_NAME),
            "motion_plan": str(video_dir / TEMPLATE_DIRECTION_DIR / MOTION_PLAN_NAME),
        },
        "frames": frame_artifacts,
    }
    return TemplateReviewReport(
        video_dir=video_dir,
        output_path=resolved_output,
        frame_dir=frame_dir,
        template_id=template.get("id") or (context.get("typography_plan") or {}).get("template_id"),
        render_mode=template_brief.get("render_mode") or template.get("render_mode"),
        checks=checks,
        issues=issues,
        artifacts=artifacts,
    )


def write_template_review_report(report: TemplateReviewReport) -> Path:
    path = report.video_dir / AE_REVIEW_DIR / AE_REVIEW_REPORT_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report.to_dict(), indent=2), encoding="utf-8")
    return path


def merge_template_review_into_quality_report(report: TemplateReviewReport) -> Path | None:
    qa_path = default_quality_report_path(report.video_dir)
    if not qa_path.exists():
        return None
    try:
        data = json.loads(qa_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise TemplateReviewError(f"quality report is not valid JSON: {qa_path}") from exc
    data["after_effects"] = report.to_dict()
    checks = list(data.get("checks") or [])
    checks.append(
        {
            "name": "after_effects_template_review",
            "ok": report.ok,
            "detail": report.summary(),
            "severity": "error",
        }
    )
    data["checks"] = checks
    data["ok"] = bool(data.get("ok", True)) and report.ok
    data["summary"] = _quality_summary(checks)
    qa_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return qa_path


def _resolve_output_path(video_dir: Path, output_path: Path | None) -> Path | None:
    if output_path is not None:
        return Path(output_path).resolve()
    render_report = _load_json(video_dir / "cache" / "ae" / "render-report.json") or {}
    raw = render_report.get("output_path")
    if raw:
        return Path(raw).resolve()
    render_summary = _load_json(video_dir / "cache" / "render" / "summary.json") or {}
    raw = render_summary.get("output_path") or render_summary.get("output")
    if isinstance(raw, str):
        return Path(raw).resolve()
    output_dir = video_dir / "output"
    candidates = sorted(output_dir.glob("*.mp4")) if output_dir.exists() else []
    return candidates[0].resolve() if candidates else None


def _check_direction_artifacts(
    video_dir: Path,
    checks: list[dict[str, Any]],
    issues: list[TemplateReviewIssue],
) -> None:
    required = [
        TEMPLATE_BRIEF_NAME,
        SCENE_SLOT_PLAN_NAME,
        VISUAL_STYLE_BRIEFS_NAME,
        TYPOGRAPHY_PLAN_NAME,
        MOTION_PLAN_NAME,
    ]
    missing = [name for name in required if not (video_dir / TEMPLATE_DIRECTION_DIR / name).exists()]
    _add_check(
        checks,
        issues,
        name="direction_artifacts",
        ok=not missing,
        message=(
            "Template direction artifacts are complete."
            if not missing
            else "Missing template direction artifacts: " + ", ".join(missing)
        ),
        code="missing_direction_artifacts",
        level="error",
    )


def _check_typography(
    context: dict[str, Any],
    checks: list[dict[str, Any]],
    issues: list[TemplateReviewIssue],
) -> None:
    typography = context.get("typography_plan") or {}
    scenes = typography.get("scenes") or []
    overlong: list[TemplateReviewIssue] = []
    unsupported: list[TemplateReviewIssue] = []
    dense = False
    low_palette = len(typography.get("palette") or []) < 2
    for scene in scenes:
        scene_id = str(scene.get("scene_id") or "")
        constraints = scene.get("line_length_constraints") or {}
        max_chars = _int_or_none(constraints.get("max_chars")) or 64
        for key in ("title_card_copy", "lower_third_copy"):
            text = str(scene.get(key) or "")
            if text and len(text) > max_chars:
                overlong.append(
                    TemplateReviewIssue(
                        "error",
                        "text_over_max_chars",
                        f"{key} is {len(text)} characters, above the template limit of {max_chars}.",
                        scene_id=scene_id,
                    )
                )
        if str(scene.get("caption_density") or "").lower() in {"heavy", "dense", "high"}:
            dense = True
        if _unsupported_claim(scene):
            unsupported.append(
                TemplateReviewIssue(
                    "warning",
                    "possible_unsupported_title_claim",
                    "Title/lower-third copy contains terms that are not visible in the script fidelity notes.",
                    scene_id=scene_id,
                )
            )
    checks.append(
        _check_dict(
            "text_fit",
            not overlong,
            "Title and lower-third copy fit template character limits."
            if not overlong
            else f"{len(overlong)} text item(s) exceed template character limits.",
        )
    )
    issues.extend(overlong)
    _add_check(
        checks,
        issues,
        name="caption_density",
        ok=not dense,
        message="Caption density is suitable for template readability."
        if not dense
        else "One or more scenes use dense caption settings that need manual review.",
        code="caption_density_high",
        level="warning",
    )
    _add_check(
        checks,
        issues,
        name="contrast_basis",
        ok=not low_palette,
        message="Template palette has enough colors for contrast review."
        if not low_palette
        else "Template palette has fewer than two colors; verify text contrast manually.",
        code="contrast_manual_review",
        level="warning",
    )
    checks.append(
        _check_dict(
            "script_claims",
            not unsupported,
            "Template text stays aligned with script fidelity notes."
            if not unsupported
            else f"{len(unsupported)} text item(s) need script-claim review.",
        )
    )
    issues.extend(unsupported)


def _check_visual_safe_areas(
    context: dict[str, Any],
    checks: list[dict[str, Any]],
    issues: list[TemplateReviewIssue],
) -> None:
    template_brief = context.get("template_brief") or {}
    mapped_slots = template_brief.get("mapped_slots") or {}
    visual_slots = [
        (slot_id, slot)
        for slot_id, slot in mapped_slots.items()
        if isinstance(slot, dict) and slot.get("kind") in {"image", "video"}
    ]
    missing_safe = [
        TemplateReviewIssue(
            "warning",
            "missing_visual_safe_area",
            "Visual slot has no safe-area metadata; verify subject placement against title layers.",
            slot_id=str(slot_id),
        )
        for slot_id, slot in visual_slots
        if not slot.get("safe_area")
    ]
    _add_check(
        checks,
        issues,
        name="visual_safe_area",
        ok=not missing_safe,
        message="Visual slots include safe-area metadata."
        if not missing_safe
        else f"{len(missing_safe)} visual slot(s) are missing safe-area metadata.",
        code="missing_visual_safe_area",
        level="warning",
    )
    issues.extend(missing_safe)

    visual_briefs = (context.get("visual_style_briefs") or {}).get("briefs") or []
    weak_negative_space = [
        TemplateReviewIssue(
            "warning",
            "subject_occlusion_manual_review",
            "Visual guidance does not explicitly reserve negative space for template typography.",
            scene_id=str(brief.get("scene_id") or ""),
        )
        for brief in visual_briefs
        if "negative space" not in str(brief.get("prompt_guidance") or "").lower()
    ]
    checks.append(
        _check_dict(
            "subject_occlusion",
            not weak_negative_space,
            "Visual prompts reserve negative space for template layers."
            if not weak_negative_space
            else f"{len(weak_negative_space)} scene(s) need subject-occlusion review.",
        )
    )
    issues.extend(weak_negative_space)


def _check_script_fidelity(
    context: dict[str, Any],
    checks: list[dict[str, Any]],
    issues: list[TemplateReviewIssue],
) -> None:
    visual_briefs = (context.get("visual_style_briefs") or {}).get("briefs") or []
    missing = []
    unwanted_text = []
    for brief in visual_briefs:
        scene_id = str(brief.get("scene_id") or "")
        if not brief.get("script_intent") or not brief.get("must_preserve"):
            missing.append(
                TemplateReviewIssue(
                    "error",
                    "missing_script_fidelity",
                    "Scene is missing script intent or must-preserve guidance for template adaptation.",
                    scene_id=scene_id,
                )
            )
        guidance = str(brief.get("prompt_guidance") or "").lower()
        if not any(token in guidance for token in ("no text", "without text", "avoid text", "avoid logos", "watermark")):
            unwanted_text.append(
                TemplateReviewIssue(
                    "warning",
                    "image_text_logo_manual_review",
                    "Generated visual guidance does not explicitly ban unwanted text, logos, or watermarks.",
                    scene_id=scene_id,
                )
            )
    checks.append(
        _check_dict(
            "script_fidelity",
            not missing,
            "Script-critical subject, setting, and mood guidance is present."
            if not missing
            else f"{len(missing)} scene(s) lack script-fidelity guidance.",
        )
    )
    issues.extend(missing)
    checks.append(
        _check_dict(
            "image_text_logo_guard",
            not unwanted_text,
            "Visual guidance includes unwanted text/logo guardrails."
            if not unwanted_text
            else f"{len(unwanted_text)} scene(s) need generated-image text/logo review.",
        )
    )
    issues.extend(unwanted_text)


def _review_frames(
    *,
    output_path: Path | None,
    scene_list,
    frame_dir: Path,
    enabled: bool,
) -> dict[str, Any]:
    frame_dir.mkdir(parents=True, exist_ok=True)
    points: list[dict[str, Any]] = []
    for scene in scene_list.scenes:
        title_ts = scene.start_sec + min(0.5, max(scene.duration_sec / 2, 0.0))
        lower_ts = scene.start_sec + min(max(scene.duration_sec - 0.5, 0.0), max(scene.duration_sec / 2, 0.0))
        points.append({"scene_id": scene.id, "kind": "title", "timestamp_sec": round(title_ts, 3)})
        if lower_ts != title_ts:
            points.append({"scene_id": scene.id, "kind": "lower_third", "timestamp_sec": round(lower_ts, 3)})
    frames: list[dict[str, Any]] = []
    errors: list[str] = []
    if not enabled:
        return {"enabled": False, "directory": str(frame_dir), "points": points, "frames": frames, "errors": errors}
    if output_path is None or not output_path.exists():
        errors.append("final output not found; review frames were not extracted")
        return {"enabled": True, "directory": str(frame_dir), "points": points, "frames": frames, "errors": errors}
    for index, point in enumerate(points, start=1):
        frame_path = frame_dir / f"{index:03d}_{point['scene_id']}_{point['kind']}.jpg"
        command = [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-ss",
            f"{point['timestamp_sec']:.3f}",
            "-i",
            str(output_path),
            "-frames:v",
            "1",
            "-q:v",
            "2",
            str(frame_path),
        ]
        error = _run_ffmpeg(command)
        if error:
            errors.append(f"{frame_path.name}: {error}")
            continue
        frames.append({**point, "path": str(frame_path)})
    return {"enabled": True, "directory": str(frame_dir), "points": points, "frames": frames, "errors": errors}


def _check_frame_artifacts(
    frame_artifacts: dict[str, Any],
    checks: list[dict[str, Any]],
    issues: list[TemplateReviewIssue],
) -> None:
    if not frame_artifacts.get("enabled"):
        _add_check(
            checks,
            issues,
            name="review_frames",
            ok=False,
            message="Review frame extraction was skipped.",
            code="review_frames_skipped",
            level="warning",
        )
        return
    errors = frame_artifacts.get("errors") or []
    _add_check(
        checks,
        issues,
        name="review_frames",
        ok=not errors,
        message="Title and lower-third review frames were extracted."
        if not errors
        else "; ".join(errors[:3]),
        code="review_frame_extraction_failed",
        level="warning",
    )


def _add_check(
    checks: list[dict[str, Any]],
    issues: list[TemplateReviewIssue],
    *,
    name: str,
    ok: bool,
    message: str,
    code: str,
    level: ReviewLevel,
) -> None:
    checks.append(_check_dict(name, ok, message))
    if not ok:
        issues.append(TemplateReviewIssue(level, code, message))


def _check_dict(name: str, ok: bool, detail: str) -> dict[str, Any]:
    return {"name": name, "ok": ok, "detail": detail}


def _unsupported_claim(scene: dict[str, Any]) -> bool:
    text = " ".join(
        str(scene.get(key) or "")
        for key in ("title_card_copy", "lower_third_copy")
    ).lower()
    fidelity = " ".join(str(item) for item in scene.get("script_fidelity_notes") or []).lower()
    important_words = [
        word.strip(".,:;!?()[]{}\"'")
        for word in text.split()
        if len(word.strip(".,:;!?()[]{}\"'")) >= 5
    ]
    return any(word not in fidelity for word in important_words)


def _run_ffmpeg(command: list[str]) -> str | None:
    try:
        proc = subprocess.run(command, capture_output=True, text=True, timeout=120)
    except FileNotFoundError:
        return "ffmpeg binary not found on PATH"
    except subprocess.TimeoutExpired:
        return "ffmpeg timed out while extracting review frame"
    if proc.returncode != 0:
        return (proc.stderr or proc.stdout or "ffmpeg failed").strip()
    return None


def _load_json(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def _quality_summary(checks: list[dict[str, Any]]) -> str:
    passed = sum(1 for check in checks if check.get("ok"))
    errors = sum(
        1
        for check in checks
        if not check.get("ok") and check.get("severity", "error") == "error"
    )
    warnings = sum(
        1
        for check in checks
        if not check.get("ok") and check.get("severity") == "warning"
    )
    return f"{passed}/{len(checks)} checks passed, {errors} error(s), {warnings} warning(s)"


def _int_or_none(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None
