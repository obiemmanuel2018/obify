from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from obify.planning.compiler import ManifestCompileError, parse_duration_hint
from obify.planning.context import PlanningContext
from obify.planning.intelligence.models import AssetDirection, IntelligenceResult


@dataclass(frozen=True)
class IntelligenceIssue:
    level: Literal["error", "warning"]
    message: str
    scene_id: str | None = None


class IntelligenceValidationError(ValueError):
    def __init__(self, issues: list[IntelligenceIssue]):
        self.issues = tuple(issues)
        messages = "; ".join(issue.message for issue in issues if issue.level == "error")
        super().__init__(messages or "intelligence result is invalid")


def validate_intelligence_result(
    context: PlanningContext,
    result: IntelligenceResult,
) -> list[IntelligenceIssue]:
    issues: list[IntelligenceIssue] = []
    script_scenes = {scene.id: scene for scene in context.script.scenes}
    result_scenes = {scene.id: scene for scene in result.scenes}

    if len(result_scenes) != len(result.scenes):
        issues.append(IntelligenceIssue("error", "scene ids must be unique"))

    missing = [scene.id for scene in context.script.scenes if scene.id not in result_scenes]
    extra = [scene.id for scene in result.scenes if scene.id not in script_scenes]
    for scene_id in missing:
        issues.append(IntelligenceIssue("error", f"missing intelligence for scene {scene_id!r}", scene_id))
    for scene_id in extra:
        issues.append(IntelligenceIssue("error", f"unknown scene id {scene_id!r}", scene_id))

    for scene in result.scenes:
        if scene.id not in script_scenes:
            continue
        if not scene.voiceover.text:
            issues.append(IntelligenceIssue("error", "voiceover text is required", scene.id))
        if not scene.still and not scene.motion:
            issues.append(IntelligenceIssue("error", "scene needs still or motion direction", scene.id))
        if scene.still and not scene.still.prompt:
            issues.append(IntelligenceIssue("error", "still prompt is required", scene.id))
        if scene.motion and not scene.motion.prompt:
            issues.append(IntelligenceIssue("error", "motion prompt is required", scene.id))
        if scene.motion and not scene.still:
            issues.append(IntelligenceIssue("error", "motion direction requires a still direction", scene.id))
        if scene.music and not scene.music.prompt:
            issues.append(IntelligenceIssue("error", "music prompt is required", scene.id))
        if scene.sfx and not scene.sfx.prompt:
            issues.append(IntelligenceIssue("error", "sfx prompt is required", scene.id))
        for label, duration in _durations(scene):
            _validate_duration(issues, scene.id, label, duration)
        for label, direction in _directions(scene):
            _validate_provider_model_pair(issues, scene.id, label, direction)

    return issues


def _durations(scene):
    yield "scene", scene.duration
    for label, direction in _directions(scene):
        if direction:
            yield label, direction.duration


def _directions(scene):
    yield "voiceover", scene.voiceover
    yield "still", scene.still
    yield "motion", scene.motion
    yield "music", scene.music
    yield "sfx", scene.sfx


def _validate_duration(
    issues: list[IntelligenceIssue],
    scene_id: str,
    label: str,
    duration: str | None,
) -> None:
    if not duration:
        return
    try:
        parse_duration_hint(duration)
    except ManifestCompileError:
        issues.append(
            IntelligenceIssue("error", f"{label} duration is unsupported: {duration!r}", scene_id)
        )


def _validate_provider_model_pair(
    issues: list[IntelligenceIssue],
    scene_id: str,
    label: str,
    direction: AssetDirection | None,
) -> None:
    if direction is None:
        return
    if direction.model and not direction.provider:
        issues.append(
            IntelligenceIssue("error", f"{label} model override requires provider override", scene_id)
        )
