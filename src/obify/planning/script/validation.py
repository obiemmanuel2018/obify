from __future__ import annotations

from obify.planning.script.models import ScriptDocument, ScriptIssue


def validate_script(document: ScriptDocument) -> tuple[ScriptIssue, ...]:
    issues: list[ScriptIssue] = []
    if not document.title:
        issues.append(ScriptIssue("warning", "script has no title in frontmatter or # heading"))
    if not document.scenes:
        issues.append(ScriptIssue("error", "script must contain at least one ## scene heading"))
        return tuple(issues)

    seen_ids: set[str] = set()
    for scene in document.scenes:
        if scene.id in seen_ids:
            issues.append(
                ScriptIssue(
                    "error",
                    f"duplicate scene id {scene.id!r}; use unique scene numbers",
                    scene.line,
                )
            )
        seen_ids.add(scene.id)
        if not scene.voiceover.strip():
            issues.append(
                ScriptIssue(
                    "error",
                    f"{scene.id} is missing a Voiceover block",
                    scene.line,
                )
            )
        if not any((scene.visual, scene.motion)):
            issues.append(
                ScriptIssue(
                    "warning",
                    f"{scene.id} has no Visual or Motion note",
                    scene.line,
                )
            )
    return tuple(issues)
