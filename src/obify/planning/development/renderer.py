from __future__ import annotations

import yaml

from obify.planning.development.models import DevelopedScript


def render_developed_script(script: DevelopedScript) -> str:
    lines: list[str] = []
    if script.frontmatter:
        lines.append("---")
        lines.extend(yaml.safe_dump(script.frontmatter, sort_keys=False).strip().splitlines())
        lines.append("---")
        lines.append("")
    lines.append(f"# {script.title}")
    if script.notes:
        lines.append("")
        lines.append("Production Notes:")
        lines.extend(f"- {note}" for note in script.notes)
    for index, scene in enumerate(script.scenes, start=1):
        lines.append("")
        lines.append(f"## Scene {index:02d}: {scene.title}")
        if scene.duration:
            lines.append(f"Duration: {scene.duration}")
            lines.append("")
        if scene.characters:
            lines.append("Characters:")
            lines.append(", ".join(scene.characters))
            lines.append("")
        lines.append("Voiceover:")
        lines.append(scene.voiceover.strip())
        if scene.voiceover_direction:
            lines.append("")
            lines.append("Voiceover Direction:")
            lines.append(scene.voiceover_direction.strip())
        lines.append("")
        lines.append("Visual:")
        lines.append(scene.visual.strip())
        if scene.motion:
            lines.append("")
            lines.append("Motion:")
            lines.append(scene.motion.strip())
        if scene.sfx:
            lines.append("")
            lines.append("SFX:")
            lines.append(scene.sfx.strip())
        if scene.music:
            lines.append("")
            lines.append("Music:")
            lines.append(scene.music.strip())
        if scene.notes:
            lines.append("")
            lines.append("Notes:")
            lines.append(scene.notes.strip())
    lines.append("")
    return "\n".join(lines)
