from __future__ import annotations

from typing import Any

from obify.planning.development.models import DevelopedScript, StoryDevelopmentRequest
from obify.planning.development.renderer import render_developed_script
from obify.planning.script import ScriptParseError, parse_script, validate_script


def validate_developed_script(script: DevelopedScript) -> list[str]:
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
