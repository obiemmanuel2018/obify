from __future__ import annotations

from typing import Any

from obify.core.settings import PlanningSettings
from obify.planning.development.models import DevelopedScript, StoryDevelopmentRequest
from obify.planning.development.renderer import render_developed_script
from obify.planning.script import ScriptParseError, parse_script, validate_script


def validate_developed_script(
    script: DevelopedScript,
    *,
    settings: PlanningSettings | None = None,
) -> list[str]:
    errors: list[str] = []
    seen: set[str] = set()
    for scene in script.scenes:
        if scene.id in seen:
            errors.append(f"duplicate scene id {scene.id!r}")
        seen.add(scene.id)
        if not scene.title.strip():
            errors.append(f"{scene.id} missing title")
        if not scene.voiceover.strip():
            errors.append(f"{scene.id} missing voiceover")
        if not scene.visual.strip():
            errors.append(f"{scene.id} missing visual")
    errors.extend(_character_reference_errors(script))
    errors.extend(_budget_errors(script, settings or PlanningSettings()))
    return errors


def validate_rendered_script(
    script: DevelopedScript,
    *,
    request: StoryDevelopmentRequest,
) -> list[str]:
    rendered = render_developed_script(script)
    try:
        document = parse_script(rendered, path=request.path.with_name("script.md"))
    except ScriptParseError as exc:
        return [f"rendered script parse error: {exc}"]
    return [
        script_issue_message(issue)
        for issue in validate_script(document)
        if issue.level == "error"
    ]


def script_issue_message(issue: Any) -> str:
    location = f"line {issue.line}: " if issue.line else ""
    return f"rendered script validation error: {location}{issue.message}"


def _character_reference_errors(script: DevelopedScript) -> list[str]:
    referenced = {
        character_id
        for scene in script.scenes
        for character_id in scene.characters
        if character_id.strip()
    }
    if not referenced:
        return []
    defined = {character.id for character in script.characters}
    missing = sorted(referenced - defined)
    if not missing:
        return []
    return [
        "top-level characters missing for scene character ids: "
        + ", ".join(repr(character_id) for character_id in missing)
    ]


def _budget_errors(script: DevelopedScript, settings: PlanningSettings) -> list[str]:
    budgets = settings.development.budgets
    checks = (
        ("motion", "motion_scenes", budgets.motion_scenes.mode, budgets.motion_scenes.count),
        ("music", "music_tracks", budgets.music_tracks.mode, budgets.music_tracks.count),
        ("sfx", "sfx_cues", budgets.sfx_cues.mode, budgets.sfx_cues.count),
    )
    errors: list[str] = []
    for field, label, mode, count in checks:
        actual = sum(1 for scene in script.scenes if _has_value(getattr(scene, field)))
        if mode == "max" and actual > count:
            errors.append(
                f"budget exceeded for {label}: expected at most {count}, got {actual}"
            )
        if mode == "exact" and actual != count:
            errors.append(
                f"budget mismatch for {label}: expected exactly {count}, got {actual}"
            )
    return errors


def _has_value(value: str | None) -> bool:
    return bool(value and value.strip())
