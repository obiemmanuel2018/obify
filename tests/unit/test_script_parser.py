from pathlib import Path

import pytest

from obify.planning.script import ScriptParseError, parse_script, parse_script_file, validate_script


SCRIPT_TEXT = """---
title: Shiphrah and Puah
style: cinematic documentary
duration: 8m
---

# Episode 01

## Scene 01: Cold Open
duration: 25s

Characters:
shiphrah, puah

Voiceover:
The king thought fear would be enough.

Voiceover Direction:
tone: serious, intimate
pause after: The king thought fear would be enough. 0.8s

Visual:
A dark royal court, torchlight, tense atmosphere.

Motion:
Slow push toward the empty throne.

SFX:
Low room tone, distant footsteps.

Music:
Sparse, tense strings.

## 02 - The Refusal

Voiceover: Two women heard the command and refused to obey it.

Visual:
Two midwives walking through a narrow alley at dawn.
"""


def test_parse_script_reads_frontmatter_and_scene_blocks():
    document = parse_script(SCRIPT_TEXT)

    assert document.title == "Shiphrah and Puah"
    assert document.frontmatter["style"] == "cinematic documentary"
    assert len(document.scenes) == 2
    first = document.scenes[0]
    assert first.id == "scene-01"
    assert first.title == "Cold Open"
    assert first.duration == "25s"
    assert first.characters == ("shiphrah", "puah")
    assert "fear would be enough" in first.voiceover
    assert "tone: serious" in first.voiceover_direction
    assert "royal court" in first.visual
    assert "Slow push" in first.motion
    assert "distant footsteps" in first.sfx
    assert "Sparse" in first.music
    second = document.scenes[1]
    assert second.id == "scene-02"
    assert second.title == "The Refusal"
    assert second.voiceover.startswith("Two women heard")


def test_parse_script_file_errors_on_invalid_frontmatter(tmp_path: Path):
    path = tmp_path / "script.md"
    path.write_text("---\n- bad\n---\n\n## Scene 01\n\nVoiceover:\nHi\n", encoding="utf-8")

    with pytest.raises(ScriptParseError, match="frontmatter must be a YAML mapping"):
        parse_script_file(path)


def test_validate_script_requires_scene_and_voiceover():
    no_scene = parse_script("---\ntitle: Empty\n---\n\nNo scenes yet.\n")
    no_scene_issues = validate_script(no_scene)
    assert any(issue.level == "error" and "at least one" in issue.message for issue in no_scene_issues)

    missing_voiceover = parse_script("## Scene 01\n\nVisual:\nA quiet room.\n")
    issues = validate_script(missing_voiceover)
    assert any(issue.level == "error" and "Voiceover" in issue.message for issue in issues)


def test_validate_script_warns_without_visual_or_motion():
    document = parse_script("## Scene 01\n\nVoiceover:\nOnly narration.\n")

    issues = validate_script(document)

    assert not [issue for issue in issues if issue.level == "error"]
    assert any(issue.level == "warning" and "Visual or Motion" in issue.message for issue in issues)
