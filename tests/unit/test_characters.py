from pathlib import Path

import yaml

from obify.core.characters import (
    CharacterRegistryError,
    approve_character_reference,
    assert_character_lock_ready,
    character_lock_context,
    inspect_character_status,
    load_character_registry,
    plan_character_registry,
)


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


def test_plan_character_registry_from_script_characters(tmp_path: Path):
    (tmp_path / "script.md").write_text(
        """## Scene 01

Characters:
shiphrah, puah

Voiceover:
Story.
""",
        encoding="utf-8",
    )

    registry = plan_character_registry(tmp_path)

    assert [character.id for character in registry.characters] == ["shiphrah", "puah"]
    assert (tmp_path / "inputs" / "references" / "characters.yaml").exists()
    assert registry.by_id()["shiphrah"].lock_strength == "high"
    assert registry.by_id()["shiphrah"].approved is False


def test_approve_character_reference_promotes_candidate(tmp_path: Path):
    plan_character_registry(tmp_path)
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
