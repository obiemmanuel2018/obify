from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pytest

from obify.agents import AgentInput, AgentRegistry, AgentResult
from obify.domain import (
    AssetPlan,
    AssetRef,
    AssetRequest,
    CharacterIdentitySpec,
    CharacterProfile,
    ContinuityQualityDecision,
)
from obify.pipeline import PipelineContext, PipelineState
from obify.pipeline.stages import (
    CharacterPlanningStage,
    CharacterReferenceQualityStage,
    CharacterReferenceStage,
    ContinuityError,
    ContinuityQualityStage,
    ContinuityStage,
    DeterministicImageProvider,
)
from obify.quality.continuity_review import AgentContinuityReviewer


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


def test_hidden_face_and_ensemble_bind_no_identity_reference(tmp_path: Path) -> None:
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
    assert request.metadata["required_reference_images"] == ()
    assert "Do not repeat one face" in request.prompt
    assert bound.continuity.bindings[0].reference_images == ()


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

    bound = ContinuityStage().run(
        context, _visual_state(_cast("taster"), _cast("elder"))
    )

    request = bound.assets.requests[0]
    assert request.metadata["required_reference_images"] == tuple(
        path.as_posix() for path in references
    )
    assert bound.continuity.bindings[0].reference_images == tuple(
        path.as_posix() for path in references
    )


class _ApprovedReferenceReviewer:
    name = "approved-reference-reviewer"

    def review_reference(
        self,
        profile: CharacterProfile,
        reference_path: str,
        *,
        comparison_paths: tuple[str, ...] = (),
        attempt: int = 1,
    ) -> ContinuityQualityDecision:
        return ContinuityQualityDecision(
            subject_id=reference_path,
            subject_kind="reference",
            status="approved",
            reason="Identity is readable, internally consistent, and distinct.",
            character_ids=(profile.character_id,),
            attempt=attempt,
        )

    def review_shot(self, *args, **kwargs):
        raise AssertionError("shot review was not expected")


def test_generated_reference_requires_visual_review_before_ready(tmp_path: Path) -> None:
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
    generated = CharacterReferenceStage(provider=DeterministicImageProvider()).run(
        context, state
    )
    assert context.settings["characters"]["episode"]["taster"]["status"] == "needs_review"

    reviewed = CharacterReferenceQualityStage(
        provider=DeterministicImageProvider(),
        reviewer=_ApprovedReferenceReviewer(),
    ).run(context, generated)

    assert reviewed.character_reference_quality.status == "ready"
    assert context.settings["characters"]["episode"]["taster"]["status"] == "ready"
    assert context.settings["characters"]["episode"]["taster"]["references"][0][
        "fingerprint"
    ]


def test_look_id_does_not_create_separate_reference_or_binding(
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
    generated = CharacterReferenceStage(provider=DeterministicImageProvider()).run(
        context, planned
    )
    reviewed = CharacterReferenceQualityStage(
        provider=DeterministicImageProvider(),
        reviewer=_ApprovedReferenceReviewer(),
    ).run(context, generated)
    bound = ContinuityStage().run(context, reviewed)

    references = context.settings["characters"]["episode"]["taster"]["references"]
    assert {item["reference_type"] for item in references} == {"identity"}
    assert len(references) == 1
    request = bound.assets.requests[0]
    assert request.metadata["look_reference_images"] == {}
    assert request.metadata["character_reference_images"]["taster"] == (
        references[0]["path"],
    )
    assert request.metadata["reference_manifest"] == (
        "Reference image 1 -> taster, identity only",
    )
    assert request.metadata["character_appearance_contract"] == (
        {
            "character_id": "taster",
            "entity_type": "named_identity",
            "prominence": "primary",
            "face_visibility": "clear",
            "continuity_mode": "required",
            "look_id": "taster-cave-v1",
            "moment_id": "first-root-test",
            "state_tags": (),
            "held_props": (),
        },
    )
    assert "## Character Appearance Contract" in (request.prompt or "")
    assert "look_id=taster-cave-v1" in (request.prompt or "")
    assert "moment_id=first-root-test" in (request.prompt or "")


class _RetryThenApproveShotReviewer(_ApprovedReferenceReviewer):
    name = "retry-then-approve"

    def __init__(self) -> None:
        self.shot_calls = 0

    def review_shot(
        self,
        request: AssetRequest,
        asset: AssetRef,
        *,
        reference_paths: tuple[str, ...],
        attempt: int = 1,
    ) -> ContinuityQualityDecision:
        self.shot_calls += 1
        return ContinuityQualityDecision(
            subject_id=asset.asset_id,
            subject_kind="shot",
            status="retry" if self.shot_calls == 1 else "approved",
            reason=(
                "Background faces are conspicuous clones."
                if self.shot_calls == 1
                else "Crowd faces are varied and no named identity leaked."
            ),
            repair_prompt="Vary facial geometry, age, hair, and build.",
            attempt=attempt,
        )


def test_cloned_crowd_gets_one_repair_and_approved_asset_is_selected(
    tmp_path: Path,
) -> None:
    context = PipelineContext(project_root=tmp_path / "episode", episode_id="episode")
    request = _visual_state(
        _cast(
            "group",
            entity_type="anonymous_ensemble",
            prominence="background",
            face_visibility="partial",
            continuity_mode="off",
        )
    ).assets.requests[0]
    original_path = tmp_path / "original.png"
    original_path.write_bytes(b"original")
    state = PipelineState(
        assets=AssetPlan(
            requests=(request,),
            assets=(
                AssetRef(
                    asset_id=request.request_id,
                    kind="image",
                    path=original_path.as_posix(),
                ),
            ),
        )
    )
    reviewer = _RetryThenApproveShotReviewer()

    reviewed = ContinuityQualityStage(
        provider=DeterministicImageProvider(),
        reviewer=reviewer,
        max_repair_attempts=1,
    ).run(context, state)

    assert reviewer.shot_calls == 2
    assert reviewed.continuity_quality.status == "ready"
    assert reviewed.assets.assets[0].path != original_path.as_posix()
    assert reviewed.continuity_quality.decisions[-1].subject_id == request.request_id


@dataclass
class _CapturingContinuityAgent:
    role: str = "continuity_reviewer"
    name: str = "capturing-continuity-agent"
    last_input: AgentInput | None = None

    def run(self, inputs: AgentInput) -> AgentResult:
        self.last_input = inputs
        return AgentResult(
            intent={
                "status": "approved",
                "reason": "Attached candidate and comparison are visibly distinct.",
            }
        )


def test_agent_reviewer_receives_actual_candidate_and_comparison_media(
    tmp_path: Path,
) -> None:
    candidate = tmp_path / "candidate.png"
    comparison = tmp_path / "comparison.png"
    candidate.write_bytes(b"candidate")
    comparison.write_bytes(b"comparison")
    agent = _CapturingContinuityAgent()
    reviewer = AgentContinuityReviewer(
        AgentRegistry(agents={"continuity_reviewer": agent})  # type: ignore[arg-type]
    )
    profile = CharacterProfile(
        character_id="taster",
        lock="high",
        identity_spec=CharacterIdentitySpec(
            age_band="adult",
            face_shape="long angular face",
            nose="slightly crooked nose",
            hair="coarse dark hair",
        ),
    )

    decision = reviewer.review_reference(
        profile, candidate.as_posix(), comparison_paths=(comparison.as_posix(),)
    )

    assert decision.status == "approved"
    assert agent.last_input is not None
    assert tuple(Path(media.path) for media in agent.last_input.media) == (
        candidate,
        comparison,
    )
