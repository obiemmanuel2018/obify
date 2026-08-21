from __future__ import annotations

from pathlib import Path

import pytest

from obify.domain import AssetPlan, AssetRequest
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
