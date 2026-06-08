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

Voiceover TTS:
[serious] The king thought fear would be enough. [short pause]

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
    assert first.id == "scene_01"
    assert first.title == "Cold Open"
    assert first.duration == "25s"
    assert first.characters == ("shiphrah", "puah")
    assert "fear would be enough" in first.voiceover
    assert first.voiceover_tts == "[serious] The king thought fear would be enough. [short pause]"
    assert "tone: serious" in first.voiceover_direction
    assert "royal court" in first.visual
    assert "Slow push" in first.motion
    assert "distant footsteps" in first.sfx
    assert "Sparse" in first.music
    second = document.scenes[1]
    assert second.id == "scene_02"
    assert second.title == "The Refusal"
    assert second.voiceover.startswith("Two women heard")


def test_parse_script_file_errors_on_invalid_frontmatter(tmp_path: Path):
    path = tmp_path / "script.md"
    path.write_text("---\n- bad\n---\n\n## Scene 01\n\nVoiceover:\nHi\n", encoding="utf-8")

    with pytest.raises(ScriptParseError, match="frontmatter must be a YAML mapping"):
        parse_script_file(path)


def test_validate_script_requires_scene():
    no_scene = parse_script("---\ntitle: Empty\n---\n\nNo scenes yet.\n")
    no_scene_issues = validate_script(no_scene)
    assert any(issue.level == "error" and "at least one" in issue.message for issue in no_scene_issues)

    missing_voiceover = parse_script("## Scene 01\n\nVisual:\nA quiet room.\n")
    issues = validate_script(missing_voiceover)
    assert not [issue for issue in issues if issue.level == "error"]


def test_validate_script_warns_without_visual_or_motion():
    document = parse_script("## Scene 01\n\nVoiceover:\nOnly narration.\n")

    issues = validate_script(document)

    assert not [issue for issue in issues if issue.level == "error"]
    assert any(issue.level == "warning" and "Visual, Visual Clips, or Motion" in issue.message for issue in issues)


def test_parse_script_reads_top_level_sfx_cues():
    document = parse_script(
        """---
title: Clip Anchored SFX
sfx_cues:
  - id: sfx-sticks
    prompt: Brittle sticks lifted from dust.
    start_clip_id: scene_01_clip_01
---

## Scene 01: Sticks

Voiceover:
She gathered sticks.

Visual Clips:
  - id: scene_01_clip_01
    type: still
    prompt: Widow gathering sticks near the gate.
"""
    )

    assert len(document.sfx_cues) == 1
    assert document.sfx_cues[0].id == "sfx-sticks"
    assert document.sfx_cues[0].start_clip_id == "scene_01_clip_01"
    assert not [issue for issue in validate_script(document) if issue.level == "error"]


def test_parse_script_tolerates_utf8_bom_before_frontmatter():
    document = parse_script(
        "\ufeff---\n"
        "title: BOM Script\n"
        "music_arcs:\n"
        "  - id: opening-bed\n"
        "    prompt: Quiet bed.\n"
        "    start_scene_id: scene_01\n"
        "    end_scene_id: scene_01\n"
        "---\n\n"
        "## Scene 01\n\n"
        "Voiceover:\n"
        "A calm opening.\n"
    )

    assert document.title == "BOM Script"
    assert len(document.music_arcs) == 1
    assert document.music_arcs[0].id == "opening-bed"


def test_parse_script_reads_top_level_ambience_cues():
    document = parse_script(
        """---
title: Ambience
ambience_cues:
  - id: gate-bed
    prompt: Soft gate ambience under narration.
    start_scene_id: scene_01
    starts_before_scene_sec: 0.6
    ends_after_scene_sec: 0.8
    mix:
      role: ambient
      base_gain_db: -18
      ducked_gain_db: -28
---

## Scene 01: Gate

Voiceover:
She waited at the gate.

Visual:
A quiet gate at dusk.
"""
    )

    assert len(document.ambience_cues) == 1
    assert document.ambience_cues[0].id == "gate-bed"
    assert document.ambience_cues[0].start_scene_id == "scene_01"
    assert document.ambience_cues[0].starts_before_scene_sec == 0.6
    assert document.ambience_cues[0].mix.base_gain_db == -18
    assert not [issue for issue in validate_script(document) if issue.level == "error"]


def test_validate_script_accepts_underscore_clip_refs():
    document = parse_script(
        """---
title: Clip Anchored SFX
sfx_cues:
  - id: sfx-sticks
    prompt: Brittle sticks lifted from dust.
    start_clip_id: scene_01_clip_01
    end_clip_id: scene_01_clip_01
---

## Scene 01: Sticks

Voiceover:
She gathered sticks.

Visual Clips:
  - id: scene_01_clip_01
    type: still
    prompt: Widow gathering sticks near the gate.
"""
    )

    assert not [issue for issue in validate_script(document) if issue.level == "error"]
