from pathlib import Path

import yaml

from obify.core.characters import (
    CharacterRegistryError,
    approve_character_reference,
    assert_character_lock_ready,
    character_lock_context,
    inspect_character_status,
    load_character_registry,
    sync_character_registry,
    write_developed_character_registry,
)
from obify.planning.development.models import CharacterDesign, DevelopedScript


def test_load_character_registry_merges_channel_and_video(tmp_path: Path):
    channel = tmp_path / "channels" / "the-footnoted"
    video = channel / "videos" / "episode-01"
    channel_registry = channel / "inputs" / "references" / "characters.yaml"
    video_registry = video / "inputs" / "references" / "characters.yaml"
    channel_registry.parent.mkdir(parents=True)
    video_registry.parent.mkdir(parents=True)
    channel_registry.write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "characters": [
                    {
                        "id": "shiphrah",
                        "name": "Shiphrah",
                        "reference_images": ["assets/references/characters/shiphrah/main.png"],
                        "approved": False,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    video_registry.write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "characters": [
                    {
                        "id": "shiphrah",
                        "name": "Shiphrah locked",
                        "reference_images": ["assets/references/characters/shiphrah/approved.png"],
                        "approved": True,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    registry = load_character_registry(video)

    assert registry.by_id()["shiphrah"].name == "Shiphrah locked"
    assert registry.by_id()["shiphrah"].approved is True


def test_character_lock_context_resolves_approved_reference_images(tmp_path: Path):
    image = tmp_path / "assets" / "references" / "characters" / "shiphrah" / "approved.png"
    image.parent.mkdir(parents=True)
    image.write_bytes(b"image")
    (tmp_path / "characters.yaml").write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "characters": [
                    {
                        "id": "shiphrah",
                        "reference_images": ["assets/references/characters/shiphrah/approved.png"],
                        "lock_strength": "high",
                        "approved": True,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    context = character_lock_context(tmp_path, ["shiphrah"])

    assert context.character_ids == ("shiphrah",)
    assert context.lock_strength == "high"
    assert context.approved is True
    assert context.reference_images == (image.resolve().as_posix(),)
    assert_character_lock_ready(tmp_path, context)


def test_high_character_lock_requires_approved_reference_image(tmp_path: Path):
    (tmp_path / "characters.yaml").write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "characters": [
                    {
                        "id": "shiphrah",
                        "reference_images": ["assets/references/characters/shiphrah/missing.png"],
                        "lock_strength": "high",
                        "approved": True,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    context = character_lock_context(tmp_path, ["shiphrah"])

    assert context.approved is False
    try:
        assert_character_lock_ready(tmp_path, context)
    except CharacterRegistryError as exc:
        assert "not approved or are missing" in str(exc)
    else:
        raise AssertionError("expected missing reference to fail")


def test_sync_character_registry_from_script_characters(tmp_path: Path):
    (tmp_path / "script.md").write_text(
        """---
title: Midwives of Egypt
visual_style: grounded biblical historical realism
---

## Scene 01

Characters:
shiphrah, puah

Voiceover:
Story.

Visual:
Two Hebrew midwives stand inside a modest Nile Delta home, tense but composed.
""",
        encoding="utf-8",
    )

    registry = sync_character_registry(tmp_path)

    assert [character.id for character in registry.characters] == ["shiphrah", "puah"]
    assert (tmp_path / "inputs" / "references" / "characters.yaml").exists()
    assert registry.by_id()["shiphrah"].lock_strength == "high"
    assert registry.by_id()["shiphrah"].approved is False
    assert "Midwives of Egypt" in registry.by_id()["shiphrah"].description
    assert "Two Hebrew midwives" in registry.by_id()["shiphrah"].prompt
    assert "Reference image requirements" in registry.by_id()["shiphrah"].prompt
    assert "Avoid:" in registry.by_id()["shiphrah"].prompt
    assert registry.by_id()["shiphrah"].visual_traits["visual_style"] == (
        "grounded biblical historical realism"
    )


def test_write_developed_character_registry_uses_agent_character_prompt(tmp_path: Path):
    developed = DevelopedScript(
        title="Widow of Zarephath",
        scenes=(),
        characters=(
            CharacterDesign(
                id="the-widow",
                name="The Widow of Zarephath",
                description="A Phoenician widow, lean from famine and emotionally restrained.",
                prompt="Cinematic reference portrait of a Phoenician widow in worn dark linen, clear face, neutral background.",
                visual_traits={
                    "age": "late 30s",
                    "wardrobe": "worn dark linen wrap",
                    "avoid": ["royal styling", "modern jewelry"],
                },
            ),
        ),
    )

    registry = write_developed_character_registry(tmp_path, developed)

    assert registry is not None
    character = registry.by_id()["the-widow"]
    assert character.prompt.startswith("Cinematic reference portrait")
    assert character.description.startswith("A Phoenician widow")
    assert character.visual_traits["wardrobe"] == "worn dark linen wrap"
    assert (tmp_path / "inputs" / "references" / "characters.yaml").exists()


def test_sync_character_registry_upgrades_legacy_default_prompt(tmp_path: Path):
    (tmp_path / "script.md").write_text(
        """# Widow of Zarephath

## Scene 01

Characters:
ahab

Voiceover:
The king's choices leave the land under a hard famine.

Visual:
A severe Israelite ruler in a drought-stricken palace corridor, guarded and dangerous.
""",
        encoding="utf-8",
    )
    (tmp_path / "characters.yaml").write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "characters": [
                    {
                        "id": "ahab",
                        "name": "Ahab",
                        "prompt": (
                            "Character reference portrait of Ahab. Neutral background, "
                            "clear face, consistent wardrobe, cinematic documentary style, "
                            "full production reference."
                        ),
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    registry = sync_character_registry(tmp_path)

    ahab = registry.by_id()["ahab"]
    assert "drought-stricken palace corridor" in ahab.prompt
    assert "generic face unrelated to the story" in ahab.prompt
    assert "Widow of Zarephath" in ahab.description


def test_sync_character_registry_preserves_custom_prompt(tmp_path: Path):
    (tmp_path / "script.md").write_text(
        """## Scene 01

Characters:
elijah

Voiceover:
Elijah arrives in the famine.

Visual:
An exhausted prophet approaches a poor village gate.
""",
        encoding="utf-8",
    )
    (tmp_path / "characters.yaml").write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "characters": [
                    {
                        "id": "elijah",
                        "name": "Elijah",
                        "prompt": "Use this exact approved custom casting direction.",
                        "visual_traits": {"age_range": "older adult"},
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    registry = sync_character_registry(tmp_path)

    elijah = registry.by_id()["elijah"]
    assert elijah.prompt == "Use this exact approved custom casting direction."
    assert elijah.visual_traits["age_range"] == "older adult"
    assert "An exhausted prophet" in " ".join(elijah.visual_traits["role_evidence"])


def test_approve_character_reference_promotes_candidate(tmp_path: Path):
    sync_character_registry(tmp_path)
    (tmp_path / "inputs" / "references" / "characters.yaml").write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "characters": [{"id": "shiphrah", "name": "Shiphrah", "approved": False}],
            }
        ),
        encoding="utf-8",
    )
    candidate = tmp_path / "assets" / "references" / "characters" / "shiphrah" / "candidate.png"
    candidate.parent.mkdir(parents=True)
    candidate.write_bytes(b"candidate")

    character = approve_character_reference(tmp_path, "shiphrah")

    approved = tmp_path / "assets" / "references" / "characters" / "shiphrah" / "approved.png"
    assert approved.read_bytes() == b"candidate"
    assert character.approved is True
    assert character.reference_images == ("assets/references/characters/shiphrah/approved.png",)


def test_inspect_character_status_reports_next_command(tmp_path: Path):
    (tmp_path / "characters.yaml").write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "characters": [{"id": "shiphrah", "lock_strength": "high", "approved": False}],
            }
        ),
        encoding="utf-8",
    )

    report = inspect_character_status(tmp_path)

    assert not report.ready
    assert report.characters[0].id == "shiphrah"
    assert report.characters[0].next_command
    assert "characters generate" in report.characters[0].next_command
