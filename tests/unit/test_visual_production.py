from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from obify.domain import (
    AssetPlan,
    AssetRef,
    AssetRequest,
    Clip,
    ClipPlan,
    EpisodePlan,
    ProductionAnchor,
    ProductionAnchorPlan,
    ScenePlan,
    ShotCard,
    TimingPlan,
    VisualPlan,
)
from obify.pipeline.context import PipelineContext
from obify.pipeline.persistence import PipelineStatePersistence, load_state_from_plans
from obify.pipeline.state import PipelineState
from obify.pipeline.stages import (
    CharacterPlanningStage,
    CharacterReferenceStage,
    ContinuityStage,
    DeterministicImageProvider,
    ProductionAnchorStage,
    SceneVisualPlanningStage,
    ShotCardPlanningStage,
    VisualBibleStage,
    VisualProductionError,
    VisualRequestStage,
)
from obify.quality.production_cost import build_production_cost_forecast
from obify.quality.reference_validation import CharacterReferenceValidationError


class _MissingDeliveryProvider:
    name = "missing_delivery"

    def output_suffix(self, request: AssetRequest) -> str:
        return ".png"

    def generate(self, request: AssetRequest, output_path: Path) -> AssetRef:
        asset = DeterministicImageProvider().generate(request, output_path)
        return replace(
            asset,
            metadata={
                **asset.metadata,
                "required_reference_images_delivered": (),
            },
        )


def _context(tmp_path: Path, *, agents_enabled: bool = False) -> PipelineContext:
    return PipelineContext(
        project_root=tmp_path / "episode",
        episode_id="episode",
        settings={
            "agents": {"enabled": agents_enabled},
            "visual_identity": {
                "art_direction": {
                    "medium": "editorial illustration",
                    "palette": "charcoal and muted blue",
                    "lighting": "motivated window light",
                    "composition": "one hero subject",
                },
                "channel_rules": {"avoid": ["glossy stock imagery"]},
            },
            "generation": {
                "image": {"enabled": True, "provider": "fal", "max_reference_images": 4}
            },
            "cost_forecast": {
                "enabled": True,
                "pricing": {"image": {"provider": "fal", "per_generation_usd": 0.05}},
            },
            "motion": {"enabled": False},
        },
    )


def _state() -> PipelineState:
    clips = (
        Clip(
            clip_id="clip-001",
            scene_id="scene-001",
            start_sec=0.0,
            end_sec=3.0,
            narration="Mara enters the archive.",
            visual_brief="Mara enters a dim archive carrying the brass key.",
            character_ids=("mara",),
            metadata={
                "cast": (
                    {
                        "entity_id": "mara",
                        "prominence": "primary",
                        "face_visibility": "clear",
                        "continuity_mode": "required",
                        "look_id": "mara-archive",
                    },
                ),
                "hero_prop_ids": ("brass-key",),
                "source_ids": ("source-001",),
            },
        ),
        Clip(
            clip_id="clip-002",
            scene_id="scene-001",
            start_sec=3.0,
            end_sec=6.0,
            narration="The key opens the evidence drawer.",
            visual_brief="Close detail of the same brass key opening a marked drawer.",
            character_ids=("mara",),
            metadata={
                "cast": (
                    {
                        "entity_id": "mara",
                        "prominence": "primary",
                        "face_visibility": "partial",
                        "continuity_mode": "required",
                        "look_id": "mara-archive",
                    },
                ),
                "hero_prop_ids": ("brass-key",),
                "source_ids": ("source-001",),
            },
        ),
    )
    return PipelineState(
        episode=EpisodePlan(episode_id="episode", title="The Archive Key"),
        scenes=(
            ScenePlan(
                scene_id="scene-001",
                title="The archive",
                narration="Mara finds the evidence.",
                metadata={
                    "location_id": "old-archive",
                    "mood": "controlled unease",
                    "story_critical_location": True,
                },
            ),
        ),
        timing=TimingPlan(duration_sec=6.0),
        clips=ClipPlan(clips=clips),
    )


def _planned(context: PipelineContext, state: PipelineState) -> PipelineState:
    state = VisualBibleStage().run(context, state)
    state = SceneVisualPlanningStage().run(context, state)
    state = ShotCardPlanningStage().run(context, state)
    return VisualRequestStage().run(context, state)


def test_visual_milestone_builds_typed_bible_scenes_shots_and_requests(
    tmp_path: Path,
) -> None:
    context = _context(tmp_path)
    state = _planned(context, _state())

    assert state.visual_plan is not None
    assert state.visual_plan.bible is not None
    assert state.visual_plan.bible.recurring_location_ids == ("old-archive",)
    assert state.visual_plan.bible.recurring_prop_ids == ("brass-key",)
    assert len(state.visual_plan.scenes) == 1
    assert [shot.clip_id for shot in state.visual_plan.shots] == [
        "clip-001",
        "clip-002",
    ]
    assert [shot.start_sec for shot in state.visual_plan.shots] == [0.0, 3.0]
    requests = tuple(
        request for request in state.assets.requests if request.metadata.get("stage") == "visual"
    )
    assert len(requests) == 2
    assert requests[0].metadata["shot_id"] == "shot-001"
    assert requests[0].metadata["location_id"] == "old-archive"
    assert "location-old-archive" in requests[0].metadata["planned_anchor_ids"]
    assert (context.project.plans_dir / "visual-plan.md").is_file()


def test_visual_planning_blocks_when_agents_enabled_without_visual_director(
    tmp_path: Path,
) -> None:
    with pytest.raises(VisualProductionError, match="visual_director"):
        VisualBibleStage().run(_context(tmp_path, agents_enabled=True), _state())


def test_location_anchors_group_recurring_settings_and_follow_channel_identity(
    tmp_path: Path,
) -> None:
    context = _context(tmp_path)
    scenes = (
        ScenePlan(
            scene_id="scene-001",
            title="Arrival by the river",
            narration="The settlement wakes beside the river.",
        ),
        ScenePlan(
            scene_id="scene-002",
            title="Return to the river",
            narration="The same settlement gathers near the riverbank.",
        ),
        ScenePlan(
            scene_id="scene-003",
            title="A woodland passage",
            narration="A brief journey crosses a forest clearing.",
        ),
    )
    clips = (
        Clip(
            clip_id="clip-001",
            scene_id="scene-001",
            start_sec=0.0,
            end_sec=3.0,
            narration=scenes[0].narration,
            visual_brief="Wide view of a riverside settlement at dawn.",
        ),
        Clip(
            clip_id="clip-002",
            scene_id="scene-002",
            start_sec=3.0,
            end_sec=6.0,
            narration=scenes[1].narration,
            visual_brief="Return to the same riverside settlement in late daylight.",
        ),
        Clip(
            clip_id="clip-003",
            scene_id="scene-003",
            start_sec=6.0,
            end_sec=9.0,
            narration=scenes[2].narration,
            visual_brief="One-off wide view of a forest clearing.",
        ),
    )
    state = PipelineState(
        episode=EpisodePlan(episode_id="episode", title="River Story"),
        scenes=scenes,
        timing=TimingPlan(duration_sec=9.0),
        clips=ClipPlan(clips=clips),
    )

    planned = _planned(context, state)

    assert planned.visual_plan is not None
    location_anchors = tuple(
        anchor for anchor in planned.visual_plan.anchors.anchors if anchor.kind == "location"
    )
    assert len(location_anchors) == 1
    anchor = location_anchors[0]
    assert anchor.anchor_id == "location-riverside-settlement"
    assert anchor.required_by_shot_ids == ("shot-001", "shot-002")
    assert context.settings["visual_identity"]["art_direction"]["medium"] in anchor.prompt
    assert "Do not create a location reference board" in anchor.prompt
    assert "photorealism" in anchor.prompt
    assert all(
        scene.location_id == "riverside-settlement" for scene in planned.visual_plan.scenes[:2]
    )
    assert planned.visual_plan.scenes[2].required_anchor_ids == ()


def test_anonymous_ensemble_does_not_receive_canonical_identity_anchor(
    tmp_path: Path,
) -> None:
    context = _context(tmp_path)
    state = _state()
    ensemble_clip = Clip(
        clip_id="clip-003",
        scene_id="scene-001",
        start_sec=6.0,
        end_sec=9.0,
        narration="Anonymous helpers carry the archive boxes.",
        visual_brief="Several anonymous helpers carry boxes through the archive.",
        character_ids=("archive-helpers",),
        metadata={
            "cast": (
                {
                    "entity_id": "archive-helpers",
                    "entity_type": "anonymous_ensemble",
                    "prominence": "background",
                    "face_visibility": "hidden",
                    "look_id": "archive-helpers-work-wrap",
                    "continuity_mode": "off",
                },
            ),
            "source_ids": ("source-001",),
        },
    )
    state = replace(
        state,
        timing=TimingPlan(duration_sec=9.0),
        clips=ClipPlan(clips=(*state.clips.clips, ensemble_clip)),
    )

    planned = _planned(context, state)

    assert planned.visual_plan is not None
    assert not any(
        anchor.subject_id == "archive-helpers" for anchor in planned.visual_plan.anchors.anchors
    )
    ensemble_shot = next(shot for shot in planned.visual_plan.shots if shot.clip_id == "clip-003")
    assert "character-archive-helpers-portrait" not in ensemble_shot.required_anchor_ids

    assert ensemble_shot.look_ids == ()
    assert "look-archive-helpers-work-wrap" not in ensemble_shot.required_anchor_ids
    assert not any(
        anchor.anchor_id == "look-archive-helpers-work-wrap"
        for anchor in planned.visual_plan.anchors.anchors
    )


def test_production_anchor_stage_repairs_cached_anonymous_ensemble_anchor(
    tmp_path: Path,
) -> None:
    context = _context(tmp_path)
    context.settings["characters"] = {
        "archive-helpers": {
            "entity_type": "anonymous_ensemble",
            "scope": "generic",
            "lock": "none",
        }
    }
    stale_anchor_id = "character-archive-helpers-portrait"
    unprofiled_anchor_id = "character-anonymous-healer-hands-portrait"
    dependent_look_id = "look-anonymous-healer-hands-umber-wrap"
    orphaned_look_id = "look-orphaned-apprentice-wrap"
    shot = ShotCard(
        shot_id="shot-001",
        clip_id="clip-001",
        scene_id="scene-001",
        start_sec=0.0,
        end_sec=3.0,
        purpose="Show anonymous assistance.",
        subject="Anonymous hands",
        action="Assist the patient.",
        shot_size="close",
        camera_angle="eye level",
        composition="hands at center",
        transition="cut",
        motion_treatment="still",
        prompt="Anonymous hands assist the patient.",
        character_ids=("anonymous-healer-hands",),
        required_anchor_ids=(unprofiled_anchor_id, dependent_look_id, orphaned_look_id),
    )
    state = PipelineState(
        visual_plan=VisualPlan(
            shots=(shot,),
            anchors=ProductionAnchorPlan(
                anchors=(
                    ProductionAnchor(
                        anchor_id=stale_anchor_id,
                        kind="character",
                        subject_id="archive-helpers",
                        prompt="Invalid canonical identity for an anonymous group.",
                    ),
                    ProductionAnchor(
                        anchor_id=unprofiled_anchor_id,
                        kind="character",
                        subject_id="anonymous-healer-hands",
                        prompt="Invalid identity anchor for an unprofiled one-off role.",
                    ),
                    ProductionAnchor(
                        anchor_id=dependent_look_id,
                        kind="look",
                        subject_id="anonymous-healer-hands-umber-wrap",
                        prompt="Invalid look dependent on an unprofiled one-off role.",
                        dependency_ids=(unprofiled_anchor_id,),
                    ),
                    ProductionAnchor(
                        anchor_id=orphaned_look_id,
                        kind="look",
                        subject_id="orphaned-apprentice-wrap",
                        prompt="Invalid look whose character prerequisite is absent.",
                        dependency_ids=("character-orphaned-apprentice-portrait",),
                    ),
                )
            ),
        ),
        assets=AssetPlan(
            requests=(
                AssetRequest(
                    request_id="visual-001",
                    kind="image",
                    scene_id="scene-001",
                    metadata={
                        "stage": "visual",
                        "shot_id": shot.shot_id,
                        "character_ids": shot.character_ids,
                        "planned_anchor_ids": shot.required_anchor_ids,
                    },
                ),
            )
        ),
    )

    repaired = ProductionAnchorStage(provider=DeterministicImageProvider()).run(
        context,
        state,
    )

    assert repaired.visual_plan is not None
    assert repaired.visual_plan.anchors.anchors == ()
    assert repaired.visual_plan.shots[0].required_anchor_ids == ()
    assert repaired.assets is not None
    assert repaired.assets.requests[0].metadata["planned_anchor_ids"] == ()
    assert repaired.artifacts["production_anchors"]["skipped_non_identity_anchor_ids"] == (
        unprofiled_anchor_id,
        stale_anchor_id,
        dependent_look_id,
        orphaned_look_id,
    )
    ContinuityStage().run(context, repaired)


def test_balanced_anchor_pack_materializes_and_binds_all_anchor_types(
    tmp_path: Path,
) -> None:
    context = _context(tmp_path)
    state = _planned(context, _state())
    state = CharacterPlanningStage().run(context, state)
    provider = DeterministicImageProvider()
    state = CharacterReferenceStage(provider=provider).run(context, state)
    state = ProductionAnchorStage(provider=provider).run(context, state)
    state = ContinuityStage().run(context, state)

    assert state.visual_plan is not None
    anchors = {item.anchor_id: item for item in state.visual_plan.anchors.anchors}
    assert anchors["character-mara-portrait"].status == "ready"
    assert anchors["character-mara-three-quarter"].status == "ready"
    assert anchors["character-mara-full-body"].status == "ready"
    assert anchors["look-mara-archive"].status == "ready"
    assert anchors["location-old-archive"].status == "ready"
    assert anchors["prop-brass-key"].status == "ready"

    request = next(
        item for item in state.assets.requests if item.metadata.get("clip_id") == "clip-001"
    )
    assert request.metadata["character_reference_images"]["mara"]
    assert request.metadata["look_reference_images"]["mara-archive"]
    assert request.metadata["location_reference_images"]["old-archive"]
    assert request.metadata["prop_reference_images"]["brass-key"]
    assert tuple(request.metadata["required_reference_images"]) == tuple(
        request.metadata["reference_images"]
    )


def test_deleted_anchor_regenerates_with_new_revision_and_invalidates_dependents(
    tmp_path: Path,
) -> None:
    context = _context(tmp_path)
    provider = DeterministicImageProvider()
    state = _planned(context, _state())
    state = CharacterPlanningStage().run(context, state)
    state = CharacterReferenceStage(provider=provider).run(context, state)
    state = ProductionAnchorStage(provider=provider).run(context, state)
    assert state.visual_plan is not None
    location = state.visual_plan.anchors.get("location-old-archive")
    assert location is not None and location.path is not None
    old_revision = location.revision
    Path(location.path).unlink()

    regenerated = ProductionAnchorStage(provider=provider).run(context, state)
    replacement = regenerated.visual_plan.anchors.get("location-old-archive")
    assert replacement is not None
    assert replacement.revision == old_revision + 1
    assert replacement.path != location.path
    assert regenerated.continuity is None
    assert regenerated.motion is None
    assert regenerated.render is None


def test_visual_plan_round_trips_and_forecast_counts_production_anchors(
    tmp_path: Path,
) -> None:
    context = _context(tmp_path)
    state = _planned(context, _state())
    PipelineStatePersistence().persist(context, state, stage_name="visual")

    restored = load_state_from_plans(context)
    assert restored.visual_plan == state.visual_plan

    forecast = build_production_cost_forecast(context, state)
    image = next(item for item in forecast["components"] if item["component"] == "image")
    expected = len(state.visual_plan.shots) + len(state.visual_plan.anchors.anchors)
    assert image["expected_quantity"] == expected


def test_visual_plan_blocks_when_shot_loses_clip_evidence(tmp_path: Path) -> None:
    context = _context(tmp_path)
    state = VisualBibleStage().run(context, _state())
    state = SceneVisualPlanningStage().run(context, state)
    state = ShotCardPlanningStage().run(context, state)
    assert state.visual_plan is not None
    shots = (replace(state.visual_plan.shots[0], source_ids=()), *state.visual_plan.shots[1:])
    state = state.with_visual_plan(replace(state.visual_plan, shots=shots))

    with pytest.raises(VisualProductionError, match="loses required evidence"):
        VisualRequestStage().run(context, state)


def test_visual_plan_blocks_when_required_anchors_exceed_provider_capacity(
    tmp_path: Path,
) -> None:
    context = _context(tmp_path)
    context.settings["generation"]["image"]["max_reference_images"] = 2
    state = VisualBibleStage().run(context, _state())
    state = SceneVisualPlanningStage().run(context, state)

    with pytest.raises(VisualProductionError, match="split or reframe"):
        ShotCardPlanningStage().run(context, state)


def test_deleted_character_view_regenerates_only_that_view(tmp_path: Path) -> None:
    context = _context(tmp_path)
    provider = DeterministicImageProvider()
    state = _planned(context, _state())
    state = CharacterPlanningStage().run(context, state)
    state = CharacterReferenceStage(provider=provider).run(context, state)
    before = context.settings["characters"]["generated"]["mara"]
    before_paths = tuple(before["reference_images"])
    before_attempts = tuple(item["attempt"] for item in before["references"])
    assert len(before_paths) == 3
    Path(before_paths[1]).unlink()

    CharacterReferenceStage(provider=provider).run(context, state)
    after = context.settings["characters"]["generated"]["mara"]
    after_paths = tuple(after["reference_images"])
    after_attempts = tuple(item["attempt"] for item in after["references"])

    assert after_paths[0] == before_paths[0]
    assert after_paths[2] == before_paths[2]
    assert after_paths[1] != before_paths[1]
    assert after_attempts == (
        before_attempts[0],
        before_attempts[1] + 1,
        before_attempts[2],
    )


def test_character_pack_blocks_when_provider_drops_base_identity_reference(
    tmp_path: Path,
) -> None:
    context = _context(tmp_path)
    state = _planned(context, _state())
    state = CharacterPlanningStage().run(context, state)

    with pytest.raises(CharacterReferenceValidationError, match="required base-identity"):
        CharacterReferenceStage(provider=_MissingDeliveryProvider()).run(context, state)
