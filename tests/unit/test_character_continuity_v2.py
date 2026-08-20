from __future__ import annotations

from pathlib import Path

from obify.domain import (
    AssetPlan,
    AssetRequest,
)
from obify.pipeline import PipelineContext, PipelineState
from obify.pipeline.stages import (
    CharacterPlanningStage,
    CharacterReferenceStage,
    ContinuityStage,
    DeterministicImageProvider,
)


def _cast(
    entity_id: str,
    *,
    entity_type: str = "named_identity",
    prominence: str = "primary",
    face_visibility: str = "clear",
    continuity_mode: str = "required",
    look_id: str | None = None,
    moment_id: str | None = None,
) -> dict[str, object]:
    return {
        "entity_id": entity_id,
        "entity_type": entity_type,
        "prominence": prominence,
        "face_visibility": face_visibility,
        "continuity_mode": continuity_mode,
        "look_id": look_id,
        "moment_id": moment_id,
    }


def _visual_state(*cast: dict[str, object]) -> PipelineState:
    ids = tuple(str(item["entity_id"]) for item in cast)
    return PipelineState(
        assets=AssetPlan(
            requests=(
                AssetRequest(
                    request_id="visual-001",
                    kind="image",
                    prompt="A poison-tasting scene with distinct people.",
                    metadata={
                        "stage": "visual",
                        "clip_id": "clip-001",
                        "character_ids": ids,
                        "visible_character_ids": ids,
                        "cast": cast,
                    },
                ),
            )
        )
    )


def test_poison_taster_cast_separates_identities_and_keeps_group_anonymous(
    tmp_path: Path,
) -> None:
    context = PipelineContext(project_root=tmp_path / "episode", episode_id="episode")
    state = _visual_state(
        _cast("taster", look_id="taster-cave-v1", moment_id="first-root-test"),
        _cast("elder"),
        _cast("child"),
        _cast(
            "group",
            entity_type="anonymous_ensemble",
            prominence="background",
            face_visibility="partial",
            continuity_mode="off",
        ),
    )

    planned = CharacterPlanningStage().run(context, state)

    profiles = {item.character_id: item for item in planned.character_plan.characters}
    assert profiles["group"].entity_type == "anonymous_ensemble"
    assert profiles["group"].identity_spec is None
    assert profiles["group"].lock == "none"
    assert profiles["taster"].lock == "high"
    assert profiles["elder"].identity_spec != profiles["child"].identity_spec
    assert profiles["taster"].description != profiles["elder"].description
    assert {item.ensemble_id for item in planned.character_plan.ensembles} == {"group"}


def test_hidden_recurring_identity_stays_bound_while_ensemble_has_no_reference(
    tmp_path: Path,
) -> None:
    reference = tmp_path / "taster.png"
    reference.write_bytes(b"reference")
    context = PipelineContext(
        project_root=tmp_path / "episode",
        episode_id="episode",
        settings={
            "characters": {
                "taster": {
                    "lock": "high",
                    "status": "ready",
                    "approved": True,
                    "reference_images": (reference.as_posix(),),
                    "identity_spec": {
                        "age_band": "adult",
                        "face_shape": "long angular face",
                        "nose": "slightly crooked nose",
                        "hair": "coarse dark hair",
                    },
                },
                "group": {
                    "entity_type": "anonymous_ensemble",
                    "lock": "none",
                },
            }
        },
    )
    state = _visual_state(
        _cast(
            "taster",
            face_visibility="hidden",
            continuity_mode="off",
            look_id="taster-cave-v1",
            moment_id="first-root-test",
        ),
        _cast(
            "group",
            entity_type="anonymous_ensemble",
            prominence="background",
            face_visibility="partial",
            continuity_mode="off",
        ),
    )

    bound = ContinuityStage().run(context, state)

    request = bound.assets.requests[0]
    assert request.metadata["required_reference_images"] == (reference.as_posix(),)
    assert "Do not repeat one face" in request.prompt
    assert bound.continuity.bindings[0].reference_images == (reference.as_posix(),)


def test_continuity_stage_does_not_cap_required_named_identity_references(tmp_path: Path) -> None:
    references = []
    characters = {}
    for name in ("taster", "elder"):
        path = tmp_path / f"{name}.png"
        path.write_bytes(name.encode())
        references.append(path)
        characters[name] = {
            "lock": "high",
            "status": "ready",
            "approved": True,
            "reference_images": (path.as_posix(),),
        }
    context = PipelineContext(
        project_root=tmp_path / "episode",
        episode_id="episode",
        settings={
            "characters": characters,
            "generation": {"image": {"max_reference_images": 1}},
        },
    )

    bound = ContinuityStage().run(context, _visual_state(_cast("taster"), _cast("elder")))

    request = bound.assets.requests[0]
    assert request.metadata["required_reference_images"] == tuple(
        path.as_posix() for path in references
    )
    assert bound.continuity.bindings[0].reference_images == tuple(
        path.as_posix() for path in references
    )


def test_generated_reference_is_ready_after_technical_validation(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode",
        episode_id="episode",
        settings={
            "characters": {
                "taster": {
                    "lock": "high",
                    "identity_spec": {
                        "age_band": "adult",
                        "face_shape": "long angular face",
                        "nose": "slightly crooked nose",
                        "hair": "coarse dark hair",
                    },
                }
            }
        },
    )
    state = _visual_state(_cast("taster"))
    CharacterReferenceStage(provider=DeterministicImageProvider()).run(context, state)
    profile = context.settings["characters"]["episode"]["taster"]
    assert profile["status"] == "ready"
    assert profile["approved"] is True
    assert profile["references"][0]["fingerprint"]
    assert profile["references"][0]["provider"] == "deterministic_png"


def test_character_reference_retry_reuses_existing_slot_with_old_fingerprint(
    tmp_path: Path,
) -> None:
    class _CountingImageProvider:
        name = "counting_png"

        def __init__(self) -> None:
            self.delegate = DeterministicImageProvider()
            self.calls: list[str] = []

        def output_suffix(self, request: AssetRequest) -> str:
            return self.delegate.output_suffix(request)

        def generate(self, request: AssetRequest, output_path: Path):
            self.calls.append(request.request_id)
            return self.delegate.generate(request, output_path)

    context = PipelineContext(
        project_root=tmp_path / "episode",
        episode_id="episode",
        settings={"characters": {"taster": {"lock": "high", "reference_count": 2}}},
    )
    existing = (
        context.project.root
        / "cache"
        / "assets"
        / "characters"
        / "taster"
        / "reference-01-r1-oldfingerprint.png"
    )
    DeterministicImageProvider().generate(
        AssetRequest(request_id="old-reference", kind="image", prompt="old"),
        existing,
    )
    provider = _CountingImageProvider()

    result = CharacterReferenceStage(provider=provider).run(
        context,
        _visual_state(_cast("taster")),
    )

    profile = context.settings["characters"]["episode"]["taster"]
    assert profile["reference_images"][0] == existing.as_posix()
    assert len(profile["reference_images"]) == 2
    assert provider.calls == ["character-reference-taster-02"]
    assert result.artifacts["character_reference"]["generated_count"] == 1


def test_balanced_pack_keeps_look_separate_from_identity_references(
    tmp_path: Path,
) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode",
        episode_id="episode",
        settings={
            "characters": {
                "taster": {
                    "lock": "high",
                    "wardrobe": "rough fur wrap with a woven root pouch",
                    "identity_spec": {
                        "age_band": "adult",
                        "face_shape": "long angular face",
                        "nose": "slightly crooked nose",
                        "hair": "coarse dark hair",
                    },
                }
            }
        },
    )
    state = _visual_state(
        _cast(
            "taster",
            look_id="taster-cave-v1",
            moment_id="first-root-test",
        )
    )
    planned = CharacterPlanningStage().run(context, state)
    generated = CharacterReferenceStage(provider=DeterministicImageProvider()).run(context, planned)
    bound = ContinuityStage().run(context, generated)

    references = context.settings["characters"]["episode"]["taster"]["references"]
    assert {item["reference_type"] for item in references} == {"identity"}
    assert len(references) == 2
    request = bound.assets.requests[0]
    assert request.metadata["look_reference_images"] == {}
    assert request.metadata["character_reference_images"]["taster"] == (references[0]["path"],)
    assert request.metadata["reference_manifest"] == ("Reference image 1 -> taster, identity only",)
    assert request.metadata["character_appearance_contract"] == (
        {
            "character_id": "taster",
            "entity_type": "named_identity",
            "prominence": "primary",
            "face_visibility": "clear",
            "continuity_mode": "required",
            "identity_anchor": True,
            "look_id": "taster-cave-v1",
            "moment_id": "first-root-test",
            "state_tags": (),
            "held_props": (),
        },
    )
    assert "## Character Appearance Contract" in (request.prompt or "")
    assert "look_id=taster-cave-v1" in (request.prompt or "")
    assert "moment_id=first-root-test" in (request.prompt or "")
