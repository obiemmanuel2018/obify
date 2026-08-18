from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from obify.agents import AgentInput, AgentRegistry, AgentResult
from obify.domain import (
    AssetPlan,
    AssetRef,
    AssetRequest,
    Clip,
    ClipPlan,
    ContinuityStateSnapshot,
    MotionClip,
    MotionPlan,
    MotionProviderRequest,
    Sequence,
    SequencePlan,
    SequenceQualityDecision,
    SequenceShot,
)
from obify.motion import resolve_motion_provider_capabilities
from obify.pipeline import PipelineContext, PipelineState
from obify.pipeline.stages import (
    DeterministicImageProvider,
    SequencePlanningStage,
    SequenceQualityStage,
    SequenceMotionQualityStage,
)
from obify.pipeline.stages.prepare.motion_stage import _motion_params


def _request(
    clip_id: str,
    *,
    scene_id: str = "cave",
    prompt: str | None = None,
    moment_id: str | None = None,
    start_sec: float = 0.0,
) -> AssetRequest:
    cast = ()
    if moment_id:
        cast = ({"entity_id": "taster", "moment_id": moment_id},)
    return AssetRequest(
        request_id=f"visual-{clip_id}",
        kind="image",
        prompt=prompt or f"Visual beat for {clip_id}",
        scene_id=scene_id,
        metadata={
            "stage": "visual",
            "clip_id": clip_id,
            "start_sec": start_sec,
            "visual_brief": prompt or f"Visual beat for {clip_id}",
            "cast": cast,
        },
    )


def _state(*requests: AssetRequest) -> PipelineState:
    return PipelineState(
        clips=ClipPlan(
            clips=tuple(
                Clip(
                    clip_id=str(request.metadata["clip_id"]),
                    scene_id=request.scene_id,
                    start_sec=float(request.metadata.get("start_sec") or index),
                    end_sec=float(request.metadata.get("start_sec") or index) + 1,
                    narration=request.prompt,
                    visual_brief=request.prompt,
                )
                for index, request in enumerate(requests)
            )
        ),
        assets=AssetPlan(requests=requests),
    )


def _motion_boundary_state() -> PipelineState:
    shots = (
        SequenceShot(clip_id="clip-a", request_id="visual-a", order=1),
        SequenceShot(
            clip_id="clip-b",
            request_id="visual-b",
            order=2,
            predecessor_clip_id="clip-a",
            predecessor_request_id="visual-a",
        ),
    )
    clips = tuple(
        MotionClip(
            clip_id=clip_id,
            source_asset_id=request_id,
            provider="depthflow",
            output_path=f"cache/motion/clips/{clip_id}.motion.mp4",
            start_sec=float(index),
            end_sec=float(index + 1),
            duration_sec=1.0,
            motion_intent="subtle push",
            status="rendered",
        )
        for index, (clip_id, request_id) in enumerate(
            (("clip-a", "visual-a"), ("clip-b", "visual-b"))
        )
    )
    return PipelineState(
        sequence_plan=SequencePlan(
            sequences=(
                Sequence(
                    sequence_id="sequence-001",
                    sequence_type="continuous_action",
                    execution_strategy="still_chain",
                    shots=shots,
                ),
            )
        ),
        motion=MotionPlan(provider="depthflow", clips=clips),
    )


def test_sequence_motion_quality_requires_explicit_enabled_setting(
    tmp_path: Path, monkeypatch
) -> None:
    from obify.pipeline.stages.render import sequence_motion_quality_stage as stage_module

    calls: list[str] = []
    monkeypatch.setattr(
        stage_module, "_sample_frames", lambda *args, **kwargs: calls.append("sample")
    )
    for settings in ({}, {"quality": {"sequence_continuity": {"enabled": False}}}):
        context = PipelineContext(tmp_path / "episode", "episode", settings=settings)
        state = _motion_boundary_state()
        assert SequenceMotionQualityStage().run(context, state) is state
    assert calls == []


def test_sequence_motion_quality_runs_when_explicitly_enabled(tmp_path: Path, monkeypatch) -> None:
    from obify.pipeline.stages.render import sequence_motion_quality_stage as stage_module

    calls: list[str] = []
    monkeypatch.setattr(
        stage_module,
        "_sample_frames",
        lambda *args, **kwargs: calls.append("sample") or (),
    )
    context = PipelineContext(
        tmp_path / "episode",
        "episode",
        settings={"quality": {"sequence_continuity": {"enabled": True}}},
    )

    result = SequenceMotionQualityStage().run(context, _motion_boundary_state())

    assert calls == ["sample", "sample"]
    assert result.sequence_quality is not None
    assert result.sequence_quality.status == "degraded"


@dataclass
class _SequenceAgent:
    sequences: tuple[dict[str, object], ...]
    role: str = "sequence_director"
    name: str = "sequence-agent"
    last_input: AgentInput | None = None

    def run(self, inputs: AgentInput) -> AgentResult:
        self.last_input = inputs
        return AgentResult(intent={"sequences": self.sequences})


def test_car_flow_links_in_order_with_action_state_contracts(tmp_path: Path) -> None:
    sequence = {
        "sequence_id": "car-entry",
        "sequence_type": "continuous_action",
        "execution_strategy": "video_chain",
        "confidence": 0.94,
        "anchors": [
            {
                "anchor_id": "car",
                "kind": "vehicle",
                "description": "same dark sedan parked curbside",
                "invariants": ["driver door stays on screen right"],
            }
        ],
        "shots": [
            {
                "clip_id": "approach",
                "action_delta": "walk toward the parked car",
                "end_state": {"props": {"car-door": "closed"}},
            },
            {
                "clip_id": "reach",
                "action_delta": "hand reaches the same driver handle",
                "start_state": {"props": {"car-door": "closed"}},
                "end_state": {"props": {"car-door": "hand on handle"}},
            },
            {
                "clip_id": "open",
                "action_delta": "pull the same door open",
                "start_state": {"props": {"car-door": "hand on handle"}},
                "end_state": {"props": {"car-door": "open"}},
            },
        ],
    }
    context = PipelineContext(
        project_root=tmp_path / "episode",
        episode_id="episode",
        settings={"motion": {"provider": "fal"}},
    )
    agent = _SequenceAgent(sequences=(sequence,))

    planned = SequencePlanningStage(
        agents=AgentRegistry(agents={"sequence_director": agent})  # type: ignore[arg-type]
    ).run(context, _state(_request("approach"), _request("reach"), _request("open")))

    assert len(planned.sequence_plan.sequences) == 1
    linked = planned.sequence_plan.sequences[0]
    assert linked.execution_strategy == "video_chain"
    assert [shot.clip_id for shot in linked.shots] == ["approach", "reach", "open"]
    assert linked.shots[1].predecessor_request_id == "visual-approach"
    assert linked.shots[2].start_state.props["car-door"] == "hand on handle"
    request = planned.assets.requests[2]
    assert "## Action Delta" in request.prompt
    assert (
        request.metadata["sequence_fingerprint"]
        != planned.assets.requests[1].metadata["sequence_fingerprint"]
    )


def test_poison_taster_same_moment_fallback_keeps_root_flow(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode", episode_id="episode")
    state = _state(
        _request("extract", prompt="hands pull the root from dirt", moment_id="first-root-test"),
        _request(
            "examine", prompt="same root is examined near the fire", moment_id="first-root-test"
        ),
        _request(
            "taste", prompt="same root is lifted toward the mouth", moment_id="first-root-test"
        ),
        _request("later", scene_id="village", prompt="later village aftermath"),
    )

    planned = SequencePlanningStage().run(context, state)

    assert len(planned.sequence_plan.sequences) == 1
    sequence = planned.sequence_plan.sequences[0]
    assert sequence.sequence_type == "same_moment"
    assert [shot.clip_id for shot in sequence.shots] == ["extract", "examine", "taste"]
    assert planned.sequence_plan.independent_clip_ids == ("later",)
    assert planned.assets.requests[1].metadata["sequence_handoff_required"] is True


def test_time_jumps_and_low_confidence_remain_independent(tmp_path: Path) -> None:
    raw = {
        "sequence_id": "uncertain",
        "sequence_type": "editorial_progression",
        "execution_strategy": "still_chain",
        "confidence": 0.42,
        "shots": [{"clip_id": "now"}, {"clip_id": "years-later"}],
    }
    context = PipelineContext(project_root=tmp_path / "episode", episode_id="episode")
    agent = _SequenceAgent(sequences=(raw,))

    planned = SequencePlanningStage(
        agents=AgentRegistry(agents={"sequence_director": agent})  # type: ignore[arg-type]
    ).run(context, _state(_request("now"), _request("years-later", scene_id="city")))

    assert planned.sequence_plan.sequences == ()
    assert planned.sequence_plan.independent_clip_ids == ("now", "years-later")


def test_duplicate_agent_clip_sequence_is_rejected(tmp_path: Path) -> None:
    raw = {
        "sequence_id": "bad-duplicate",
        "sequence_type": "same_moment",
        "execution_strategy": "still_chain",
        "confidence": 0.99,
        "shots": [{"clip_id": "a"}, {"clip_id": "a"}, {"clip_id": "b"}],
    }
    context = PipelineContext(project_root=tmp_path / "episode", episode_id="episode")
    agent = _SequenceAgent(sequences=(raw,))

    planned = SequencePlanningStage(
        agents=AgentRegistry(agents={"sequence_director": agent})  # type: ignore[arg-type]
    ).run(context, _state(_request("a"), _request("b")))

    assert planned.sequence_plan.sequences == ()
    assert planned.sequence_plan.independent_clip_ids == ("a", "b")


def test_depthflow_continuous_action_falls_back_to_still_chain(tmp_path: Path) -> None:
    raw = {
        "sequence_id": "root-clean",
        "sequence_type": "continuous_action",
        "execution_strategy": "video_chain",
        "confidence": 0.97,
        "shots": [{"clip_id": "clean"}, {"clip_id": "transfer"}],
    }
    context = PipelineContext(
        project_root=tmp_path / "episode",
        episode_id="episode",
        settings={"motion": {"provider": "depthflow"}},
    )
    agent = _SequenceAgent(sequences=(raw,))

    planned = SequencePlanningStage(
        agents=AgentRegistry(agents={"sequence_director": agent})  # type: ignore[arg-type]
    ).run(context, _state(_request("clean"), _request("transfer")))

    sequence = planned.sequence_plan.sequences[0]
    assert sequence.execution_strategy == "still_chain"
    assert sequence.metadata["strategy_fallback"] == "depthflow_is_camera_motion_only"


class _AlwaysRetrySequenceReviewer:
    name = "always-retry"

    def __init__(self) -> None:
        self.calls = 0

    def review_transition(
        self,
        *,
        sequence_id: str,
        shot: SequenceShot,
        previous_asset: AssetRef,
        current_asset: AssetRef,
        reference_paths: tuple[str, ...] = (),
        attempt: int = 1,
    ) -> SequenceQualityDecision:
        self.calls += 1
        return SequenceQualityDecision(
            sequence_id=sequence_id,
            from_request_id=previous_asset.asset_id,
            to_request_id=current_asset.asset_id,
            status="retry",
            reason="The root position resets between frames.",
            repair_prompt="Keep the same root in the same hand and advance the motion.",
            bridge_prompt="Use a macro insert of the same root in the same hand.",
            attempt=attempt,
        )


def test_failed_transition_gets_one_repair_one_bridge_then_degrades(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode", episode_id="episode")
    planned = SequencePlanningStage().run(
        context,
        _state(
            _request("extract", moment_id="root"),
            _request("taste", moment_id="root"),
        ),
    )
    assets = []
    for request in planned.assets.requests:
        path = tmp_path / f"{request.request_id}.png"
        path.write_bytes(request.request_id.encode())
        assets.append(
            AssetRef(
                asset_id=request.request_id,
                kind="image",
                path=path.as_posix(),
                metadata=request.metadata,
            )
        )
    state = planned.with_assets(AssetPlan(requests=planned.assets.requests, assets=tuple(assets)))
    reviewer = _AlwaysRetrySequenceReviewer()

    reviewed = SequenceQualityStage(
        provider=DeterministicImageProvider(),
        reviewer=reviewer,
    ).run(context, state)

    assert reviewer.calls == 3
    assert reviewed.sequence_quality.status == "degraded"
    assert len(reviewed.sequence_quality.decisions) == 3
    assert reviewed.sequence_quality.decisions[-1].status == "degraded"
    assert "continuity_proof" in reviewed.artifacts
    assert reviewed.artifacts["continuity_proof"]["sequence_continuity"]["status"] == "degraded"


def test_action_capable_motion_prompt_includes_sequence_delta() -> None:
    capabilities = resolve_motion_provider_capabilities("fal")
    asset = AssetRef(
        asset_id="visual-open",
        kind="image",
        path="visual-open.png",
        metadata={
            "sequence_execution_strategy": "video_chain",
            "sequence_action_delta": "pull the same car door open and begin entering",
            "sequence_start_state": {"props": {"car-door": "closed"}},
            "sequence_end_state": {"props": {"car-door": "open"}},
        },
    )

    params = _motion_params(
        PipelineContext(project_root=Path("."), episode_id="episode"),
        direction={"prompt": "Slow forward motion"},
        capabilities=capabilities,
        asset=asset,
    )

    assert "Sequential Action Continuity" in params["prompt"]
    assert "pull the same car door open" in params["prompt"]


def test_depthflow_motion_prompt_does_not_claim_physical_action() -> None:
    capabilities = resolve_motion_provider_capabilities("depthflow")
    asset = AssetRef(
        asset_id="visual-open",
        kind="image",
        path="visual-open.png",
        metadata={
            "sequence_execution_strategy": "video_chain",
            "sequence_action_delta": "open the car door",
        },
    )

    params = _motion_params(
        PipelineContext(project_root=Path("."), episode_id="episode"),
        direction={"preset": "subject_focus_push"},
        capabilities=capabilities,
        asset=asset,
    )

    assert "prompt" not in params


def test_sequence_quality_reviewer_receives_previous_frame_and_references(tmp_path: Path) -> None:
    class CapturingReviewer(_AlwaysRetrySequenceReviewer):
        def review_transition(self, **kwargs):  # type: ignore[no-untyped-def]
            self.kwargs = kwargs
            return SequenceQualityDecision(
                sequence_id=kwargs["sequence_id"],
                from_request_id=kwargs["previous_asset"].asset_id,
                to_request_id=kwargs["current_asset"].asset_id,
                status="approved",
                reason="Boundary is continuous.",
            )

    reference = tmp_path / "identity.png"
    reference.write_bytes(b"reference")
    request_a = _request("a", moment_id="root")
    request_b = _request("b", moment_id="root")
    request_b = AssetRequest(
        **{
            **request_b.__dict__,
            "metadata": {
                **request_b.metadata,
                "required_reference_images": (reference.as_posix(),),
            },
        }
    )
    context = PipelineContext(project_root=tmp_path / "episode", episode_id="episode")
    planned = SequencePlanningStage().run(context, _state(request_a, request_b))
    assets = []
    for request in planned.assets.requests:
        path = tmp_path / f"{request.request_id}.png"
        path.write_bytes(request.request_id.encode())
        assets.append(AssetRef(asset_id=request.request_id, kind="image", path=path.as_posix()))
    state = planned.with_assets(AssetPlan(requests=planned.assets.requests, assets=tuple(assets)))
    reviewer = CapturingReviewer()

    SequenceQualityStage(reviewer=reviewer).run(context, state)

    assert reviewer.kwargs["previous_asset"].path.endswith("visual-a.png")
    assert reviewer.kwargs["reference_paths"] == (reference.as_posix(),)
