from __future__ import annotations

from pathlib import Path

import pytest

from obify.domain import AssetPlan, AssetRequest, CharacterCatalog, CharacterProfile
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.contracts.state import PipelineState
from obify.pipeline.stages import CharacterStage, DeterministicImageProvider


def _state(*, character_ids: tuple[str, ...], cast: tuple[dict[str, object], ...]) -> PipelineState:
    return PipelineState(
        assets=AssetPlan(
            requests=(
                AssetRequest(
                    request_id="visual-001",
                    kind="image",
                    prompt="A presenter in a market.",
                    character_ids=character_ids,
                    metadata={"stage": "visual", "cast": cast},
                ),
            )
        )
    )


def test_named_character_gets_one_reference_request_and_shot_attachment(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode", episode_id="episode")
    state = _state(
        character_ids=("host",),
        cast=({"entity_id": "host", "name": "Host", "visual_description": "Warm presenter"},),
    )

    result = CharacterStage(provider=DeterministicImageProvider()).run(context, state)

    assert result.characters is not None
    assert [profile.character_id for profile in result.characters.profiles] == ["host"]
    assert result.assets is not None
    reference, shot = result.assets.requests
    assert reference.purpose == "character_reference"
    assert reference.output_path is not None
    assert shot.reference_images == (reference.output_path,)
    assert shot.depends_on_request_ids == (reference.request_id,)


def test_generic_group_is_prompt_only(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode", episode_id="episode")
    state = _state(
        character_ids=("crowd",),
        cast=({"entity_id": "crowd", "entity_type": "anonymous_ensemble"},),
    )

    result = CharacterStage(provider=DeterministicImageProvider()).run(context, state)

    assert result.characters is not None and result.characters.profiles == ()
    assert result.assets is not None and len(result.assets.requests) == 1


def test_character_stage_replaces_prior_reference_requests_on_rerun(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode", episode_id="episode")
    state = _state(
        character_ids=("host",),
        cast=({"entity_id": "host", "visual_description": "Warm presenter"},),
    )

    first = CharacterStage(provider=DeterministicImageProvider()).run(context, state)
    second = CharacterStage(provider=DeterministicImageProvider()).run(context, first)

    assert second.assets is not None
    assert [request.purpose for request in second.assets.requests].count("character_reference") == 1


def test_character_reference_uses_the_configured_visual_language(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode",
        episode_id="episode",
        settings={
            "visual_identity": {
                "variant": "premium_stylized_historical_animation",
                "art_direction": {
                    "medium": "Illustrated historical reconstruction.",
                    "character_style": "Believable illustrated people.",
                    "lighting": "Cinematic lighting.",
                },
                "channel_rules": {"no_readable_text": True, "avoid": ["photorealism"]},
            }
        },
    )
    state = _state(
        character_ids=("host",),
        cast=({"entity_id": "host", "visual_description": "Warm presenter"},),
    )

    result = CharacterStage(provider=DeterministicImageProvider()).run(context, state)

    assert result.assets is not None
    prompt = result.assets.requests[0].prompt or ""
    assert "premium stylized historical animation" in prompt
    assert "human rendering" in prompt
    assert "photorealism or uncanny realism" in prompt


def test_missing_explicit_reference_fails(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode",
        episode_id="episode",
        settings={
            "characters": {
                "episode": {
                    "host": {
                        "name": "Host",
                        "visual_description": "Warm presenter",
                        "reference_image": "missing.png",
                    }
                }
            }
        },
    )
    state = _state(character_ids=("host",), cast=({"entity_id": "host"},))

    with pytest.raises(ValueError, match="reference_image does not exist"):
        CharacterStage(provider=DeterministicImageProvider()).run(context, state)


def test_discovered_visible_character_reuses_discovery_profile(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode", episode_id="episode")
    state = _state(
        character_ids=("joseph-lockard",),
        cast=({"entity_id": "joseph-lockard"},),
    ).with_characters(
        CharacterCatalog(
            profiles=(
                CharacterProfile(
                    character_id="joseph-lockard",
                    name="Joseph Lockard",
                    visual_description="Conservative illustrated historical depiction; no claimed likeness.",
                    scope="episode",
                    reference_image=str(tmp_path / "episode" / "assets" / "characters" / "joseph-lockard" / "reference.png"),
                    source="discovered",
                    source_ids=("src-001",),
                    claim_ids=("claim-001",),
                    depiction_policy="conservative_illustrated",
                ),
            )
        )
    )

    result = CharacterStage(provider=DeterministicImageProvider()).run(context, state)

    assert result.characters is not None
    assert result.characters.get("joseph-lockard").source == "discovered"
    assert result.assets is not None
    reference, shot = result.assets.requests
    assert reference.purpose == "character_reference"
    assert shot.reference_images == (reference.output_path,)
