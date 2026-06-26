from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from obify.domain import (
    ApprovalRecord,
    AssemblyPlan,
    AssetDecision,
    AssetDecisionPlan,
    AssetPlan,
    AssetRef,
    AssetRequest,
    Clip,
    ClipPlan,
    ContinuityPlan,
    EditorialBeat,
    EditorialPlan,
    EpisodePlan,
    RenderJob,
    RenderPlan,
    ReviewFinding,
    ReviewReport,
    ScenePlan,
    ScriptPlan,
    ScriptSegment,
    TemplateAssignment,
    TemplatePlan,
    TemplateSlotFill,
    TemplateUsage,
    TemplateUsagePlan,
    TimingCue,
    TimingPlan,
    VisualQualityDecision,
    VisualQualityPlan,
    VoiceoverPlan,
)
from obify.pipeline.context import PipelineContext
from obify.pipeline.persistence import PipelineStatePersistence
from obify.pipeline.state import PipelineState


PublishFixtureName = Literal["draft-ready", "pilot-ready", "publish-ready", "publish-failing"]


@dataclass(frozen=True)
class PublishProfileFixture:
    name: PublishFixtureName
    path: Path
    profile: str
    expected_status: str


DEFAULT_PUBLISH_PROFILE_FIXTURES: tuple[PublishFixtureName, ...] = (
    "draft-ready",
    "pilot-ready",
    "publish-ready",
    "publish-failing",
)


def create_publish_profile_fixtures(
    root: Path,
    *,
    names: tuple[PublishFixtureName, ...] = DEFAULT_PUBLISH_PROFILE_FIXTURES,
) -> tuple[PublishProfileFixture, ...]:
    """Create deterministic persisted projects for profile acceptance testing."""

    return tuple(create_publish_profile_fixture(root, name=name) for name in names)


def create_publish_profile_fixture(root: Path, *, name: PublishFixtureName) -> PublishProfileFixture:
    root = Path(root)
    project = root / name
    profile = _profile_for_fixture(name)
    expected_status = "publish_ready" if name != "publish-failing" else "blocked"
    context = PipelineContext(project_root=project, episode_id=name, settings={})
    state = _fixture_state(name=name, profile=profile)
    context.ensure_layout()
    _write_obify_yaml(project, name=name, profile=profile)
    _write_fixture_media(project)
    if profile == "publish" and name == "publish-ready":
        context.manifests.write_json(
            context.cache.plan_artifact("media-source-report"),
            {
                "kind": "obify.v2.media_source_report",
                "source_count": 1,
                "issue_count": 0,
                "ready": True,
                "media_policy": "strict",
                "media_policy_source": "fixture",
            },
        )
    PipelineStatePersistence().persist(context, state, stage_name="review")
    return PublishProfileFixture(name=name, path=project, profile=profile, expected_status=expected_status)


def _profile_for_fixture(name: PublishFixtureName) -> str:
    if name.startswith("draft"):
        return "draft"
    if name.startswith("pilot"):
        return "pilot"
    return "publish"


def _fixture_state(*, name: str, profile: str) -> PipelineState:
    publish_ready = name == "publish-ready"
    known_failing = name == "publish-failing"
    approval = profile in {"pilot", "publish"} and not known_failing
    visual_quality = profile in {"pilot", "publish"} and not known_failing
    review_findings: tuple[ReviewFinding, ...] = (
        (ReviewFinding(severity="warning", message="Fixture intentionally keeps a warning."),)
        if known_failing
        else ()
    )
    return PipelineState(
        episode=EpisodePlan(episode_id=name, title=name.replace("-", " ").title(), tone="cinematic documentary"),
        editorial=EditorialPlan(
            title=name.replace("-", " ").title(),
            premise="A deterministic Obify publish profile fixture.",
            beats=(EditorialBeat(beat_id="beat-001", summary="Fixture opening.", purpose="opening"),),
        ),
        script=ScriptPlan(
            title=name.replace("-", " ").title(),
            segments=(
                ScriptSegment(
                    segment_id="segment-001",
                    scene_id="scene-001",
                    text="This deterministic fixture verifies Obify publish readiness.",
                    estimated_duration_sec=6.0,
                ),
            ),
        ),
        scenes=(
            ScenePlan(
                scene_id="scene-001",
                title="Fixture Scene",
                narration="This deterministic fixture verifies Obify publish readiness.",
                actual_duration_sec=6.0,
            ),
        ),
        timing=TimingPlan(
            duration_sec=6.0,
            cues=(
                TimingCue(
                    cue_id="cue-001",
                    scene_id="scene-001",
                    start_sec=0.0,
                    end_sec=6.0,
                    text="This deterministic fixture verifies Obify publish readiness.",
                ),
            ),
            voiceover=VoiceoverPlan(
                asset_id="voiceover-main",
                path="cache/assets/voiceover/main.mp3",
                duration_sec=6.0,
                provider="elevenlabs",
                voice_id="fixture-voice",
            ),
        ),
        clips=ClipPlan(
            clips=(
                Clip(
                    clip_id="clip-001",
                    scene_id="scene-001",
                    start_sec=0.0,
                    end_sec=6.0,
                    narration="This deterministic fixture verifies Obify publish readiness.",
                    visual_brief="Cinematic documentary fixture visual.",
                    template_role="photo-card",
                    asset_request_ids=("visual-001",),
                ),
            ),
        ),
        asset_decisions=AssetDecisionPlan(
            decisions=(
                AssetDecision(
                    decision_id="decision-001",
                    request_id="visual-001",
                    kind="cache",
                    asset_kind="image",
                    reason="Fixture media is cached.",
                    scene_id="scene-001",
                    clip_id="clip-001",
                    source_path="cache/assets/image/visual-001.png",
                ),
            ),
            metadata={"estimated_paid_cost": 0},
        ),
        assets=AssetPlan(
            requests=(
                AssetRequest(
                    request_id="visual-001",
                    kind="image",
                    scene_id="scene-001",
                    prompt="Cinematic documentary fixture visual.",
                    metadata={"clip_id": "clip-001"},
                ),
            ),
            assets=(
                AssetRef(
                    asset_id="visual-001",
                    kind="image",
                    path="cache/assets/image/visual-001.png",
                    scene_id="scene-001",
                    width=1920,
                    height=1080,
                    metadata={"provider": "fixture", "placeholder": known_failing},
                ),
            ),
        ),
        continuity=ContinuityPlan(metadata={"fixture": True}),
        visual_quality=(
            VisualQualityPlan(
                decisions=(VisualQualityDecision(asset_id="visual-001", status="approved", reason="Fixture visual approved."),),
                metadata={"reviewer": "fixture", "selected_asset_ids": {}},
            )
            if visual_quality
            else None
        ),
        templates=TemplatePlan(
            assignments=(
                TemplateAssignment(
                    assignment_id="assignment-001",
                    scene_id="scene-001",
                    template_id="documentary-photo-card",
                    renderer="ffmpeg",
                    slot_fills=(TemplateSlotFill(slot_id="image", kind="image", value="visual-001", asset_id="visual-001"),),
                ),
            ),
        ),
        template_usage=TemplateUsagePlan(
            usages=(
                TemplateUsage(
                    usage_id="usage-001",
                    template_id="documentary-photo-card",
                    renderer="ffmpeg",
                    scene_id="scene-001",
                    clip_id="clip-001",
                    role="photo-card",
                    slot_ids=("image",),
                ),
            ),
        ),
        render=RenderPlan(
            jobs=(
                RenderJob(
                    job_id="render-001",
                    renderer="ffmpeg",
                    scene_id="scene-001",
                    output_path="cache/rendered/scene-001.mp4",
                    duration_sec=6.0,
                    template_assignment_id="assignment-001",
                    input_asset_ids=("visual-001",),
                    status="rendered",
                ),
            ),
        ),
        assembly=AssemblyPlan(
            segment_paths=("cache/rendered/scene-001.mp4",),
            output_path="dist/final.mp4",
            metadata={
                "audio_mix_status": "mixed",
                "audio_mean_volume_db": -18.0,
                "audio_max_volume_db": -1.5,
                "final_output_status": "assembled",
            },
        ),
        review=ReviewReport(
            passed=True,
            findings=review_findings,
            summary=f"Fixture review passed with {len(review_findings)} warning(s).",
            metadata={
                "template_readiness_status": "ready",
                "quality_reviewer_status": "approved" if publish_ready or profile == "pilot" else "not_configured",
                "quality_reviewer_reason": "Fixture quality reviewer approved." if publish_ready or profile == "pilot" else "",
            },
        ),
        approval=(
            ApprovalRecord(
                decision="approve_with_notes",
                publishable=True,
                reviewer="fixture",
                note="Fixture approval.",
                final_output_path="dist/final.mp4",
                technical_passed=True,
                creative_approved=True,
            )
            if approval
            else None
        ),
    )


def _write_obify_yaml(project: Path, *, name: str, profile: str) -> None:
    project.mkdir(parents=True, exist_ok=True)
    project.joinpath("obify.yaml").write_text(
        f"title: {name.replace('-', ' ').title()}\n"
        "prompt: Deterministic publish profile fixture.\n"
        "readiness:\n"
        f"  profile: {profile}\n",
        encoding="utf-8",
    )


def _write_fixture_media(project: Path) -> None:
    for relative, data in (
        ("cache/assets/image/visual-001.png", b"fixture-image"),
        ("cache/assets/voiceover/main.mp3", b"fixture-voiceover"),
        ("cache/rendered/scene-001.mp4", b"fixture-rendered-segment"),
        ("dist/final.mp4", b"fixture-final-video"),
    ):
        path = project / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
