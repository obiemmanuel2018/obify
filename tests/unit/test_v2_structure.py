from __future__ import annotations

import importlib
import json
import os
import shutil
import subprocess
import time
import zipfile
from dataclasses import replace
from pathlib import Path

import pytest
import yaml
import click
from click.testing import CliRunner

from obify.agents import AgentInput, AgentRegistry, AgentResult
from obify.agents.providers import (
    AnthropicCreativeAgent,
    FakeAgentProviderClient,
    OpenAICreativeAgent,
    ProviderBackedCreativeAgent,
)
from obify.agents.structured_outputs import (
    CopyDirectorAgentOutput,
    ProducerAgentOutput,
    QualityReviewerAgentOutput,
    RetentionDirectorAgentOutput,
    VoiceDirectorAgentOutput,
    output_model_for_role,
    output_schema_for_role,
)
from obify.app.production import GenerationPolicyError, load_generation_policy, load_readiness_policy
from obify.app.projects import load_project_config
from obify.app.creator_review import build_creator_review_actions
from obify.app.release_candidate import (
    ReleaseCandidateOptions,
    build_release_candidate_fixture_dry_run,
    build_real_channel_candidate_selection,
    build_release_candidate_runbook,
    write_live_provider_approval,
)
from obify.app.settings import (
    AfterEffectsSettings,
    AnthropicSettings,
    FalSettings,
    OpenAISettings,
    ProviderSettings,
    Settings,
    TavilySettings,
    load_settings,
)
from obify.domain import (
    ApprovalRecord,
    AssemblyPlan,
    AssetDecision,
    AssetDecisionPlan,
    EpisodePlan,
    AssetPlan,
    AssetRef,
    AssetRequest,
    Clip,
    ClipPlan,
    ContinuityPlan,
    CopyItem,
    CopyPlan,
    EditorialBeat,
    EditorialPlan,
    ProductionBrief,
    ResearchClaim,
    ResearchDossier,
    ResearchSource,
    RenderJob,
    RenderPlan,
    RetentionPlan,
    RetentionSceneBeat,
    ReviewFinding,
    ReviewReport,
    SceneBeat,
    ScenePlan,
    ScriptPlan,
    ScriptSegment,
    TemplateAssignment,
    TemplateDirection,
    TemplateDirectionPlan,
    TemplatePlan,
    TemplateSlot,
    TemplateSlotFill,
    TemplateTimingChunk,
    TemplateTimingPlan,
    TemplateTimingSlotFill,
    TemplateUsage,
    TemplateUsagePlan,
    TimingCue,
    TimingPlan,
    VoiceoverAlignment,
    VoiceoverAlignmentSegment,
    VoiceoverChunk,
    VoiceoverChunkPlan,
    VoiceoverPlan,
    VisualQualityDecision,
    VisualQualityPlan,
)
from obify.pipeline import (
    PipelineContext,
    PipelineOrchestrator,
    PipelineRehydrationError,
    PipelineState,
    PipelineStatePersistence,
    ProductionPipelineOptions,
    build_production_stages,
    execute_resume_next_stage,
    execute_resume_until_stop,
    load_resume_snapshot,
    load_state_from_plans,
    plan_resume_dry_run,
    production_policy_for_options,
    production_stage_by_name,
    resume_option_flags_for_stage,
    run_production_pipeline,
    stage_cache_fingerprint,
)
from obify.pipeline.stages import (
    AssetDecisionStage,
    AssetStage,
    AssemblyStage,
    BriefResearchStage,
    AudioMixStage,
    CharacterReferenceStage,
    ClipPlanningStage,
    CopyStage,
    DeterministicImageProvider,
    ImportedImageProvider,
    ImportedVideoProvider,
    EvidenceBinderStage,
    PlaceholderAssetProvider,
    PlanQualityStage,
    ProductionBriefStage,
    ResearchRequiredError,
    ResearchStage,
    RetentionStage,
    RoutedAssetProvider,
    ContinuityError,
    ContinuityStage,
    RenderStage,
    ReviewStage,
    SceneStage,
    ScriptStage,
    ScriptQualityStage,
    SourceGroundingRepairStage,
    SoundStage,
    EditorialStage,
    TemplateStage,
    TemplateTimingStage,
    TemplateDirectionStage,
    TimingAlignmentError,
    TimingStage,
    VisualStage,
    VisualQualityError,
    VisualQualityStage,
    VisualRepairStage,
    VoiceoverDirectionStage,
    VoiceoverStage,
)
from obify.quality.scene_template_contract import build_scene_template_contract_report
from obify.quality.source_grounding import build_source_grounding_report
from obify.quality.visual_review import AgentVisualQualityReviewer
from obify.quality.approval import (
    build_publish_gate,
    build_publish_readiness_report,
    readiness_policy_for_profile,
    write_human_approval,
)
from obify.quality.acceptance import build_production_acceptance_matrix, evaluate_acceptance_release_bar
from obify.quality.fixtures import create_publish_profile_fixtures
from obify.quality.publisher import build_publish_package, write_publish_package
from obify.quality.proof import evaluate_proof_video_gate
from obify.research import (
    GPTResearcherProvider,
    ManualResearchProvider,
    TavilyResearchProvider,
    evidence_packet_for_role,
    gpt_researcher_output_to_dossier,
    normalize_research_dossier,
    research_validation_issues,
    tavily_response_to_dossier,
)
from obify.quality.template_readiness import (
    assignment_readiness,
    asset_source_coverage,
    build_template_readiness_report,
    recommendation_warnings,
    scene_coverage,
    slot_coverage,
    slot_fill_source,
    template_readiness_findings,
)
from obify.storage import ArtifactRef, ArtifactRegistry, CacheLayout, ManifestStore, ProjectRef
from obify.templates.abstraction import StaticTemplateAdapter, TemplateRegistry, TemplateSpec
from obify.templates.ae_adapter_v2 import AfterEffectsEnvironment, AfterEffectsTemplateAdapter
from obify.templates.library_v2 import discover_template_library_paths, load_template_registry
from obify.renderers.v2 import FakeV2Renderer, RenderJobRequest, RendererContext
from obify.renderers.after_effects import AfterEffectsV2Renderer
from obify.renderers.after_effects.inspector import resolve_after_effects_app
from obify.renderers.after_effects.nexrender import (
    NexrenderRunner,
    export_nexrender_job,
    nexrender_runner_for_context,
)
from obify.renderers.ffmpeg import FFmpegV2Renderer
from obify.generation.providers.elevenlabs import ElevenLabsProviderError, ElevenLabsVoiceoverProvider
from obify.generation.providers.elevenlabs_audio import ElevenLabsAudioProvider
from obify.generation.elevenlabs_tags import elevenlabs_v3_tag_guide_for_agent
from obify.generation.providers.fal import FalImageProvider, FalSdkImageClient
from obify.generation.providers.openai_vision import OpenAIVisionQualityReviewer
from obify.app.cli.main import cli as public_cli
from obify.templates.ae_import import AEImportOptions, import_after_effects_template


def _write_fake_aepx(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        """
<Project>
  <Composition name="Main Render" duration="8">
    <Layer name="Main Title" type="Text" />
    <Layer name="Photo Placeholder 01" type="AVLayer" />
    <Layer name="Video Clip Placeholder" type="AVLayer" />
  </Composition>
</Project>
""".strip(),
        encoding="utf-8",
    )


def _write_fake_aepx_zip(zip_path: Path, *, arc_prefix: str = "downloaded-template") -> None:
    source = zip_path.parent / f"{arc_prefix}.aepx"
    _write_fake_aepx(source)
    with zipfile.ZipFile(zip_path, "w") as archive:
        archive.write(source, arcname=f"{arc_prefix}/{source.name}")


class _RecordingStage:
    name = "recording"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        return state.with_artifact("episode_id", context.episode_id)


class _FakeVisualAgent:
    name = "fake_visual_director"
    role = "visual_director"

    def run(self, inputs: AgentInput) -> AgentResult:
        return (
            AgentResult(confidence=0.9)
            .with_intent(prompt=f"{inputs.context['scene_title']} cinematic establishing image")
            .with_message("Visual direction created.", code="visual.intent")
        )


class _FakeSoundAgent:
    name = "fake_sound_director"
    role = "sound_director"

    def run(self, inputs: AgentInput) -> AgentResult:
        scenes = inputs.context.get("scenes") or ()
        scene = scenes[0] if scenes else {}
        scene_id = scene.get("scene_id") if isinstance(scene, dict) else "scene-001"
        title = scene.get("title") if isinstance(scene, dict) else "episode"
        end_sec = scene.get("end_sec") if isinstance(scene, dict) else inputs.context.get("duration_sec")
        return (
            AgentResult(confidence=0.8)
            .with_intent(
                music_beds=(
                    {
                        "id": "music-001",
                        "start_sec": 0.0,
                        "end_sec": inputs.context.get("duration_sec"),
                        "prompt": "restrained investigative music arc under narration",
                        "mood": "curious and tense",
                        "duck_under_voiceover": True,
                        "target_lufs": -24,
                        "required": True,
                    },
                ),
                ambience_beds=(
                    {
                        "scene_id": scene_id,
                        "start_sec": scene.get("start_sec", 0.0) if isinstance(scene, dict) else 0.0,
                        "end_sec": end_sec,
                        "prompt": f"low dry wind ambience for {title}",
                        "mood": "sparse",
                        "duck_under_voiceover": True,
                        "target_lufs": -30,
                        "required": False,
                    },
                ),
                sfx_moments=(
                    {
                        "scene_id": scene_id,
                        "time_hint": "ending",
                        "anchor_text": "dry brook",
                        "duration_sec": 1.1,
                        "prompt": f"soft distant stone shift for {title}",
                        "mood": "subtle",
                        "duck_under_voiceover": True,
                        "target_lufs": -22,
                        "required": False,
                    },
                ),
                mix_notes={
                    "voice_priority": "highest",
                    "music_lufs": -24,
                    "ambience_lufs": -30,
                    "sfx_lufs": -22,
                    "avoid": ("busy percussion",),
                },
            )
            .with_message("Sound direction created.", code="sound.intent")
        )


class _FakeVoiceDirectorAgent:
    name = "fake_voice_director"
    role = "voice_director"

    def run(self, inputs: AgentInput) -> AgentResult:
        chunks = inputs.context.get("chunks") or ()
        def performed_text(chunk: dict) -> str:
            spoken = str(chunk["spoken_text"])
            directed = spoken.replace(" But ", "...\n\n[exhales] But ")
            return f"[curious] {directed}"

        return AgentResult(
            intent={
                "overall_direction": "quiet mystery with deliberate pauses",
                "chunks": [
                    {
                        "chunk_id": chunk["chunk_id"],
                        "performed_text": performed_text(chunk),
                        "delivery_intent": "curious, restrained documentary narration",
                        "tags_used": ["[curious]", "[exhales]"],
                        "pacing_note": "give the opening question space",
                        "pronunciation_notes": ["Keep dates natural."],
                    }
                    for chunk in chunks
                ],
            },
            confidence=0.91,
        ).with_message("Voice performance created.", code="voice.intent")


class _FakeCreativeAgent:
    name = "fake_creative_director"
    role = "creative_director"

    def __init__(self, intent: dict, confidence: float = 0.86) -> None:
        self.intent = intent
        self.confidence = confidence
        self.calls = 0

    def run(self, inputs: AgentInput) -> AgentResult:
        self.calls += 1
        return (
            AgentResult(intent=self.intent, confidence=self.confidence)
            .with_message("Template recommendation created.", code="template.recommendation")
        )


class _FakeProducerAgent:
    name = "fake_producer"
    role = "producer"

    def run(self, inputs: AgentInput) -> AgentResult:
        return AgentResult(
            intent={
                "title": "Agent Brief",
                "premise": "A researched documentary opening.",
                "hook": "A mystery opens the story.",
                "research_need": "standard",
                "story_arc": ("hook", "evidence", "payoff"),
                "source_constraints": ("Use supplied sources.", "Mark unsupported claims."),
                "template_strategy": "Use documentary cards for source moments.",
            },
            confidence=0.88,
        )


class _FakeStoryEditorAgent:
    name = "fake_story_editor"
    role = "story_editor"

    def run(self, inputs: AgentInput) -> AgentResult:
        return AgentResult(
            intent={
                "title": "Story Agent Editorial",
                "premise": "A structured source-grounded story.",
                "beats": [
                    {
                        "summary": "Open on the dry brook as Elijah waits.",
                        "purpose": "intro",
                        "visual_anchor": "Elijah beside the shrinking brook",
                        "character_ids": ["elijah"],
                        "lower_third": "The Dry Brook",
                    },
                    {
                        "summary": "The command redirects him toward Zarephath.",
                        "purpose": "body",
                        "visual_anchor": "Elijah walking away from the dry brook",
                        "source_notes": ["1 Kings 17"],
                        "music_note": "restrained tension",
                    },
                ],
            },
            confidence=0.9,
        )


class _FakeRetentionDirectorAgent:
    name = "fake_retention_director"
    role = "retention_director"

    def run(self, inputs: AgentInput) -> AgentResult:
        return AgentResult(
            intent={
                "core_question": "What does the dry brook reveal about trust under pressure?",
                "opening_hook": "You think the miracle is the food. But first, watch the water disappear.",
                "viewer_implication": "Use direct address to make waiting feel personal, then widen into shared reflection.",
                "reveal_ladder": [
                    "Start with the ordinary sound of water fading.",
                    "Reveal that obedience led into scarcity.",
                    "Turn the story toward the widow before the viewer expects it.",
                ],
                "scene_beats": [
                    {
                        "beat_id": "retention-001",
                        "role": "hook",
                        "viewer_question": "Why would obedience lead to a drying brook?",
                        "tension": "The place that protected Elijah is now failing.",
                        "transition_hook": "But the dry brook is only the first test.",
                        "devices": ["open_loop", "direct_address"],
                    },
                    {
                        "beat_id": "retention-002",
                        "role": "turn",
                        "viewer_question": "Where does he go when the provision stops?",
                        "tension": "The next instruction sends him toward someone with almost nothing.",
                        "transition_hook": "And that is where the story becomes harder.",
                        "devices": ["reversal", "viewer_implication"],
                    },
                ],
                "closing_payoff": "Return to the dry brook as the image that forced the journey forward.",
                "direct_address_guidance": "Use you in the hook and final reframe; use we for the moral question.",
            },
            confidence=0.93,
        )


class _FakeSceneWriterAgent:
    name = "fake_scene_writer"
    role = "scene_writer"

    def run(self, inputs: AgentInput) -> AgentResult:
        return AgentResult(
            intent={
                "title": "Scene Writer Script",
                "synopsis": "A produced script with scene direction.",
                "segments": [
                    {
                        "text": "Elijah sits beside the brook as the water thins.",
                        "visual_anchor": "Elijah on the right third beside a dry brook",
                        "character_ids": ["elijah"],
                        "source_notes": ["1 Kings 17:7"],
                        "lower_third": "The Brook Runs Dry",
                        "music_note": "low strings",
                        "sfx_note": "faint water and wind",
                        "timing_risk": "needs_pause_after_reveal",
                        "template_tags": ["documentary", "lower-third"],
                    }
                ],
            },
            confidence=0.91,
        )


class _FakeImageProvider:
    name = "fake_imported_image"

    def output_suffix(self, request: AssetRequest) -> str:
        return ".jpg"

    def generate(self, request: AssetRequest, output_path: Path) -> AssetRef:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(b"fake jpeg")
        return AssetRef(
            asset_id=request.request_id,
            kind=request.kind,
            path=output_path.as_posix(),
            scene_id=request.scene_id,
            beat_id=request.beat_id,
            duration_sec=request.duration_sec,
            width=640,
            height=360,
            metadata={"provider": self.name, "placeholder": False},
        )


def _write_test_png(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    DeterministicImageProvider().generate(
        AssetRequest(request_id="test-source", kind="image"),
        path,
    )


def _write_test_mp4(path: Path) -> None:
    if shutil.which("ffmpeg") is None:
        pytest.skip("ffmpeg executable is required to create a test mp4")
    path.parent.mkdir(parents=True, exist_ok=True)
    result = subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "color=c=0x25384d:s=320x180:r=30:d=0.5",
            "-f",
            "lavfi",
            "-i",
            "anullsrc=channel_layout=stereo:sample_rate=48000",
            "-t",
            "0.5",
            "-shortest",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            str(path),
        ],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


def test_v2_domain_contracts_import_and_construct() -> None:
    episode = EpisodePlan(episode_id="ep-001", title="Elijah", channel_id="history")
    segment = ScriptSegment(segment_id="seg-001", scene_id="scene-001", text="A dry brook.")
    script = ScriptPlan(title=episode.title, segments=(segment,))
    beat = SceneBeat(beat_id="beat-001", purpose="establish", description="Dry brook")
    scene = ScenePlan(scene_id="scene-001", title="Brook", narration=segment.text, beats=(beat,))
    timing = TimingPlan(
        duration_sec=5.0,
        cues=(TimingCue(cue_id="cue-001", scene_id=scene.scene_id, start_sec=0.0, end_sec=5.0),),
    )
    render = RenderPlan(
        jobs=(
            RenderJob(
                job_id="render-001",
                renderer="ffmpeg",
                scene_id=scene.scene_id,
                output_path="cache/renders/scene-001.mp4",
                duration_sec=timing.duration_sec,
            ),
        )
    )
    assembly = AssemblyPlan(segment_paths=("cache/renders/scene-001.mp4",))

    assert script.segments[0].scene_id == scene.scene_id
    assert render.jobs[0].renderer == "ffmpeg"
    assert assembly.output_path == "dist/final.mp4"


def test_v2_domain_contracts_model_real_production_handoffs() -> None:
    episode = EpisodePlan(
        episode_id="ep-001",
        title="Elijah By The Brook",
        production_mode="hybrid",
        target_duration_sec=600.0,
        tone="cinematic documentary",
    )
    segment = ScriptSegment(
        segment_id="seg-001",
        scene_id="scene-001",
        text="Elijah waited by the dry brook.",
        estimated_duration_sec=4.0,
    )
    scene = ScenePlan(
        scene_id="scene-001",
        title="The Dry Brook",
        narration=segment.text,
        role="intro",
        script_segment_ids=(segment.segment_id,),
        beats=(
            SceneBeat(
                beat_id="beat-001",
                purpose="establish",
                description="Elijah by a dry brook with lower-third space",
                script_segment_id=segment.segment_id,
            ),
        ),
        desired_template_tags=("lower-third", "documentary"),
    )
    voiceover = VoiceoverPlan(
        asset_id="voiceover-001",
        path="cache/audio/voiceover.wav",
        duration_sec=4.2,
        provider="test",
    )
    timing = TimingPlan(
        duration_sec=voiceover.duration_sec,
        voiceover=voiceover,
        cues=(
            TimingCue(
                cue_id="cue-001",
                scene_id=scene.scene_id,
                script_segment_id=segment.segment_id,
                start_sec=0.0,
                end_sec=voiceover.duration_sec,
                text=segment.text,
            ),
        ),
    )
    asset_request = AssetRequest(
        request_id="asset-request-001",
        kind="image",
        scene_id=scene.scene_id,
        beat_id="beat-001",
        script_segment_id=segment.segment_id,
        prompt="Historical image of Elijah by a dry brook.",
        style_tags=("cinematic", "documentary"),
    )
    asset = AssetRef(
        asset_id="image-001",
        kind="image",
        path="cache/images/scene-001.png",
        scene_id=scene.scene_id,
        beat_id="beat-001",
        width=3840,
        height=2160,
    )
    assets = AssetPlan(requests=(asset_request,), assets=(asset,))
    template_slot = TemplateSlot(slot_id="photo", kind="image", label="Hero photo")
    template = TemplatePlan(
        assignments=(
            TemplateAssignment(
                assignment_id="template-001",
                scene_id=scene.scene_id,
                template_id="documentary-lower-third",
                renderer="ffmpeg",
                slot_fills=(
                    TemplateSlotFill(
                        slot_id=template_slot.slot_id,
                        kind=template_slot.kind,
                        value=asset.path,
                        asset_id=asset.asset_id,
                    ),
                ),
                reason="Intro scene needs a documentary lower third.",
            ),
        )
    )
    render = RenderPlan(
        jobs=(
            RenderJob(
                job_id="render-001",
                renderer="ffmpeg",
                scene_id=scene.scene_id,
                output_path="cache/renders/scene-001.mp4",
                duration_sec=timing.duration_sec,
                template_assignment_id=template.assignments[0].assignment_id,
                input_asset_ids=(asset.asset_id, voiceover.asset_id),
                status="ready",
            ),
        )
    )

    assert episode.production_mode == "hybrid"
    assert timing.cues[0].duration_sec == voiceover.duration_sec
    assert assets.requests[0].beat_id == scene.beats[0].beat_id
    assert template.assignments[0].slot_fills[0].asset_id == asset.asset_id
    assert render.jobs[0].input_asset_ids == ("image-001", "voiceover-001")


def test_v2_pipeline_orchestrator_runs_stages() -> None:
    context = PipelineContext(project_root=Path("."), episode_id="ep-001")
    result = PipelineOrchestrator([_RecordingStage()], persist_state=False).run(context)

    assert result.artifacts["episode_id"] == "ep-001"


def test_v2_pipeline_orchestrator_persists_stage_snapshots(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")

    PipelineOrchestrator([_RecordingStage()]).run(context)

    latest = context.manifests.read_json(context.cache.pipeline_artifact("latest"))
    recording = context.manifests.read_json(context.cache.pipeline_artifact("recording"))

    assert latest["stage"] == "recording"
    assert latest["state"]["artifact_keys"] == ["episode_id"]
    assert recording["stage"] == "recording"


def test_v2_resume_snapshot_reads_persisted_stage_index(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")

    PipelineOrchestrator([_RecordingStage()]).run(context)

    snapshot = load_resume_snapshot(context)

    assert snapshot.resumable is True
    assert snapshot.latest_stage == "recording"
    assert snapshot.completed_stages == ("recording",)
    assert snapshot.state_index["artifact_keys"] == ["episode_id"]
    assert snapshot.available_plans == ()


def test_v2_resume_snapshot_reports_missing_state(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")

    snapshot = load_resume_snapshot(context)

    assert snapshot.resumable is False
    assert snapshot.latest_stage is None
    assert snapshot.completed_stages == ()
    assert snapshot.available_plans == ()
    assert snapshot.state_index == {}


def test_v2_load_state_from_plans_rehydrates_typed_pipeline_state(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={
            "title": "Elijah And The Dry Brook",
            "prompt": "Elijah waits by a dry brook.",
        },
    )
    run_production_pipeline(context)

    state = load_state_from_plans(context)

    assert state.require_episode().title == "Elijah And The Dry Brook"
    assert state.require_editorial().beats[0].beat_id == "editorial-001"
    assert state.require_script().segments[0].scene_id == "scene-001"
    assert state.scenes[0].beats[0].script_segment_id == "seg-001"
    assert state.require_timing().voiceover is not None
    assert state.require_timing().voiceover.asset_id == "voiceover-main"
    assert state.assets is not None
    assert "cinematic" in state.assets.requests[0].style_tags
    assert "documentary" in state.assets.requests[0].style_tags
    assert state.templates is not None
    assert state.templates.assignments[0].slot_fills[0].slot_id == "image"
    assert state.render is not None
    assert state.render.jobs[0].status == "ready"
    assert state.assembly is not None
    assert state.assembly.output_path == "dist/final.mp4"
    assert state.review is not None
    assert state.review.passed is True
    assert state.artifact_registry.get("voiceover-main") is not None
    assert state.artifact_registry.get("visual-001") is not None
    assert state.artifact_registry.get("sound-music-001") is not None
    assert state.artifact_registry.get("render-scene-001") is None


def test_v2_load_state_from_plans_rehydrates_render_artifacts_after_execution(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={
            "title": "Elijah And The Dry Brook",
            "prompt": "Elijah waits by a dry brook.",
        },
    )
    run_production_pipeline(
        context,
        options=ProductionPipelineOptions(execute_render=True, require_rendered_assembly=True),
    )

    state = load_state_from_plans(context)
    render_artifact = state.artifact_registry.get("render-scene-001")

    assert render_artifact is not None
    assert render_artifact.kind == "render"
    assert render_artifact.stage == "render"
    assert render_artifact.path.exists()
    assert render_artifact.metadata["renderer"] == "ffmpeg"


def test_v2_load_state_from_plans_rejects_invalid_plan_shape(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    context.ensure_layout()
    context.manifests.write_json(context.cache.plan_artifact("episode-plan"), {"title": "Missing id"})

    with pytest.raises(PipelineRehydrationError, match="missing required field 'episode_id'"):
        load_state_from_plans(context)


def test_v2_stage_cache_reuses_agent_plans_without_rerunning_agents(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={"title": "The Dry Brook", "prompt": "Elijah waits beside a dry brook."},
    )
    first_agents = (
        AgentRegistry(agents={})
        .with_agent(_FakeProducerAgent())
        .with_agent(_FakeStoryEditorAgent())
        .with_agent(_FakeSceneWriterAgent())
    )

    PipelineOrchestrator(
        [
            ProductionBriefStage(agents=first_agents),
            EditorialStage(agents=first_agents),
            ScriptStage(agents=first_agents),
        ]
    ).run(context)

    class _ExplodingAgent:
        name = "exploding_agent"

        def __init__(self, role: str) -> None:
            self.role = role

        def run(self, inputs: AgentInput) -> AgentResult:
            raise AssertionError(f"{self.role} should have been reused from stage cache")

    second_agents = AgentRegistry(
        agents={
            "producer": _ExplodingAgent("producer"),
            "story_editor": _ExplodingAgent("story_editor"),
            "scene_writer": _ExplodingAgent("scene_writer"),
        }
    )

    reused = PipelineOrchestrator(
        [
            ProductionBriefStage(agents=second_agents),
            EditorialStage(agents=second_agents),
            ScriptStage(agents=second_agents),
        ]
    ).run(context)

    assert reused.production_brief is not None
    assert reused.production_brief.metadata["stage_cache"]["stage"] == "production_brief"
    assert reused.require_editorial().metadata["stage_cache"]["stage"] == "editorial"
    assert reused.require_script().metadata["stage_cache"]["stage"] == "script"
    assert reused.artifacts["production_brief_stage_cache"]["status"] == "reused"
    assert reused.artifacts["editorial_stage_cache"]["status"] == "reused"
    assert reused.artifacts["script_stage_cache"]["status"] == "reused"


def test_v2_stage_cache_invalidates_when_inputs_change(tmp_path: Path) -> None:
    first_context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={"title": "The Dry Brook", "prompt": "Elijah waits beside a dry brook."},
    )
    agents = AgentRegistry(agents={}).with_agent(_FakeProducerAgent())
    PipelineOrchestrator([ProductionBriefStage(agents=agents)]).run(first_context)

    class _CountingProducerAgent(_FakeProducerAgent):
        def __init__(self) -> None:
            self.calls = 0

        def run(self, inputs: AgentInput) -> AgentResult:
            self.calls += 1
            return super().run(inputs)

    producer = _CountingProducerAgent()
    second_context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={"title": "Changed Brief", "prompt": "A different story seed."},
    )

    result = PipelineOrchestrator([ProductionBriefStage(agents=AgentRegistry(agents={"producer": producer}))]).run(
        second_context
    )

    assert producer.calls == 1
    assert "production_brief_stage_cache" not in result.artifacts


def test_v2_stage_cache_fingerprint_is_stable_for_same_inputs(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={"title": "The Dry Brook", "prompt": "Elijah waits beside a dry brook."},
    )
    state = PipelineState(production_brief=ProductionBrief(title="The Dry Brook", premise="Elijah waits."))

    assert stage_cache_fingerprint(context, state, "editorial") == stage_cache_fingerprint(context, state, "editorial")


def test_v2_creative_engine_contracts_persist_and_rehydrate(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    state = PipelineState(
        production_brief=ProductionBrief(
            title="The Dry Brook",
            premise="Elijah waits beside a dry brook.",
            research_need="quick",
            story_arc=("famine", "waiting", "command"),
        ),
        research=ResearchDossier(
            topic="Elijah and the dry brook",
            sources=(ResearchSource(source_id="source-001", title="1 Kings 17"),),
            claims=(
                ResearchClaim(
                    claim_id="claim-001",
                    text="Elijah is sent to the brook Cherith.",
                    source_ids=("source-001",),
                ),
            ),
        ),
        voiceover_alignment=VoiceoverAlignment(
            voiceover_asset_id="voiceover-main",
            duration_sec=12.0,
            segments=(
                VoiceoverAlignmentSegment(
                    segment_id="align-001",
                    scene_id="scene-001",
                    start_sec=0.0,
                    end_sec=6.0,
                    text="The brook ran dry.",
                ),
            ),
        ),
        clips=ClipPlan(
            clips=(
                Clip(
                    clip_id="clip-001",
                    scene_id="scene-001",
                    start_sec=0.0,
                    end_sec=6.0,
                    visual_brief="Dry brook establishing image.",
                    character_ids=("elijah",),
                ),
            )
        ),
        asset_decisions=AssetDecisionPlan(
            decisions=(
                AssetDecision(
                    decision_id="decision-001",
                    request_id="visual-001",
                    kind="generate",
                    asset_kind="image",
                    reason="No approved matching media exists.",
                    scene_id="scene-001",
                    clip_id="clip-001",
                    provider="fal",
                ),
            )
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
                    slot_ids=("image", "title"),
                ),
            )
        ),
        approval=ApprovalRecord(
            decision="approve_with_notes",
            publishable=True,
            note="Gate 1 contract proof.",
            technical_passed=True,
            creative_approved=True,
        ),
    )

    PipelineStatePersistence().persist(context, state, stage_name="contract")

    loaded = load_state_from_plans(context)

    assert loaded.production_brief is not None
    assert loaded.production_brief.title == "The Dry Brook"
    assert loaded.research is not None
    assert loaded.research.sources[0].title == "1 Kings 17"
    assert loaded.voiceover_alignment is not None
    assert loaded.voiceover_alignment.segments[0].duration_sec == 6.0
    assert loaded.clips is not None
    assert loaded.clips.clips[0].character_ids == ("elijah",)
    assert loaded.asset_decisions is not None
    assert loaded.asset_decisions.decisions[0].kind == "generate"
    assert loaded.template_usage is not None
    assert loaded.template_usage.usages[0].slot_ids == ("image", "title")
    assert loaded.approval is not None
    assert loaded.approval.publishable is True


def test_v2_resume_dry_run_reports_complete_pipeline(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={
            "title": "Elijah And The Dry Brook",
            "prompt": "Elijah waits by a dry brook.",
        },
    )
    run_production_pipeline(context)
    state = load_state_from_plans(context)

    dry_run = plan_resume_dry_run(state)

    assert dry_run.complete is True
    assert dry_run.next_stage is None
    assert dry_run.remaining_stages == ()
    assert dry_run.completed_stages[-1] == "review"


def test_v2_resume_dry_run_reports_next_missing_stage() -> None:
    episode = EpisodePlan(episode_id="ep-001", title="Elijah")
    editorial = EditorialPlan(title="Elijah", premise="Elijah waits.")
    script = ScriptPlan(
        title="Elijah",
        segments=(ScriptSegment(segment_id="seg-001", scene_id="scene-001", text="Elijah waits."),),
    )
    scene = ScenePlan(scene_id="scene-001", title="Elijah waits", narration="Elijah waits.")
    state = PipelineState(episode=episode, editorial=editorial, script=script, scenes=(scene,))

    dry_run = plan_resume_dry_run(state)

    assert dry_run.complete is False
    assert dry_run.completed_stages == ()
    assert dry_run.next_stage == "production_brief"
    assert dry_run.remaining_stages[0] == "production_brief"
    assert dry_run.remaining_stages[-1] == "review"


def test_v2_resume_option_flags_are_stage_specific() -> None:
    assert resume_option_flags_for_stage(None) == ()
    assert resume_option_flags_for_stage("voiceover") == ()
    assert resume_option_flags_for_stage("render") == ("--execute-render",)
    assert resume_option_flags_for_stage("assembly") == ("--require-rendered-assembly",)


def test_v2_resume_executes_exactly_one_next_stage(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    episode = EpisodePlan(episode_id="ep-001", title="Elijah")
    editorial = EditorialPlan(title="Elijah", premise="Elijah waits.")
    script = ScriptPlan(
        title="Elijah",
        segments=(ScriptSegment(segment_id="seg-001", scene_id="scene-001", text="Elijah waits."),),
    )
    scene = ScenePlan(scene_id="scene-001", title="Elijah waits", narration="Elijah waits.")
    state = PipelineState(episode=episode, editorial=editorial, script=script, scenes=(scene,))

    result = execute_resume_next_stage(
        context,
        state,
        stages_by_name=production_stage_by_name(ProductionPipelineOptions()),
    )

    assert result.executed is True
    assert result.stage_name == "production_brief"
    assert result.state.production_brief is not None
    assert plan_resume_dry_run(result.state).next_stage == "retention"
    latest = context.manifests.read_json(context.cache.pipeline_artifact("latest"))
    assert latest["stage"] == "production_brief"
    assert context.cache.plan_artifact("production-brief").exists()
    assert not context.cache.plan_artifact("timing-plan").exists()
    assert not context.cache.plan_artifact("render-plan").exists()


def test_v2_resume_execute_noops_when_pipeline_complete(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={
            "title": "Elijah And The Dry Brook",
            "prompt": "Elijah waits by a dry brook.",
        },
    )
    run_production_pipeline(context)
    state = load_state_from_plans(context)

    result = execute_resume_next_stage(
        context,
        state,
        stages_by_name=production_stage_by_name(ProductionPipelineOptions()),
    )

    assert result.executed is False
    assert result.stage_name is None
    assert result.state.review is not None


def test_v2_resume_until_stop_respects_max_steps(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    episode = EpisodePlan(episode_id="ep-001", title="Elijah")
    editorial = EditorialPlan(title="Elijah", premise="Elijah waits.")
    script = ScriptPlan(
        title="Elijah",
        segments=(ScriptSegment(segment_id="seg-001", scene_id="scene-001", text="Elijah waits."),),
    )
    scene = ScenePlan(scene_id="scene-001", title="Elijah waits", narration="Elijah waits.")
    state = PipelineState(episode=episode, editorial=editorial, script=script, scenes=(scene,))

    result = execute_resume_until_stop(
        context,
        state,
        stages_by_name=production_stage_by_name(ProductionPipelineOptions()),
        max_steps=2,
    )

    assert result.executed_stages == ("production_brief", "retention")
    assert result.stop_reason == "max_steps"
    assert result.dry_run.next_stage == "evidence_binder"
    latest = context.manifests.read_json(context.cache.pipeline_artifact("latest"))
    assert latest["stage"] == "retention"


def test_v2_resume_until_stop_finishes_when_complete(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={
            "title": "Elijah And The Dry Brook",
            "prompt": "Elijah waits by a dry brook.",
        },
    )
    run_production_pipeline(context, options=ProductionPipelineOptions(include_review=False))
    state = load_state_from_plans(context)

    result = execute_resume_until_stop(
        context,
        state,
        stages_by_name=production_stage_by_name(ProductionPipelineOptions()),
        max_steps=3,
    )

    assert result.executed_stages == ("review",)
    assert result.stop_reason == "complete"
    assert result.complete is True
    assert result.state.review is not None


def test_v2_resume_until_stop_requires_positive_max_steps(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")

    with pytest.raises(ValueError, match="max_steps must be at least 1"):
        execute_resume_until_stop(
            context,
            PipelineState(),
            stages_by_name=production_stage_by_name(ProductionPipelineOptions()),
            max_steps=0,
        )


def test_v2_pipeline_context_exposes_storage_helpers(tmp_path: Path) -> None:
    project = ProjectRef(root=tmp_path / "episode-001", episode_id="ep-001")
    context = PipelineContext.for_project(project, settings={"renderer": "ffmpeg"})

    context.ensure_layout()

    assert context.project is project
    assert context.cache.render_artifact("scene-001.mp4") == project.renders_dir / "scene-001.mp4"
    assert context.manifests.exists(project.manifest_path("missing")) is False
    assert context.settings["renderer"] == "ffmpeg"


def test_v2_pipeline_state_carries_typed_handoffs_immutably() -> None:
    episode = EpisodePlan(episode_id="ep-001", title="Elijah")
    script = ScriptPlan(
        title=episode.title,
        segments=(ScriptSegment(segment_id="seg-001", scene_id="scene-001", text="A dry brook."),),
    )
    scene = ScenePlan(scene_id="scene-001", title="Brook", narration=script.segments[0].text)
    timing = TimingPlan(
        duration_sec=5.0,
        cues=(TimingCue(cue_id="cue-001", scene_id=scene.scene_id, start_sec=0.0, end_sec=5.0),),
    )
    artifact = ArtifactRef(
        artifact_id="voiceover-001",
        path=Path("cache/assets/voiceover/voiceover.wav"),
        kind="audio",
    )

    empty = PipelineState()
    updated = (
        empty.with_episode(episode)
        .with_script(script)
        .with_scenes((scene,))
        .with_timing(timing)
        .with_registered_artifact(artifact)
    )

    assert empty.episode is None
    assert updated.require_episode() == episode
    assert updated.require_script() == script
    assert updated.require_timing().duration_sec == 5.0
    assert updated.scenes == (scene,)
    assert updated.artifact_registry.get("voiceover-001") == artifact


def test_v2_production_brief_stage_creates_strategy_from_idea(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={
            "title": "The Dry Brook",
            "prompt": "Create a cinematic biblical story about Elijah waiting by the brook.",
            "audience": "Bible documentary viewers",
            "target_duration_sec": 480,
        },
    )

    result = PipelineOrchestrator([ProductionBriefStage()]).run(context)
    brief = result.production_brief

    assert brief is not None
    assert brief.title == "The Dry Brook"
    assert brief.audience == "Bible documentary viewers"
    assert brief.target_duration_sec == 480.0
    assert brief.research_need == "quick"
    assert brief.metadata["source"] == "deterministic"
    assert result.research is not None
    assert result.research.metadata["status"] == "required_not_collected"
    assert result.research.sources == ()


def test_v2_production_brief_stage_imports_supplied_research_dossier(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={
            "title": "Battlefield Dispatch",
            "prompt": "Create a historical documentary.",
            "research_need": "standard",
            "research_dossier": {
                "topic": "Battlefield Dispatch",
                "summary": "Verified source notes.",
                "sources": [{"source_id": "src-001", "title": "Archive Record", "url": "https://example.test"}],
                "claims": [{"claim_id": "claim-001", "text": "The event began at dawn.", "source_ids": ["src-001"]}],
            },
        },
    )

    result = PipelineOrchestrator([ProductionBriefStage()]).run(context)

    assert result.research is not None
    assert result.research.summary == "Verified source notes."
    assert result.research.sources[0].source_id == "src-001"
    assert result.research.claims[0].source_ids == ("src-001",)
    assert result.research.metadata["source"] == "settings"


def test_v2_production_brief_stage_can_use_producer_agent(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    agents = AgentRegistry(agents={"producer": _FakeProducerAgent()})

    result = PipelineOrchestrator([ProductionBriefStage(agents=agents)]).run(context)

    assert result.production_brief is not None
    assert result.production_brief.title == "Agent Brief"
    assert result.production_brief.story_arc == ("hook", "evidence", "payoff")
    assert result.production_brief.metadata["source"] == "producer_agent"
    assert result.research is not None
    assert result.research.metadata["research_need"] == "standard"


def test_v2_producer_agent_receives_research_briefing(tmp_path: Path) -> None:
    class _ResearchAwareProducerAgent:
        name = "research_aware_producer"
        role = "producer"

        def __init__(self) -> None:
            self.research = None
            self.research_packet = None

        def run(self, inputs: AgentInput) -> AgentResult:
            self.research = inputs.context.get("research")
            self.research_packet = inputs.context.get("research_packet")
            return AgentResult(
                intent={
                    "title": "Research Brief",
                    "premise": "A source-grounded documentary opening.",
                    "hook": "A source-backed reveal opens the story.",
                    "research_need": "quick",
                    "story_arc": ("source", "tension", "payoff"),
                    "source_constraints": ("Use claim IDs from the research dossier.",),
                },
                confidence=0.83,
            )

    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    state = PipelineState(
        research=ResearchDossier(
            topic="The Dry Brook",
            sources=(ResearchSource(source_id="src-001", title="1 Kings 17"),),
            claims=(
                ResearchClaim(
                    claim_id="claim-001",
                    text="The brook dried up.",
                    source_ids=("src-001",),
                ),
            ),
            metadata={"status": "supplied"},
        )
    )
    agent = _ResearchAwareProducerAgent()

    result = PipelineOrchestrator([ProductionBriefStage(agents=AgentRegistry(agents={"producer": agent}))]).run(context, state)

    assert result.production_brief is not None
    assert result.production_brief.metadata["research_status"] == "supplied"
    assert agent.research["source_count"] == 1
    assert agent.research["claims"][0]["claim_id"] == "claim-001"
    assert agent.research_packet["role"] == "producer"
    assert agent.research_packet["claims"][0]["claim_id"] == "claim-001"
    assert "Use only packet claim_ids/source_ids" in agent.research_packet["instructions"][0]


def test_v2_research_evidence_packet_selects_relevant_claims_and_sources() -> None:
    dossier = ResearchDossier(
        topic="The Vanishing Village",
        summary="A report about maps, settlement records, and missing villages.",
        sources=(
            ResearchSource(
                source_id="maps",
                title="Historic Map Archive",
                url="https://example.test/maps",
                notes="Digitized maps show changing village labels near the river.",
            ),
            ResearchSource(
                source_id="tax",
                title="Tax Records",
                url="https://example.test/tax",
                notes="Tax records describe settlement obligations and population change.",
            ),
        ),
        claims=(
            ResearchClaim(
                claim_id="claim-map",
                text="Historic maps can show when a settlement label disappears.",
                source_ids=("maps",),
            ),
            ResearchClaim(
                claim_id="claim-tax",
                text="Tax records can reveal population and ownership changes.",
                source_ids=("tax",),
            ),
        ),
        uncertainties=("The exact cause of disappearance may be disputed.",),
        visual_opportunities=("Use archival map texture and river geography.",),
        metadata={"status": "ready"},
    )

    packet = evidence_packet_for_role(
        dossier,
        "visual_director",
        focus_text="Show the archival map and river geography.",
    )

    assert packet is not None
    assert packet["role"] == "visual_director"
    assert packet["claims"][0]["claim_id"] == "claim-map"
    assert packet["sources"][0]["source_id"] == "maps"
    assert packet["sources"][0]["notes"].startswith("Digitized maps")
    assert packet["metadata"]["selected_claim_ids"][0] == "claim-map"
    assert "Do not put readable factual text" in packet["instructions"][-1]


def test_v2_provider_backed_creative_agent_maps_structured_result() -> None:
    client = FakeAgentProviderClient(
        {
            "intent": {"title": "Model Brief", "premise": "A model-shaped premise."},
            "notes": ["Keep it source grounded."],
            "messages": [{"level": "info", "message": "Brief ready.", "code": "brief.ready"}],
            "confidence": 0.74,
            "metadata": {"request_id": "req-001"},
        }
    )
    agent = ProviderBackedCreativeAgent(
        role="producer",
        model="gpt-test",
        client=client,
        provider="test_agent_sdk",
        temperature=0.3,
    )

    result = agent.run(
        AgentInput(
            role="producer",
            task="Create a brief.",
            context={"title": "The Dry Brook"},
            constraints=("return structured intent",),
        )
    )

    assert result.intent["title"] == "Model Brief"
    assert result.notes == ("Keep it source grounded.",)
    assert result.messages[0].code == "brief.ready"
    assert result.confidence == 0.74
    assert result.metadata["model"] == "gpt-test"
    assert result.metadata["provider"] == "test_agent_sdk"
    assert client.calls[0]["role"] == "producer"
    assert client.calls[0]["model"] == "gpt-test"
    assert client.calls[0]["temperature"] == 0.3
    assert client.calls[0]["output_model"] is ProducerAgentOutput
    assert client.calls[0]["output_schema"]["properties"]["intent"]["$ref"].endswith("ProducerIntentOutput")
    assert "response_contract" in client.calls[0]["prompt"]
    assert "research_need" in client.calls[0]["prompt"]
    assert "standard" in client.calls[0]["prompt"]
    assert "Obify's producer" in client.calls[0]["instructions"]


def test_v2_provider_backed_creative_agent_maps_pydantic_structured_result() -> None:
    output = ProducerAgentOutput(
        intent={
            "title": "Typed Brief",
            "premise": "A provider-native structured premise.",
            "hook": "A strong opening.",
            "research_need": "quick",
            "story_arc": ["hook", "evidence"],
            "source_constraints": ["Use supplied research."],
        },
        confidence=0.81,
    )
    client = FakeAgentProviderClient(response=output)
    agent = ProviderBackedCreativeAgent(
        role="producer",
        model="gpt-test",
        client=client,
        provider="test_agent_sdk",
    )

    result = agent.run(AgentInput(role="producer", task="Create a brief."))

    assert result.intent["title"] == "Typed Brief"
    assert result.intent["story_arc"] == ["hook", "evidence"]
    assert result.confidence == 0.81
    assert result.metadata["provider"] == "test_agent_sdk"


def test_v2_agent_structured_output_models_are_role_specific() -> None:
    assert output_model_for_role("producer") is ProducerAgentOutput
    assert output_model_for_role("retention_director") is RetentionDirectorAgentOutput
    retention_schema = output_schema_for_role("retention_director")
    assert retention_schema["properties"]["intent"]["$ref"].endswith("RetentionDirectorIntentOutput")
    assert "RetentionSceneBeatOutput" in retention_schema["$defs"]
    assert "transition_hook" in retention_schema["$defs"]["RetentionSceneBeatOutput"]["required"]
    scene_schema = output_schema_for_role("scene_writer")
    assert scene_schema["properties"]["intent"]["$ref"].endswith("SceneWriterIntentOutput")
    assert "SceneWriterSegmentOutput" in scene_schema["$defs"]
    assert "visual_anchor" in scene_schema["$defs"]["SceneWriterSegmentOutput"]["required"]
    assert "retention_role" in scene_schema["$defs"]["SceneWriterSegmentOutput"]["properties"]
    assert output_model_for_role("voice_director") is VoiceDirectorAgentOutput
    voice_schema = output_schema_for_role("voice_director")
    assert voice_schema["properties"]["intent"]["$ref"].endswith("VoiceDirectorIntentOutput")
    assert "VoiceDirectorChunkOutput" in voice_schema["$defs"]
    visual_schema = output_schema_for_role("visual_director")
    assert visual_schema["properties"]["intent"]["$ref"].endswith("VisualDirectorIntentOutput")
    assert "asset_action" in visual_schema["$defs"]["VisualDirectorIntentOutput"]["properties"]
    assert "VisualDirectorClipDirectionOutput" in visual_schema["$defs"]
    assert output_model_for_role("copy_director") is CopyDirectorAgentOutput
    copy_schema = output_schema_for_role("copy_director")
    assert copy_schema["properties"]["intent"]["$ref"].endswith("CopyDirectorIntentOutput")
    assert "text" in copy_schema["$defs"]["CopyDirectorIntentOutput"]["required"]
    assert output_model_for_role("quality_reviewer") is QualityReviewerAgentOutput
    quality_schema = output_schema_for_role("quality_reviewer")
    assert quality_schema["properties"]["intent"]["$ref"].endswith("QualityReviewerIntentOutput")
    assert "QualityReviewerFindingOutput" in quality_schema["$defs"]
    assert "status" in quality_schema["$defs"]["QualityReviewerIntentOutput"]["required"]


def test_v2_elevenlabs_tag_guide_is_not_a_small_whitelist() -> None:
    guide = elevenlabs_v3_tag_guide_for_agent()
    known_tags = guide["known_tags"]

    assert known_tags["not_a_whitelist"] is True
    assert "[laughing hysterically]" in known_tags["documented_example_tags"]
    assert "[professional]" in known_tags["documented_example_tags"]
    assert "[long pause]" in known_tags["enhance_prompt_examples"]["non_verbal"]
    assert "[delivery direction]" in known_tags["open_ended_patterns"]
    assert "not an exhaustive whitelist" in guide["flexibility"]


def test_v2_production_brief_stage_rejects_invalid_producer_agent_intent(tmp_path: Path) -> None:
    class _InvalidProducerAgent:
        name = "invalid_producer"
        role = "producer"

        def run(self, inputs: AgentInput) -> AgentResult:
            return AgentResult(intent={"title": "Missing Premise"}, confidence=0.2)

    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={"title": "Fallback Title", "prompt": "A fallback premise."},
    )
    agents = AgentRegistry(agents={"producer": _InvalidProducerAgent()})

    result = PipelineOrchestrator([ProductionBriefStage(agents=agents)]).run(context)

    assert result.production_brief is not None
    assert result.production_brief.title == "Fallback Title"
    assert result.production_brief.metadata["source"] == "deterministic"
    diagnostic = result.production_brief.metadata["agent_diagnostics"][0]
    assert diagnostic["role"] == "producer"
    assert diagnostic["status"] == "rejected"
    assert diagnostic["fallback"] == "deterministic production brief"
    assert "missing required key" in diagnostic["reason"]


def test_v2_production_brief_stage_requires_full_producer_strategy(tmp_path: Path) -> None:
    class _ThinProducerAgent:
        name = "thin_producer"
        role = "producer"

        def run(self, inputs: AgentInput) -> AgentResult:
            return AgentResult(
                intent={
                    "title": "Thin Brief",
                    "premise": "A thin but valid-looking premise.",
                    "hook": "A hook exists.",
                    "research_need": "none",
                    "story_arc": ("opening", "payoff"),
                },
                confidence=0.5,
            )

    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={"title": "Fallback Title", "prompt": "A fallback premise."},
    )
    agents = AgentRegistry(agents={"producer": _ThinProducerAgent()})

    result = PipelineOrchestrator([ProductionBriefStage(agents=agents)]).run(context)

    diagnostic = result.production_brief.metadata["agent_diagnostics"][0]
    assert diagnostic["role"] == "producer"
    assert "source_constraints" in diagnostic["reason"]
    assert result.production_brief.metadata["source"] == "deterministic"


def test_v2_research_stage_imports_manual_dossier_before_brief(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={
            "research_dossier": {
                "topic": "The Dry Brook",
                "summary": "Manual source notes.",
                "sources": [{"source_id": "src-001", "title": "1 Kings 17"}],
                "claims": [{"claim_id": "claim-001", "text": "The brook dried up.", "source_ids": ["src-001"]}],
            }
        },
    )

    result = PipelineOrchestrator([ResearchStage(), ProductionBriefStage()]).run(context)

    assert result.research is not None
    assert result.research.summary == "Manual source notes."
    assert result.research.sources[0].title == "1 Kings 17"
    assert result.research.metadata["stage"] == "research"
    assert result.research.metadata["provider"] == "manual_research"
    assert result.research.metadata["raw_artifact_path"] == "cache/research/raw-research.json"
    raw_research = context.manifests.read_json(context.project.cache_path("research", "raw-research.json"))
    assert raw_research["raw"]["topic"] == "The Dry Brook"
    evidence_packets = context.manifests.read_json(context.cache.plan_artifact("research-evidence-packets"))
    assert evidence_packets["scene_writer"]["role"] == "scene_writer"
    assert evidence_packets["scene_writer"]["claims"][0]["claim_id"] == "claim-001"
    assert result.production_brief is not None


def test_v2_research_stage_can_block_when_required_research_is_missing(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={"title": "Battlefield History", "research_need": "standard"},
    )

    with pytest.raises(ResearchRequiredError, match="Research is required"):
        ResearchStage(missing_policy="block").run(context, PipelineState())


def test_v2_research_stage_can_block_factual_topics_from_settings_policy(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={
            "title": "The Hidden History Of A Battlefield",
            "research": {"missing_policy": "block"},
        },
    )

    with pytest.raises(ResearchRequiredError, match="history"):
        ResearchStage().run(context, PipelineState())


def test_v2_research_placeholder_records_requirement_reasons(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={"title": "Breaking News Explainer"},
    )

    result = ResearchStage().run(context, PipelineState())

    assert result.research is not None
    assert result.research.metadata["research_need"] == "standard"
    assert result.research.metadata["requirement"]["policy"] == "factual_keyword"
    assert "news" in result.research.metadata["requirement"]["reasons"]


def test_v2_research_stage_does_not_call_configured_provider_when_initial_need_is_none(tmp_path: Path) -> None:
    class _ExplodingResearchProvider:
        name = "exploding_research"

        def research(self, context: PipelineContext, state: PipelineState) -> ResearchDossier:
            raise AssertionError("early research provider should not run without an initial research requirement")

    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={"title": "Original Fiction Story", "research_need": "none"},
    )

    result = ResearchStage(provider=_ExplodingResearchProvider()).run(context, PipelineState())

    assert result.research is None


def test_v2_brief_research_stage_collects_and_normalizes_after_producer_decision(tmp_path: Path) -> None:
    class _FakeBriefResearchProvider:
        name = "fake_brief_research"

        def __init__(self) -> None:
            self.calls = 0

        def research(self, context: PipelineContext, state: PipelineState) -> ResearchDossier:
            self.calls += 1
            assert state.production_brief is not None
            assert state.production_brief.research_need == "standard"
            return ResearchDossier(
                topic=state.production_brief.title,
                sources=(
                    ResearchSource(
                        source_id="src-001",
                        title="Village Archive Map",
                        url="https://example.test/archive-map",
                        notes="An archival map labels the village near the river.",
                    ),
                ),
                metadata={"status": "needs_synthesis"},
            )

    provider = _FakeBriefResearchProvider()
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={
            "title": "The Vanishing Village",
            "prompt": "Create a documentary mystery about a village missing from modern maps.",
        },
    )
    agents = AgentRegistry(agents={"producer": _FakeProducerAgent(), "story_editor": _FakeStoryEditorAgent()})

    result = PipelineOrchestrator(
        [
            ProductionBriefStage(agents=agents),
            BriefResearchStage(provider=provider),
            EditorialStage(agents=agents),
        ]
    ).run(context)

    assert provider.calls == 1
    assert result.research is not None
    assert result.research.metadata["status"] == "ready"
    assert result.research.metadata["provider"] == "fake_brief_research"
    assert result.research.metadata["requirement"]["policy"] == "brief"
    assert result.research.sources[0].source_id == "src-001"
    assert result.research.claims[0].source_ids == ("src-001",)
    assert result.require_editorial().metadata["research_status"] == "ready"


def test_v2_brief_research_stage_replaces_link_only_research(tmp_path: Path) -> None:
    class _FakeBriefResearchProvider:
        name = "fake_brief_research"

        def __init__(self) -> None:
            self.calls = 0

        def research(self, context: PipelineContext, state: PipelineState) -> ResearchDossier:
            self.calls += 1
            return ResearchDossier(
                topic="The Vanishing Village",
                summary=(
                    "Digital mapping can reveal changes in historical settlement patterns "
                    "([HIS 218 Maps](https://example.test/maps))."
                ),
                sources=(
                    ResearchSource(
                        source_id="maps",
                        title="HIS 218 Maps",
                        url="https://example.test/maps",
                    ),
                ),
                metadata={"status": "needs_normalization"},
            )

    provider = _FakeBriefResearchProvider()
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001", settings={})
    state = PipelineState(
        production_brief=ProductionBrief(
            title="The Vanishing Village",
            premise="A source-grounded mystery documentary.",
            research_need="standard",
        ),
        research=ResearchDossier(
            topic="The Vanishing Village",
            sources=(ResearchSource(source_id="src-001", title="Loose search result", url="https://example.test/loose"),),
            metadata={"status": "needs_sources"},
        ),
    )

    result = BriefResearchStage(provider=provider).run(context, state)

    assert provider.calls == 1
    assert result.research is not None
    assert result.research.metadata["status"] == "ready"
    assert result.research.claims[0].source_ids == ("maps",)


def test_v2_brief_research_stage_refreshes_old_normalized_research(tmp_path: Path) -> None:
    class _FakeBriefResearchProvider:
        name = "fake_brief_research"

        def __init__(self) -> None:
            self.calls = 0

        def research(self, context: PipelineContext, state: PipelineState) -> ResearchDossier:
            self.calls += 1
            return ResearchDossier(
                topic="The Vanishing Village",
                summary="A cited report claim is supported by the archive ([Archive](https://example.test/archive)).",
                sources=(ResearchSource(source_id="archive", title="Archive", url="https://example.test/archive"),),
                metadata={"status": "needs_normalization"},
            )

    provider = _FakeBriefResearchProvider()
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001", settings={})
    state = PipelineState(
        production_brief=ProductionBrief(
            title="The Vanishing Village",
            premise="A source-grounded mystery documentary.",
            research_need="standard",
        ),
        research=ResearchDossier(
            topic="The Vanishing Village",
            sources=(ResearchSource(source_id="old", title="Old Source", url="https://example.test/old"),),
            claims=(ResearchClaim(claim_id="claim-001", text="Old claim.", source_ids=("old",)),),
            metadata={"source": "normalized", "status": "ready", "normalizer_version": 1},
        ),
    )

    result = BriefResearchStage(provider=provider).run(context, state)

    assert provider.calls == 1
    assert result.research is not None
    assert result.research.metadata["normalizer_version"] == 5
    assert result.research.claims[0].source_ids == ("archive",)


def test_v2_research_stage_blocks_unknown_claim_source_ids(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={
            "title": "History Episode",
            "research_need": "standard",
            "research": {
                "missing_policy": "block",
                "dossier": {
                    "topic": "History Episode",
                    "sources": [{"source_id": "src-001", "title": "Primary Source"}],
                    "claims": [
                        {
                            "claim_id": "claim-001",
                            "text": "A verified claim.",
                            "source_ids": ["missing-source"],
                        }
                    ],
                },
            },
        },
    )

    with pytest.raises(ResearchRequiredError, match="unknown source_id"):
        ResearchStage().run(context, PipelineState())


@pytest.mark.parametrize(
    ("settings", "expected_need", "expected_policy"),
    (
        (
            {"title": "Breaking News Update", "prompt": "Explain what changed today."},
            "standard",
            "factual_keyword",
        ),
        (
            {"title": "The Hidden History Of A Battlefield", "prompt": "Create a documentary."},
            "standard",
            "factual_keyword",
        ),
        (
            {"title": "The Widow Of Zarephath", "prompt": "Create a cinematic Bible story."},
            "quick",
            "source_keyword",
        ),
        (
            {"title": "The Clockwork Moon", "prompt": "Create an original fictional fantasy story.", "genre": "fiction"},
            "none",
            "inferred",
        ),
    ),
)
def test_v2_research_stage_classifies_content_genres(
    tmp_path: Path,
    settings: dict,
    expected_need: str,
    expected_policy: str,
) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001", settings=settings)

    result = ResearchStage().run(context, PipelineState())

    if expected_need == "none":
        assert result.research is None
    else:
        assert result.research is not None
        assert result.research.metadata["research_need"] == expected_need
        assert result.research.metadata["requirement"]["policy"] == expected_policy


@pytest.mark.parametrize(
    ("settings", "expected_need"),
    (
        ({"title": "Breaking News Update", "prompt": "Explain what changed today."}, "standard"),
        ({"title": "The Hidden History Of A Battlefield", "prompt": "Create a documentary."}, "standard"),
        ({"title": "The Widow Of Zarephath", "prompt": "Create a cinematic Bible story."}, "quick"),
        ({"title": "The Clockwork Moon", "prompt": "Create an original fictional fantasy story.", "genre": "fiction"}, "none"),
    ),
)
def test_v2_production_brief_infers_research_need_by_genre(
    tmp_path: Path,
    settings: dict,
    expected_need: str,
) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001", settings=settings)

    result = ProductionBriefStage().run(context, PipelineState())

    assert result.production_brief is not None
    assert result.production_brief.research_need == expected_need
    if expected_need == "none":
        assert result.research is None
    else:
        assert result.research is not None


def test_v2_editorial_stage_uses_production_brief_as_source(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    state = PipelineState(
        production_brief=ProductionBrief(
            title="Brief Title",
            premise="A producer-approved premise for the episode.",
            hook="A producer-approved premise",
            research_need="none",
        )
    )

    result = PipelineOrchestrator([EditorialStage()]).run(context, state)

    assert result.require_editorial().title == "Brief Title"
    assert result.require_editorial().premise == "A producer-approved premise for the episode."
    assert result.require_editorial().metadata["source"] == "production_brief"


def test_v2_story_editor_agent_can_shape_editorial_beats(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    state = PipelineState(
        production_brief=ProductionBrief(
            title="The Dry Brook",
            premise="A source-grounded story about Elijah.",
            research_need="quick",
        )
    )
    agents = AgentRegistry(agents={"story_editor": _FakeStoryEditorAgent()})

    result = PipelineOrchestrator([EditorialStage(agents=agents)]).run(context, state)

    assert result.require_editorial().title == "Story Agent Editorial"
    assert result.require_editorial().metadata["source"] == "story_editor_agent"
    assert result.require_editorial().beats[0].metadata["visual_anchor"] == "Elijah beside the shrinking brook"
    assert result.require_editorial().beats[1].metadata["source_notes"] == ("1 Kings 17",)


def test_v2_retention_director_creates_spine_before_editorial(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    state = PipelineState(
        episode=EpisodePlan(episode_id="ep-001", title="The Dry Brook"),
        production_brief=ProductionBrief(
            title="The Dry Brook",
            premise="A source-grounded story about Elijah.",
            research_need="quick",
        ),
    )
    agents = AgentRegistry(agents={"retention_director": _FakeRetentionDirectorAgent()})

    result = PipelineOrchestrator([RetentionStage(agents=agents)]).run(context, state)

    retention = result.retention
    assert retention is not None
    assert retention.metadata["source"] == "retention_director_agent"
    assert retention.core_question == "What does the dry brook reveal about trust under pressure?"
    assert retention.scene_beats[0].viewer_question == "Why would obedience lead to a drying brook?"
    assert retention.scene_beats[0].transition_hook == "But the dry brook is only the first test."


def test_v2_retention_metadata_flows_to_editorial_script_scene_and_clips(tmp_path: Path) -> None:
    retention = RetentionPlan(
        core_question="Why does the familiar place fail?",
        opening_hook="You think the story begins with a miracle. It begins with water disappearing.",
        viewer_implication="Use you in the hook, then we for reflection.",
        reveal_ladder=("ordinary image", "hidden pressure", "reframe"),
        scene_beats=(
            RetentionSceneBeat(
                beat_id="retention-001",
                role="hook",
                viewer_question="Why is the brook drying?",
                tension="The safe place is becoming unsafe.",
                transition_hook="But the dry brook is only the beginning.",
                devices=("open_loop", "direct_address"),
            ),
        ),
        closing_payoff="The dry brook becomes the moment that forced movement.",
    )
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    state = PipelineState(
        episode=EpisodePlan(episode_id="ep-001", title="The Dry Brook", target_duration_sec=45.0),
        retention=retention,
        editorial=EditorialPlan(
            title="The Dry Brook",
            premise="Elijah waits beside a brook that stops flowing.",
            beats=(
                EditorialBeat(
                    beat_id="editorial-001",
                    summary="Elijah waits beside a brook that stops flowing.",
                    purpose="intro",
                    metadata={"visual_anchor": "Elijah beside a shrinking brook"},
                ),
            ),
        ),
    )

    result = PipelineOrchestrator([EditorialStage(), ScriptStage(), SceneStage(), VoiceoverStage(), TimingStage(), ClipPlanningStage()]).run(
        context,
        state,
    )

    beat = result.require_editorial().beats[0]
    segment = result.require_script().segments[0]
    scene = result.scenes[0]
    clip = result.clips.clips[0]  # type: ignore[union-attr]
    assert beat.metadata["retention_role"] == "hook"
    assert segment.metadata["viewer_question"] == "Why is the brook drying?"
    assert scene.metadata["transition_hook"] == "But the dry brook is only the beginning."
    assert clip.metadata["retention_devices"] == ("open_loop", "direct_address")
    assert "Why is the brook drying?" in clip.visual_brief


def test_v2_story_editor_agent_requires_visual_anchors_for_beats(tmp_path: Path) -> None:
    class _ThinStoryEditorAgent:
        name = "thin_story_editor"
        role = "story_editor"

        def run(self, inputs: AgentInput) -> AgentResult:
            return AgentResult(
                intent={
                    "title": "Thin Editorial",
                    "premise": "Thin editorial premise.",
                    "beats": [{"summary": "A beat without visual direction.", "purpose": "intro"}],
                },
                confidence=0.4,
            )

    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    state = PipelineState(
        production_brief=ProductionBrief(
            title="The Dry Brook",
            premise="A source-grounded story about Elijah.",
            research_need="quick",
        )
    )
    agents = AgentRegistry(agents={"story_editor": _ThinStoryEditorAgent()})

    result = PipelineOrchestrator([EditorialStage(agents=agents)]).run(context, state)

    editorial = result.require_editorial()
    assert editorial.metadata["source"] == "production_brief"
    diagnostic = editorial.metadata["agent_diagnostics"][0]
    assert diagnostic["role"] == "story_editor"
    assert "visual_anchor" in diagnostic["reason"]


def test_v2_story_editor_agent_requires_source_notes_when_research_supplied(tmp_path: Path) -> None:
    class _UnsourcedStoryEditorAgent:
        name = "unsourced_story_editor"
        role = "story_editor"

        def run(self, inputs: AgentInput) -> AgentResult:
            return AgentResult(
                intent={
                    "title": "Unsourced Editorial",
                    "premise": "A researched premise.",
                    "beats": [
                        {
                            "summary": "A beat with visual direction but no source notes.",
                            "purpose": "intro",
                            "visual_anchor": "A historical establishing shot",
                        }
                    ],
                },
                confidence=0.4,
            )

    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    state = PipelineState(
        production_brief=ProductionBrief(title="History", premise="A researched premise.", research_need="standard"),
        research=ResearchDossier(
            topic="History",
            sources=(ResearchSource(source_id="src-001", title="Source"),),
            claims=(ResearchClaim(claim_id="claim-001", text="Claim.", source_ids=("src-001",)),),
        ),
    )
    agents = AgentRegistry(agents={"story_editor": _UnsourcedStoryEditorAgent()})

    result = PipelineOrchestrator([EditorialStage(agents=agents)]).run(context, state)

    editorial = result.require_editorial()
    assert editorial.metadata["source"] == "production_brief"
    diagnostic = editorial.metadata["agent_diagnostics"][0]
    assert diagnostic["role"] == "story_editor"
    assert "source_notes" in diagnostic["reason"]


def test_v2_editorial_stage_normalizes_source_notes_to_claim_and_source_ids(tmp_path: Path) -> None:
    class _SourceNoteStoryEditorAgent:
        name = "source_note_story_editor"
        role = "story_editor"

        def __init__(self) -> None:
            self.research_packet = None

        def run(self, inputs: AgentInput) -> AgentResult:
            self.research_packet = inputs.context.get("research_packet")
            return AgentResult(
                intent={
                    "title": "Sourced Editorial",
                    "premise": "A researched premise.",
                    "beats": [
                        {
                            "summary": "The brook dried up.",
                            "purpose": "body",
                            "visual_anchor": "Elijah beside a dry streambed",
                            "source_notes": ["The brook dried up"],
                        }
                    ],
                },
                confidence=0.8,
            )

    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    state = PipelineState(
        production_brief=ProductionBrief(title="The Dry Brook", premise="A researched premise.", research_need="quick"),
        research=ResearchDossier(
            topic="The Dry Brook",
            sources=(ResearchSource(source_id="src-001", title="1 Kings 17"),),
            claims=(
                ResearchClaim(
                    claim_id="claim-001",
                    text="The brook dried up.",
                    source_ids=("src-001",),
                ),
            ),
        ),
    )
    agent = _SourceNoteStoryEditorAgent()
    agents = AgentRegistry(agents={"story_editor": agent})

    result = PipelineOrchestrator([EditorialStage(agents=agents), ScriptStage()]).run(context, state)

    assert agent.research_packet["role"] == "story_editor"
    assert agent.research_packet["claims"][0]["claim_id"] == "claim-001"
    beat = result.require_editorial().beats[0]
    assert beat.metadata["source_notes"] == ("The brook dried up",)
    assert beat.metadata["claim_ids"] == ("claim-001",)
    assert beat.metadata["source_ids"] == ("src-001",)
    segment = result.require_script().segments[0]
    assert segment.metadata["claim_ids"] == ("claim-001",)
    assert segment.metadata["source_ids"] == ("src-001",)


def test_v2_script_stage_adds_production_notes_from_editorial(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    editorial = EditorialPlan(
        title="The Dry Brook",
        premise="Elijah waits and then moves.",
        beats=(
            EditorialBeat(
                beat_id="editorial-001",
                summary="Elijah waits beside the brook.",
                purpose="intro",
                metadata={
                    "visual_anchor": "Elijah beside a dry brook",
                    "character_ids": ("elijah",),
                    "source_notes": ("1 Kings 17",),
                    "lower_third": "The Dry Brook",
                    "music_note": "quiet desert tension",
                },
            ),
        ),
        metadata={"source": "story_editor_agent", "research_status": "settings"},
    )
    state = PipelineState(
        episode=EpisodePlan(episode_id="ep-001", title="The Dry Brook"),
        production_brief=ProductionBrief(title="The Dry Brook", premise="A produced story.", research_need="quick"),
        editorial=editorial,
        research=ResearchDossier(topic="The Dry Brook", metadata={"source": "settings"}),
    )

    result = PipelineOrchestrator([ScriptStage(), SceneStage()]).run(context, state)
    segment = result.require_script().segments[0]
    scene = result.scenes[0]

    assert result.require_script().metadata["research_status"] == "settings"
    assert segment.metadata["visual_anchor"] == "Elijah beside a dry brook"
    assert segment.metadata["character_ids"] == ("elijah",)
    assert segment.metadata["source_notes"] == ("1 Kings 17",)
    assert scene.beats[0].description == "Elijah beside a dry brook"
    assert scene.beats[0].metadata["lower_third"] == "The Dry Brook"
    assert scene.metadata["music_note"] == "quiet desert tension"


def test_v2_script_stage_expands_source_grounded_editorial_fallback(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    editorial = EditorialPlan(
        title="The Vanishing Village",
        premise="A researched documentary mystery.",
        beats=(
            EditorialBeat(
                beat_id="editorial-001",
                summary="The village appears in old letters, but the present landscape is empty.",
                purpose="Create the mystery before explaining it.",
                metadata={
                    "visual_anchor": "Handwritten letters over an empty valley",
                    "viewer_question": "How can a place appear in writing and disappear from the land?",
                    "lower_third": "The paper trail begins",
                },
            ),
            EditorialBeat(
                beat_id="editorial-002",
                summary="Documented deserted villages prove that settlements can disappear from daily life.",
                purpose="Ground the mystery in a real historical pattern.",
                metadata={
                    "visual_anchor": "Old map dots marking deserted villages",
                    "claim_ids": ("claim-002",),
                    "template_tags": ("map",),
                },
            ),
        ),
        metadata={"source": "story_editor_agent", "research_status": "ready"},
    )
    state = PipelineState(
        episode=EpisodePlan(
            episode_id="ep-001",
            title="The Vanishing Village",
            target_duration_sec=180.0,
        ),
        production_brief=ProductionBrief(
            title="The Vanishing Village",
            premise="A researched documentary mystery.",
            research_need="standard",
        ),
        editorial=editorial,
        research=ResearchDossier(
            topic="The Vanishing Village",
            claims=(
                ResearchClaim(
                    claim_id="claim-001",
                    text="A narrative source describes the village in old correspondence.",
                    source_ids=("src-001",),
                ),
                ResearchClaim(
                    claim_id="claim-002",
                    text="Beresford and Hurst documented deserted medieval villages in published scholarship.",
                    source_ids=("src-002",),
                ),
            ),
            sources=(
                ResearchSource(source_id="src-001", title="Narrative Source"),
                ResearchSource(source_id="src-002", title="Beresford and Hurst"),
            ),
            metadata={"status": "ready"},
        ),
    )

    result = PipelineOrchestrator([ScriptStage(), SceneStage(), PlanQualityStage()]).run(context, state)

    script = result.require_script()
    assert script.metadata["source"] == "editorial"
    assert len(script.segments) > len(editorial.beats)
    assert any(segment.metadata.get("claim_ids") for segment in script.segments)
    assert any(segment.metadata.get("source_ids") for segment in script.segments)
    assert script.segments[0].metadata["template_tags"] == ("lower-third", "archival", "documentary")
    assert result.artifacts["plan_quality"]["source_grounding_ready"] is True
    assert not any(finding["category"] == "source_grounding" for finding in result.artifacts["plan_quality"]["findings"])


def test_v2_scene_writer_agent_can_create_rich_script_segments(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    agents = AgentRegistry(agents={"scene_writer": _FakeSceneWriterAgent()})
    state = PipelineState(
        episode=EpisodePlan(episode_id="ep-001", title="The Dry Brook"),
        production_brief=ProductionBrief(title="The Dry Brook", premise="A produced story.", research_need="quick"),
        editorial=EditorialPlan(title="The Dry Brook", premise="Elijah waits."),
        research=ResearchDossier(topic="The Dry Brook", metadata={"source": "settings"}),
    )

    result = PipelineOrchestrator([ScriptStage(agents=agents), SceneStage()]).run(context, state)
    segment = result.require_script().segments[0]
    scene = result.scenes[0]

    assert result.require_script().metadata["source"] == "scene_writer_agent"
    assert result.require_script().metadata["agent_role"] == "scene_writer"
    assert segment.text == "Elijah sits beside the brook as the water thins."
    assert segment.metadata["sfx_note"] == "faint water and wind"
    assert scene.beats[0].metadata["visual_anchor"] == "Elijah on the right third beside a dry brook"
    assert scene.desired_template_tags == ("documentary", "lower-third")


def test_v2_scene_writer_agent_normalizes_research_evidence_into_scenes(tmp_path: Path) -> None:
    class _SourceAwareSceneWriterAgent:
        name = "source_aware_scene_writer"
        role = "scene_writer"

        def __init__(self) -> None:
            self.research_packet = None

        def run(self, inputs: AgentInput) -> AgentResult:
            self.research_packet = inputs.context.get("research_packet")
            return AgentResult(
                intent={
                    "title": "Sourced Scene Writer Script",
                    "segments": [
                        {
                            "text": "The brook dries up, and Elijah has to move.",
                            "visual_anchor": "Elijah beside a cracked dry brook",
                            "source_notes": ["The brook dried up"],
                            "template_tags": ["documentary", "timeline"],
                        }
                    ],
                },
                confidence=0.84,
            )

    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    agent = _SourceAwareSceneWriterAgent()
    agents = AgentRegistry(agents={"scene_writer": agent})
    state = PipelineState(
        episode=EpisodePlan(episode_id="ep-001", title="The Dry Brook"),
        production_brief=ProductionBrief(title="The Dry Brook", premise="A produced story.", research_need="quick"),
        editorial=EditorialPlan(title="The Dry Brook", premise="Elijah waits."),
        research=ResearchDossier(
            topic="The Dry Brook",
            sources=(ResearchSource(source_id="src-001", title="1 Kings 17"),),
            claims=(
                ResearchClaim(
                    claim_id="claim-001",
                    text="The brook dried up.",
                    source_ids=("src-001",),
                ),
            ),
            metadata={"source": "settings"},
        ),
    )

    result = PipelineOrchestrator([ScriptStage(agents=agents), SceneStage()]).run(context, state)
    segment = result.require_script().segments[0]
    scene = result.scenes[0]

    assert agent.research_packet["role"] == "scene_writer"
    assert agent.research_packet["claims"][0]["claim_id"] == "claim-001"
    assert segment.metadata["source_notes"] == ("The brook dried up",)
    assert segment.metadata["claim_ids"] == ("claim-001",)
    assert segment.metadata["source_ids"] == ("src-001",)
    assert scene.metadata["claim_ids"] == ("claim-001",)
    assert scene.beats[0].metadata["source_ids"] == ("src-001",)
    assert scene.beats[0].metadata["template_tags"] == ["documentary", "timeline"]


def test_v2_script_stage_repairs_semantically_misaligned_claim_ids(tmp_path: Path) -> None:
    class _MisalignedSceneWriterAgent:
        name = "misaligned_scene_writer"
        role = "scene_writer"

        def run(self, inputs: AgentInput) -> AgentResult:
            return AgentResult(
                intent={
                    "title": "Convenience Script",
                    "segments": [
                        {
                            "text": "Free trials quietly become monthly fees, and small subscriptions pile up in the bank statement.",
                            "visual_anchor": "Phone showing recurring subscription charges",
                            "claim_ids": ["claim-traffic"],
                            "source_ids": ["src-traffic"],
                        }
                    ],
                },
                confidence=0.8,
            )

    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    agents = AgentRegistry(agents={"scene_writer": _MisalignedSceneWriterAgent()})
    state = PipelineState(
        episode=EpisodePlan(episode_id="ep-001", title="The Hidden Cost"),
        production_brief=ProductionBrief(title="The Hidden Cost", premise="A sourced explainer.", research_need="standard"),
        editorial=EditorialPlan(
            title="The Hidden Cost",
            premise="A sourced explainer.",
            beats=(
                EditorialBeat(
                    beat_id="editorial-001",
                    summary="Subscription charges quietly accumulate.",
                    purpose="body",
                    metadata={"visual_anchor": "Phone showing recurring subscription charges"},
                ),
                EditorialBeat(
                    beat_id="editorial-002",
                    summary="The viewer realizes the cost was hidden in tiny payments.",
                    purpose="outro",
                    metadata={"visual_anchor": "Bank statement with small repeated charges"},
                ),
            ),
        ),
        research=ResearchDossier(
            topic="The Hidden Cost",
            sources=(
                ResearchSource(source_id="src-traffic", title="Traffic Source"),
                ResearchSource(source_id="src-subscriptions", title="Subscription Source"),
            ),
            claims=(
                ResearchClaim(
                    claim_id="claim-traffic",
                    text="Delivery vehicle traffic can increase congestion and air pollution in dense urban cores.",
                    source_ids=("src-traffic",),
                ),
                ResearchClaim(
                    claim_id="claim-subscriptions",
                    text="Free trials and auto-renew subscriptions can become recurring monthly charges that consumers overlook.",
                    source_ids=("src-subscriptions",),
                ),
            ),
            metadata={"status": "ready"},
        ),
    )

    result = PipelineOrchestrator([ScriptStage(agents=agents), SceneStage()]).run(context, state)

    segment = result.require_script().segments[0]
    assert segment.metadata["claim_ids"] == ("claim-subscriptions",)
    assert segment.metadata["source_ids"] == ("src-subscriptions",)
    assert segment.metadata["source_alignment"]["status"] == "repaired"
    assert segment.metadata["source_alignment"]["dropped_claim_ids"] == ("claim-traffic",)


def test_v2_plan_quality_blocks_semantically_misaligned_claim_ids(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    state = PipelineState(
        episode=EpisodePlan(episode_id="ep-001", title="The Hidden Cost", target_duration_sec=90.0),
        production_brief=ProductionBrief(title="The Hidden Cost", premise="A sourced explainer.", research_need="standard"),
        editorial=EditorialPlan(
            title="The Hidden Cost",
            premise="A sourced explainer.",
            beats=(
                EditorialBeat(
                    beat_id="editorial-001",
                    summary="Small subscription charges pile up quietly.",
                    purpose="body",
                    metadata={"visual_anchor": "Recurring charges on a bank statement", "claim_ids": ("claim-subscriptions",)},
                ),
            ),
        ),
        script=ScriptPlan(
            title="The Hidden Cost",
            segments=(
                ScriptSegment(
                    segment_id="seg-001",
                    scene_id="scene-001",
                    text="Free trials quietly become monthly fees, and small subscriptions pile up in the bank statement.",
                    estimated_duration_sec=20.0,
                    metadata={
                        "visual_anchor": "Phone showing recurring subscription charges",
                        "claim_ids": ("claim-traffic",),
                        "source_ids": ("src-traffic",),
                        "template_tags": ("documentary",),
                    },
                ),
            ),
            metadata={"source": "scene_writer_agent"},
        ),
        scenes=(
            ScenePlan(
                scene_id="scene-001",
                title="Subscription Creep",
                narration="Free trials quietly become monthly fees, and small subscriptions pile up in the bank statement.",
                desired_template_tags=("documentary",),
                metadata={"claim_ids": ("claim-traffic",), "source_ids": ("src-traffic",)},
                beats=(SceneBeat(beat_id="beat-001", purpose="setup", description="Phone showing recurring subscription charges"),),
            ),
        ),
        research=ResearchDossier(
            topic="The Hidden Cost",
            sources=(
                ResearchSource(source_id="src-traffic", title="Traffic Source"),
                ResearchSource(source_id="src-subscriptions", title="Subscription Source"),
            ),
            claims=(
                ResearchClaim(
                    claim_id="claim-traffic",
                    text="Delivery vehicle traffic can increase congestion and air pollution in dense urban cores.",
                    source_ids=("src-traffic",),
                ),
                ResearchClaim(
                    claim_id="claim-subscriptions",
                    text="Free trials and auto-renew subscriptions can become recurring monthly charges that consumers overlook.",
                    source_ids=("src-subscriptions",),
                ),
            ),
            metadata={"status": "ready"},
        ),
    )

    result = PlanQualityStage().run(context, state)

    report = result.artifacts["plan_quality"]
    assert report["status"] == "blocked"
    assert any(
        finding["category"] == "source_grounding" and "claim-traffic" in finding["message"]
        for finding in report["findings"]
    )


def test_v2_source_grounding_repair_prevents_creator_blockage_for_repairable_claims(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    state = PipelineState(
        episode=EpisodePlan(episode_id="ep-001", title="The Hidden Cost", target_duration_sec=90.0),
        production_brief=ProductionBrief(title="The Hidden Cost", premise="A sourced explainer.", research_need="standard"),
        editorial=EditorialPlan(
            title="The Hidden Cost",
            premise="A sourced explainer.",
            beats=(
                EditorialBeat(
                    beat_id="editorial-001",
                    summary="Small subscription charges pile up quietly.",
                    purpose="body",
                    metadata={"visual_anchor": "Recurring charges on a bank statement", "claim_ids": ("claim-subscriptions",)},
                ),
            ),
        ),
        script=ScriptPlan(
            title="The Hidden Cost",
            segments=(
                ScriptSegment(
                    segment_id="seg-001",
                    scene_id="scene-001",
                    text="Free trials quietly become monthly fees, and small subscriptions pile up in the bank statement.",
                    estimated_duration_sec=20.0,
                    metadata={
                        "visual_anchor": "Phone showing recurring subscription charges",
                        "claim_ids": ("claim-traffic",),
                        "source_ids": ("src-traffic",),
                        "template_tags": ("documentary",),
                    },
                ),
            ),
            metadata={"source": "scene_writer_agent"},
        ),
        scenes=(
            ScenePlan(
                scene_id="scene-001",
                title="Subscription Creep",
                narration="Free trials quietly become monthly fees, and small subscriptions pile up in the bank statement.",
                desired_template_tags=("documentary",),
                metadata={"claim_ids": ("claim-traffic",), "source_ids": ("src-traffic")},
                beats=(SceneBeat(beat_id="beat-001", purpose="setup", description="Phone showing recurring subscription charges"),),
            ),
        ),
        research=ResearchDossier(
            topic="The Hidden Cost",
            sources=(
                ResearchSource(source_id="src-traffic", title="Traffic Source"),
                ResearchSource(source_id="src-subscriptions", title="Subscription Source"),
            ),
            claims=(
                ResearchClaim(
                    claim_id="claim-traffic",
                    text="Delivery vehicle traffic can increase congestion and air pollution in dense urban cores.",
                    source_ids=("src-traffic",),
                ),
                ResearchClaim(
                    claim_id="claim-subscriptions",
                    text="Free trials and auto-renew subscriptions can become recurring monthly charges that consumers overlook.",
                    source_ids=("src-subscriptions",),
                ),
            ),
            metadata={"status": "ready"},
        ),
    )

    result = PipelineOrchestrator([SourceGroundingRepairStage(), PlanQualityStage()]).run(context, state)

    segment = result.require_script().segments[0]
    assert segment.metadata["claim_ids"] == ("claim-subscriptions",)
    assert segment.metadata["source_ids"] == ("src-subscriptions",)
    assert result.scenes[0].metadata["claim_ids"] == ("claim-subscriptions",)
    assert result.artifacts["source_grounding_repair"]["repaired"] >= 1
    report = result.artifacts["plan_quality"]
    assert report["source_grounding_ready"] is True
    assert not any(finding["category"] == "source_grounding" for finding in report["findings"])


def test_v2_plan_quality_treats_repaired_weak_alignment_as_advisory(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    state = PipelineState(
        episode=EpisodePlan(episode_id="ep-001", title="The Silent Signal", target_duration_sec=60.0),
        production_brief=ProductionBrief(title="The Silent Signal", premise="A sourced explainer.", research_need="standard"),
        editorial=EditorialPlan(
            title="The Silent Signal",
            premise="A sourced explainer.",
            beats=(
                EditorialBeat(
                    beat_id="editorial-001",
                    summary="The viewer notices the automatic pull of a phone notification.",
                    purpose="hook",
                    metadata={
                        "visual_anchor": "Phone glowing on a nightstand.",
                        "claim_ids": ("claim-001",),
                        "source_ids": ("src-001",),
                        "source_alignment": {
                            "status": "repaired",
                            "score": 3,
                            "claim_ids": ("claim-001",),
                            "source_ids": ("src-001",),
                        },
                    },
                ),
                EditorialBeat(
                    beat_id="editorial-002",
                    summary="Removing the phone from the room can improve concentration.",
                    purpose="body",
                    metadata={
                        "visual_anchor": "Phone placed outside a work room.",
                        "claim_ids": ("claim-001",),
                        "source_ids": ("src-001",),
                    },
                ),
                EditorialBeat(
                    beat_id="editorial-003",
                    summary="The episode closes on awareness instead of panic.",
                    purpose="outro",
                    metadata={
                        "visual_anchor": "A quiet desk with no phone nearby.",
                    },
                ),
            ),
        ),
        script=ScriptPlan(
            title="The Silent Signal",
            segments=(
                ScriptSegment(
                    segment_id="seg-001",
                    scene_id="scene-001",
                    text="Research suggests notifications can act as cues that pull attention back to the phone.",
                    estimated_duration_sec=20.0,
                    metadata={
                        "visual_anchor": "Phone glowing on a nightstand.",
                        "claim_ids": ("claim-001",),
                        "source_ids": ("src-001",),
                        "template_tags": ("documentary",),
                        "source_alignment": {
                            "status": "repaired",
                            "score": 3,
                            "claim_ids": ("claim-001",),
                            "source_ids": ("src-001",),
                        },
                    },
                ),
                ScriptSegment(
                    segment_id="seg-002",
                    scene_id="scene-002",
                    text="Removing a phone from the immediate environment can improve cognitive performance.",
                    estimated_duration_sec=20.0,
                    metadata={
                        "visual_anchor": "Phone placed outside a work room.",
                        "claim_ids": ("claim-001",),
                        "source_ids": ("src-001",),
                        "template_tags": ("documentary",),
                    },
                ),
                ScriptSegment(
                    segment_id="seg-003",
                    scene_id="scene-003",
                    text="The practical lesson is not panic; it is noticing which signals deserve attention.",
                    estimated_duration_sec=20.0,
                    metadata={
                        "visual_anchor": "A quiet desk with no phone nearby.",
                        "template_tags": ("documentary",),
                    },
                ),
            ),
            metadata={"source": "scene_writer_agent"},
        ),
        scenes=(
            ScenePlan(
                scene_id="scene-001",
                title="Notification Cue",
                narration="Research suggests notifications can act as cues that pull attention back to the phone.",
                desired_template_tags=("documentary",),
                metadata={"claim_ids": ("claim-001",), "source_ids": ("src-001",)},
                beats=(SceneBeat(beat_id="beat-001", purpose="setup", description="Phone glowing on a nightstand."),),
            ),
            ScenePlan(
                scene_id="scene-002",
                title="Phone Out Of Room",
                narration="Removing a phone from the immediate environment can improve cognitive performance.",
                desired_template_tags=("documentary",),
                metadata={"claim_ids": ("claim-001",), "source_ids": ("src-001")},
                beats=(SceneBeat(beat_id="beat-002", purpose="evidence", description="Phone placed outside a work room."),),
            ),
            ScenePlan(
                scene_id="scene-003",
                title="Awareness",
                narration="The practical lesson is not panic; it is noticing which signals deserve attention.",
                desired_template_tags=("documentary",),
                metadata={},
                beats=(SceneBeat(beat_id="beat-003", purpose="payoff", description="A quiet desk with no phone nearby."),),
            ),
        ),
        research=ResearchDossier(
            topic="The Silent Signal",
            sources=(ResearchSource(source_id="src-001", title="Notification Research"),),
            claims=(
                ResearchClaim(
                    claim_id="claim-001",
                    text="Removing a phone from the immediate environment can improve cognitive performance.",
                    source_ids=("src-001",),
                ),
            ),
            metadata={"status": "ready"},
        ),
    )

    result = PipelineOrchestrator([EvidenceBinderStage(), PlanQualityStage()]).run(context, state)

    source_grounding = build_source_grounding_report(result)
    assert source_grounding["status"] == "ready"
    assert source_grounding["ready"] is True
    assert source_grounding["blocking_issue_count"] == 0
    assert source_grounding["advisory_issue_count"] >= 1
    report = result.artifacts["plan_quality"]
    assert report["status"] == "revise"
    assert report["source_grounding_ready"] is True
    assert any(
        finding["category"] == "source_grounding" and finding["severity"] == "warning"
        for finding in report["findings"]
    )
    assert not any(
        finding["category"] == "source_grounding" and finding["severity"] == "error"
        for finding in report["findings"]
    )


def test_v2_evidence_binder_is_advisory_when_research_is_disabled(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    state = PipelineState(
        episode=EpisodePlan(episode_id="ep-001", title="Original Opinion", target_duration_sec=90.0),
        production_brief=ProductionBrief(title="Original Opinion", premise="A source-free opinion.", research_need="none"),
        script=ScriptPlan(
            title="Original Opinion",
            segments=(
                ScriptSegment(
                    segment_id="seg-001",
                    scene_id="scene-001",
                    text="A small study of everyday habits can reveal how attention quietly slips away.",
                    estimated_duration_sec=8.0,
                    metadata={"visual_anchor": "Person checking a phone at night"},
                ),
            ),
            metadata={"source": "scene_writer_agent"},
        ),
        scenes=(
            ScenePlan(
                scene_id="scene-001",
                title="Attention Slip",
                narration="A small study of everyday habits can reveal how attention quietly slips away.",
                beats=(SceneBeat(beat_id="beat-001", purpose="setup", description="Person checking a phone at night"),),
            ),
        ),
    )

    result = PipelineOrchestrator([EvidenceBinderStage(), PlanQualityStage()]).run(context, state)

    binder = result.artifacts["evidence_binder"]
    assert binder["required"] is False
    assert binder["status"] == "advisory"
    assert binder["ready"] is True
    assert binder["unbound_factual_count"] == 1
    plan_quality = result.artifacts["plan_quality"]
    assert not any(finding["severity"] == "error" and finding["category"] == "evidence_binder" for finding in plan_quality["findings"])
    assert context.cache.plan_artifact("evidence-binder").exists()


def test_v2_evidence_binder_blocks_researched_script_without_bindings(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    state = PipelineState(
        episode=EpisodePlan(episode_id="ep-001", title="The Hidden Cost", target_duration_sec=90.0),
        production_brief=ProductionBrief(title="The Hidden Cost", premise="A sourced explainer.", research_need="standard"),
        research=ResearchDossier(
            topic="The Hidden Cost",
            sources=(ResearchSource(source_id="src-001", title="Subscription Report"),),
            claims=(
                ResearchClaim(
                    claim_id="claim-001",
                    text="Auto-renew subscriptions can become recurring charges consumers overlook.",
                    source_ids=("src-001",),
                ),
            ),
            metadata={"status": "ready"},
        ),
        script=ScriptPlan(
            title="The Hidden Cost",
            segments=(
                ScriptSegment(
                    segment_id="seg-001",
                    scene_id="scene-001",
                    text="A subscription trial can quietly become a monthly fee.",
                    estimated_duration_sec=8.0,
                    metadata={"visual_anchor": "Phone showing subscription charge"},
                ),
            ),
            metadata={"source": "scene_writer_agent"},
        ),
        scenes=(
            ScenePlan(
                scene_id="scene-001",
                title="Subscription Creep",
                narration="A subscription trial can quietly become a monthly fee.",
                beats=(SceneBeat(beat_id="beat-001", purpose="setup", description="Phone showing subscription charge"),),
            ),
        ),
    )

    result = PipelineOrchestrator([EvidenceBinderStage(), PlanQualityStage()]).run(context, state)

    binder = result.artifacts["evidence_binder"]
    assert binder["required"] is True
    assert binder["status"] == "blocked"
    assert binder["bound_segment_count"] == 0
    assert any(issue["code"] == "no_script_evidence_bindings" for issue in binder["issues"])
    assert any(
        finding["category"] == "evidence_binder" and finding["severity"] == "error"
        for finding in result.artifacts["plan_quality"]["findings"]
    )


def test_v2_evidence_binder_maps_researched_script_to_claims_and_sources(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    state = PipelineState(
        episode=EpisodePlan(episode_id="ep-001", title="The Hidden Cost", target_duration_sec=90.0),
        production_brief=ProductionBrief(title="The Hidden Cost", premise="A sourced explainer.", research_need="standard"),
        research=ResearchDossier(
            topic="The Hidden Cost",
            sources=(ResearchSource(source_id="src-001", title="Subscription Report"),),
            claims=(
                ResearchClaim(
                    claim_id="claim-001",
                    text="Auto-renew subscriptions can become recurring charges consumers overlook.",
                    source_ids=("src-001",),
                ),
            ),
            metadata={"status": "ready"},
        ),
        script=ScriptPlan(
            title="The Hidden Cost",
            segments=(
                ScriptSegment(
                    segment_id="seg-001",
                    scene_id="scene-001",
                    text="A subscription trial can quietly become a monthly fee.",
                    estimated_duration_sec=8.0,
                    metadata={
                        "visual_anchor": "Phone showing subscription charge",
                        "claim_ids": ("claim-001",),
                    },
                ),
            ),
            metadata={"source": "scene_writer_agent"},
        ),
        scenes=(
            ScenePlan(
                scene_id="scene-001",
                title="Subscription Creep",
                narration="A subscription trial can quietly become a monthly fee.",
                beats=(SceneBeat(beat_id="beat-001", purpose="setup", description="Phone showing subscription charge"),),
            ),
        ),
    )

    result = PipelineOrchestrator([EvidenceBinderStage(), PlanQualityStage()]).run(context, state)

    binder = result.artifacts["evidence_binder"]
    assert binder["status"] == "ready"
    assert binder["bound_segment_count"] == 1
    assert binder["bindings"][0]["claim_ids"] == ("claim-001",)
    assert binder["bindings"][0]["source_ids"] == ("src-001",)
    assert result.artifacts["plan_quality"]["evidence_binder_ready"] is True


def test_v2_plan_quality_stage_blocks_thin_unsourced_plans(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    state = PipelineState(
        episode=EpisodePlan(episode_id="ep-001", title="The Vanishing Village", target_duration_sec=480.0),
        production_brief=ProductionBrief(
            title="The Vanishing Village",
            premise="A researched documentary mystery.",
            research_need="deep",
        ),
        research=ResearchDossier(topic="The Vanishing Village", metadata={"status": "required_not_collected"}),
        editorial=EditorialPlan(
            title="The Vanishing Village",
            premise="A researched documentary mystery.",
            beats=(
                EditorialBeat(
                    beat_id="editorial-001",
                    summary="A single generic intro beat.",
                    purpose="intro",
                    metadata={"visual_anchor": "Misty village map"},
                ),
            ),
        ),
        script=ScriptPlan(
            title="The Vanishing Village",
            segments=(
                ScriptSegment(
                    segment_id="scene-001",
                    scene_id="intro",
                    text="A short documentary opening.",
                    estimated_duration_sec=30.0,
                    metadata={"visual_anchor": "Misty village map", "template_tags": ("intro",)},
                ),
            ),
            metadata={"source": "scene_writer_agent"},
        ),
        scenes=(
            ScenePlan(
                scene_id="intro",
                title="Intro",
                narration="A short documentary opening.",
                estimated_duration_sec=30.0,
                desired_template_tags=("intro",),
                beats=(SceneBeat(beat_id="beat-001", purpose="establish", description="Misty village map"),),
            ),
        ),
    )

    result = PlanQualityStage().run(context, state)

    report = result.artifacts["plan_quality"]
    assert report["status"] == "blocked"
    assert report["editorial_beats"] == 1
    assert any(finding["category"] == "research" for finding in report["findings"])
    assert any(finding["category"] == "editorial" for finding in report["findings"])
    assert context.cache.plan_artifact("plan-quality").exists()


def test_v2_plan_quality_stage_approves_substantial_source_free_story_plans(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    beats = tuple(
        EditorialBeat(
            beat_id=f"editorial-{index:03d}",
            summary=f"Beat {index} develops the mystery with a clear turn.",
            purpose="intro" if index == 1 else "outro" if index == 6 else "body",
            metadata={"visual_anchor": f"Visual anchor {index}", "viewer_question": f"Question {index}"},
        )
        for index in range(1, 7)
    )
    segments = tuple(
        ScriptSegment(
            segment_id=f"scene-{index:03d}",
            scene_id=f"scene-{index:03d}",
            text=f"Narration segment {index}.",
            estimated_duration_sec=80.0,
            metadata={"visual_anchor": f"Visual anchor {index}", "template_tags": ("documentary",)},
        )
        for index in range(1, 7)
    )
    scenes = tuple(
        ScenePlan(
            scene_id=f"scene-{index:03d}",
            title=f"Scene {index}",
            narration=f"Narration segment {index}.",
            estimated_duration_sec=80.0,
            desired_template_tags=("documentary",),
            beats=(
                SceneBeat(beat_id=f"beat-{index:03d}-001", purpose="setup", description=f"Visual anchor {index} A"),
                SceneBeat(beat_id=f"beat-{index:03d}-002", purpose="turn", description=f"Visual anchor {index} B"),
            ),
        )
        for index in range(1, 7)
    )
    state = PipelineState(
        episode=EpisodePlan(episode_id="ep-001", title="Original Mystery", target_duration_sec=480.0),
        production_brief=ProductionBrief(title="Original Mystery", premise="A fictional mystery.", research_need="none"),
        editorial=EditorialPlan(title="Original Mystery", premise="A fictional mystery.", beats=beats),
        script=ScriptPlan(title="Original Mystery", segments=segments, metadata={"source": "scene_writer_agent"}),
        scenes=scenes,
    )

    result = PlanQualityStage().run(context, state)

    report = result.artifacts["plan_quality"]
    assert report["status"] == "approved"
    assert report["duration_ratio"] == 1.0
    assert report["findings"] == []


def test_v2_script_stage_rejects_unsourced_researched_scene_writer_output(tmp_path: Path) -> None:
    class _UnsourcedSceneWriterAgent:
        name = "unsourced_scene_writer"
        role = "scene_writer"

        def run(self, inputs: AgentInput) -> AgentResult:
            return AgentResult(
                intent={
                    "title": "Unsourced Scene Writer Script",
                    "segments": [
                        {
                            "text": "The brook dries up, and Elijah has to move.",
                            "visual_anchor": "Elijah beside a cracked dry brook",
                        }
                    ],
                },
                confidence=0.32,
            )

    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    agents = AgentRegistry(agents={"scene_writer": _UnsourcedSceneWriterAgent()})
    state = PipelineState(
        episode=EpisodePlan(episode_id="ep-001", title="The Dry Brook"),
        editorial=EditorialPlan(title="The Dry Brook", premise="Fallback narration."),
        research=ResearchDossier(
            topic="The Dry Brook",
            sources=(ResearchSource(source_id="src-001", title="1 Kings 17"),),
            claims=(ResearchClaim(claim_id="claim-001", text="The brook dried up.", source_ids=("src-001",)),),
        ),
    )

    result = PipelineOrchestrator([ScriptStage(agents=agents)]).run(context, state)

    assert result.require_script().metadata["source"] == "editorial"
    diagnostic = result.require_script().metadata["agent_diagnostics"][0]
    assert diagnostic["role"] == "scene_writer"
    assert "source_notes" in diagnostic["reason"]


def test_v2_script_stage_rejects_invalid_scene_writer_agent_output(tmp_path: Path) -> None:
    class _InvalidSceneWriterAgent:
        name = "invalid_scene_writer"
        role = "scene_writer"

        def run(self, inputs: AgentInput) -> AgentResult:
            return AgentResult(intent={}, confidence=0.1)

    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    agents = AgentRegistry(agents={"scene_writer": _InvalidSceneWriterAgent()})
    state = PipelineState(
        episode=EpisodePlan(episode_id="ep-001", title="The Dry Brook"),
        editorial=EditorialPlan(title="The Dry Brook", premise="Fallback narration."),
    )

    result = PipelineOrchestrator([ScriptStage(agents=agents)]).run(context, state)

    assert result.require_script().metadata["source"] == "editorial"
    assert result.require_script().segments[0].text == "Fallback narration."


def test_v2_script_stage_rejects_evidence_ids_inside_spoken_text(tmp_path: Path) -> None:
    class _LeakyEvidenceSceneWriterAgent:
        name = "leaky_evidence_scene_writer"
        role = "scene_writer"

        def run(self, inputs: AgentInput) -> AgentResult:
            return AgentResult(
                intent={
                    "title": "Leaky Evidence Script",
                    "segments": [
                        {
                            "text": "The brook dried up, forcing Elijah to move. [claim-001]",
                            "visual_anchor": "Elijah beside a cracked dry brook",
                            "claim_ids": ["claim-001"],
                            "source_ids": ["src-001"],
                        }
                    ],
                },
                confidence=0.8,
            )

    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    agents = AgentRegistry(agents={"scene_writer": _LeakyEvidenceSceneWriterAgent()})
    state = PipelineState(
        episode=EpisodePlan(episode_id="ep-001", title="The Dry Brook"),
        editorial=EditorialPlan(title="The Dry Brook", premise="Fallback narration."),
        research=ResearchDossier(
            topic="The Dry Brook",
            sources=(ResearchSource(source_id="src-001", title="1 Kings 17"),),
            claims=(ResearchClaim(claim_id="claim-001", text="The brook dried up.", source_ids=("src-001",)),),
        ),
    )

    result = PipelineOrchestrator([ScriptStage(agents=agents)]).run(context, state)

    script = result.require_script()
    assert script.metadata["source"] == "editorial"
    diagnostic = script.metadata["agent_diagnostics"][0]
    assert diagnostic["role"] == "scene_writer"
    assert "must not include claim/source IDs" in diagnostic["reason"]


def test_v2_scene_writer_prompt_contract_keeps_script_role_focused() -> None:
    from obify.agents.providers.base import prompt_for_input

    prompt = prompt_for_input(
        AgentInput(
            role="scene_writer",
            task="Write the script.",
            context={"title": "The Hidden Cost"},
        )
    )
    contract = json.loads(prompt)["response_contract"]["role_contract"]

    assert "spoken script" in contract["quality_bar"]
    assert "production metadata" in contract["quality_bar"]
    assert "music_note" not in contract["segment_optional_fields"]
    assert "sfx_note" not in contract["segment_optional_fields"]
    assert "timing_risk" not in contract["segment_optional_fields"]
    assert "template_tags" not in contract["segment_optional_fields"]


def test_v2_visual_director_prompt_contract_includes_clip_rhythm_context() -> None:
    from obify.agents.providers.base import prompt_for_input

    prompt = prompt_for_input(
        AgentInput(
            role="visual_director",
            task="Direct clip visuals.",
            context={
                "clips": (
                    {
                        "clip_id": "clip-001",
                        "visual_beat_role": "evidence",
                        "visual_beat_reason": "narration introduces proof",
                    },
                )
            },
        )
    )
    contract = json.loads(prompt)["response_contract"]["role_contract"]

    assert "visual_beat_role" in contract["clip_rhythm_rule"]
    assert "visually distinct" in contract["clip_rhythm_rule"]
    assert "clip_directions" in contract["batch_rule"]


def test_v2_script_quality_stage_flags_generic_opening_before_scene_planning(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    state = PipelineState(
        episode=EpisodePlan(episode_id="ep-001", title="The Hidden Cost", target_duration_sec=60.0),
        retention=RetentionPlan(
            core_question="What does convenience quietly cost you?",
            opening_hook="A single tap starts a cost chain the viewer never sees.",
            viewer_implication="The viewer may be paying without noticing.",
            reveal_ladder=("tap", "fee", "payoff"),
            closing_payoff="Convenience is never free; it moves the cost out of sight.",
        ),
        script=ScriptPlan(
            title="The Hidden Cost",
            segments=(
                ScriptSegment(
                    segment_id="seg-001",
                    scene_id="scene-001",
                    text="In this video, we explore the hidden cost of convenience.",
                    estimated_duration_sec=8.0,
                    metadata={"visual_anchor": "Phone app checkout"},
                ),
                ScriptSegment(
                    segment_id="seg-002",
                    scene_id="scene-002",
                    text="Small charges begin to pile up behind a smooth checkout screen.",
                    estimated_duration_sec=8.0,
                    metadata={"visual_anchor": "Bank statement with small fees"},
                ),
            ),
            metadata={"source": "scene_writer_agent"},
        ),
    )

    result = ScriptQualityStage().run(context, state)

    report = result.artifacts["script_quality"]
    assert report["status"] == "revise"
    assert any(item["code"] == "generic_opening" for item in report["findings"])
    assert any(item["code"] == "retention_hook_mismatch" for item in report["findings"])
    assert result.require_script().metadata["script_quality_status"] == "revise"
    assert context.cache.plan_artifact("script-quality").exists()


def test_v2_script_quality_stage_accepts_improving_scene_writer_rewrite(tmp_path: Path) -> None:
    class _RewriteSceneWriterAgent:
        name = "rewrite_scene_writer"
        role = "scene_writer"

        def run(self, inputs: AgentInput) -> AgentResult:
            return AgentResult(
                intent={
                    "title": "The Hidden Cost",
                    "segments": [
                        {
                            "segment_id": "seg-001",
                            "scene_id": "scene-001",
                            "text": "A single tap starts a cost chain you never see until the bill arrives.",
                            "visual_anchor": "Finger tapping buy-now on a dark phone screen",
                            "estimated_duration_sec": 12.0,
                        },
                        {
                            "segment_id": "seg-002",
                            "scene_id": "scene-002",
                            "text": "The service feels instant, but each shortcut moves labor, fees, and attention somewhere else.",
                            "visual_anchor": "Delivery route lines over a city map",
                            "estimated_duration_sec": 14.0,
                        },
                        {
                            "segment_id": "seg-003",
                            "scene_id": "scene-003",
                            "text": "Convenience is not free; it hides the cost until the habit feels normal.",
                            "visual_anchor": "Monthly statement with repeated convenience charges",
                            "estimated_duration_sec": 12.0,
                        },
                    ],
                },
                confidence=0.86,
            )

    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    state = PipelineState(
        episode=EpisodePlan(episode_id="ep-001", title="The Hidden Cost", target_duration_sec=40.0),
        retention=RetentionPlan(
            core_question="What does convenience quietly cost you?",
            opening_hook="A single tap starts a cost chain you never see.",
            viewer_implication="The viewer may be paying without noticing.",
            reveal_ladder=("tap", "fee", "habit"),
            closing_payoff="Convenience is not free; it hides the cost until the habit feels normal.",
        ),
        script=ScriptPlan(
            title="The Hidden Cost",
            segments=(
                ScriptSegment(
                    segment_id="seg-001",
                    scene_id="scene-001",
                    text="In this video, we explore the hidden cost of convenience.",
                    estimated_duration_sec=8.0,
                    metadata={"visual_anchor": "Phone app checkout"},
                ),
                ScriptSegment(
                    segment_id="seg-002",
                    scene_id="scene-002",
                    text="Small charges pile up.",
                    estimated_duration_sec=4.0,
                    metadata={"visual_anchor": "Bank statement"},
                ),
            ),
            metadata={"source": "scene_writer_agent"},
        ),
    )
    agents = AgentRegistry(agents={"scene_writer": _RewriteSceneWriterAgent()})

    result = ScriptQualityStage(agents=agents).run(context, state)

    script = result.require_script()
    report = result.artifacts["script_quality"]
    assert report["status"] == "approved"
    assert report["rewrite"]["accepted"] is True
    assert script.segments[0].text.startswith("A single tap starts")
    assert script.metadata["script_quality_status"] == "approved"


def test_v2_script_and_editorial_stages_create_typed_plans(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={
            "title": "Elijah And The Dry Brook",
            "prompt": "Elijah is sent to a dry brook.\nThe brook runs out and a new command arrives.",
            "tone": "cinematic documentary",
            "production_mode": "ffmpeg",
        },
    )

    result = PipelineOrchestrator([EditorialStage(), ScriptStage(), SceneStage()]).run(context)

    assert result.require_editorial().title == "Elijah And The Dry Brook"
    assert result.require_script().segments[0].metadata["editorial_beat_id"] == "editorial-001"
    assert result.require_episode().title == "Elijah And The Dry Brook"
    assert result.require_episode().production_mode == "ffmpeg"
    assert len(result.require_script().segments) == 2
    assert len(result.scenes) == 2
    assert result.scenes[0].role == "intro"
    assert result.scenes[0].beats[0].script_segment_id == "seg-001"
    assert result.scenes[1].role == "outro"


def test_v2_voiceover_stage_creates_timing_spine_and_artifact(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={
            "title": "Elijah And The Dry Brook",
            "prompt": "Elijah is sent to a dry brook.\nThe brook runs out and a new command arrives.",
        },
    )

    result = PipelineOrchestrator([EditorialStage(), ScriptStage(), SceneStage(), VoiceoverStage()]).run(context)
    voiceover = result.require_timing().voiceover
    artifact = result.artifact_registry.get("voiceover-main")

    assert voiceover is not None
    assert voiceover.provider == "fake"
    assert voiceover.path == "cache/assets/voiceover/voiceover.fake.txt"
    assert result.require_timing().duration_sec == voiceover.duration_sec
    assert artifact is not None
    assert artifact.path.exists()
    assert artifact.kind == "voiceover"
    assert "The brook runs out" in artifact.path.read_text(encoding="utf-8")


def test_v2_voiceover_direction_stage_prepares_elevenlabs_ready_chunks(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={
            "title": "The Vanishing Village",
            "prompt": "In 1945, the village vanished.\nBut $1,200 remained in the town fund.",
            "voiceover": {
                "chunking": {"max_duration_sec": 8, "target_duration_sec": 6},
            },
        },
    )

    result = PipelineOrchestrator(
        [EditorialStage(), ScriptStage(), SceneStage(), VoiceoverDirectionStage()]
    ).run(context)

    assert result.voiceover_chunks is not None
    assert result.voiceover_chunks.mode == "chunked"
    assert result.voiceover_chunks.metadata["elevenlabs_best_practice"]["normalize_text_for_speech"] is True
    assert len(result.voiceover_chunks.chunks) >= 1
    assert result.script is not None
    tts_text = result.script.segments[0].metadata["tts_text"]
    joined_chunks = "\n\n".join(chunk.tts_text for chunk in result.voiceover_chunks.chunks)
    assert "nineteen forty-five" in joined_chunks
    assert "one thousand two hundred dollars" in joined_chunks
    assert not tts_text.startswith("[")


def test_v2_voiceover_direction_stage_can_use_voice_director_agent(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={
            "title": "The Vanishing Village",
            "prompt": "In 1945, the village vanished. But the records said nothing.",
            "voiceover": {
                "chunking": {"max_duration_sec": 30, "target_duration_sec": 20},
            },
        },
    )
    agents = AgentRegistry(agents={}).with_agent(_FakeVoiceDirectorAgent())

    result = PipelineOrchestrator(
        [EditorialStage(), ScriptStage(), SceneStage(), VoiceoverDirectionStage(agents=agents)]
    ).run(context)

    assert result.voiceover_chunks is not None
    chunk = result.voiceover_chunks.chunks[0]
    assert chunk.tts_text.startswith("[curious]")
    assert "[exhales]" in chunk.tts_text
    assert chunk.metadata["voice_director"]["source"] == "voice_director_agent"
    assert chunk.metadata["voice_director"]["tags_used"] == ("[curious]", "[exhales]")
    assert result.voiceover_chunks.metadata["voice_director_used"] is True
    assert result.script is not None
    assert result.script.metadata["voiceover_direction"]["source"] == "voice_director_agent"


def test_v2_voiceover_direction_stage_blocks_voice_director_fallback_when_policy_requires_it(tmp_path: Path) -> None:
    class _SlowVoiceDirectorAgent:
        name = "slow_voice_director"
        role = "voice_director"

        def run(self, inputs: AgentInput) -> AgentResult:
            time.sleep(0.2)
            return AgentResult(intent={"chunks": []}, confidence=0.1)

    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={
            "title": "The Vanishing Village",
            "prompt": "In 1945, the village vanished. But the records said nothing.",
            "agents": {"fallback_policy": "block", "timeouts": {"voice_director_sec": 0.01}},
            "voiceover": {
                "chunking": {"max_duration_sec": 30, "target_duration_sec": 20},
            },
        },
    )
    agents = AgentRegistry(agents={}).with_agent(_SlowVoiceDirectorAgent())

    with pytest.raises(Exception, match="Voice Director failed"):
        PipelineOrchestrator(
            [EditorialStage(), ScriptStage(), SceneStage(), VoiceoverDirectionStage(agents=agents)]
        ).run(context)


def test_v2_voiceover_stage_uses_tts_text_when_direction_exists(tmp_path: Path) -> None:
    script = ScriptPlan(
        title="Directed Voiceover",
        segments=(
            ScriptSegment(
                segment_id="seg-001",
                scene_id="scene-001",
                text="In 1945, the village vanished.",
                metadata={"tts_text": "[measured] In nineteen forty-five... the village vanished."},
            ),
        ),
    )
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    state = PipelineState(script=script)

    result = VoiceoverStage().run(context, state)

    assert result.timing is not None
    assert result.timing.voiceover is not None
    transcript = context.project.resolve(result.timing.voiceover.path).read_text(encoding="utf-8")
    assert "[measured] In nineteen forty-five" in transcript
    assert "In 1945" not in transcript


def test_v2_voiceover_stage_executes_chunk_plan_and_stitches_master(tmp_path: Path) -> None:
    script = ScriptPlan(
        title="Chunked Voiceover",
        segments=(
            ScriptSegment(
                segment_id="seg-001",
                scene_id="scene-001",
                text="First scene.",
                metadata={"tts_text": "[curious] First scene."},
            ),
            ScriptSegment(
                segment_id="seg-002",
                scene_id="scene-002",
                text="Second scene.",
                metadata={"tts_text": "[thoughtful] Second scene."},
            ),
        ),
    )
    chunks = VoiceoverChunkPlan(
        chunks=(
            VoiceoverChunk(
                chunk_id="vo-001",
                script_segment_ids=("seg-001",),
                scene_ids=("scene-001",),
                spoken_text="First scene.",
                tts_text="[curious] First scene.",
                pause_after_sec=0.5,
            ),
            VoiceoverChunk(
                chunk_id="vo-002",
                script_segment_ids=("seg-002",),
                scene_ids=("scene-002",),
                spoken_text="Second scene.",
                tts_text="[thoughtful] Second scene.",
                pause_after_sec=0.5,
            ),
        )
    )
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    state = PipelineState(script=script, voiceover_chunks=chunks)

    result = VoiceoverStage().run(context, state)

    voiceover = result.require_timing().voiceover
    assert voiceover is not None
    assert voiceover.path == "cache/assets/voiceover/voiceover.fake.txt"
    assert voiceover.metadata["chunked"] is True
    assert voiceover.metadata["chunk_count"] == 2
    assert voiceover.metadata["chunks"][0]["path"] == "cache/assets/voiceover/chunks/vo-001.fake.txt"
    assert (context.project.root / "cache" / "assets" / "voiceover" / "chunks" / "vo-001.fake.txt").exists()
    transcript = context.project.resolve(voiceover.path).read_text(encoding="utf-8")
    assert "[curious] First scene." in transcript
    assert "[pause 0.50s]" in transcript
    assert "[thoughtful] Second scene." in transcript


def test_v2_voiceover_stage_uses_voice_directed_chunk_text(tmp_path: Path) -> None:
    script = ScriptPlan(
        title="Directed Chunk Voiceover",
        segments=(
            ScriptSegment(
                segment_id="seg-001",
                scene_id="scene-001",
                text="In 1945, the village vanished.",
                metadata={"tts_text": "In nineteen forty-five, the village vanished."},
            ),
        ),
    )
    chunks = VoiceoverChunkPlan(
        chunks=(
            VoiceoverChunk(
                chunk_id="vo-001",
                script_segment_ids=("seg-001",),
                scene_ids=("scene-001",),
                spoken_text="In nineteen forty-five, the village vanished.",
                tts_text="[curious] In nineteen forty-five, the village vanished...",
            ),
        )
    )
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")

    result = VoiceoverStage().run(context, PipelineState(script=script, voiceover_chunks=chunks))

    voiceover = result.require_timing().voiceover
    assert voiceover is not None
    transcript = context.project.resolve(voiceover.path).read_text(encoding="utf-8")
    assert "[curious] In nineteen forty-five" in transcript
    assert "In nineteen forty-five, the village vanished.\n" not in transcript


def test_v2_voiceover_stage_reuses_unchanged_chunks_and_regenerates_changed_chunk(tmp_path: Path) -> None:
    class _CountingChunkProvider:
        name = "counting"
        voice_id = "voice-123"

        def __init__(self) -> None:
            self.calls: list[str] = []

        def output_suffix(self) -> str:
            return ".fake.txt"

        def synthesize(self, script: ScriptPlan, output_path: Path) -> VoiceoverPlan:
            text = " ".join(segment.metadata.get("tts_text", segment.text) for segment in script.segments)
            self.calls.append(text)
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_text(text + "\n", encoding="utf-8")
            return VoiceoverPlan(
                asset_id="voiceover-main",
                path=output_path.as_posix(),
                duration_sec=3.0,
                provider=self.name,
                voice_id=self.voice_id,
                metadata={"placeholder": True},
            )

    def _state(second_text: str) -> PipelineState:
        script = ScriptPlan(
            title="Chunk Reuse",
            segments=(
                ScriptSegment(
                    segment_id="seg-001",
                    scene_id="scene-001",
                    text="First scene.",
                    metadata={"tts_text": "First scene."},
                ),
                ScriptSegment(
                    segment_id="seg-002",
                    scene_id="scene-002",
                    text=second_text,
                    metadata={"tts_text": second_text},
                ),
            ),
        )
        chunks = VoiceoverChunkPlan(
            chunks=(
                VoiceoverChunk(
                    chunk_id="vo-001",
                    script_segment_ids=("seg-001",),
                    scene_ids=("scene-001",),
                    spoken_text="First scene.",
                    tts_text="First scene.",
                    pause_after_sec=0.5,
                ),
                VoiceoverChunk(
                    chunk_id="vo-002",
                    script_segment_ids=("seg-002",),
                    scene_ids=("scene-002",),
                    spoken_text=second_text,
                    tts_text=second_text,
                    pause_after_sec=0.0,
                ),
            )
        )
        return PipelineState(script=script, voiceover_chunks=chunks)

    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    provider = _CountingChunkProvider()

    first = VoiceoverStage(provider=provider).run(context, _state("Second scene."))
    second = VoiceoverStage(provider=provider).run(context, _state("Second scene changed."))

    assert provider.calls == ["First scene.", "Second scene.", "Second scene changed."]
    assert first.require_timing().voiceover.metadata["chunk_cache"] == {"reused": 0, "generated": 2}
    assert second.require_timing().voiceover.metadata["chunk_cache"] == {"reused": 1, "generated": 1}
    assert second.require_timing().voiceover.metadata["chunks"][0]["cached"] is True
    assert second.require_timing().voiceover.metadata["chunks"][1]["cached"] is False
    assert (context.project.root / "cache" / "assets" / "voiceover" / "chunks" / "vo-001.fake.txt.obify.json").exists()
    assert (context.project.root / "cache" / "assets" / "voiceover" / "voiceover.fake.txt.chunks.json").exists()
    transcript = context.project.resolve(second.require_timing().voiceover.path).read_text(encoding="utf-8")
    assert "First scene." in transcript
    assert "Second scene changed." in transcript


def test_v2_voiceover_stage_offsets_chunk_alignments_to_global_timeline(tmp_path: Path) -> None:
    class _ChunkAlignedProvider:
        name = "chunk_aligned"
        voice_id = "voice-123"

        def output_suffix(self) -> str:
            return ".fake.txt"

        def synthesize(self, script: ScriptPlan, output_path: Path) -> VoiceoverPlan:
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_text(" ".join(segment.text for segment in script.segments), encoding="utf-8")
            first_word = script.segments[0].text.split()[0]
            return VoiceoverPlan(
                asset_id="voiceover-main",
                path=output_path.as_posix(),
                duration_sec=2.0,
                provider=self.name,
                voice_id=self.voice_id,
                metadata={
                    "forced_alignment": {
                        "words": [
                            {"text": first_word, "start": 0.0, "end": 0.5},
                            {"text": "scene.", "start": 0.6, "end": 1.6},
                        ]
                    },
                    "alignment_source": "elevenlabs_forced_alignment",
                },
            )

    script = ScriptPlan(
        title="Chunked Alignment",
        segments=(
            ScriptSegment(segment_id="seg-001", scene_id="scene-001", text="First scene."),
            ScriptSegment(segment_id="seg-002", scene_id="scene-002", text="Second scene."),
        ),
    )
    chunks = VoiceoverChunkPlan(
        chunks=(
            VoiceoverChunk(
                chunk_id="vo-001",
                script_segment_ids=("seg-001",),
                scene_ids=("scene-001",),
                spoken_text="First scene.",
                tts_text="First scene.",
                pause_after_sec=0.5,
            ),
            VoiceoverChunk(
                chunk_id="vo-002",
                script_segment_ids=("seg-002",),
                scene_ids=("scene-002",),
                spoken_text="Second scene.",
                tts_text="Second scene.",
                pause_after_sec=0.0,
            ),
        )
    )
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    state = PipelineState(
        episode=EpisodePlan(episode_id="ep-001", title="Chunked Alignment"),
        script=script,
        voiceover_chunks=chunks,
    )

    result = VoiceoverStage(provider=_ChunkAlignedProvider()).run(context, state)

    assert result.voiceover_alignment is not None
    assert result.voiceover_alignment.source == "chunked_voiceover_alignment"
    assert result.voiceover_alignment.segments[0].start_sec == 0.0
    assert result.voiceover_alignment.segments[0].end_sec == 1.6
    assert result.voiceover_alignment.segments[1].start_sec == 2.5
    assert result.voiceover_alignment.segments[1].end_sec == 4.1
    assert result.require_timing().voiceover.metadata["chunks"][1]["offset_sec"] == 2.5
    assert (context.project.root / "cache" / "assets" / "voiceover" / "voiceover.fake.txt.alignment.json").exists()


def test_v2_voiceover_stage_creates_alignment_from_provider_words(tmp_path: Path) -> None:
    class _AlignedVoiceoverProvider:
        name = "aligned"
        voice_id = "voice-123"

        def output_suffix(self) -> str:
            return ".mp3"

        def synthesize(self, script: ScriptPlan, output_path: Path) -> VoiceoverPlan:
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_bytes(b"fake-mp3")
            return VoiceoverPlan(
                asset_id="voiceover-main",
                path=output_path.as_posix(),
                duration_sec=3.0,
                provider=self.name,
                voice_id=self.voice_id,
                metadata={
                    "forced_alignment": {
                        "words": [
                            {"text": "First", "start": 0.1, "end": 0.4},
                            {"text": "scene.", "start": 0.45, "end": 1.1},
                            {"text": "Second", "start": 1.35, "end": 1.75},
                            {"text": "scene.", "start": 1.8, "end": 2.7},
                        ]
                    },
                    "alignment_source": "elevenlabs_forced_alignment",
                },
            )

    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    script = ScriptPlan(
        title="Aligned",
        segments=(
            ScriptSegment(segment_id="seg-001", scene_id="scene-001", text="First scene."),
            ScriptSegment(segment_id="seg-002", scene_id="scene-002", text="Second scene."),
        ),
    )
    state = PipelineState(episode=EpisodePlan(episode_id="ep-001", title="Aligned"), script=script)

    result = PipelineOrchestrator([VoiceoverStage(provider=_AlignedVoiceoverProvider()), TimingStage()]).run(context, state)

    assert result.voiceover_alignment is not None
    assert result.voiceover_alignment.source == "elevenlabs_forced_alignment"
    assert result.voiceover_alignment.segments[0].start_sec == 0.1
    assert result.voiceover_alignment.segments[1].end_sec == 2.7
    assert result.require_timing().metadata["allocation"] == "voiceover_alignment"
    assert result.require_timing().cues[0].start_sec == 0.1
    assert result.require_timing().cues[1].start_sec == 1.35


def test_v2_timing_stage_blocks_inconsistent_voiceover_alignment() -> None:
    script = ScriptPlan(
        title="Aligned",
        segments=(ScriptSegment(segment_id="seg-001", scene_id="scene-001", text="One scene."),),
    )
    voiceover = VoiceoverPlan(asset_id="voiceover-main", path="voiceover.mp3", duration_sec=2.0)
    alignment = VoiceoverAlignment(
        voiceover_asset_id="voiceover-main",
        duration_sec=2.0,
        source="elevenlabs_forced_alignment",
        segments=(
            VoiceoverAlignmentSegment(
                segment_id="alignment-001",
                scene_id="scene-001",
                script_segment_id="seg-001",
                start_sec=0.0,
                end_sec=3.0,
                text="One scene.",
            ),
        ),
    )
    state = PipelineState(
        script=script,
        timing=TimingPlan(duration_sec=2.0, voiceover=voiceover),
        voiceover_alignment=alignment,
    )

    with pytest.raises(TimingAlignmentError, match="ends after voiceover duration"):
        TimingStage().run(PipelineContext(project_root=Path("."), episode_id="ep-001"), state)


def test_v2_timing_stage_reconciles_voiceover_to_scene_cues(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={
            "title": "Elijah And The Dry Brook",
            "prompt": "Elijah is sent to a dry brook.\nThe brook runs out and a new command arrives.",
        },
    )

    result = PipelineOrchestrator([EditorialStage(), ScriptStage(), SceneStage(), VoiceoverStage(), TimingStage()]).run(context)
    timing = result.require_timing()

    assert len(timing.cues) == 2
    assert timing.cues[0].scene_id == result.scenes[0].scene_id
    assert timing.cues[0].start_sec == 0.0
    assert timing.cues[-1].end_sec == timing.duration_sec
    assert result.scenes[0].actual_duration_sec == timing.cues[0].duration_sec
    assert result.scenes[0].beats[0].start_sec == timing.cues[0].start_sec
    assert result.scenes[1].beats[0].end_sec == timing.cues[1].end_sec
    assert timing.metadata["allocation"] == "estimated-proportional"


def test_v2_visual_stage_creates_timed_asset_requests(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={
            "title": "Elijah And The Dry Brook",
            "prompt": "Elijah is sent to a dry brook.\nThe brook runs out and a new command arrives.",
            "tone": "cinematic documentary",
        },
    )

    result = PipelineOrchestrator(
        [EditorialStage(), ScriptStage(), SceneStage(), VoiceoverStage(), TimingStage(), VisualStage()]
    ).run(context)

    assert result.assets is not None
    assert len(result.assets.requests) == 2
    assert result.assets.requests[0].kind == "image"
    assert result.assets.requests[0].scene_id == result.scenes[0].scene_id
    assert result.assets.requests[0].duration_sec == result.scenes[0].actual_duration_sec
    assert "no readable text" in result.assets.requests[0].prompt
    assert "cinematic documentary" in result.assets.requests[0].style_tags
    assert result.assets.metadata["request_count"] == 2


def test_v2_clip_planning_stage_splits_voiceover_timed_scene_into_clips(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    scene = ScenePlan(
        scene_id="scene-001",
        title="The Dry Brook",
        narration=(
            "Elijah waits beside the brook as the water disappears. "
            "The silence makes the famine feel close. "
            "Then the command redirects him toward Zarephath."
        ),
        role="intro",
        script_segment_ids=("seg-001",),
        desired_template_tags=("lower-third",),
        metadata={"visual_anchor": "Elijah beside a dry brook"},
    )
    state = PipelineState(
        episode=EpisodePlan(episode_id="ep-001", title="The Dry Brook"),
        script=ScriptPlan(
            title="The Dry Brook",
            segments=(
                ScriptSegment(
                    segment_id="seg-001",
                    scene_id="scene-001",
                    text=scene.narration,
                    metadata={
                        "visual_anchor": "Elijah on the right third beside the brook",
                        "character_ids": ("elijah",),
                        "lower_third": "The Brook Runs Dry",
                    },
                ),
            ),
        ),
        scenes=(scene,),
        timing=TimingPlan(
            duration_sec=18.0,
            cues=(
                TimingCue(
                    cue_id="cue-001",
                    scene_id="scene-001",
                    script_segment_id="seg-001",
                    start_sec=0.0,
                    end_sec=18.0,
                    text=scene.narration,
                ),
            ),
        ),
    )

    planned = ClipPlanningStage().run(context, state)

    assert planned.clips is not None
    assert len(planned.clips.clips) >= 3
    assert planned.clips.clips[0].start_sec == 0.0
    assert planned.clips.clips[-1].end_sec == 18.0
    assert planned.clips.clips[0].character_ids == ("elijah",)
    assert planned.clips.clips[0].template_role == "opener"
    assert planned.clips.clips[0].motion_style == "slow_push"
    assert planned.clips.clips[0].metadata["clip_purpose"] == "hook"
    assert planned.clips.clips[0].metadata["narration_anchor"]
    assert planned.clips.clips[0].metadata["visual_moment"]
    assert planned.clips.clips[-1].template_role == "lower-third"
    assert planned.clips.clips[0].metadata["asset_decision_requirements"]["generate_only_if_no_suitable_asset"] is True
    assert planned.clips.metadata["draft_asset_decision_plan"] is True
    assert planned.clips.metadata["draft_template_usage_plan"] is True


def test_v2_clip_planning_uses_max_duration_as_ceiling(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    text = "The letter appears. The valley is empty."
    state = PipelineState(
        script=ScriptPlan(
            title="The Vanishing Village",
            segments=(
                ScriptSegment(
                    segment_id="seg-001",
                    scene_id="scene-001",
                    text=text,
                    metadata={
                        "visual_anchor": "old letter; empty valley; historical map",
                        "lower_third": "The village is missing",
                    },
                ),
            ),
        ),
        scenes=(
            ScenePlan(
                scene_id="scene-001",
                title="The Vanishing Village",
                narration=text,
                role="intro",
                desired_template_tags=("lower-third", "archival"),
            ),
        ),
        timing=TimingPlan(
            duration_sec=19.6,
            cues=(
                TimingCue(
                    cue_id="cue-001",
                    scene_id="scene-001",
                    script_segment_id="seg-001",
                    start_sec=0.0,
                    end_sec=19.6,
                    text=text,
                ),
            ),
        ),
    )

    planned = ClipPlanningStage().run(context, state)

    assert planned.clips is not None
    assert len(planned.clips.clips) == 3
    assert all(clip.duration_sec <= 7.0 for clip in planned.clips.clips)
    assert planned.clips.clips[0].metadata["visual_moment"].startswith("old letter")
    assert "empty valley" in planned.clips.clips[1].metadata["visual_moment"]
    assert "historical map" in planned.clips.clips[2].metadata["visual_moment"]


def test_v2_clip_planning_can_reduce_visual_density_for_long_proof_runs(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={"clip_planning": {"max_clip_duration_sec": 14.0}},
    )
    text = (
        "The brook is quiet now. The stones are exposed beneath the sun. "
        "Elijah waits in the wilderness. The ravens arrive in the morning. "
        "The prophet learns that provision can be daily instead of dramatic. "
        "When the water disappears, faith must listen for the next command."
    )
    state = PipelineState(
        script=ScriptPlan(
            title="The Dry Brook",
            segments=(ScriptSegment(segment_id="seg-001", scene_id="scene-001", text=text),),
        ),
        scenes=(ScenePlan(scene_id="scene-001", title="The Dry Brook", narration=text),),
        timing=TimingPlan(
            duration_sec=42.0,
            cues=(
                TimingCue(
                    cue_id="cue-001",
                    scene_id="scene-001",
                    script_segment_id="seg-001",
                    start_sec=0.0,
                    end_sec=42.0,
                    text=text,
                ),
            ),
        ),
    )

    planned = ClipPlanningStage().run(context, state)

    assert planned.clips is not None
    assert len(planned.clips.clips) == 3
    assert planned.clips.metadata["max_clip_duration_sec"] == 14.0
    assert planned.clips.clips[-1].end_sec == 42.0


def test_v2_clip_planning_labels_semantic_visual_beats_from_word_timing(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    text = (
        "A single tap starts a cost chain you never see. "
        "But the first fee is only the visible part. "
        "According to the report, the habit grows when payment feels invisible."
    )
    words = text.replace(".", "").replace(",", "").split()
    word_timings = tuple(
        {"word": word, "start_sec": round(index * 0.55, 2), "end_sec": round(index * 0.55 + 0.45, 2)}
        for index, word in enumerate(words)
    )
    state = PipelineState(
        script=ScriptPlan(
            title="The Hidden Cost",
            segments=(
                ScriptSegment(
                    segment_id="seg-001",
                    scene_id="scene-001",
                    text=text,
                    metadata={"visual_anchor": "phone tap; hidden fee; report page"},
                ),
            ),
        ),
        scenes=(ScenePlan(scene_id="scene-001", title="The Hidden Cost", narration=text, role="intro"),),
        timing=TimingPlan(
            duration_sec=18.0,
            cues=(
                TimingCue(
                    cue_id="cue-001",
                    scene_id="scene-001",
                    script_segment_id="seg-001",
                    start_sec=0.0,
                    end_sec=18.0,
                    text=text,
                    metadata={"word_timings": word_timings},
                ),
            ),
        ),
    )

    planned = ClipPlanningStage().run(context, state)

    clips = planned.clips.clips  # type: ignore[union-attr]
    assert [clip.metadata["visual_beat_role"] for clip in clips] == [
        "opening_hook",
        "contrast_turn",
        "evidence",
    ]
    assert all(clip.metadata["anchor_source"] == "elevenlabs_word_alignment" for clip in clips)
    assert clips[1].metadata["clip_purpose"] == "turn"
    assert clips[2].motion_style == "documentary_scan"
    assert "proof, document, map, record" in clips[2].metadata["visual_moment"]


def test_v2_clip_planning_uses_semantic_beats_with_estimated_timing(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    text = (
        "Why does a village disappear from the map? "
        "Because the records stop where the money begins. "
        "So the final clue is not a ruin, but a missing signature."
    )
    state = PipelineState(
        script=ScriptPlan(
            title="The Vanishing Village",
            segments=(ScriptSegment(segment_id="seg-001", scene_id="scene-001", text=text),),
        ),
        scenes=(ScenePlan(scene_id="scene-001", title="The Vanishing Village", narration=text),),
        timing=TimingPlan(duration_sec=21.0),
    )

    timed = TimingStage().run(context, state)
    planned = ClipPlanningStage().run(context, timed)

    clips = planned.clips.clips  # type: ignore[union-attr]
    assert len(clips) == 3
    assert timed.timing.metadata["allocation"] == "estimated-proportional"  # type: ignore[union-attr]
    assert all(clip.metadata["anchor_source"] == "proportional_text_allocation" for clip in clips)
    assert clips[0].metadata["visual_beat_role"] == "opening_hook"
    assert clips[1].metadata["visual_beat_role"] == "consequence"
    assert clips[2].metadata["clip_purpose"] == "turn"


def test_v2_visual_stage_prefers_clip_plan_over_scene_beats(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    scene = ScenePlan(
        scene_id="scene-001",
        title="The Dry Brook",
        narration="Elijah waits. The brook runs dry.",
        beats=(SceneBeat(beat_id="beat-001", purpose="scene", description="One broad scene beat"),),
    )
    state = PipelineState(
        episode=EpisodePlan(episode_id="ep-001", title="The Dry Brook", tone="cinematic documentary"),
        scenes=(scene,),
        timing=TimingPlan(duration_sec=8.0),
        clips=ClipPlan(
            clips=(
                Clip(
                    clip_id="scene-001-clip-01",
                    scene_id="scene-001",
                    start_sec=0.0,
                    end_sec=4.0,
                    narration="Elijah waits.",
                    visual_brief="Elijah beside the brook.",
                    character_ids=("elijah",),
                    template_role="narration-visual",
                    motion_style="slow_push",
                    metadata={
                        "visual_beat_role": "opening_hook",
                        "visual_beat_reason": "first visual beat should earn attention quickly",
                    },
                ),
                Clip(
                    clip_id="scene-001-clip-02",
                    scene_id="scene-001",
                    start_sec=4.0,
                    end_sec=8.0,
                    narration="The brook runs dry.",
                    visual_brief="Dry stones in the brook bed.",
                    character_ids=("elijah",),
                    template_role="lower-third",
                    motion_style="slow_drift",
                    metadata={
                        "visual_beat_role": "absence",
                        "visual_beat_reason": "narration emphasizes what is missing",
                    },
                ),
            )
        ),
    )

    result = VisualStage().run(context, state)

    assert result.assets is not None
    assert result.assets.metadata["visual_source"] == "clip_plan"
    assert len(result.assets.requests) == 2
    assert result.assets.requests[0].request_id == "visual-001"
    assert result.assets.requests[0].beat_id == "scene-001-clip-01"
    assert result.assets.requests[0].metadata["clip_id"] == "scene-001-clip-01"
    assert result.assets.requests[0].metadata["visible_characters"] == ("elijah",)
    assert "arresting opening image" in result.assets.requests[0].prompt
    assert "visual beat role: opening_hook" in result.assets.requests[0].prompt
    assert "negative space" in result.assets.requests[1].prompt
    assert result.assets.requests[1].metadata["template_role"] == "lower-third"


def test_v2_visual_stage_batches_visual_director_by_scene_for_clip_plan(tmp_path: Path) -> None:
    class _BatchVisualAgent:
        name = "batch_visual_director"
        role = "visual_director"

        def __init__(self) -> None:
            self.calls: list[AgentInput] = []

        def run(self, inputs: AgentInput) -> AgentResult:
            self.calls.append(inputs)
            clips = inputs.context["clips"]
            return AgentResult(
                intent={
                    "scene_visual_style": "cold blue documentary interiors",
                    "clip_directions": [
                        {
                            "clip_id": clip["clip_id"],
                            "prompt": (
                                f"Directed prompt for {clip['clip_id']} "
                                f"({clip['visual_beat_role']}): {clip['visual_brief']}"
                            ),
                            "asset_action": "generate",
                            "composition_notes": ["leave safe lower third"],
                        }
                        for clip in clips
                    ],
                },
                confidence=0.88,
            )

    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    scene = ScenePlan(
        scene_id="scene-001",
        title="The Hidden Cost",
        narration="A couch tap starts a hidden chain.",
    )
    state = PipelineState(
        episode=EpisodePlan(episode_id="ep-001", title="The Hidden Cost", tone="cinematic documentary"),
        scenes=(scene,),
        timing=TimingPlan(duration_sec=12.0),
        clips=ClipPlan(
            clips=(
                Clip(
                    clip_id="scene-001-clip-01",
                    scene_id="scene-001",
                    start_sec=0.0,
                    end_sec=4.0,
                    narration="A thumb taps order now.",
                    visual_brief="Close-up of a hand tapping a generic app.",
                    metadata={
                        "visual_beat_role": "opening_hook",
                        "visual_beat_reason": "first visual beat should earn attention quickly",
                        "visual_moment": "thumb tap begins the chain",
                    },
                ),
                Clip(
                    clip_id="scene-001-clip-02",
                    scene_id="scene-001",
                    start_sec=4.0,
                    end_sec=8.0,
                    narration="A rider receives the order.",
                    visual_brief="Delivery rider phone glowing at night.",
                    metadata={
                        "visual_beat_role": "consequence",
                        "visual_beat_reason": "narration explains cause or consequence",
                        "visual_moment": "the request reaches a rider",
                    },
                ),
                Clip(
                    clip_id="scene-001-clip-03",
                    scene_id="scene-001",
                    start_sec=8.0,
                    end_sec=12.0,
                    narration="A conveyor belt starts moving.",
                    visual_brief="Warehouse conveyor belt in cold light.",
                    metadata={
                        "visual_beat_role": "evidence",
                        "visual_beat_reason": "narration introduces proof or source material",
                        "visual_moment": "warehouse system reveals hidden labor",
                    },
                ),
            )
        ),
    )
    agent = _BatchVisualAgent()

    result = VisualStage(agents=AgentRegistry(agents={}).with_agent(agent)).run(context, state)

    assert len(agent.calls) == 1
    assert len(agent.calls[0].context["clips"]) == 3
    assert agent.calls[0].context["clips"][0]["visual_beat_role"] == "opening_hook"
    assert agent.calls[0].context["clips"][1]["visual_beat_reason"] == "narration explains cause or consequence"
    assert agent.calls[0].context["clips"][2]["visual_moment"] == "warehouse system reveals hidden labor"
    assert result.assets is not None
    assert result.assets.metadata["visual_agent_call_count"] == 1
    assert [request.prompt for request in result.assets.requests] == [
        "Directed prompt for scene-001-clip-01 (opening_hook): Close-up of a hand tapping a generic app.",
        "Directed prompt for scene-001-clip-02 (consequence): Delivery rider phone glowing at night.",
        "Directed prompt for scene-001-clip-03 (evidence): Warehouse conveyor belt in cold light.",
    ]
    assert result.assets.requests[0].metadata["visual_director_composition_notes"] == ("leave safe lower third",)
    assert result.assets.requests[0].metadata["visual_director_scene_visual_style"] == "cold blue documentary interiors"


def test_v2_visual_stage_times_out_slow_visual_director_for_clip_plan(tmp_path: Path) -> None:
    class _SlowVisualAgent:
        name = "slow_visual_director"
        role = "visual_director"

        def run(self, inputs: AgentInput) -> AgentResult:
            time.sleep(0.2)
            return AgentResult(intent={"prompt": "This should not be used."}, confidence=0.2)

    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={"agents": {"fallback_policy": "warn", "timeouts": {"visual_director_sec": 0.01}}},
    )
    scene = ScenePlan(scene_id="scene-001", title="The Hidden Cost", narration="A hidden chain begins.")
    state = PipelineState(
        episode=EpisodePlan(episode_id="ep-001", title="The Hidden Cost"),
        scenes=(scene,),
        timing=TimingPlan(duration_sec=4.0),
        clips=ClipPlan(
            clips=(
                Clip(
                    clip_id="scene-001-clip-01",
                    scene_id="scene-001",
                    start_sec=0.0,
                    end_sec=4.0,
                    narration="A hidden chain begins.",
                    visual_brief="Phone tap at night.",
                ),
            )
        ),
    )

    result = VisualStage(agents=AgentRegistry(agents={}).with_agent(_SlowVisualAgent())).run(context, state)

    request = result.assets.requests[0]  # type: ignore[union-attr]
    assert request.prompt != "This should not be used."
    assert "Phone tap at night" in request.prompt
    assert request.metadata["agent_diagnostics"][0]["reason"] == "visual_director agent timed out after 0.01s"
    assert result.assets.metadata["agent_diagnostics"][0]["scene_id"] == "scene-001"  # type: ignore[union-attr]


def test_v2_visual_stage_blocks_visual_director_fallback_when_policy_requires_it(tmp_path: Path) -> None:
    class _SlowVisualAgent:
        name = "slow_visual_director"
        role = "visual_director"

        def run(self, inputs: AgentInput) -> AgentResult:
            time.sleep(0.2)
            return AgentResult(intent={"prompt": "Too late."}, confidence=0.2)

    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={"agents": {"fallback_policy": "block", "timeouts": {"visual_director_sec": 0.01}}},
    )
    scene = ScenePlan(scene_id="scene-001", title="The Hidden Cost", narration="A hidden chain begins.")
    state = PipelineState(
        episode=EpisodePlan(episode_id="ep-001", title="The Hidden Cost"),
        scenes=(scene,),
        timing=TimingPlan(duration_sec=4.0),
        clips=ClipPlan(
            clips=(
                Clip(
                    clip_id="scene-001-clip-01",
                    scene_id="scene-001",
                    start_sec=0.0,
                    end_sec=4.0,
                    narration="A hidden chain begins.",
                    visual_brief="Phone tap at night.",
                ),
            )
        ),
    )

    with pytest.raises(Exception, match="Visual Director failed"):
        VisualStage(agents=AgentRegistry(agents={}).with_agent(_SlowVisualAgent())).run(context, state)


def test_v2_visual_stage_can_use_visual_director_agent(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={
            "title": "Elijah And The Dry Brook",
            "prompt": "Elijah waits by a dry brook.",
        },
    )
    agents = AgentRegistry(agents={}).with_agent(_FakeVisualAgent())

    result = PipelineOrchestrator(
        [EditorialStage(), ScriptStage(), SceneStage(), VoiceoverStage(), TimingStage(), VisualStage(agents=agents)]
    ).run(context)

    assert result.assets is not None
    assert result.assets.requests[0].prompt == "Elijah waits by a dry brook cinematic establishing image"


def test_v2_visual_director_receives_scene_specific_research_packet(tmp_path: Path) -> None:
    class _ResearchAwareVisualAgent:
        name = "research_aware_visual_director"
        role = "visual_director"

        def __init__(self) -> None:
            self.research_packet = None

        def run(self, inputs: AgentInput) -> AgentResult:
            self.research_packet = inputs.context.get("research_packet")
            return AgentResult(
                intent={
                    "prompt": "Cinematic archival-map inspired village visual, no readable text.",
                    "composition_notes": ["map texture", "river geography"],
                },
                confidence=0.82,
            )

    scene = ScenePlan(
        scene_id="scene-001",
        title="The Vanishing Village",
        narration="Historic maps show the village label disappearing near the river.",
        beats=(
            SceneBeat(
                beat_id="beat-001",
                purpose="evidence",
                description="An archival map motif with a river and missing village marker.",
                metadata={"claim_ids": ("claim-map",), "source_ids": ("maps",)},
            ),
        ),
        metadata={"claim_ids": ("claim-map",), "source_ids": ("maps",)},
    )
    agent = _ResearchAwareVisualAgent()
    state = PipelineState(
        episode=EpisodePlan(episode_id="ep-001", title="The Vanishing Village"),
        scenes=(scene,),
        timing=TimingPlan(duration_sec=8.0),
        research=ResearchDossier(
            topic="The Vanishing Village",
            sources=(
                ResearchSource(
                    source_id="maps",
                    title="Historic Map Archive",
                    notes="Digitized maps show changing village labels near the river.",
                ),
            ),
            claims=(
                ResearchClaim(
                    claim_id="claim-map",
                    text="Historic maps can show when a settlement label disappears.",
                    source_ids=("maps",),
                ),
            ),
            metadata={"status": "ready"},
        ),
    )

    result = VisualStage(agents=AgentRegistry(agents={}).with_agent(agent)).run(
        PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001"),
        state,
    )

    assert agent.research_packet["role"] == "visual_director"
    assert agent.research_packet["claims"][0]["claim_id"] == "claim-map"
    assert agent.research_packet["sources"][0]["source_id"] == "maps"
    request = result.assets.requests[0]  # type: ignore[union-attr]
    assert request.metadata["claim_ids"] == ("claim-map",)
    assert request.metadata["source_ids"] == ("maps",)
    assert request.metadata["visual_director_composition_notes"] == ("map texture", "river geography")


def test_v2_visual_stage_reuses_cached_asset_requests_without_rerunning_agent(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    scene = ScenePlan(
        scene_id="scene-001",
        title="The Dry Brook",
        narration="Elijah waits by a dry brook.",
        beats=(
            SceneBeat(
                beat_id="beat-001",
                purpose="establish",
                description="Elijah beside the brook.",
                start_sec=0.0,
                end_sec=6.0,
            ),
        ),
    )
    state = PipelineState(
        episode=EpisodePlan(episode_id="ep-001", title="The Dry Brook"),
        scenes=(scene,),
        timing=TimingPlan(duration_sec=6.0),
    )
    first_agents = AgentRegistry(agents={}).with_agent(_FakeVisualAgent())

    PipelineOrchestrator([VisualStage(agents=first_agents)]).run(context, state)

    class _ExplodingVisualAgent(_FakeVisualAgent):
        def run(self, inputs: AgentInput) -> AgentResult:
            raise AssertionError("visual_director should have been reused from asset request cache")

    second_agents = AgentRegistry(agents={}).with_agent(_ExplodingVisualAgent())

    reused = PipelineOrchestrator([VisualStage(agents=second_agents)]).run(context, state)

    assert reused.assets is not None
    assert reused.assets.requests[0].prompt == "The Dry Brook cinematic establishing image"
    assert reused.assets.requests[0].metadata["stage_cache"]["stage"] == "visual"
    assert reused.artifacts["visual_stage_cache"]["status"] == "reused"
    assert reused.artifacts["visual_stage_cache"]["request_count"] == 1


def test_v2_visual_stage_cache_invalidates_when_scene_inputs_change(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    first_scene = ScenePlan(
        scene_id="scene-001",
        title="The Dry Brook",
        narration="Elijah waits by a dry brook.",
        beats=(SceneBeat(beat_id="beat-001", purpose="establish", description="Elijah beside the brook."),),
    )
    first_state = PipelineState(
        episode=EpisodePlan(episode_id="ep-001", title="The Dry Brook"),
        scenes=(first_scene,),
        timing=TimingPlan(duration_sec=6.0),
    )
    PipelineOrchestrator([VisualStage(agents=AgentRegistry(agents={}).with_agent(_FakeVisualAgent()))]).run(
        context, first_state
    )

    class _CountingVisualAgent(_FakeVisualAgent):
        def __init__(self) -> None:
            self.calls = 0

        def run(self, inputs: AgentInput) -> AgentResult:
            self.calls += 1
            return super().run(inputs)

    changed_scene = ScenePlan(
        scene_id="scene-001",
        title="The Widow's House",
        narration="Elijah walks toward Zarephath.",
        beats=(SceneBeat(beat_id="beat-001", purpose="establish", description="Elijah approaches the city gate."),),
    )
    changed_state = PipelineState(
        episode=EpisodePlan(episode_id="ep-001", title="The Dry Brook"),
        scenes=(changed_scene,),
        timing=TimingPlan(duration_sec=6.0),
    )
    agent = _CountingVisualAgent()

    result = PipelineOrchestrator([VisualStage(agents=AgentRegistry(agents={}).with_agent(agent))]).run(
        context, changed_state
    )

    assert agent.calls == 1
    assert result.assets is not None
    assert result.assets.requests[0].prompt == "The Widow's House cinematic establishing image"
    assert "visual_stage_cache" not in result.artifacts


def test_v2_visual_stage_accepts_rich_visual_director_asset_intent(tmp_path: Path) -> None:
    class _RichVisualAgent:
        name = "rich_visual_director"
        role = "visual_director"

        def run(self, inputs: AgentInput) -> AgentResult:
            return AgentResult(
                intent={
                    "prompt": "Use the approved dry brook plate with a restrained documentary crop.",
                    "asset_action": "import",
                    "source_path": "media/approved-brook.png",
                    "negative_prompt": "readable text, modern objects",
                    "composition_notes": ["subject right third", "leave lower-left safe space"],
                    "continuity_notes": ["keep Elijah's rough mantle consistent"],
                    "template_fit_notes": ["lower-third safe area"],
                    "generation_priority": "high",
                },
                confidence=0.87,
            )

    media = tmp_path / "episode-001" / "media" / "approved-brook.png"
    media.parent.mkdir(parents=True)
    media.write_bytes(b"image")
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={"title": "The Dry Brook", "prompt": "Elijah waits by a dry brook."},
    )
    agents = AgentRegistry(agents={}).with_agent(_RichVisualAgent())

    visualized = PipelineOrchestrator(
        [EditorialStage(), ScriptStage(), SceneStage(), VoiceoverStage(), TimingStage(), VisualStage(agents=agents)]
    ).run(context)
    decided = AssetDecisionStage().run(context, visualized)

    request = decided.assets.requests[0]  # type: ignore[union-attr]
    assert request.prompt == "Use the approved dry brook plate with a restrained documentary crop."
    assert request.metadata["source_path"] == media.as_posix()
    assert request.metadata["source"] == "visual_director"
    assert request.metadata["visual_director_asset_action"] == "import"
    assert request.metadata["visual_director_generation_priority"] == "high"
    assert request.metadata["visual_director_composition_notes"] == ("subject right third", "leave lower-left safe space")
    assert decided.asset_decisions.decisions[0].kind == "import"  # type: ignore[union-attr]
    assert decided.asset_decisions.decisions[0].source_path == media.as_posix()  # type: ignore[union-attr]


def test_v2_visual_stage_rejects_invalid_visual_director_prompt(tmp_path: Path) -> None:
    class _InvalidVisualAgent:
        name = "invalid_visual_director"
        role = "visual_director"

        def run(self, inputs: AgentInput) -> AgentResult:
            return AgentResult(intent={"visual_brief": "Not a prompt."}, confidence=0.1)

    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={
            "title": "Elijah And The Dry Brook",
            "prompt": "Elijah waits by a dry brook.",
            "agents": {"fallback_policy": "warn"},
        },
    )
    agents = AgentRegistry(agents={}).with_agent(_InvalidVisualAgent())

    result = PipelineOrchestrator(
        [EditorialStage(), ScriptStage(), SceneStage(), VoiceoverStage(), TimingStage(), VisualStage(agents=agents)]
    ).run(context)

    assert result.assets is not None
    assert "cinematic establishing image" not in result.assets.requests[0].prompt
    assert "Elijah waits by a dry brook" in result.assets.requests[0].prompt
    diagnostic = result.assets.requests[0].metadata["agent_diagnostics"][0]
    assert diagnostic["role"] == "visual_director"
    assert diagnostic["fallback"] == "deterministic visual prompt"
    assert result.assets.metadata["agent_diagnostics"][0]["role"] == "visual_director"


def test_v2_visual_stage_rejects_import_without_source_path(tmp_path: Path) -> None:
    class _UnsafeVisualAgent:
        name = "unsafe_visual_director"
        role = "visual_director"

        def run(self, inputs: AgentInput) -> AgentResult:
            return AgentResult(
                intent={
                    "prompt": "Use an approved image, but I forgot which one.",
                    "asset_action": "import",
                },
                confidence=0.3,
            )

    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={
            "title": "Elijah And The Dry Brook",
            "prompt": "Elijah waits by a dry brook.",
            "agents": {"fallback_policy": "warn"},
        },
    )
    agents = AgentRegistry(agents={}).with_agent(_UnsafeVisualAgent())

    result = PipelineOrchestrator(
        [EditorialStage(), ScriptStage(), SceneStage(), VoiceoverStage(), TimingStage(), VisualStage(agents=agents)]
    ).run(context)

    request = result.assets.requests[0]  # type: ignore[union-attr]
    assert request.prompt != "Use an approved image, but I forgot which one."
    assert "source_path" not in request.metadata
    diagnostic = request.metadata["agent_diagnostics"][0]
    assert "source_path" in diagnostic["reason"]


def test_v2_scene_stage_attaches_visual_sources_from_settings(tmp_path: Path) -> None:
    source = tmp_path / "media" / "brook.png"
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={
            "title": "Elijah And The Dry Brook",
            "prompt": "Elijah waits by a dry brook.",
            "visual_sources": [str(source)],
        },
    )

    result = PipelineOrchestrator([EditorialStage(), ScriptStage(), SceneStage()]).run(context)

    beat = result.scenes[0].beats[0]
    assert beat.metadata["source_path"] == str(source)
    assert beat.metadata["source"] == "settings.visual_sources"


def test_v2_scene_stage_marks_video_sources_as_video_beats(tmp_path: Path) -> None:
    source = tmp_path / "media" / "brook.mp4"
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={
            "title": "Elijah And The Dry Brook",
            "prompt": "Elijah waits by a dry brook.",
            "visual_sources": [{"source_path": str(source), "kind": "video"}],
        },
    )

    result = PipelineOrchestrator([EditorialStage(), ScriptStage(), SceneStage()]).run(context)

    beat = result.scenes[0].beats[0]
    assert beat.kind == "video"
    assert beat.metadata["source_path"] == str(source)


def test_v2_scene_stage_selects_episode_media_before_generation_when_inherited(tmp_path: Path) -> None:
    episode = tmp_path / "channels" / "history" / "videos" / "episode-001"
    source = episode / "assets" / "stills" / "elijah-dry-brook.png"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"image")
    context = PipelineContext(
        project_root=episode,
        episode_id="episode-001",
        settings={
            "title": "Elijah And The Dry Brook",
            "prompt": "Elijah waits beside a dry brook.",
            "inputs": {"inherit_channel_existing_assets": True},
        },
    )

    result = PipelineOrchestrator([EditorialStage(), ScriptStage(), SceneStage()]).run(context)

    beat = result.scenes[0].beats[0]
    assert beat.metadata["source_path"] == source.as_posix()
    assert beat.metadata["source"] == "media_library"
    assert beat.metadata["selected_existing_media"] is True
    assert beat.metadata["media_library_scope"] == "episode"
    assert beat.metadata["media_library_match_reason"] == "filename_text_overlap"


def test_v2_scene_stage_selects_channel_media_when_episode_media_missing(tmp_path: Path) -> None:
    channel = tmp_path / "channels" / "history"
    episode = channel / "videos" / "episode-001"
    source = channel / "assets" / "stills" / "elijah-dry-brook.png"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"image")
    context = PipelineContext(
        project_root=episode,
        episode_id="episode-001",
        settings={
            "title": "Elijah And The Dry Brook",
            "prompt": "Elijah waits beside a dry brook.",
            "inputs": {"inherit_channel_existing_assets": True},
        },
    )

    result = PipelineOrchestrator([EditorialStage(), ScriptStage(), SceneStage()]).run(context)

    beat = result.scenes[0].beats[0]
    assert beat.metadata["source_path"] == source.as_posix()
    assert beat.metadata["source"] == "media_library"
    assert beat.metadata["media_library_scope"] == "channel"


def test_v2_scene_stage_keeps_explicit_visual_sources_ahead_of_media_library(tmp_path: Path) -> None:
    channel = tmp_path / "channels" / "history"
    episode = channel / "videos" / "episode-001"
    explicit = episode / "media" / "explicit.png"
    inherited = channel / "assets" / "stills" / "elijah-dry-brook.png"
    inherited.parent.mkdir(parents=True)
    inherited.write_bytes(b"image")
    context = PipelineContext(
        project_root=episode,
        episode_id="episode-001",
        settings={
            "title": "Elijah And The Dry Brook",
            "prompt": "Elijah waits beside a dry brook.",
            "visual_sources": [explicit.as_posix()],
            "inputs": {"inherit_channel_existing_assets": True},
        },
    )

    result = PipelineOrchestrator([EditorialStage(), ScriptStage(), SceneStage()]).run(context)

    beat = result.scenes[0].beats[0]
    assert beat.metadata["source_path"] == explicit.as_posix()
    assert beat.metadata["source"] == "settings.visual_sources"
    assert "selected_existing_media" not in beat.metadata


def test_v2_scene_stage_leaves_generation_open_when_no_existing_media_matches(tmp_path: Path) -> None:
    channel = tmp_path / "channels" / "history"
    episode = channel / "videos" / "episode-001"
    source = channel / "assets" / "stills" / "city-skyline.png"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"image")
    context = PipelineContext(
        project_root=episode,
        episode_id="episode-001",
        settings={
            "title": "Elijah And The Dry Brook",
            "prompt": "Elijah waits beside a dry brook.",
            "inputs": {"inherit_channel_existing_assets": True},
        },
    )

    result = PipelineOrchestrator([EditorialStage(), ScriptStage(), SceneStage()]).run(context)

    assert "source_path" not in result.scenes[0].beats[0].metadata


def test_v2_visual_stage_forwards_beat_media_metadata_to_asset_request() -> None:
    episode = EpisodePlan(episode_id="ep-001", title="Elijah", language="en")
    timing = TimingPlan(duration_sec=4.0)
    scene = ScenePlan(
        scene_id="scene-001",
        title="Dry Brook",
        narration="Elijah waits by the brook.",
        beats=(
            SceneBeat(
                beat_id="beat-001",
                purpose="establish",
                description="Elijah by a dry brook.",
                start_sec=0.0,
                end_sec=4.0,
                metadata={"source_path": "media/brook.png", "creator_note": "use supplied image"},
            ),
        ),
    )
    state = PipelineState(episode=episode, scenes=(scene,), timing=timing)

    result = VisualStage().run(PipelineContext(project_root=Path("."), episode_id="ep-001"), state)

    request = result.assets.requests[0]
    assert request.metadata["source_path"] == "media/brook.png"
    assert request.metadata["creator_note"] == "use supplied image"
    assert request.metadata["stage"] == "visual"


def test_v2_visual_stage_creates_video_request_for_video_media() -> None:
    episode = EpisodePlan(episode_id="ep-001", title="Elijah", language="en")
    timing = TimingPlan(duration_sec=4.0)
    scene = ScenePlan(
        scene_id="scene-001",
        title="Dry Brook",
        narration="Elijah waits by the brook.",
        beats=(
            SceneBeat(
                beat_id="beat-001",
                purpose="establish",
                description="Elijah by a dry brook.",
                kind="video",
                start_sec=0.0,
                end_sec=4.0,
                metadata={"source_path": "media/brook.mp4"},
            ),
        ),
    )
    state = PipelineState(episode=episode, scenes=(scene,), timing=timing)

    result = VisualStage().run(PipelineContext(project_root=Path("."), episode_id="ep-001"), state)

    request = result.assets.requests[0]
    assert request.kind == "video"
    assert request.metadata["source_path"] == "media/brook.mp4"


def test_v2_sound_stage_appends_music_and_sfx_asset_requests(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={
            "title": "Elijah And The Dry Brook",
            "prompt": "Elijah is sent to a dry brook.\nThe brook runs out and a new command arrives.",
            "tone": "cinematic documentary",
        },
    )

    result = PipelineOrchestrator(
        [EditorialStage(), ScriptStage(), SceneStage(), VoiceoverStage(), TimingStage(), VisualStage(), SoundStage()]
    ).run(context)

    assert result.assets is not None
    visual_requests = [request for request in result.assets.requests if request.metadata.get("stage") == "visual"]
    sound_requests = [request for request in result.assets.requests if request.metadata.get("stage") == "sound"]
    music_requests = [request for request in sound_requests if request.kind == "music"]
    sfx_requests = [request for request in sound_requests if request.kind == "sfx"]

    assert len(visual_requests) == 2
    assert len(music_requests) == 1
    assert len(sfx_requests) == 2
    assert music_requests[0].duration_sec == result.require_timing().duration_sec
    assert sfx_requests[0].scene_id == result.scenes[0].scene_id
    assert sfx_requests[0].required is False
    assert sfx_requests[0].metadata["duck_under_voiceover"] is True
    assert len(sfx_requests[0].prompt) <= 450
    assert sfx_requests[0].metadata["prompt_max_char_count"] == 450
    assert result.assets.metadata["sound_request_count"] == 3


def test_v2_sound_stage_caps_long_sfx_prompts_for_provider_limits(tmp_path: Path) -> None:
    long_narration = " ".join(["Elijah waits in a dry ravine without flowing water."] * 30)
    state = PipelineState(
        episode=EpisodePlan(episode_id="ep-001", title="The Dry Brook"),
        timing=TimingPlan(duration_sec=12.0),
        scenes=(
            ScenePlan(
                scene_id="scene-001",
                title="A very long scene title about the dry brook in the wilderness",
                narration=long_narration,
                role="intro",
                actual_duration_sec=12.0,
            ),
        ),
    )

    result = SoundStage().run(PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001"), state)

    request = [item for item in result.assets.requests if item.kind == "sfx"][0]  # type: ignore[union-attr]
    assert len(request.prompt) <= 450
    assert request.prompt.endswith("...")
    assert request.metadata["prompt_original_char_count"] > 450
    assert request.metadata["prompt_truncated"] is True


def test_v2_sound_stage_can_use_sound_director_agent(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={
            "title": "Elijah And The Dry Brook",
            "prompt": "Elijah waits by a dry brook.",
        },
    )
    agents = AgentRegistry(agents={}).with_agent(_FakeSoundAgent())

    result = PipelineOrchestrator(
        [EditorialStage(), ScriptStage(), SceneStage(), VoiceoverStage(), TimingStage(), SoundStage(agents=agents)]
    ).run(context)
    sound_requests = [request for request in result.assets.requests if request.metadata.get("stage") == "sound"]

    assert tuple(request.metadata["sound_layer"] for request in sound_requests) == ("music", "ambience", "sfx_moment")
    assert sound_requests[0].prompt == "restrained investigative music arc under narration"
    assert sound_requests[1].prompt == "low dry wind ambience for Elijah waits by a dry brook"
    assert sound_requests[2].metadata["anchor_text"] == "dry brook"
    assert sound_requests[2].metadata["time_hint"] == "ending"
    assert result.assets.metadata["sound_design_source"] == "sound_director_agent"
    assert result.assets.metadata["sound_design"]["agent_trace"]["agent_role"] == "sound_director"


def test_v2_sound_stage_reuses_cached_asset_requests_without_rerunning_agent(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    state = PipelineState(
        episode=EpisodePlan(episode_id="ep-001", title="The Dry Brook"),
        timing=TimingPlan(duration_sec=8.0),
        scenes=(
            ScenePlan(
                scene_id="scene-001",
                title="The Dry Brook",
                narration="Elijah waits by a dry brook.",
                actual_duration_sec=8.0,
            ),
        ),
    )
    first_agents = AgentRegistry(agents={}).with_agent(_FakeSoundAgent())

    PipelineOrchestrator([SoundStage(agents=first_agents)]).run(context, state)

    class _ExplodingSoundAgent(_FakeSoundAgent):
        def run(self, inputs: AgentInput) -> AgentResult:
            raise AssertionError("sound_director should have been reused from asset request cache")

    second_agents = AgentRegistry(agents={}).with_agent(_ExplodingSoundAgent())

    reused = PipelineOrchestrator([SoundStage(agents=second_agents)]).run(context, state)
    sound_requests = [request for request in reused.assets.requests if request.metadata.get("stage") == "sound"]  # type: ignore[union-attr]

    assert tuple(request.prompt for request in sound_requests) == (
        "restrained investigative music arc under narration",
        "low dry wind ambience for The Dry Brook",
        "soft distant stone shift for The Dry Brook",
    )
    assert sound_requests[0].metadata["stage_cache"]["stage"] == "sound"
    assert reused.artifacts["sound_stage_cache"]["status"] == "reused"
    assert reused.artifacts["sound_stage_cache"]["request_count"] == 3


def test_v2_sound_stage_rejects_invalid_sound_director_prompt(tmp_path: Path) -> None:
    class _InvalidSoundAgent:
        name = "invalid_sound_director"
        role = "sound_director"

        def run(self, inputs: AgentInput) -> AgentResult:
            return AgentResult(intent={"mood": "quiet"}, confidence=0.1)

    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={"title": "Elijah And The Dry Brook", "prompt": "Elijah waits by a dry brook."},
    )
    agents = AgentRegistry(agents={}).with_agent(_InvalidSoundAgent())

    result = PipelineOrchestrator(
        [EditorialStage(), ScriptStage(), SceneStage(), VoiceoverStage(), TimingStage(), SoundStage(agents=agents)]
    ).run(context)
    sound_requests = [request for request in result.assets.requests if request.metadata.get("stage") == "sound"]

    assert sound_requests[0].prompt.startswith("subtle background score")
    assert sound_requests[1].prompt.startswith("subtle ambience")
    diagnostic = sound_requests[0].metadata["agent_diagnostics"][0]
    assert diagnostic["role"] == "sound_director"
    assert diagnostic["fallback"] == "deterministic sound design"
    assert result.assets.metadata["agent_diagnostics"][0]["role"] == "sound_director"
    assert result.assets.metadata["sound_design_source"] == "deterministic_sound_design"


def test_v2_asset_decision_stage_records_import_cache_generate_and_block(tmp_path: Path) -> None:
    explicit = tmp_path / "episode-001" / "media" / "explicit.png"
    explicit.parent.mkdir(parents=True)
    explicit.write_bytes(b"explicit")
    approved = tmp_path / "episode-001" / "media" / "approved.png"
    approved.write_bytes(b"approved")
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="episode-001",
        settings={
            "approved_media": [
                {"kind": "image", "scene_id": "scene-002", "source_path": "media/approved.png", "source": "channel"}
            ],
            "estimated_asset_costs": {"image": 0.04},
        },
    )
    cached = context.cache.asset_artifact("image", "visual-003.png")
    cached.parent.mkdir(parents=True)
    cached.write_bytes(b"cached")
    state = PipelineState(
        assets=AssetPlan(
            requests=(
                AssetRequest(
                    request_id="visual-001",
                    kind="image",
                    scene_id="scene-001",
                    metadata={"source_path": explicit.as_posix()},
                ),
                AssetRequest(request_id="visual-002", kind="image", scene_id="scene-002"),
                AssetRequest(request_id="visual-003", kind="image", scene_id="scene-003"),
                AssetRequest(request_id="visual-004", kind="image", scene_id="scene-004"),
                AssetRequest(
                    request_id="visual-005",
                    kind="image",
                    scene_id="scene-005",
                    metadata={"source_path": (tmp_path / "missing.png").as_posix()},
                ),
            )
        )
    )

    decided = AssetDecisionStage().run(context, state)

    assert decided.asset_decisions is not None
    assert [decision.kind for decision in decided.asset_decisions.decisions] == [
        "import",
        "import",
        "cache",
        "generate",
        "blocked",
    ]
    assert decided.asset_decisions.decisions[1].source_path == approved.as_posix()
    assert decided.asset_decisions.decisions[3].estimated_cost == 0.04
    assert decided.asset_decisions.metadata["estimated_paid_cost"] == 0.04
    assert decided.assets.requests[0].metadata["asset_decision_kind"] == "import"  # type: ignore[union-attr]
    assert decided.assets.requests[1].metadata["source_path"] == approved.as_posix()  # type: ignore[union-attr]
    assert decided.assets.requests[4].metadata["blocked"] is True  # type: ignore[union-attr]


def test_v2_asset_decision_stage_scores_approved_media_before_generation(tmp_path: Path) -> None:
    episode = tmp_path / "episode-001"
    brook = episode / "media" / "elijah-dry-brook.png"
    city = episode / "media" / "city-skyline.png"
    brook.parent.mkdir(parents=True)
    brook.write_bytes(b"brook")
    city.write_bytes(b"city")
    context = PipelineContext(
        project_root=episode,
        episode_id="episode-001",
        settings={
            "approved_media": [
                {"kind": "image", "source_path": "media/city-skyline.png", "tags": ["city"]},
                {
                    "kind": "image",
                    "source_path": "media/elijah-dry-brook.png",
                    "tags": ["elijah", "brook"],
                    "character_ids": ["elijah"],
                    "source": "channel",
                },
            ],
            "estimated_asset_costs": {"image": 0.04},
        },
    )
    state = PipelineState(
        assets=AssetPlan(
            requests=(
                AssetRequest(
                    request_id="visual-001",
                    kind="image",
                    scene_id="scene-001",
                    prompt="Elijah waits beside the dry brook in a wilderness ravine.",
                    metadata={"character_ids": ("elijah",), "visual_brief": "dry brook"},
                ),
            )
        )
    )

    decided = AssetDecisionStage().run(context, state)

    decision = decided.asset_decisions.decisions[0]  # type: ignore[union-attr]
    assert decision.kind == "import"
    assert decision.source_path == brook.as_posix()
    assert decision.estimated_cost == 0.0
    assert decided.assets.requests[0].metadata["source_path"] == brook.as_posix()  # type: ignore[union-attr]


def test_v2_asset_decision_stage_rejects_wrong_character_approved_media(tmp_path: Path) -> None:
    episode = tmp_path / "episode-001"
    widow = episode / "media" / "dry-brook-widow.png"
    elijah = episode / "media" / "dry-brook-elijah.png"
    widow.parent.mkdir(parents=True)
    widow.write_bytes(b"widow")
    elijah.write_bytes(b"elijah")
    context = PipelineContext(
        project_root=episode,
        episode_id="episode-001",
        settings={
            "approved_media": [
                {
                    "kind": "image",
                    "source_path": "media/dry-brook-widow.png",
                    "tags": ["dry", "brook"],
                    "character_ids": ["widow"],
                },
                {
                    "kind": "image",
                    "source_path": "media/dry-brook-elijah.png",
                    "tags": ["dry", "brook"],
                    "character_ids": ["elijah"],
                },
            ],
            "estimated_asset_costs": {"image": 0.04},
        },
    )
    state = PipelineState(
        assets=AssetPlan(
            requests=(
                AssetRequest(
                    request_id="visual-001",
                    kind="image",
                    scene_id="scene-001",
                    prompt="Elijah waits beside the dry brook.",
                    metadata={"character_ids": ("elijah",), "visual_brief": "dry brook"},
                ),
            )
        )
    )

    decided = AssetDecisionStage().run(context, state)

    decision = decided.asset_decisions.decisions[0]  # type: ignore[union-attr]
    assert decision.kind == "import"
    assert decision.source_path == elijah.as_posix()


def test_v2_asset_decision_stage_generates_when_only_wrong_character_media_matches(tmp_path: Path) -> None:
    episode = tmp_path / "episode-001"
    widow = episode / "media" / "dry-brook-widow.png"
    widow.parent.mkdir(parents=True)
    widow.write_bytes(b"widow")
    context = PipelineContext(
        project_root=episode,
        episode_id="episode-001",
        settings={
            "approved_media": [
                {
                    "kind": "image",
                    "source_path": "media/dry-brook-widow.png",
                    "tags": ["dry", "brook", "elijah"],
                    "character_ids": ["widow"],
                }
            ],
            "estimated_asset_costs": {"image": 0.04},
        },
    )
    state = PipelineState(
        assets=AssetPlan(
            requests=(
                AssetRequest(
                    request_id="visual-001",
                    kind="image",
                    scene_id="scene-001",
                    prompt="Elijah waits beside the dry brook.",
                    metadata={"character_ids": ("elijah",), "visual_brief": "dry brook"},
                ),
            )
        )
    )

    decided = AssetDecisionStage().run(context, state)

    decision = decided.asset_decisions.decisions[0]  # type: ignore[union-attr]
    assert decision.kind == "generate"
    assert decision.source_path is None
    assert decision.estimated_cost == 0.04


def test_v2_asset_decision_stage_prefers_episode_media_on_tie(tmp_path: Path) -> None:
    episode = tmp_path / "episode-001"
    episode_media = episode / "media" / "dry-brook.png"
    channel_media = episode / "media" / "channel-dry-brook.png"
    episode_media.parent.mkdir(parents=True)
    episode_media.write_bytes(b"episode")
    channel_media.write_bytes(b"channel")
    context = PipelineContext(
        project_root=episode,
        episode_id="episode-001",
        settings={
            "approved_media": [
                {"kind": "image", "source_path": "media/channel-dry-brook.png", "source": "channel"},
                {"kind": "image", "source_path": "media/dry-brook.png", "source": "episode"},
            ]
        },
    )
    state = PipelineState(
        assets=AssetPlan(
            requests=(
                AssetRequest(
                    request_id="visual-001",
                    kind="image",
                    prompt="Dry brook establishing shot.",
                ),
            )
        )
    )

    decided = AssetDecisionStage().run(context, state)

    assert decided.asset_decisions.decisions[0].source_path == episode_media.as_posix()  # type: ignore[union-attr]


def test_v2_asset_decision_stage_scans_episode_media_library_before_generation(tmp_path: Path) -> None:
    episode = tmp_path / "channels" / "history" / "videos" / "episode-001"
    source = episode / "assets" / "stills" / "elijah-dry-brook.png"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"image")
    context = PipelineContext(
        project_root=episode,
        episode_id="episode-001",
        settings={
            "inputs": {"inherit_channel_existing_assets": True},
            "estimated_asset_costs": {"image": 0.04},
        },
    )
    state = PipelineState(
        assets=AssetPlan(
            requests=(
                AssetRequest(
                    request_id="visual-001",
                    kind="image",
                    prompt="Elijah waits beside the dry brook.",
                    metadata={"visual_brief": "dry brook", "character_ids": ("elijah",)},
                ),
            )
        )
    )

    decided = AssetDecisionStage().run(context, state)

    decision = decided.asset_decisions.decisions[0]  # type: ignore[union-attr]
    assert decision.kind == "import"
    assert decision.source_path == source.as_posix()
    assert decision.metadata["import_source"] == "media_library"
    assert decision.metadata["media_library_scope"] == "episode"
    assert decided.asset_decisions.metadata["estimated_paid_cost"] == 0.0  # type: ignore[union-attr]


def test_v2_asset_decision_stage_scans_channel_media_library_before_generation(tmp_path: Path) -> None:
    channel = tmp_path / "channels" / "history"
    episode = channel / "videos" / "episode-001"
    source = channel / "assets" / "stills" / "elijah-dry-brook.png"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"image")
    context = PipelineContext(
        project_root=episode,
        episode_id="episode-001",
        settings={"inputs": {"inherit_channel_existing_assets": True}},
    )
    state = PipelineState(
        assets=AssetPlan(
            requests=(
                AssetRequest(
                    request_id="visual-001",
                    kind="image",
                    prompt="Elijah waits beside the dry brook.",
                ),
            )
        )
    )

    decided = AssetDecisionStage().run(context, state)

    assert decided.asset_decisions.decisions[0].source_path == source.as_posix()  # type: ignore[union-attr]
    assert decided.asset_decisions.decisions[0].metadata["media_library_scope"] == "channel"  # type: ignore[union-attr]


def test_v2_asset_decision_stage_scans_template_media_before_generation(tmp_path: Path) -> None:
    episode = tmp_path / "channels" / "history" / "videos" / "episode-001"
    source = episode / "templates" / "history-card" / "media" / "archival-brook.png"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"image")
    context = PipelineContext(
        project_root=episode,
        episode_id="episode-001",
        settings={"media_library": {"scan": True}},
    )
    state = PipelineState(
        assets=AssetPlan(
            requests=(
                AssetRequest(
                    request_id="visual-001",
                    kind="image",
                    prompt="Archival brook image for the history card.",
                ),
            )
        )
    )

    decided = AssetDecisionStage().run(context, state)

    decision = decided.asset_decisions.decisions[0]  # type: ignore[union-attr]
    assert decision.kind == "import"
    assert decision.source_path == source.as_posix()
    assert decision.metadata["media_library_scope"] == "template"
    assert decision.metadata["media_library_root"] == "templates"


def test_v2_asset_decision_stage_uses_media_sidecar_template_role_when_scanning(tmp_path: Path) -> None:
    episode = tmp_path / "channels" / "history" / "videos" / "episode-001"
    lower_third = episode / "assets" / "stills" / "dry-brook-lower-third.png"
    photo_card = episode / "assets" / "stills" / "dry-brook-photo-card.png"
    lower_third.parent.mkdir(parents=True)
    lower_third.write_bytes(b"lower-third")
    photo_card.write_bytes(b"photo-card")
    lower_third.with_suffix(".json").write_text(
        json.dumps({"template_role": "lower-third", "tags": ["dry", "brook"]}),
        encoding="utf-8",
    )
    photo_card.with_suffix(".json").write_text(
        json.dumps({"template_role": "photo-card", "tags": ["dry", "brook"]}),
        encoding="utf-8",
    )
    context = PipelineContext(
        project_root=episode,
        episode_id="episode-001",
        settings={"inputs": {"inherit_channel_existing_assets": True}},
    )
    state = PipelineState(
        assets=AssetPlan(
            requests=(
                AssetRequest(
                    request_id="visual-001",
                    kind="image",
                    prompt="Dry brook visual for a photo card.",
                    metadata={"template_role": "photo-card", "visual_brief": "dry brook"},
                ),
            )
        )
    )

    decided = AssetDecisionStage().run(context, state)

    decision = decided.asset_decisions.decisions[0]  # type: ignore[union-attr]
    assert decision.kind == "import"
    assert decision.source_path == photo_card.as_posix()
    assert decision.metadata["media_library_match_reason"] == "metadata_and_filename_text_overlap"


def test_v2_asset_decision_stage_scans_existing_music_before_generation(tmp_path: Path) -> None:
    episode = tmp_path / "channels" / "history" / "videos" / "episode-001"
    source = episode / "assets" / "music" / "subtle-documentary-score.mp3"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"music")
    context = PipelineContext(
        project_root=episode,
        episode_id="episode-001",
        settings={
            "inputs": {"inherit_channel_existing_assets": True},
            "estimated_asset_costs": {"music": 0.25},
        },
    )
    state = PipelineState(
        assets=AssetPlan(
            requests=(
                AssetRequest(
                    request_id="sound-music-001",
                    kind="music",
                    prompt="Subtle documentary score under narration.",
                ),
            )
        )
    )

    decided = AssetDecisionStage().run(context, state)

    decision = decided.asset_decisions.decisions[0]  # type: ignore[union-attr]
    assert decision.kind == "import"
    assert decision.source_path == source.as_posix()
    assert decision.estimated_cost == 0.0
    assert decided.asset_decisions.metadata["safety_review"]["import_count"] == 1  # type: ignore[union-attr]
    assert decided.asset_decisions.metadata["safety_review"]["cost_risk"] == "none"  # type: ignore[union-attr]


def test_v2_asset_decision_stage_force_regenerate_overrides_media_library_scan(tmp_path: Path) -> None:
    episode = tmp_path / "channels" / "history" / "videos" / "episode-001"
    source = episode / "assets" / "stills" / "elijah-dry-brook.png"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"image")
    context = PipelineContext(
        project_root=episode,
        episode_id="episode-001",
        settings={
            "inputs": {"inherit_channel_existing_assets": True},
            "force_regenerate_assets": True,
            "estimated_asset_costs": {"image": 0.04},
        },
    )
    state = PipelineState(
        assets=AssetPlan(
            requests=(AssetRequest(request_id="visual-001", kind="image", prompt="Elijah by the dry brook."),)
        )
    )

    decided = AssetDecisionStage().run(context, state)

    decision = decided.asset_decisions.decisions[0]  # type: ignore[union-attr]
    assert decision.kind == "generate"
    assert decision.source_path is None
    assert decision.estimated_cost == 0.04


def test_v2_asset_decision_stage_blocks_paid_generation_over_budget(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="episode-001",
        settings={
            "estimated_asset_costs": {"image": 0.04},
            "asset_budget": {"max_paid_cost": 0.04, "max_paid_generations": 1},
        },
    )
    state = PipelineState(
        assets=AssetPlan(
            requests=(
                AssetRequest(request_id="visual-001", kind="image", prompt="First generated image."),
                AssetRequest(request_id="visual-002", kind="image", prompt="Second generated image."),
            )
        )
    )

    decided = AssetDecisionStage().run(context, state)

    decisions = decided.asset_decisions.decisions  # type: ignore[union-attr]
    assert [decision.kind for decision in decisions] == ["generate", "blocked"]
    assert decisions[1].metadata["blocked_reason"] == "asset_budget_exceeded"
    assert decided.assets.requests[1].metadata["blocked"] is True  # type: ignore[union-attr]
    assert decided.asset_decisions.metadata["estimated_paid_cost"] == 0.04  # type: ignore[union-attr]
    assert decided.asset_decisions.metadata["budget"]["status"] == "blocked"  # type: ignore[union-attr]
    assert decided.asset_decisions.metadata["budget"]["blocked_by_budget_count"] == 1  # type: ignore[union-attr]
    assert decided.asset_decisions.metadata["safety_review"]["blocked_count"] == 1  # type: ignore[union-attr]
    assert decided.asset_decisions.metadata["decision_summary"][1]["kind"] == "blocked"  # type: ignore[union-attr]


def test_v2_asset_decision_stage_warn_only_budget_keeps_generation_with_summary(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="episode-001",
        settings={
            "estimated_asset_costs": {"image": 0.05},
            "asset_budget": {"max_paid_cost": 0.01, "warn_only": True},
        },
    )
    state = PipelineState(
        assets=AssetPlan(requests=(AssetRequest(request_id="visual-001", kind="image", prompt="Generated image."),))
    )

    decided = AssetDecisionStage().run(context, state)

    decision = decided.asset_decisions.decisions[0]  # type: ignore[union-attr]
    assert decision.kind == "generate"
    assert decided.asset_decisions.metadata["budget"]["status"] == "warning"  # type: ignore[union-attr]
    assert decided.asset_decisions.metadata["budget"]["enforce"] is False  # type: ignore[union-attr]
    assert decided.asset_decisions.metadata["decision_summary"][0]["estimated_cost"] == 0.05  # type: ignore[union-attr]


def test_v2_asset_stage_imports_selected_audio_instead_of_generating(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="episode-001")
    source = tmp_path / "episode-001" / "media" / "selected-score.mp3"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"selected-audio")
    state = PipelineState(
        assets=AssetPlan(
            requests=(
                AssetRequest(
                    request_id="sound-music-001",
                    kind="music",
                    prompt="Selected score",
                    metadata={
                        "source_path": source.as_posix(),
                        "asset_decision_id": "asset-decision-001",
                        "asset_decision_kind": "import",
                        "asset_decision_reason": "Use selected existing music.",
                    },
                ),
            )
        ),
        asset_decisions=AssetDecisionPlan(
            decisions=(
                AssetDecision(
                    decision_id="asset-decision-001",
                    request_id="sound-music-001",
                    kind="import",
                    asset_kind="music",
                    reason="Use selected existing music.",
                    source_path=source.as_posix(),
                ),
            )
        ),
    )

    result = AssetStage().run(context, state)

    asset = result.assets.assets[0]  # type: ignore[union-attr]
    assert asset.path == "cache/assets/music/sound-music-001.mp3"
    assert (context.project.root / asset.path).read_bytes() == b"selected-audio"
    assert asset.metadata["provider"] == "import"
    assert asset.metadata["imported"] is True
    assert result.assets.metadata["generated_asset_count"] == 1  # type: ignore[union-attr]


def test_v2_asset_stage_preserves_decision_metadata_and_skips_blocked_requests(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="episode-001")
    request = AssetRequest(
        request_id="visual-001",
        kind="image",
        prompt="A dry brook",
        metadata={
            "asset_decision_id": "asset-decision-001",
            "asset_decision_kind": "generate",
            "asset_decision_reason": "No suitable media exists.",
        },
    )
    blocked = AssetRequest(
        request_id="visual-002",
        kind="image",
        prompt="Missing creator image",
        metadata={
            "asset_decision_id": "asset-decision-002",
            "asset_decision_kind": "blocked",
            "asset_decision_reason": "Explicit user media is missing.",
            "blocked": True,
        },
    )
    state = PipelineState(
        assets=AssetPlan(requests=(request, blocked)),
        asset_decisions=AssetDecisionPlan(
            decisions=(
                AssetDecision(
                    decision_id="asset-decision-001",
                    request_id="visual-001",
                    kind="generate",
                    asset_kind="image",
                    reason="No suitable media exists.",
                    estimated_cost=0.03,
                ),
                AssetDecision(
                    decision_id="asset-decision-002",
                    request_id="visual-002",
                    kind="blocked",
                    asset_kind="image",
                    reason="Explicit user media is missing.",
                ),
            )
        ),
    )

    result = AssetStage(provider=DeterministicImageProvider()).run(context, state)

    assert result.assets is not None
    assert [asset.asset_id for asset in result.assets.assets] == ["visual-001"]
    assert result.assets.assets[0].metadata["asset_decision_id"] == "asset-decision-001"
    assert result.assets.assets[0].metadata["asset_decision_estimated_cost"] == 0.03
    assert result.assets.metadata["blocked_asset_request_count"] == 1


def test_v2_asset_stage_resolves_requests_to_placeholder_assets(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={
            "title": "Elijah And The Dry Brook",
            "prompt": "Elijah is sent to a dry brook.\nThe brook runs out and a new command arrives.",
            "tone": "cinematic documentary",
        },
    )

    result = PipelineOrchestrator(
        [
            EditorialStage(),
            ScriptStage(),
            SceneStage(),
            VoiceoverStage(),
            TimingStage(),
            VisualStage(),
            SoundStage(),
            AssetStage(),
        ]
    ).run(context)

    assert result.assets is not None
    assert len(result.assets.assets) == len(result.assets.requests)
    assert result.assets.metadata["asset_provider"] == "placeholder"
    assert result.assets.metadata["image_asset_provider"] == "deterministic_png"
    assert result.assets.metadata["generated_asset_count"] == len(result.assets.requests)

    first_asset = result.assets.assets[0]
    first_artifact = result.artifact_registry.get(first_asset.asset_id)

    assert first_asset.path == "cache/assets/image/visual-001.png"
    assert first_asset.width == 1280
    assert first_asset.height == 720
    assert first_artifact is not None
    assert first_artifact.path.exists()
    assert first_artifact.path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    assert result.artifact_registry.get("sound-music-001") is not None


def test_v2_asset_stage_reuses_existing_cached_asset_outputs(tmp_path: Path) -> None:
    class _ProviderThatMustNotRun:
        name = "paid_provider"

        def output_suffix(self, request: AssetRequest) -> str:
            return ".png"

        def generate(self, request: AssetRequest, output_path: Path) -> AssetRef:
            raise AssertionError("provider should not run when cache output exists")

    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    cached = context.cache.asset_artifact("image", "visual-001.png")
    cached.parent.mkdir(parents=True)
    cached.write_bytes(b"cached-image")
    state = PipelineState(
        assets=AssetPlan(
            requests=(
                AssetRequest(
                    request_id="visual-001",
                    kind="image",
                    scene_id="scene-001",
                    duration_sec=4.0,
                ),
            )
        )
    )

    result = AssetStage(provider=_ProviderThatMustNotRun()).run(context, state)

    assert result.assets is not None
    assert result.assets.assets[0].path == "cache/assets/image/visual-001.png"
    assert result.assets.assets[0].metadata["cached"] is True
    assert result.assets.assets[0].metadata["cache_policy"] == "reuse_existing_output"
    assert result.assets.metadata["reused_cached_asset_count"] == 1
    assert result.artifact_registry.get("visual-001") is not None


def test_v2_voiceover_stage_reuses_existing_cached_voiceover(tmp_path: Path) -> None:
    class _VoiceProviderThatMustNotRun:
        name = "paid_voice"
        voice_id = "voice-123"

        def output_suffix(self) -> str:
            return ".fake.txt"

        def synthesize(self, script: ScriptPlan, output_path: Path) -> VoiceoverPlan:
            raise AssertionError("voice provider should not run when cache output exists")

    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    cached = context.cache.asset_artifact("voiceover", "voiceover.fake.txt")
    cached.parent.mkdir(parents=True)
    cached.write_text("Cached narration.\n", encoding="utf-8")
    state = PipelineState(
        script=ScriptPlan(
            title="Cached",
            segments=(ScriptSegment(segment_id="seg-001", scene_id="scene-001", text="Cached narration."),),
        )
    )

    result = VoiceoverStage(provider=_VoiceProviderThatMustNotRun()).run(context, state)

    assert result.timing is not None
    assert result.timing.voiceover is not None
    assert result.timing.voiceover.path == "cache/assets/voiceover/voiceover.fake.txt"
    assert result.timing.voiceover.metadata["cached"] is True
    assert result.timing.voiceover.metadata["cache_policy"] == "reuse_existing_output"
    assert result.artifact_registry.get("voiceover-main") is not None


def test_v2_asset_stage_accepts_swappable_image_provider(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={
            "title": "Elijah And The Dry Brook",
            "prompt": "Elijah waits by a dry brook.",
        },
    )
    provider = PlaceholderAssetProvider(image_provider=_FakeImageProvider())

    result = PipelineOrchestrator(
        [
            EditorialStage(),
            ScriptStage(),
            SceneStage(),
            VoiceoverStage(),
            TimingStage(),
            VisualStage(),
            AssetStage(provider=provider),
        ]
    ).run(context)

    assert result.assets is not None
    image_asset = next(asset for asset in result.assets.assets if asset.kind == "image")
    image_artifact = result.artifact_registry.get(image_asset.asset_id)

    assert result.assets.metadata["asset_provider"] == "placeholder"
    assert result.assets.metadata["image_asset_provider"] == "fake_imported_image"
    assert image_asset.path == "cache/assets/image/visual-001.jpg"
    assert image_asset.width == 640
    assert image_asset.height == 360
    assert image_asset.metadata["provider"] == "fake_imported_image"
    assert image_artifact is not None
    assert image_artifact.path.read_bytes() == b"fake jpeg"


def test_v2_imported_image_provider_copies_user_media(tmp_path: Path) -> None:
    source = tmp_path / "user-media" / "brook.jpg"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"user image")
    request = AssetRequest(
        request_id="visual-001",
        kind="image",
        scene_id="scene-001",
        metadata={"source_path": str(source)},
    )
    provider = ImportedImageProvider()
    output_path = tmp_path / "episode-001" / "cache" / "assets" / "image" / f"visual-001{provider.output_suffix(request)}"

    asset = provider.generate(request, output_path)

    assert output_path.name == "visual-001.jpg"
    assert output_path.read_bytes() == b"user image"
    assert asset.metadata["provider"] == "imported_image"
    assert asset.metadata["imported"] is True
    assert asset.metadata["placeholder"] is False
    assert asset.metadata["source_path"] == source.as_posix()


def test_v2_imported_video_provider_copies_user_media(tmp_path: Path) -> None:
    source = tmp_path / "user-media" / "brook.mp4"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"user video")
    request = AssetRequest(
        request_id="visual-001",
        kind="video",
        scene_id="scene-001",
        metadata={"source_path": str(source)},
    )
    provider = ImportedVideoProvider()
    output_path = tmp_path / "episode-001" / "cache" / "assets" / "video" / f"visual-001{provider.output_suffix(request)}"

    asset = provider.generate(request, output_path)

    assert output_path.name == "visual-001.mp4"
    assert output_path.read_bytes() == b"user video"
    assert asset.kind == "video"
    assert asset.metadata["provider"] == "imported_video"
    assert asset.metadata["imported"] is True
    assert asset.metadata["placeholder"] is False
    assert asset.metadata["source_path"] == source.as_posix()


def test_v2_asset_stage_preserves_imported_image_provenance(tmp_path: Path) -> None:
    source = tmp_path / "user-media" / "brook.webp"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"user webp")
    request = AssetRequest(
        request_id="visual-001",
        kind="image",
        scene_id="scene-001",
        metadata={"source_path": str(source)},
    )
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    state = PipelineState(assets=AssetPlan(requests=(request,)))
    provider = PlaceholderAssetProvider(image_provider=ImportedImageProvider())

    result = AssetStage(provider=provider).run(context, state)

    asset = result.assets.assets[0]
    artifact = result.artifact_registry.get("visual-001")
    assert asset.path == "cache/assets/image/visual-001.webp"
    assert asset.metadata["imported"] is True
    assert asset.metadata["source_path"] == source.as_posix()
    assert artifact is not None
    assert artifact.metadata["imported"] is True
    assert artifact.metadata["source_path"] == source.as_posix()


def test_v2_asset_stage_preserves_imported_video_provenance(tmp_path: Path) -> None:
    source = tmp_path / "user-media" / "brook.webm"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"user webm")
    request = AssetRequest(
        request_id="visual-001",
        kind="video",
        scene_id="scene-001",
        metadata={"source_path": str(source)},
    )
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    state = PipelineState(assets=AssetPlan(requests=(request,)))
    provider = PlaceholderAssetProvider(video_provider=ImportedVideoProvider())

    result = AssetStage(provider=provider).run(context, state)

    asset = result.assets.assets[0]
    artifact = result.artifact_registry.get("visual-001")
    assert asset.path == "cache/assets/video/visual-001.webm"
    assert asset.metadata["imported"] is True
    assert asset.metadata["source_path"] == source.as_posix()
    assert artifact is not None
    assert artifact.metadata["imported"] is True
    assert artifact.metadata["source_path"] == source.as_posix()


def test_v2_user_media_source_flows_to_rendered_final_mp4(tmp_path: Path) -> None:
    if shutil.which("ffmpeg") is None:
        pytest.skip("ffmpeg executable is required for rendered v2 media flow test")

    source = tmp_path / "user-media" / "brook.png"
    _write_test_png(source)
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={
            "title": "Elijah And The Dry Brook",
            "prompt": "Elijah waits by a dry brook.",
            "visual_sources": [str(source)],
        },
    )
    provider = PlaceholderAssetProvider(image_provider=ImportedImageProvider())

    result = PipelineOrchestrator(
        [
            EditorialStage(),
            ScriptStage(),
            SceneStage(),
            VoiceoverStage(),
            TimingStage(),
            VisualStage(),
            AssetStage(provider=provider),
            TemplateStage(),
            RenderStage(renderers={"ffmpeg": FFmpegV2Renderer()}, execute=True),
            AssemblyStage(require_rendered=True),
        ]
    ).run(context)

    image_asset = next(asset for asset in result.assets.assets if asset.kind == "image")
    image_artifact = result.artifact_registry.get(image_asset.asset_id)
    final_video = result.artifact_registry.get("assembly-final-video")

    assert image_asset.path == "cache/assets/image/visual-001.png"
    assert image_asset.metadata["imported"] is True
    assert image_asset.metadata["source_path"] == source.as_posix()
    assert image_artifact is not None
    assert image_artifact.path.read_bytes() == source.read_bytes()
    assert result.render is not None
    assert result.render.jobs[0].status == "rendered"
    assert result.assembly is not None
    assert result.assembly.metadata["final_output_status"] == "assembled"
    assert final_video is not None
    assert final_video.path.exists()
    assert final_video.path.suffix == ".mp4"


def test_v2_user_video_source_flows_to_rendered_final_mp4(tmp_path: Path) -> None:
    if shutil.which("ffmpeg") is None:
        pytest.skip("ffmpeg executable is required for rendered v2 media flow test")

    source = tmp_path / "user-media" / "brook.mp4"
    _write_test_mp4(source)
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={
            "title": "Elijah And The Dry Brook",
            "prompt": "Elijah waits by a dry brook.",
            "visual_sources": [{"source_path": str(source), "kind": "video"}],
        },
    )
    provider = PlaceholderAssetProvider(video_provider=ImportedVideoProvider())

    result = PipelineOrchestrator(
        [
            EditorialStage(),
            ScriptStage(),
            SceneStage(),
            VoiceoverStage(),
            TimingStage(),
            VisualStage(),
            AssetStage(provider=provider),
            TemplateStage(),
            RenderStage(renderers={"ffmpeg": FFmpegV2Renderer()}, execute=True),
            AssemblyStage(require_rendered=True),
        ]
    ).run(context)

    video_asset = next(asset for asset in result.assets.assets if asset.kind == "video")
    video_artifact = result.artifact_registry.get(video_asset.asset_id)
    final_video = result.artifact_registry.get("assembly-final-video")

    assert video_asset.path == "cache/assets/video/visual-001.mp4"
    assert video_asset.metadata["provider"] == "imported_video"
    assert video_asset.metadata["imported"] is True
    assert video_asset.metadata["source_path"] == source.as_posix()
    assert video_artifact is not None
    assert video_artifact.path.read_bytes() == source.read_bytes()
    assert result.render is not None
    assert result.render.jobs[0].status == "rendered"
    assert result.render.jobs[0].metadata["renderer_message"] == "ffmpeg v2 segment rendered from visual-001.mp4"
    assert result.assembly is not None
    assert result.assembly.metadata["final_output_status"] == "assembled"
    assert final_video is not None
    assert final_video.path.exists()


def test_v2_imported_image_provider_falls_back_without_valid_source(tmp_path: Path) -> None:
    request = AssetRequest(
        request_id="visual-001",
        kind="image",
        scene_id="scene-001",
        metadata={"source_path": str(tmp_path / "missing.jpg")},
    )
    provider = ImportedImageProvider()
    output_path = tmp_path / "episode-001" / "cache" / "assets" / "image" / f"visual-001{provider.output_suffix(request)}"

    asset = provider.generate(request, output_path)

    assert output_path.name == "visual-001.png"
    assert output_path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    assert asset.metadata["provider"] == "imported_image"
    assert asset.metadata["fallback_provider"] == "deterministic_png"
    assert asset.metadata["import_fallback_reason"] == "source_unavailable_or_unsupported"
    assert asset.metadata["placeholder"] is True


def test_v2_imported_video_provider_falls_back_without_valid_source(tmp_path: Path) -> None:
    request = AssetRequest(
        request_id="visual-001",
        kind="video",
        scene_id="scene-001",
        metadata={"source_path": str(tmp_path / "missing.mp4")},
    )
    provider = ImportedVideoProvider()
    output_path = tmp_path / "episode-001" / "cache" / "assets" / "video" / f"visual-001{provider.output_suffix(request)}"

    asset = provider.generate(request, output_path)

    assert output_path.name == "visual-001.placeholder.txt"
    assert "asset_request_id: visual-001" in output_path.read_text(encoding="utf-8")
    assert asset.metadata["provider"] == "imported_video"
    assert asset.metadata["fallback_provider"] == "placeholder_video"
    assert asset.metadata["import_fallback_reason"] == "source_unavailable_or_unsupported"
    assert asset.metadata["placeholder"] is True


def test_v2_template_abstraction_supports_optional_static_templates() -> None:
    adapter = StaticTemplateAdapter()
    spec = adapter.inspect("documentary-photo-card")
    registry = TemplateRegistry().add(spec)
    report = adapter.check_compatibility(spec)

    assert spec.renderer == "static"
    assert spec.slots_by_kind("image")[0].slot_id == "image"
    assert spec.required_slots()[0].kind == "image"
    assert registry.get("documentary-photo-card") == spec
    assert registry.matching_tags(("ffmpeg-compatible",)) == (spec,)
    assert report.compatible is True
    assert report.errors == ()


def test_v2_template_abstraction_reports_renderer_mismatch() -> None:
    adapter = StaticTemplateAdapter()
    spec = TemplateSpec(
        template_id="ae-history-timeline",
        name="AE History Timeline",
        renderer="after_effects",
        supports_scene=True,
    )
    report = adapter.check_compatibility(spec)

    assert report.compatible is False
    assert report.errors[0].code == "renderer_mismatch"


def test_v2_after_effects_adapter_allows_planning_without_installation() -> None:
    adapter = AfterEffectsTemplateAdapter()
    spec = adapter.inspect("ae-history-timeline")
    report = adapter.check_compatibility(spec)

    assert spec.renderer == "after_effects"
    assert spec.metadata["requires_external_app"] is True
    assert report.compatible is True
    assert report.errors == ()
    assert report.issues[0].code == "after_effects_app_not_configured"


def test_v2_after_effects_adapter_can_require_installation(tmp_path: Path) -> None:
    missing_app = tmp_path / "AfterFX.exe"
    adapter = AfterEffectsTemplateAdapter(
        environment=AfterEffectsEnvironment(app_exe=missing_app),
        require_installed=True,
    )
    spec = adapter.inspect("ae-history-timeline")
    report = adapter.check_compatibility(spec)

    assert report.compatible is False
    assert {issue.code for issue in report.errors} == {"after_effects_app_missing", "aerender_missing"}


def test_v2_template_library_loads_registry_from_yaml(tmp_path: Path) -> None:
    library_path = tmp_path / "template.library.yaml"
    library_path.write_text(
        """
templates:
  - id: ae-history-timeline
    name: AE History Timeline
    renderer: after_effects
    tags: [history, timeline, after-effects]
    supports_scene: true
    slots:
      - id: headline
        kind: text
        required: false
      - id: photo
        kind: image
        label: Timeline photo
    metadata:
      requires_external_app: true
""".strip(),
        encoding="utf-8",
    )

    registry = load_template_registry((library_path,))
    spec = registry.get("ae-history-timeline")

    assert spec is not None
    assert spec.renderer == "after_effects"
    assert spec.tags == ("history", "timeline", "after-effects")
    assert spec.slots_by_kind("image")[0].slot_id == "photo"
    assert spec.metadata["requires_external_app"] is True


def test_v2_template_library_discovers_channel_and_episode_libraries(tmp_path: Path) -> None:
    channel = tmp_path / "channels" / "history"
    episode = channel / "videos" / "episode-001"
    channel_templates = channel / "templates"
    episode_templates = episode / "templates"
    channel_templates.mkdir(parents=True)
    episode_templates.mkdir(parents=True)
    channel_library = channel_templates / "template.library.yaml"
    episode_library = episode_templates / "template.library.yaml"
    channel_library.write_text("templates: []\n", encoding="utf-8")
    episode_library.write_text("templates: []\n", encoding="utf-8")

    assert discover_template_library_paths(episode) == (channel_library, episode_library)


def test_v2_copy_stage_creates_slot_safe_text_from_template_direction(tmp_path: Path) -> None:
    spec = TemplateSpec(
        template_id="doc-lower-third",
        name="Documentary Lower Third",
        renderer="static",
        slots=(
            TemplateSlot(slot_id="headline", kind="text", metadata={"max_chars": 16, "role": "lower_third"}),
        ),
        metadata={"role": "lower-third"},
    )
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="episode-001")
    scene = ScenePlan(
        scene_id="scene-001",
        title="The Dry Brook",
        narration="Elijah waits beside the dry brook.",
        metadata={"lower_third": "The Brook Runs Dry In The Wilderness"},
    )
    state = PipelineState(
        scenes=(scene,),
        template_direction=TemplateDirectionPlan(
            directions=(
                TemplateDirection(
                    scene_id="scene-001",
                    template_id="doc-lower-third",
                    renderer="static",
                    role="lower-third",
                ),
            )
        ),
    )

    result = CopyStage(registry=TemplateRegistry().add(spec)).run(context, state)

    assert result.copy is not None
    assert result.copy.items[0].slot_id == "headline"
    assert result.copy.items[0].role == "lower_third"
    assert result.copy.items[0].text == "The Brook Run..."
    assert len(result.copy.items[0].text) <= 16
    assert result.copy.items[0].metadata["truncated"] is True


def test_v2_copy_stage_can_use_copy_director_agent(tmp_path: Path) -> None:
    class _FakeCopyAgent:
        name = "fake_copy_director"
        role = "copy_director"

        def run(self, inputs: AgentInput) -> AgentResult:
            assert inputs.context["slot_max_chars"] == 20
            return AgentResult(confidence=0.91).with_intent(text="The Brook Runs Dry", role="lower_third")

    spec = TemplateSpec(
        template_id="doc-lower-third",
        name="Documentary Lower Third",
        renderer="static",
        slots=(TemplateSlot(slot_id="headline", kind="text", metadata={"max_chars": 20}),),
    )
    state = PipelineState(
        scenes=(ScenePlan(scene_id="scene-001", title="The Dry Brook", narration="Elijah waits."),),
        template_direction=TemplateDirectionPlan(
            directions=(TemplateDirection(scene_id="scene-001", template_id="doc-lower-third", renderer="static"),)
        ),
    )
    agents = AgentRegistry(agents={}).with_agent(_FakeCopyAgent())

    result = CopyStage(registry=TemplateRegistry().add(spec), agents=agents).run(
        PipelineContext(project_root=tmp_path / "episode-001", episode_id="episode-001"),
        state,
    )

    assert result.copy is not None
    assert result.copy.items[0].text == "The Brook Runs Dry"
    assert result.copy.items[0].source == "copy_director"
    assert result.copy.metadata["source"] == "copy_director"


def test_v2_copy_stage_rejects_overlong_agent_copy_and_falls_back(tmp_path: Path) -> None:
    class _OverlongCopyAgent:
        name = "overlong_copy_director"
        role = "copy_director"

        def run(self, inputs: AgentInput) -> AgentResult:
            return AgentResult(confidence=0.2).with_intent(
                text="This lower third is far too long for the template slot",
                role="lower_third",
            )

    spec = TemplateSpec(
        template_id="doc-lower-third",
        name="Documentary Lower Third",
        renderer="static",
        slots=(TemplateSlot(slot_id="headline", kind="text", metadata={"max_chars": 14, "role": "lower_third"}),),
    )
    state = PipelineState(
        scenes=(
            ScenePlan(
                scene_id="scene-001",
                title="The Dry Brook",
                narration="Elijah waits.",
                metadata={"lower_third": "Dry Brook"},
            ),
        ),
        template_direction=TemplateDirectionPlan(
            directions=(TemplateDirection(scene_id="scene-001", template_id="doc-lower-third", renderer="static"),)
        ),
    )
    agents = AgentRegistry(agents={}).with_agent(_OverlongCopyAgent())

    result = CopyStage(registry=TemplateRegistry().add(spec), agents=agents).run(
        PipelineContext(project_root=tmp_path / "episode-001", episode_id="episode-001"),
        state,
    )

    assert result.copy is not None
    assert result.copy.items[0].text == "Dry Brook"
    assert result.copy.items[0].source == "deterministic"
    assert result.copy.metadata["agent_diagnostics"][0]["role"] == "copy_director"


def test_v2_copy_stage_repairs_weak_duplicate_copy_and_records_quality(tmp_path: Path) -> None:
    class _DuplicateCopyAgent:
        name = "duplicate_copy_director"
        role = "copy_director"

        def run(self, inputs: AgentInput) -> AgentResult:
            return AgentResult(confidence=0.4).with_intent(
                text="Elijah waits beside the dry brook.",
                role="lower_third",
            )

    spec = TemplateSpec(
        template_id="doc-lower-third",
        name="Documentary Lower Third",
        renderer="static",
        slots=(TemplateSlot(slot_id="headline", kind="text", metadata={"max_chars": 42, "role": "lower_third"}),),
    )
    state = PipelineState(
        scenes=(
            ScenePlan(
                scene_id="scene-001",
                title="The Dry Brook",
                narration="Elijah waits beside the dry brook.",
                metadata={"lower_third": "The Brook Runs Dry"},
            ),
        ),
        template_direction=TemplateDirectionPlan(
            directions=(TemplateDirection(scene_id="scene-001", template_id="doc-lower-third", renderer="static"),)
        ),
    )

    result = CopyStage(
        registry=TemplateRegistry().add(spec),
        agents=AgentRegistry(agents={}).with_agent(_DuplicateCopyAgent()),
    ).run(PipelineContext(project_root=tmp_path / "episode-001", episode_id="episode-001"), state)

    copy = result.copy.items[0]  # type: ignore[union-attr]
    assert copy.text == "The Brook Runs Dry"
    assert copy.metadata["repaired"] is True
    assert copy.metadata["repair_reason"] == "duplicates_narration"
    assert copy.metadata["quality_status"] == "approved"
    assert result.copy.metadata["repair_count"] == 1  # type: ignore[union-attr]
    assert result.copy.metadata["weak_copy_count"] == 0  # type: ignore[union-attr]
    assert {"source": "selected", "text": "The Brook Runs Dry"} in copy.metadata["variants"]


def test_v2_copy_stage_keeps_auditable_weak_copy_when_repair_cannot_improve(tmp_path: Path) -> None:
    spec = TemplateSpec(
        template_id="minimal-title",
        name="Minimal Title",
        renderer="static",
        slots=(TemplateSlot(slot_id="headline", kind="text", metadata={"max_chars": 12}),),
    )
    state = PipelineState(
        scenes=(ScenePlan(scene_id="scene-001", title="Untitled", narration="Untitled"),),
        template_direction=TemplateDirectionPlan(
            directions=(TemplateDirection(scene_id="scene-001", template_id="minimal-title", renderer="static"),)
        ),
    )

    result = CopyStage(registry=TemplateRegistry().add(spec)).run(
        PipelineContext(project_root=tmp_path / "episode-001", episode_id="episode-001"),
        state,
    )

    copy = result.copy.items[0]  # type: ignore[union-attr]
    assert copy.metadata["quality_status"] == "weak"
    assert "generic_placeholder" in copy.metadata["quality_findings"]
    assert result.copy.metadata["weak_copy_count"] == 1  # type: ignore[union-attr]


def test_v2_template_stage_uses_copy_plan_for_text_slots(tmp_path: Path) -> None:
    spec = TemplateSpec(
        template_id="doc-lower-third",
        name="Documentary Lower Third",
        renderer="static",
        slots=(
            TemplateSlot(slot_id="headline", kind="text"),
            TemplateSlot(slot_id="photo", kind="image"),
        ),
    )
    state = PipelineState(
        scenes=(ScenePlan(scene_id="scene-001", title="Scene Title", narration="Elijah waits."),),
        copy=CopyPlan(
            items=(
                CopyItem(
                    copy_id="copy-scene-001-headline",
                    scene_id="scene-001",
                    slot_id="headline",
                    text="The Brook Runs Dry",
                    role="lower_third",
                    confidence=0.9,
                ),
            )
        ),
        assets=AssetPlan(
            assets=(
                AssetRef(
                    asset_id="visual-001",
                    kind="image",
                    path="cache/assets/image/visual-001.png",
                    scene_id="scene-001",
                ),
            )
        ),
    )

    result = TemplateStage(registry=TemplateRegistry().add(spec)).run(
        PipelineContext(project_root=tmp_path / "episode-001", episode_id="episode-001"),
        state,
    )

    fill = next(item for item in result.templates.assignments[0].slot_fills if item.slot_id == "headline")  # type: ignore[union-attr]
    assert fill.value == "The Brook Runs Dry"
    assert fill.confidence == 0.9
    assert result.templates.assignments[0].metadata["copy_used_slot_ids"] == ("headline",)  # type: ignore[union-attr]


def test_v2_template_stage_assigns_static_fallback_templates(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={
            "title": "Elijah And The Dry Brook",
            "prompt": "Elijah is sent to a dry brook.\nThe brook runs out and a new command arrives.",
            "tone": "cinematic documentary",
        },
    )

    result = PipelineOrchestrator(
        [
            EditorialStage(),
            ScriptStage(),
            SceneStage(),
            VoiceoverStage(),
            TimingStage(),
            VisualStage(),
            SoundStage(),
            AssetStage(),
            TemplateStage(),
        ]
    ).run(context)

    assert result.templates is not None
    assert len(result.templates.assignments) == len(result.scenes)
    assert result.templates.fallback_renderer == "ffmpeg"
    assert result.templates.metadata["optional"] is True

    first = result.templates.assignments[0]
    image_fill = next(fill for fill in first.slot_fills if fill.kind == "image")
    title_fill = next(fill for fill in first.slot_fills if fill.kind == "text")
    audio_fill = next(fill for fill in first.slot_fills if fill.kind == "audio")

    assert first.template_id == "documentary-photo-card"
    assert first.renderer == "static"
    assert image_fill.value == "cache/assets/image/visual-001.png"
    assert title_fill.value == result.scenes[0].title
    assert audio_fill.value == "cache/assets/voiceover/voiceover.fake.txt"
    assert result.template_usage is not None
    assert result.template_usage.metadata["renderer_neutral"] is True
    assert result.template_usage.usages[0].template_id == first.template_id
    assert result.template_usage.usages[0].renderer == first.renderer


def test_v2_template_stage_creates_clip_level_template_usage_plan(tmp_path: Path) -> None:
    spec = TemplateSpec(
        template_id="doc-lower-third",
        name="Documentary Lower Third",
        renderer="static",
        tags=("lower-third", "documentary"),
        slots=(
            TemplateSlot(slot_id="headline", kind="text"),
            TemplateSlot(slot_id="photo", kind="image"),
        ),
        metadata={
            "role": "lower-third",
            "repeatable": True,
            "composition_hints": ("leave lower left clear",),
        },
    )
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="episode-001")
    scene = ScenePlan(
        scene_id="scene-001",
        title="The Dry Brook",
        narration="Elijah waits beside the dry brook.",
        desired_template_tags=("lower-third",),
    )
    state = PipelineState(
        scenes=(scene,),
        clips=ClipPlan(
            clips=(
                Clip(
                    clip_id="scene-001-clip-01",
                    scene_id="scene-001",
                    start_sec=0.0,
                    end_sec=4.0,
                    template_role="lower-third",
                    motion_style="slow_push",
                ),
            )
        ),
        assets=AssetPlan(
            assets=(
                AssetRef(
                    asset_id="visual-001",
                    kind="image",
                    path="cache/assets/image/visual-001.png",
                    scene_id="scene-001",
                ),
            )
        ),
    )

    result = TemplateStage(registry=TemplateRegistry().add(spec)).run(context, state)

    assert result.templates is not None
    assert result.templates.assignments[0].metadata["template_role"] == "lower-third"
    assert result.templates.assignments[0].metadata["template_repeatable"] is True
    assert result.templates.assignments[0].metadata["template_composition_hints"] == ("leave lower left clear",)
    assert result.template_usage is not None
    assert result.template_usage.metadata["clip_usage_count"] == 1
    clip_usage = next(usage for usage in result.template_usage.usages if usage.clip_id == "scene-001-clip-01")
    assert clip_usage.role == "lower-third"
    assert clip_usage.slot_ids == ("headline", "photo")
    assert clip_usage.metadata["clip_duration_sec"] == 4.0
    assert result.template_usage.metadata["template_roles"][0]["role"] == "lower-third"


def test_v2_template_stage_loads_episode_template_library(tmp_path: Path) -> None:
    episode = tmp_path / "episode-001"
    templates_dir = episode / "templates"
    templates_dir.mkdir(parents=True)
    (templates_dir / "template.library.yaml").write_text(
        """
templates:
  - id: ae-history-timeline
    name: AE History Timeline
    renderer: after_effects
    tags: [history, timeline]
    slots:
      - id: headline
        kind: text
      - id: photo
        kind: image
""".strip(),
        encoding="utf-8",
    )
    context = PipelineContext(project_root=episode, episode_id="ep-001")
    scene = ScenePlan(
        scene_id="scene-001",
        title="The War Timeline",
        narration="The conflict widened in 1945.",
        role="timeline",
        desired_template_tags=("history", "timeline"),
    )
    state = PipelineState(scenes=(scene,))

    result = TemplateStage().run(context, state)

    assert result.templates is not None
    assert result.templates.metadata["template_count"] == 1
    assert result.templates.assignments[0].template_id == "ae-history-timeline"
    assert result.templates.assignments[0].renderer == "after_effects"


def test_v2_template_stage_defaults_to_safe_static_template_even_when_ae_tags_match(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    scene = ScenePlan(
        scene_id="scene-001",
        title="The War Timeline",
        narration="The conflict widened in 1945.",
        role="timeline",
        desired_template_tags=("history", "timeline"),
    )
    static = StaticTemplateAdapter().inspect("documentary-photo-card")
    ae = TemplateSpec(
        template_id="ae-history-timeline",
        name="AE History Timeline",
        renderer="after_effects",
        slots=(
            TemplateSlot(slot_id="headline", kind="text", label="Headline"),
            TemplateSlot(slot_id="photo", kind="image", label="Timeline photo"),
        ),
        tags=("after-effects", "history", "timeline"),
        supports_scene=True,
        metadata={"requires_external_app": True},
    )
    registry = TemplateRegistry().add(static).add(ae)
    assets = AssetPlan(
        assets=(
            AssetRef(
                asset_id="visual-001",
                kind="image",
                path="cache/assets/image/visual-001.png",
                scene_id=scene.scene_id,
            ),
        )
    )
    state = PipelineState(scenes=(scene,), assets=assets)

    result = TemplateStage(registry=registry).run(context, state)

    assert result.templates is not None
    assignment = result.templates.assignments[0]
    assert assignment.template_id == "documentary-photo-card"
    assert assignment.renderer == "static"
    assert "renderer preference: static" in assignment.reason
    assert result.templates.metadata["routing"] == "scored"
    assert assignment.metadata["route_score"] > 0
    assert assignment.metadata["selection_kind"] == "scored"
    assert assignment.metadata["renderer_preference"] == ("static", "ffmpeg", "after_effects", "remotion")
    assert assignment.metadata["candidate_template_ids"] == ("documentary-photo-card", "ae-history-timeline")
    explanation = assignment.metadata["routing_explanation"]
    assert explanation["selection_kind"] == "scored"
    assert explanation["selected_template_id"] == "documentary-photo-card"
    assert explanation["renderer_preference"] == ("static", "ffmpeg", "after_effects", "remotion")
    assert explanation["creative_director_override"] is False
    assert explanation["candidates"][0]["template_id"] == "documentary-photo-card"
    assert explanation["candidates"][0]["rank"] == 1
    assert "renderer preference: static" in explanation["candidates"][0]["reasons"]
    assert explanation["candidates"][1]["template_id"] == "ae-history-timeline"
    assert assignment.metadata["required_slot_ids"] == ("image",)
    assert assignment.metadata["slot_kinds"] == {"image": "image", "title": "text", "voiceover": "audio"}
    assert assignment.metadata["filled_slot_ids"] == ("image", "title")
    assert assignment.metadata["missing_required_slot_ids"] == ()


def test_v2_template_stage_can_prefer_after_effects_when_renderer_policy_allows_it(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    scene = ScenePlan(
        scene_id="scene-001",
        title="The War Timeline",
        narration="The conflict widened in 1945.",
        role="timeline",
        desired_template_tags=("history", "timeline"),
    )
    static = StaticTemplateAdapter().inspect("documentary-photo-card")
    ae = TemplateSpec(
        template_id="ae-history-timeline",
        name="AE History Timeline",
        renderer="after_effects",
        slots=(TemplateSlot(slot_id="headline", kind="text"),),
        tags=("after-effects", "history", "timeline"),
        supports_scene=True,
    )
    registry = TemplateRegistry().add(static).add(ae)
    state = PipelineState(scenes=(scene,))

    result = TemplateStage(
        registry=registry,
        renderer_preference=("after_effects", "static", "ffmpeg", "remotion"),
    ).run(context, state)

    assignment = result.templates.assignments[0]
    assert assignment.template_id == "ae-history-timeline"
    assert assignment.renderer == "after_effects"
    assert "renderer preference: after_effects" in assignment.reason
    assert assignment.metadata["candidate_template_ids"] == ("ae-history-timeline", "documentary-photo-card")
    assert assignment.metadata["routing_explanation"]["renderer_preference"] == (
        "after_effects",
        "static",
        "ffmpeg",
        "remotion",
    )
    assert assignment.metadata["routing_explanation"]["selected_renderer"] == "after_effects"


def test_v2_template_stage_allows_explicit_creative_director_ae_template_override(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    scene = ScenePlan(scene_id="scene-001", title="The War Timeline", narration="The conflict widened.")
    static = StaticTemplateAdapter().inspect("documentary-photo-card")
    ae = TemplateSpec(
        template_id="ae-history-timeline",
        name="AE History Timeline",
        renderer="after_effects",
        slots=(TemplateSlot(slot_id="headline", kind="text"),),
        tags=("after-effects", "history", "timeline"),
    )
    agent = _FakeCreativeAgent({"preferred_template_id": "ae-history-timeline", "reason": "Use the AE opener."})
    registry = TemplateRegistry().add(static).add(ae)

    result = TemplateStage(
        registry=registry,
        agents=AgentRegistry(agents={}).with_agent(agent),
    ).run(context, PipelineState(scenes=(scene,)))

    assignment = result.templates.assignments[0]
    assert assignment.template_id == "ae-history-timeline"
    assert assignment.renderer == "after_effects"
    assert assignment.reason == "Use the AE opener."
    assert assignment.metadata["creative_director"]["preferred_template_id"] == "ae-history-timeline"
    assert assignment.metadata["selection_kind"] == "creative_director_preferred"
    assert assignment.metadata["routing_explanation"]["selection_kind"] == "creative_director_preferred"
    assert assignment.metadata["routing_explanation"]["creative_director_override"] is True
    assert assignment.metadata["routing_explanation"]["creative_director_preferred_template_id"] == "ae-history-timeline"


def test_v2_template_stage_records_missing_required_slots(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    scene = ScenePlan(scene_id="scene-001", title="The War Timeline", narration="The conflict widened.")
    spec = TemplateSpec(
        template_id="image-required",
        name="Image Required",
        renderer="static",
        slots=(
            TemplateSlot(slot_id="headline", kind="text", required=True),
            TemplateSlot(slot_id="photo", kind="image", required=True),
            TemplateSlot(slot_id="subtitle", kind="text", required=False),
        ),
    )
    state = PipelineState(scenes=(scene,))

    result = TemplateStage(registry=TemplateRegistry().add(spec)).run(context, state)

    assignment = result.templates.assignments[0]
    assert assignment.metadata["required_slot_ids"] == ("headline", "photo")
    assert assignment.metadata["optional_slot_ids"] == ("subtitle",)
    assert assignment.metadata["slot_kinds"] == {"headline": "text", "photo": "image", "subtitle": "text"}
    assert assignment.metadata["filled_slot_ids"] == ("headline", "subtitle")
    assert assignment.metadata["missing_required_slot_ids"] == ("photo",)
    assert assignment.metadata["missing_optional_slot_ids"] == ()


def test_v2_template_stage_uses_creative_director_preferred_template(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    scene = ScenePlan(scene_id="scene-001", title="The War Timeline", narration="The conflict widened.")
    static = StaticTemplateAdapter().inspect("documentary-photo-card")
    timeline = TemplateSpec(
        template_id="war-timeline",
        name="War Timeline",
        renderer="static",
        slots=(TemplateSlot(slot_id="photo", kind="image", required=False),),
        tags=("timeline", "history"),
    )
    agent = _FakeCreativeAgent({"template_id": "war-timeline", "reason": "Timeline grammar fits this scene."})
    registry = TemplateRegistry().add(static).add(timeline)
    state = PipelineState(scenes=(scene,))

    result = TemplateStage(
        registry=registry,
        agents=AgentRegistry(agents={}).with_agent(agent),
    ).run(context, state)

    assignment = result.templates.assignments[0]
    assert agent.calls == 1
    assert assignment.template_id == "war-timeline"
    assert assignment.reason == "Timeline grammar fits this scene."
    assert assignment.metadata["creative_director"]["used"] is True
    assert assignment.metadata["creative_director"]["preferred_template_id"] == "war-timeline"
    assert assignment.metadata["creative_director"]["confidence"] == 0.86
    assert assignment.metadata["creative_director"]["agent_role"] == "creative_director"


def test_v2_template_stage_rejects_empty_creative_director_recommendation(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    scene = ScenePlan(scene_id="scene-001", title="The War Timeline", narration="The conflict widened.")
    static = StaticTemplateAdapter().inspect("documentary-photo-card")
    timeline = TemplateSpec(
        template_id="war-timeline",
        name="War Timeline",
        renderer="static",
        slots=(TemplateSlot(slot_id="photo", kind="image", required=False),),
        tags=("timeline", "history"),
    )
    agent = _FakeCreativeAgent({})
    registry = TemplateRegistry().add(static).add(timeline)

    result = TemplateStage(
        registry=registry,
        agents=AgentRegistry(agents={}).with_agent(agent),
    ).run(context, PipelineState(scenes=(scene,)))

    assignment = result.templates.assignments[0]
    assert assignment.metadata["creative_director"]["used"] is False
    assert assignment.template_id in {"documentary-photo-card", "war-timeline"}


def test_v2_template_stage_uses_creative_director_tags_when_template_id_missing(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    scene = ScenePlan(scene_id="scene-001", title="The War Timeline", narration="The conflict widened.")
    static = StaticTemplateAdapter().inspect("documentary-photo-card")
    timeline = TemplateSpec(
        template_id="war-timeline",
        name="War Timeline",
        renderer="static",
        slots=(TemplateSlot(slot_id="photo", kind="image", required=False),),
        tags=("timeline", "history"),
    )
    agent = _FakeCreativeAgent({"preferred_template_id": "missing-template", "preferred_tags": ["timeline"]})
    registry = TemplateRegistry().add(static).add(timeline)
    state = PipelineState(scenes=(scene,))

    result = TemplateStage(
        registry=registry,
        agents=AgentRegistry(agents={}).with_agent(agent),
    ).run(context, state)

    assignment = result.templates.assignments[0]
    assert assignment.template_id == "war-timeline"
    assert "matched creative director tags: timeline" in assignment.reason
    assert assignment.metadata["creative_director"]["preferred_template_id"] == "missing-template"


def test_v2_template_stage_ignores_creative_director_avoid_template_ids(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    scene = ScenePlan(
        scene_id="scene-001",
        title="The War Timeline",
        narration="The conflict widened.",
        desired_template_tags=("timeline",),
    )
    timeline = TemplateSpec(
        template_id="war-timeline",
        name="War Timeline",
        renderer="static",
        tags=("timeline",),
        slots=(TemplateSlot(slot_id="photo", kind="image", required=False),),
    )
    fallback = TemplateSpec(
        template_id="fallback-card",
        name="Fallback Card",
        renderer="static",
        tags=("documentary",),
        slots=(TemplateSlot(slot_id="photo", kind="image", required=False),),
    )
    agent = _FakeCreativeAgent({"preferred_tags": ["timeline"], "avoid_template_ids": ["war-timeline"]})
    registry = TemplateRegistry().add(timeline).add(fallback)
    state = PipelineState(scenes=(scene,))

    result = TemplateStage(
        registry=registry,
        agents=AgentRegistry(agents={}).with_agent(agent),
    ).run(context, state)

    assignment = result.templates.assignments[0]
    assert assignment.template_id == "fallback-card"
    assert "war-timeline" not in assignment.metadata["candidate_template_ids"]


def test_v2_production_pipeline_options_pass_agents_to_template_stage(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={
            "title": "The War Timeline",
            "prompt": "The conflict widened in 1945.",
        },
    )
    templates_dir = context.project.root / "templates"
    templates_dir.mkdir(parents=True)
    (templates_dir / "template.library.yaml").write_text(
        "templates:\n"
        "  - id: war-timeline\n"
        "    renderer: static\n"
        "    tags: [timeline]\n"
        "    slots:\n"
        "      - id: photo\n"
        "        kind: image\n"
        "        required: false\n",
        encoding="utf-8",
    )
    agent = _FakeCreativeAgent({"preferred_template_id": "war-timeline"})
    agents = AgentRegistry(agents={}).with_agent(agent)

    result = run_production_pipeline(
        context,
        options=ProductionPipelineOptions(agents=agents, include_review=False),
    )

    assert agent.calls == 1
    assert result.templates is not None
    assert result.templates.assignments[0].template_id == "war-timeline"
    assert result.templates.assignments[0].metadata["creative_director"]["used"] is True
    assert result.templates.metadata["creative_director_used_count"] == 1
    assert result.templates.metadata["creative_director_recommended_count"] == 1
    assert result.templates.metadata["creative_director_avoided_template_count"] == 0


def test_v2_standard_production_pipeline_starts_with_production_brief() -> None:
    stages = build_production_stages(ProductionPipelineOptions(include_review=False))
    names = tuple(stage.name for stage in stages)

    assert tuple(stage.name for stage in stages[:6]) == (
        "research",
        "production_brief",
        "brief_research",
        "retention",
        "editorial",
        "script",
    )
    assert names[6:11] == ("script_quality", "scene", "source_grounding_repair", "evidence_binder", "plan_quality")
    assert "clip_planning" in names
    assert names[11:15] == ("voiceover_direction", "voiceover", "timing", "clip_planning")
    assert names[15:19] == ("template_direction", "copy", "visual", "character_reference")
    assert names[19:22] == ("continuity", "sound", "asset_decisions")
    assert names.index("template_timing") == names.index("render") - 1


def test_v2_render_stage_blocks_unavailable_template_renderer(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    scene = ScenePlan(scene_id="scene-001", title="The War Timeline", narration="The conflict widened.")
    assignment = TemplateAssignment(
        assignment_id="template-scene-001",
        scene_id=scene.scene_id,
        template_id="ae-history-timeline",
        renderer="after_effects",
        slot_fills=(
            TemplateSlotFill(slot_id="headline", kind="text", value="The War Timeline", confidence=0.8),
            TemplateSlotFill(slot_id="photo", kind="image", value="cache/assets/image/visual-001.png", asset_id="visual-001"),
        ),
    )
    state = PipelineState(
        scenes=(scene,),
        timing=TimingPlan(duration_sec=5.0),
        templates=TemplatePlan(assignments=(assignment,)),
    )

    result = RenderStage(available_renderers=("ffmpeg",), unavailable_renderer_policy="block").run(context, state)

    assert result.render is not None
    job = result.render.jobs[0]
    assert job.renderer == "after_effects"
    assert job.status == "blocked"
    assert job.metadata["blocked_reason"] == "renderer_unavailable"
    assert job.metadata["unavailable_renderer"] == "after_effects"
    assert job.metadata["template_renderer"] == "after_effects"
    assert job.metadata["template_scope"] == "scene"
    assert job.metadata["template_slots"][0]["slot_id"] == "headline"
    assert job.metadata["template_slots"][1]["asset_id"] == "visual-001"
    assert job.metadata["template_routing_explanation"] == {}


def test_v2_render_stage_can_fallback_when_template_renderer_is_unavailable(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    scene = ScenePlan(scene_id="scene-001", title="The War Timeline", narration="The conflict widened.")
    assignment = TemplateAssignment(
        assignment_id="template-scene-001",
        scene_id=scene.scene_id,
        template_id="ae-history-timeline",
        renderer="after_effects",
    )
    state = PipelineState(
        scenes=(scene,),
        timing=TimingPlan(duration_sec=5.0),
        templates=TemplatePlan(assignments=(assignment,)),
    )

    result = RenderStage(available_renderers=("ffmpeg",), unavailable_renderer_policy="fallback").run(context, state)

    assert result.render is not None
    job = result.render.jobs[0]
    assert job.renderer == "ffmpeg"
    assert job.status == "ready"
    assert job.metadata["requested_renderer"] == "after_effects"
    assert job.metadata["fallback_renderer"] == "ffmpeg"
    assert job.metadata["fallback_reason"] == "requested_renderer_unavailable"


def test_v2_template_timing_stage_repeats_ae_template_slots_over_voice_timed_clips(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    scene = ScenePlan(scene_id="scene-001", title="The Timeline", narration="One. Two. Three.")
    clips = (
        Clip(clip_id="clip-001", scene_id=scene.scene_id, start_sec=0.0, end_sec=2.0),
        Clip(clip_id="clip-002", scene_id=scene.scene_id, start_sec=2.0, end_sec=4.0),
        Clip(clip_id="clip-003", scene_id=scene.scene_id, start_sec=4.0, end_sec=6.0),
    )
    assets = tuple(
        AssetRef(
            asset_id=f"visual-{index:03d}",
            kind="image",
            path=f"cache/assets/image/visual-{index:03d}.png",
            scene_id=scene.scene_id,
            metadata={"clip_id": clip.clip_id},
        )
        for index, clip in enumerate(clips, 1)
    )
    assignment = TemplateAssignment(
        assignment_id="template-scene-001",
        scene_id=scene.scene_id,
        template_id="photo-slideshow",
        renderer="after_effects",
        slot_fills=(
            TemplateSlotFill(slot_id="image_1", kind="image", value="placeholder-1.png", asset_id="placeholder-1"),
            TemplateSlotFill(slot_id="image_2", kind="image", value="placeholder-2.png", asset_id="placeholder-2"),
        ),
        metadata={
            "entry_comp": "Render me!",
            "slot_timings": {
                "image_1": {"start_sec": 0.0, "end_sec": 2.0},
                "image_2": {"start_sec": 2.0, "end_sec": 4.0},
            },
        },
    )
    state = PipelineState(
        scenes=(scene,),
        clips=ClipPlan(clips=clips),
        assets=AssetPlan(assets=assets),
        templates=TemplatePlan(assignments=(assignment,)),
    )

    result = TemplateTimingStage().run(context, state)

    assert result.template_timing is not None
    assert len(result.template_timing.chunks) == 2
    first, second = result.template_timing.chunks
    assert first.clip_ids == ("clip-001", "clip-002")
    assert first.start_sec == 0.0
    assert first.end_sec == 4.0
    assert first.slot_fills[0].asset_id == "visual-001"
    assert first.slot_fills[0].voice_start_sec == 0.0
    assert first.slot_fills[0].template_end_sec == 2.0
    assert second.clip_ids == ("clip-003",)
    assert second.slot_fills[0].asset_id == "visual-003"
    assert second.metadata["template_timing_strategy"] == "repeat_template_grammar"


def test_v2_render_stage_creates_after_effects_jobs_from_template_timing_chunks(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    scene = ScenePlan(scene_id="scene-001", title="The Timeline", narration="One. Two.")
    assignment = TemplateAssignment(
        assignment_id="template-scene-001",
        scene_id=scene.scene_id,
        template_id="photo-slideshow",
        renderer="after_effects",
        metadata={"entry_comp": "Render me!"},
    )
    chunks = (
        TemplateTimingChunk(
            chunk_id="scene-001-ae-chunk-001",
            scene_id=scene.scene_id,
            template_id=assignment.template_id,
            renderer="after_effects",
            assignment_id=assignment.assignment_id,
            render_comp="Render me!",
            start_sec=0.0,
            end_sec=3.0,
            clip_ids=("clip-001",),
            repeat_index=1,
            slot_fills=(
                TemplateTimingSlotFill(
                    slot_id="image_1",
                    kind="image",
                    value="cache/assets/image/visual-001.png",
                    asset_id="visual-001",
                    clip_id="clip-001",
                    voice_start_sec=0.0,
                    voice_end_sec=3.0,
                ),
            ),
        ),
        TemplateTimingChunk(
            chunk_id="scene-001-ae-chunk-002",
            scene_id=scene.scene_id,
            template_id=assignment.template_id,
            renderer="after_effects",
            assignment_id=assignment.assignment_id,
            render_comp="Render me!",
            start_sec=3.0,
            end_sec=6.0,
            clip_ids=("clip-002",),
            repeat_index=2,
            slot_fills=(
                TemplateTimingSlotFill(
                    slot_id="image_1",
                    kind="image",
                    value="cache/assets/image/visual-002.png",
                    asset_id="visual-002",
                    clip_id="clip-002",
                    voice_start_sec=3.0,
                    voice_end_sec=6.0,
                ),
            ),
        ),
    )
    state = PipelineState(
        scenes=(scene,),
        timing=TimingPlan(duration_sec=6.0),
        templates=TemplatePlan(assignments=(assignment,)),
        template_timing=TemplateTimingPlan(chunks=chunks),
    )

    result = RenderStage(available_renderers=("after_effects",), unavailable_renderer_policy="block").run(context, state)

    assert result.render is not None
    assert len(result.render.jobs) == 2
    first, second = result.render.jobs
    assert first.renderer == "after_effects"
    assert first.duration_sec == 3.0
    assert first.output_path.endswith("scene-001-ae-chunk-001.after_effects.mp4")
    assert first.input_asset_ids == ("visual-001",)
    assert first.metadata["template_timing_chunk_id"] == "scene-001-ae-chunk-001"
    assert first.metadata["template_slots"][0]["clip_id"] == "clip-001"
    assert second.metadata["template_timing_repeat_index"] == 2


def test_v2_production_mode_policy_prefers_safe_ffmpeg_defaults() -> None:
    policy = production_policy_for_options(ProductionPipelineOptions(production_mode="ffmpeg"), renderers={})

    assert policy.mode == "ffmpeg"
    assert policy.renderer_preference[:2] == ("static", "ffmpeg")
    assert policy.available_renderers == ("ffmpeg",)
    assert policy.unavailable_renderer_policy == "fallback"


def test_v2_production_mode_policy_blocks_missing_after_effects_renderer() -> None:
    policy = production_policy_for_options(ProductionPipelineOptions(production_mode="after_effects"), renderers={})

    assert policy.mode == "after_effects"
    assert policy.renderer_preference[0] == "after_effects"
    assert policy.available_renderers == ()
    assert policy.unavailable_renderer_policy == "block"


def test_v2_production_stages_register_after_effects_shell_only_when_requested() -> None:
    without_shell = production_stage_by_name(ProductionPipelineOptions(production_mode="after_effects"))["render"]
    with_shell = production_stage_by_name(
        ProductionPipelineOptions(production_mode="after_effects", use_after_effects_renderer_shell=True)
    )["render"]

    assert isinstance(without_shell, RenderStage)
    assert isinstance(with_shell, RenderStage)
    assert "after_effects" not in without_shell.available_renderers
    assert "after_effects" in with_shell.available_renderers
    assert "after_effects" not in (without_shell.renderers or {})
    assert isinstance((with_shell.renderers or {})["after_effects"], AfterEffectsV2Renderer)


def test_v2_production_stages_can_register_executable_after_effects_renderer() -> None:
    stage = production_stage_by_name(
        ProductionPipelineOptions(
            production_mode="after_effects",
            use_after_effects_renderer_shell=True,
            execute_after_effects_renderer=True,
        )
    )["render"]

    assert isinstance(stage, RenderStage)
    renderer = (stage.renderers or {})["after_effects"]
    assert isinstance(renderer, AfterEffectsV2Renderer)
    assert renderer.executable is True


def test_v2_production_mode_policy_allows_hybrid_fallback() -> None:
    policy = production_policy_for_options(ProductionPipelineOptions(production_mode="hybrid"), renderers={})

    assert policy.mode == "hybrid"
    assert policy.renderer_preference[0] == "after_effects"
    assert policy.available_renderers == ("ffmpeg",)
    assert policy.unavailable_renderer_policy == "fallback"


def test_v2_production_pipeline_after_effects_shell_fails_with_handoff(tmp_path: Path) -> None:
    templates_dir = tmp_path / "episode-001" / "templates"
    templates_dir.mkdir(parents=True)
    (templates_dir / "template.library.yaml").write_text(
        "templates:\n"
        "  - id: ae-history-timeline\n"
        "    renderer: after_effects\n"
        "    tags: [documentary]\n"
        "    slots:\n"
        "      - id: headline\n"
        "        kind: text\n"
        "      - id: photo\n"
        "        kind: image\n",
        encoding="utf-8",
    )
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={
            "title": "Elijah And The Dry Brook",
            "prompt": "Elijah waits by a dry brook.",
            "production_mode": "after_effects",
        },
    )

    result = run_production_pipeline(
        context,
        options=ProductionPipelineOptions(
            production_mode="after_effects",
            execute_render=True,
            include_review=False,
            use_after_effects_renderer_shell=True,
        ),
    )

    assert result.render is not None
    job = result.render.jobs[0]
    assert job.renderer == "after_effects"
    assert job.status == "failed"
    assert "nexrender execution is not enabled" in job.metadata["renderer_message"]
    assert job.output_path.endswith(".handoff.json")
    handoff = json.loads((context.project.root / job.output_path).read_text(encoding="utf-8"))
    assert handoff["renderer"] == "after_effects"
    assert handoff["engine"] == "nexrender"
    assert handoff["template_id"] == "ae-history-timeline"
    assert handoff["failure_code"] == "nexrender_execution_not_enabled"
    assert handoff["execution_supported"] is False


def test_v2_review_stage_fails_blocked_render_jobs(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    render = RenderPlan(
        jobs=(
            RenderJob(
                job_id="render-scene-001",
                renderer="after_effects",
                scene_id="scene-001",
                output_path="cache/renders/scene-001.after_effects.txt",
                duration_sec=5.0,
                status="blocked",
                metadata={"blocked_reason": "renderer_unavailable"},
            ),
        )
    )
    state = PipelineState(render=render)

    result = ReviewStage().run(context, state)

    assert result.review is not None
    assert result.review.passed is False
    assert any(finding.message == "Render job render-scene-001 is blocked." for finding in result.review.findings)


def test_v2_renderer_contract_renders_one_planned_job(tmp_path: Path) -> None:
    job = RenderJob(
        job_id="render-scene-001",
        renderer="fake",
        scene_id="scene-001",
        output_path="cache/renders/scene-001.fake.txt",
        duration_sec=4.2,
        template_assignment_id="template-scene-001",
        input_asset_ids=("visual-001", "voiceover-main"),
        status="ready",
    )
    renderer = FakeV2Renderer()
    request = RenderJobRequest(
        job=job,
        context=RendererContext(project_root=tmp_path / "episode-001", artifacts={}),
    )

    result = renderer.render_job(request)

    assert result.success is True
    assert result.job_id == job.job_id
    assert result.output_path.exists()
    assert "FAKE_V2_RENDER" in result.output_path.read_text(encoding="utf-8")


def test_v2_ffmpeg_renderer_consumes_planned_job(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    job = RenderJob(
        job_id="render-scene-001",
        renderer="ffmpeg",
        scene_id="scene-001",
        output_path="cache/renders/scene-001.ffmpeg.mp4",
        duration_sec=4.2,
        template_assignment_id="template-scene-001",
        input_asset_ids=("visual-001", "voiceover-main"),
        status="ready",
    )
    commands: list[list[str]] = []

    class _Completed:
        returncode = 0
        stderr = ""

    def _fake_run(cmd, capture_output, text):
        commands.append(cmd)
        Path(cmd[-1]).write_bytes(b"fake mp4")
        return _Completed()

    monkeypatch.setattr("obify.renderers.ffmpeg.v2.subprocess.run", _fake_run)
    renderer = FFmpegV2Renderer(ffmpeg_exe="ffmpeg-test")
    request = RenderJobRequest(
        job=job,
        context=RendererContext(project_root=tmp_path / "episode-001", artifacts={}),
    )

    result = renderer.render_job(request)

    assert result.success is True
    assert result.renderer == "ffmpeg"
    assert result.output_path.exists()
    assert result.output_path.suffix == ".mp4"
    assert result.message == "ffmpeg v2 segment rendered from fallback color"
    assert commands[0][0] == "ffmpeg-test"
    assert "color=c=" in commands[0][commands[0].index("-i") + 1]


def test_v2_ffmpeg_renderer_uses_image_asset_when_available(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project = tmp_path / "episode-001"
    image_path = project / "cache" / "assets" / "image" / "visual-001.png"
    image_path.parent.mkdir(parents=True)
    image_path.write_bytes(b"fake png")
    job = RenderJob(
        job_id="render-scene-001",
        renderer="ffmpeg",
        scene_id="scene-001",
        output_path="cache/renders/scene-001.ffmpeg.mp4",
        duration_sec=4.2,
        input_asset_ids=("visual-001",),
        status="ready",
    )
    commands: list[list[str]] = []

    class _Completed:
        returncode = 0
        stderr = ""

    def _fake_run(cmd, capture_output, text):
        commands.append(cmd)
        Path(cmd[-1]).write_bytes(b"fake mp4")
        return _Completed()

    monkeypatch.setattr("obify.renderers.ffmpeg.v2.subprocess.run", _fake_run)
    renderer = FFmpegV2Renderer(ffmpeg_exe="ffmpeg-test")
    request = RenderJobRequest(
        job=job,
        context=RendererContext(project_root=project, artifacts={"visual-001": image_path}),
    )

    result = renderer.render_job(request)

    assert result.success is True
    assert result.message == "ffmpeg v2 segment rendered from visual-001.png"
    assert "-loop" in commands[0]
    assert str(image_path) in commands[0]
    assert not any("color=c=" in part for part in commands[0])


def test_v2_after_effects_renderer_writes_unavailable_handoff(tmp_path: Path) -> None:
    job = RenderJob(
        job_id="render-scene-001",
        renderer="after_effects",
        scene_id="scene-001",
        output_path="cache/renders/scene-001.after_effects.txt",
        duration_sec=4.2,
        template_assignment_id="template-scene-001",
        input_asset_ids=("visual-001", "voiceover-main"),
        status="ready",
        metadata={
            "template_id": "ae-history-timeline",
            "template_renderer": "after_effects",
            "template_scope": "scene",
            "template_slots": (
                {
                    "slot_id": "headline",
                    "kind": "text",
                    "value": "The War Timeline",
                    "asset_id": None,
                    "confidence": 0.8,
                },
                {
                    "slot_id": "photo",
                    "kind": "image",
                    "value": "cache/assets/image/visual-001.png",
                    "asset_id": "visual-001",
                    "confidence": 0.75,
                },
            ),
        },
    )
    renderer = AfterEffectsV2Renderer()
    request = RenderJobRequest(
        job=job,
        context=RendererContext(project_root=tmp_path / "episode-001", artifacts={}),
    )

    result = renderer.render_job(request)

    assert result.success is False
    assert result.renderer == "after_effects"
    assert "nexrender execution is not enabled" in (result.message or "")
    data = json.loads(result.output_path.read_text(encoding="utf-8"))
    assert data["renderer"] == "after_effects"
    assert data["engine"] == "nexrender"
    assert data["status"] == "unavailable"
    assert data["template_id"] == "ae-history-timeline"
    assert data["template_slots"][1]["asset_id"] == "visual-001"
    assert data["execution_supported"] is False
    assert data["failure_code"] == "nexrender_execution_not_enabled"
    assert "not enabled" in data["failure_message"]


def test_v2_nexrender_export_converts_render_job_to_job_json(tmp_path: Path) -> None:
    project = tmp_path / "episode-001"
    templates_dir = project / "templates"
    _write_nexrender_ready_template_package(templates_dir / "ae-history-timeline")
    visual_path = project / "cache" / "assets" / "image" / "visual-001.png"
    visual_path.parent.mkdir(parents=True)
    visual_path.write_bytes(b"fake image")
    job = RenderJob(
        job_id="render-scene-001",
        renderer="after_effects",
        scene_id="scene-001",
        output_path="cache/renders/scene-001.after_effects.mp4",
        duration_sec=4.2,
        template_assignment_id="template-scene-001",
        input_asset_ids=("visual-001",),
        status="ready",
        metadata={
            "template_id": "ae-history-timeline",
            "template_renderer": "after_effects",
            "template_routing_explanation": {"selected_template_id": "ae-history-timeline"},
            "template_timing_chunk_id": "scene-001-ae-chunk-001",
            "template_timing": {
                "chunk_id": "scene-001-ae-chunk-001",
                "start_sec": 0.0,
                "end_sec": 4.2,
                "clip_ids": ("clip-001",),
            },
            "template_slots": (
                {"slot_id": "headline", "kind": "text", "value": "The War Timeline"},
                {
                    "slot_id": "photo",
                    "kind": "image",
                    "value": "cache/assets/image/visual-001.png",
                    "asset_id": "visual-001",
                },
            ),
        },
    )
    request = RenderJobRequest(
        job=job,
        context=RendererContext(project_root=project, artifacts={"visual-001": visual_path}),
    )
    settings = Settings(after_effects=AfterEffectsSettings(templates_dir=templates_dir))

    export = export_nexrender_job(request, settings=settings)

    assert export.package.id == "ae-history-timeline"
    assert export.job_path == project / "cache" / "ae" / "nexrender" / "render-scene-001.json"
    assert export.job["template"]["composition"] == "Main Render"
    assert export.job["template"]["src"].endswith("/project.aep")
    assert export.job["template"]["frameStart"] == 0
    assert export.job["template"]["frameEnd"] == 125
    assert export.job["template"]["outputModule"] == "H.264"
    assert export.job["template"]["outputExt"] == "mp4"
    assert export.job["metadata"]["engine"] == "nexrender"
    assert export.job["metadata"]["routing_explanation"]["selected_template_id"] == "ae-history-timeline"
    assert export.job["metadata"]["template_timing_chunk_id"] == "scene-001-ae-chunk-001"
    assert export.job["metadata"]["template_timing"]["clip_ids"] == ("clip-001",)
    assert export.job["assets"][0] == {
        "type": "data",
        "composition": "Main Render",
        "layerName": "Title",
        "property": "Source Text",
        "value": "The War Timeline",
    }
    assert export.job["assets"][1]["type"] == "image"
    assert export.job["assets"][1]["composition"] == "Main Render"
    assert export.job["assets"][1]["layerName"] == "Photo"
    assert export.job["assets"][1]["src"].startswith("file:")
    assert export.job["actions"]["postrender"][0]["module"] == "@nexrender/action-encode"
    assert json.loads(export.job_path.read_text(encoding="utf-8"))["metadata"]["job_id"] == "render-scene-001"


def test_v2_nexrender_export_includes_package_footage_relink_script(tmp_path: Path) -> None:
    project = tmp_path / "episode-001"
    templates_dir = project / "templates"
    package_path = templates_dir / "ae-history-timeline"
    _write_nexrender_ready_template_package(package_path)
    script_path = package_path / "scripts" / "obify-relink-footage.jsx"
    script_path.parent.mkdir()
    script_path.write_text("// relink package footage\n", encoding="utf-8")
    visual_path = project / "cache" / "assets" / "image" / "visual-001.png"
    visual_path.parent.mkdir(parents=True)
    visual_path.write_bytes(b"fake image")
    job = RenderJob(
        job_id="render-scene-001",
        renderer="after_effects",
        scene_id="scene-001",
        output_path="cache/renders/scene-001.after_effects.mp4",
        duration_sec=4.2,
        template_assignment_id="template-scene-001",
        input_asset_ids=("visual-001",),
        status="ready",
        metadata={
            "template_id": "ae-history-timeline",
            "template_slots": (
                {
                    "slot_id": "photo",
                    "kind": "image",
                    "value": "cache/assets/image/visual-001.png",
                    "asset_id": "visual-001",
                },
            ),
        },
    )
    request = RenderJobRequest(
        job=job,
        context=RendererContext(project_root=project, artifacts={"visual-001": visual_path}),
    )
    settings = Settings(after_effects=AfterEffectsSettings(templates_dir=templates_dir))

    export = export_nexrender_job(request, settings=settings)

    assert export.job["assets"][0]["type"] == "script"
    assert export.job["assets"][0]["src"].endswith("/scripts/obify-relink-footage.jsx")
    assert export.job["assets"][0]["parameters"] == [
        {"type": "string", "key": "packageRoot", "value": str(package_path.resolve())}
    ]
    assert export.job["assets"][1]["type"] == "image"


def test_v2_nexrender_export_preserves_output_ext_without_output_module(tmp_path: Path) -> None:
    project = tmp_path / "episode-001"
    templates_dir = project / "templates"
    package_path = templates_dir / "ae-history-timeline"
    _write_nexrender_ready_template_package(package_path)
    manifest_path = package_path / "template.obify.yaml"
    manifest_path.write_text(
        manifest_path.read_text(encoding="utf-8").replace("  output_module: H.264\n", ""),
        encoding="utf-8",
    )
    job = RenderJob(
        job_id="render-scene-001",
        renderer="after_effects",
        scene_id="scene-001",
        output_path="cache/renders/scene-001.after_effects.mp4",
        duration_sec=4.2,
        template_assignment_id="template-scene-001",
        input_asset_ids=(),
        status="ready",
        metadata={"template_id": "ae-history-timeline", "template_slots": ()},
    )
    request = RenderJobRequest(job=job, context=RendererContext(project_root=project, artifacts={}))
    settings = Settings(after_effects=AfterEffectsSettings(templates_dir=templates_dir))

    export = export_nexrender_job(request, settings=settings)

    assert "outputModule" not in export.job["template"]
    assert export.job["template"]["outputExt"] == "mp4"


def test_v2_nexrender_production_execution_requires_template_trust(tmp_path: Path) -> None:
    project = tmp_path / "episode-001"
    templates_dir = project / "templates"
    package_path = templates_dir / "ae-history-timeline"
    _write_nexrender_ready_template_package(package_path)
    manifest_path = package_path / "template.obify.yaml"
    manifest_path.write_text(
        manifest_path.read_text(encoding="utf-8").replace("reviewed: true", "reviewed: false"),
        encoding="utf-8",
    )
    job = RenderJob(
        job_id="render-scene-001",
        renderer="after_effects",
        scene_id="scene-001",
        output_path="cache/renders/scene-001.after_effects.mp4",
        duration_sec=4.2,
        template_assignment_id="template-scene-001",
        input_asset_ids=(),
        status="ready",
        metadata={
            "template_id": "ae-history-timeline",
            "template_slots": ({"slot_id": "headline", "kind": "text", "value": "Trusted?"},),
        },
    )
    request = RenderJobRequest(job=job, context=RendererContext(project_root=project, artifacts={}))
    renderer = AfterEffectsV2Renderer(
        executable=True,
        require_template_trust=True,
        settings=Settings(after_effects=AfterEffectsSettings(templates_dir=templates_dir)),
    )

    result = renderer.render_job(request)

    assert result.success is False
    handoff = json.loads(result.output_path.read_text(encoding="utf-8"))
    assert handoff["failure_code"] == "template_trust_not_approved"
    assert "trust is not approved" in (result.message or "")


def test_v2_nexrender_runner_uses_local_cli_and_configured_aerender(tmp_path: Path) -> None:
    cli_path = tmp_path / "node_modules" / ".bin" / "nexrender-cli.cmd"
    cli_path.parent.mkdir(parents=True)
    cli_path.touch()
    aerender = tmp_path / "After Effects" / "aerender.exe"
    aerender.parent.mkdir(parents=True)
    aerender.touch()

    work_dir = tmp_path / "nexrender-work"
    runner = nexrender_runner_for_context(
        settings=Settings(
            after_effects=AfterEffectsSettings(
                aerender_exe=str(aerender),
                nexrender_work_dir=work_dir,
            )
        ),
        project_root=tmp_path,
    )

    assert runner.command == str(cli_path)
    assert runner.extra_args == ("--binary", str(aerender), "--workpath", str(work_dir))


def test_v2_nexrender_failure_diagnosis_reads_adobe_disk_space_log(tmp_path: Path) -> None:
    from obify.renderers.after_effects.nexrender import _diagnose_nexrender_failure

    workpath = tmp_path / "nexrender-work"
    log_path = workpath / "project.aep Logs" / "AE 2026-06-19.txt"
    log_path.parent.mkdir(parents=True)
    log_path.write_text("After Effects error: render can't continue - out of disk space", encoding="utf-8")

    message = _diagnose_nexrender_failure(f"Couldn't find a result file: {workpath / 'result.mp4'}")

    assert "ran out of disk space" in message
    assert str(log_path) in message


def test_v2_after_effects_renderer_executable_writes_nexrender_handoff_when_cli_missing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project = tmp_path / "episode-001"
    templates_dir = project / "templates"
    _write_nexrender_ready_template_package(templates_dir / "ae-history-timeline")
    job = RenderJob(
        job_id="render-scene-001",
        renderer="after_effects",
        scene_id="scene-001",
        output_path="cache/renders/scene-001.after_effects.mp4",
        duration_sec=4.2,
        template_assignment_id="template-scene-001",
        status="ready",
        metadata={
            "template_id": "ae-history-timeline",
            "template_renderer": "after_effects",
            "template_slots": ({"slot_id": "headline", "kind": "text", "value": "The War Timeline"},),
        },
    )
    monkeypatch.setattr("obify.renderers.after_effects.nexrender.shutil.which", lambda command: None)
    renderer = AfterEffectsV2Renderer(
        executable=True,
        settings=Settings(after_effects=AfterEffectsSettings(templates_dir=templates_dir)),
        nexrender_runner=NexrenderRunner(command="nexrender-cli"),
    )
    request = RenderJobRequest(job=job, context=RendererContext(project_root=project, artifacts={}))

    result = renderer.render_job(request)

    assert result.success is False
    assert "nexrender cli is unavailable" in (result.message or "")
    data = json.loads(result.output_path.read_text(encoding="utf-8"))
    assert data["engine"] == "nexrender"
    assert data["failure_code"] == "nexrender_cli_unavailable"
    assert data["nexrender_job_path"].endswith("render-scene-001.json")


def test_v2_after_effects_renderer_executable_collects_nexrender_output(tmp_path: Path) -> None:
    project = tmp_path / "episode-001"
    templates_dir = project / "templates"
    _write_nexrender_ready_template_package(templates_dir / "ae-history-timeline")
    output_path = project / "cache" / "renders" / "scene-001.after_effects.mp4"
    job = RenderJob(
        job_id="render-scene-001",
        renderer="after_effects",
        scene_id="scene-001",
        output_path="cache/renders/scene-001.after_effects.mp4",
        duration_sec=4.2,
        template_assignment_id="template-scene-001",
        status="ready",
        metadata={
            "template_id": "ae-history-timeline",
            "template_renderer": "after_effects",
            "template_slots": ({"slot_id": "headline", "kind": "text", "value": "The War Timeline"},),
        },
    )

    class _Completed:
        returncode = 0
        stdout = "ok"
        stderr = ""

    class _Runner:
        def available(self) -> bool:
            return True

        def run(self, job_path: Path):
            assert job_path.exists()
            output_path.parent.mkdir(parents=True)
            output_path.write_bytes(b"fake mp4")
            return _Completed()

    renderer = AfterEffectsV2Renderer(
        executable=True,
        settings=Settings(after_effects=AfterEffectsSettings(templates_dir=templates_dir)),
        nexrender_runner=_Runner(),  # type: ignore[arg-type]
    )
    request = RenderJobRequest(job=job, context=RendererContext(project_root=project, artifacts={}))

    result = renderer.render_job(request)

    assert result.success is True
    assert result.output_path == output_path
    assert result.message == "nexrender render completed"
    assert output_path.exists()


def _write_nexrender_ready_template_package(path: Path) -> None:
    path.mkdir(parents=True)
    (path / "fonts").mkdir()
    (path / "assets").mkdir()
    (path / "project.aep").write_bytes(b"fake ae project")
    (path / "preview.png").write_bytes(b"fake preview")
    (path / "template.obify.yaml").write_text(
        "version: 1\n"
        "id: ae-history-timeline\n"
        "name: AE History Timeline\n"
        "ae_project: project.aep\n"
        "entry_comp: Main Render\n"
        "render_mode: after_effects\n"
        "nexrender:\n"
        "  output_module: H.264\n"
        "  output_ext: mp4\n"
        "trust:\n"
        "  reviewed: true\n"
        "  source: test fixture\n"
        "  license_confirmed: true\n"
        "  user_supplied: true\n"
        "slots:\n"
        "  - id: headline\n"
        "    kind: text\n"
        "    layer: Title\n"
        "    required: true\n"
        "  - id: photo\n"
        "    kind: image\n"
        "    layer: Photo\n"
        "    required: false\n",
        encoding="utf-8",
    )
    (path / "template.mapping.yaml").write_text(
        "version: 1\n"
        "template_id: ae-history-timeline\n"
        "render_comp: Main Render\n"
        "render_modes: [after_effects]\n"
        "slots:\n"
        "  - slot_id: headline\n"
        "    kind: text\n"
        "    comp: Main Render\n"
        "    layer: Title\n"
        "  - slot_id: photo\n"
        "    kind: image\n"
        "    comp: Main Render\n"
        "    layer: Photo\n"
        "    required: false\n",
        encoding="utf-8",
    )
    cache = path / "cache"
    cache.mkdir()
    (cache / "inspection.json").write_text(
        json.dumps(
            {
                "status": "ok",
                "template_id": "ae-history-timeline",
                "compositions": [
                    {
                        "name": "Main Render",
                        "duration_sec": 5.0,
                        "layers": [
                            {"name": "Title", "type": "text"},
                            {"name": "Photo", "type": "footage"},
                        ],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )


def test_v2_render_stage_plans_and_executes_scene_jobs(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={
            "title": "Elijah And The Dry Brook",
            "prompt": "Elijah is sent to a dry brook.\nThe brook runs out and a new command arrives.",
            "tone": "cinematic documentary",
        },
    )

    planned = PipelineOrchestrator(
        [
            EditorialStage(),
            ScriptStage(),
            SceneStage(),
            VoiceoverStage(),
            TimingStage(),
            ClipPlanningStage(),
            TemplateDirectionStage(),
            VisualStage(),
            ContinuityStage(),
            SoundStage(),
            AssetDecisionStage(),
            AssetStage(),
            TemplateStage(),
            RenderStage(),
        ]
    ).run(context)

    assert planned.render is not None
    assert len(planned.render.jobs) == len(planned.scenes)
    assert planned.render.jobs[0].renderer == "ffmpeg"
    assert planned.render.jobs[0].status == "ready"
    assert planned.render.jobs[0].template_assignment_id == "template-scene-001"
    assert planned.render.jobs[0].metadata["template_slots"][0]["slot_id"] == "image"
    assert planned.render.jobs[0].metadata["template_slots"][0]["kind"] == "image"
    assert planned.render.jobs[0].metadata["template_routing_explanation"]["selected_template_id"] == "documentary-photo-card"
    assert planned.render.jobs[0].metadata["template_routing_explanation"]["selection_kind"] == "creative_director_preferred"
    assert "visual-001" in planned.render.jobs[0].input_asset_ids
    assert "voiceover-main" in planned.render.jobs[0].input_asset_ids
    assert planned.render.metadata["execution"] == "planned"

    executed = RenderStage(renderers={"ffmpeg": FakeV2Renderer()}, execute=True).run(
        context,
        planned,
    )

    assert executed.render.jobs[0].status == "rendered"
    assert executed.artifact_registry.get("render-scene-001") is not None
    assert (context.project.root / executed.render.jobs[0].output_path).exists()
    assert executed.render.metadata["execution"] == "executed"


def test_v2_render_stage_executes_after_effects_shell_with_clear_failure(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    scene = ScenePlan(scene_id="scene-001", title="The War Timeline", narration="The conflict widened.")
    assignment = TemplateAssignment(
        assignment_id="template-scene-001",
        scene_id=scene.scene_id,
        template_id="ae-history-timeline",
        renderer="after_effects",
        slot_fills=(
            TemplateSlotFill(slot_id="headline", kind="text", value="The War Timeline"),
            TemplateSlotFill(slot_id="photo", kind="image", value="cache/assets/image/visual-001.png", asset_id="visual-001"),
        ),
    )
    state = PipelineState(
        scenes=(scene,),
        timing=TimingPlan(duration_sec=5.0),
        templates=TemplatePlan(assignments=(assignment,)),
        assets=AssetPlan(
            assets=(
                AssetRef(
                    asset_id="visual-001",
                    kind="image",
                    path="cache/assets/image/visual-001.png",
                    scene_id=scene.scene_id,
                ),
            )
        ),
    ).with_registered_artifact(
        ArtifactRef(
            artifact_id="visual-001",
            path=context.project.root / "cache" / "assets" / "image" / "visual-001.png",
            kind="image",
            stage="assets",
        )
    )
    (context.project.root / "cache" / "assets" / "image").mkdir(parents=True)
    (context.project.root / "cache" / "assets" / "image" / "visual-001.png").write_text("image", encoding="utf-8")
    planned = RenderStage(
        renderers={"after_effects": AfterEffectsV2Renderer()},
        available_renderers=("after_effects",),
        execute=False,
    ).run(context, state)

    executed = RenderStage(
        renderers={"after_effects": AfterEffectsV2Renderer()},
        available_renderers=("after_effects",),
        execute=True,
    ).run(context, planned)

    job = executed.render.jobs[0]
    assert job.status == "failed"
    assert job.renderer == "after_effects"
    assert "nexrender execution is not enabled" in job.metadata["renderer_message"]
    assert job.output_path.endswith(".handoff.json")
    data = json.loads((context.project.root / job.output_path).read_text(encoding="utf-8"))
    assert data["template_slots"][0]["slot_id"] == "headline"
    assert data["template_slots"][1]["asset_id"] == "visual-001"


def test_v2_render_stage_executes_after_state_rehydration(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={
            "title": "Elijah And The Dry Brook",
            "prompt": "Elijah waits by a dry brook.",
            "tone": "cinematic documentary",
        },
    )
    PipelineOrchestrator(
        [
            EditorialStage(),
            ScriptStage(),
            SceneStage(),
            VoiceoverStage(),
            TimingStage(),
            ClipPlanningStage(),
            TemplateDirectionStage(),
            VisualStage(),
            ContinuityStage(),
            SoundStage(),
            AssetDecisionStage(),
            AssetStage(),
            TemplateStage(),
            RenderStage(),
        ]
    ).run(context)
    rehydrated = load_state_from_plans(context)

    executed = RenderStage(renderers={"ffmpeg": FakeV2Renderer()}, execute=True).run(
        context,
        rehydrated,
    )

    assert executed.render is not None
    assert executed.render.jobs[0].status == "rendered"
    assert executed.artifact_registry.get("voiceover-main") is not None
    assert executed.artifact_registry.get("visual-001") is not None
    assert executed.artifact_registry.get("render-scene-001") is not None


def test_v2_render_stage_fails_missing_input_artifacts(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    render = RenderPlan(
        jobs=(
            RenderJob(
                job_id="render-scene-001",
                renderer="ffmpeg",
                scene_id="scene-001",
                output_path="cache/renders/scene-001.ffmpeg.mp4",
                duration_sec=5.0,
                input_asset_ids=("missing-asset",),
                status="ready",
            ),
        )
    )
    state = PipelineState(render=render)

    result = RenderStage(renderers={"ffmpeg": FakeV2Renderer()}, execute=True).run(
        context,
        state,
    )

    assert result.render is not None
    job = result.render.jobs[0]
    assert job.status == "failed"
    assert job.metadata["error"] == "missing_input_artifacts"
    assert job.metadata["missing_input_asset_ids"] == ("missing-asset",)
    assert not (context.project.root / job.output_path).exists()


def test_v2_assembly_stage_creates_final_assembly_plan(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={
            "title": "Elijah And The Dry Brook",
            "prompt": "Elijah is sent to a dry brook.\nThe brook runs out and a new command arrives.",
            "tone": "cinematic documentary",
        },
    )
    rendered = PipelineOrchestrator(
        [
            EditorialStage(),
            ScriptStage(),
            SceneStage(),
            VoiceoverStage(),
            TimingStage(),
            VisualStage(),
            SoundStage(),
            AssetStage(),
            TemplateStage(),
            RenderStage(),
        ]
    ).run(context)
    rendered = RenderStage(renderers={"ffmpeg": FakeV2Renderer()}, execute=True).run(
        context,
        rendered,
    )

    result = AssemblyStage(require_rendered=True).run(context, rendered)

    assert result.assembly is not None
    assert len(result.assembly.segment_paths) == len(result.scenes)
    assert result.assembly.segment_paths[0] == "cache/renders/scene-001.ffmpeg.mp4"
    assert result.assembly.output_path == "dist/final.mp4"
    assert result.assembly.audio_path == "cache/assets/voiceover/voiceover.fake.txt"
    assert result.assembly.metadata["source_job_ids"][0] == "render-scene-001"
    manifest = json.loads((context.project.root / "dist" / "final.obify.json").read_text(encoding="utf-8"))
    segment = manifest["segments"][0]
    assert segment["template_assignment_id"] == "template-scene-001"
    assert segment["template_id"] == "documentary-photo-card"
    assert segment["requested_renderer"] == "ffmpeg"
    assert segment["routing_explanation"]["selected_template_id"] == "documentary-photo-card"


def test_v2_audio_mix_stage_skips_without_real_audio_inputs(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    final_path = context.project.final_output_path
    final_path.parent.mkdir(parents=True)
    final_path.write_bytes(b"placeholder")
    state = PipelineState(assembly=AssemblyPlan(output_path="dist/final.mp4"))

    result = AudioMixStage().run(context, state)

    assert result.assembly is not None
    assert result.assembly.metadata["audio_mix_status"] == "skipped"
    assert result.artifacts["audio_mix"]["status"] == "skipped"


def test_v2_audio_mix_stage_maps_sound_design_metadata_to_mix_inputs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import obify.pipeline.stages.audio_mix_stage as audio_mix_module

    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    voice = context.project.root / "cache" / "assets" / "voiceover" / "voiceover.mp3"
    music = context.project.root / "cache" / "assets" / "music" / "sound-music-001.mp3"
    ambience = context.project.root / "cache" / "assets" / "sfx" / "sound-ambience-001.mp3"
    hit = context.project.root / "cache" / "assets" / "sfx" / "sound-sfx-001.mp3"
    for path in (voice, music, ambience, hit):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"audio")
    monkeypatch.setattr(audio_mix_module, "_has_audio_stream", lambda path: True)
    state = PipelineState(
        timing=TimingPlan(
            duration_sec=30.0,
            voiceover=VoiceoverPlan(
                asset_id="voiceover",
                path="cache/assets/voiceover/voiceover.mp3",
                duration_sec=30.0,
            ),
        ),
        assets=AssetPlan(
            requests=(
                AssetRequest(
                    request_id="sound-music-001",
                    kind="music",
                    metadata={
                        "stage": "sound",
                        "sound_layer": "music",
                        "start_sec": 0.0,
                        "end_sec": 30.0,
                        "target_lufs": -24,
                        "duck_under_voiceover": True,
                    },
                ),
                AssetRequest(
                    request_id="sound-ambience-001",
                    kind="sfx",
                    metadata={
                        "stage": "sound",
                        "sound_layer": "ambience",
                        "start_sec": 5.0,
                        "end_sec": 15.0,
                        "target_lufs": -30,
                        "duck_under_voiceover": True,
                    },
                ),
                AssetRequest(
                    request_id="sound-sfx-001",
                    kind="sfx",
                    metadata={
                        "stage": "sound",
                        "sound_layer": "sfx_moment",
                        "start_sec": 12.0,
                        "end_sec": 13.2,
                        "target_lufs": -22,
                        "duck_under_voiceover": False,
                    },
                ),
            ),
            assets=(
                AssetRef(asset_id="sound-music-001", kind="music", path="cache/assets/music/sound-music-001.mp3"),
                AssetRef(asset_id="sound-ambience-001", kind="sfx", path="cache/assets/sfx/sound-ambience-001.mp3"),
                AssetRef(asset_id="sound-sfx-001", kind="sfx", path="cache/assets/sfx/sound-sfx-001.mp3"),
            ),
        ),
    )

    inputs = audio_mix_module._audio_inputs(context, state)

    assert tuple(item.sound_layer for item in inputs) == ("voiceover", "music", "ambience", "sfx_moment")
    assert inputs[1].duration_sec == 30.0
    assert inputs[2].start_sec == 5.0
    assert inputs[2].duration_sec == 10.0
    assert inputs[2].volume < inputs[1].volume
    assert inputs[3].duck_under_voiceover is False
    assert inputs[3].volume > inputs[2].volume


def test_v2_human_approval_records_publishable_final(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    final_path = context.project.final_output_path
    final_path.parent.mkdir(parents=True)
    final_path.write_bytes(b"placeholder")
    state = PipelineState(
        assembly=AssemblyPlan(output_path="dist/final.mp4"),
        review=ReviewReport(passed=True, summary="Review passed."),
    )

    path = write_human_approval(context, state, decision="approve_with_notes", note="Ready for scheduling.")

    approval = json.loads(path.read_text(encoding="utf-8"))
    assert approval["publishable"] is True
    assert approval["decision"] == "approve_with_notes"
    assert approval["final_output_path"] == "dist/final.mp4"
    assert approval["technical_passed"] is True
    assert approval["creative_approved"] is True
    assert approval["publish_approved"] is True
    assert approval["final_status"] == "publish_ready"
    assert approval["final_decision"]["status"] == "publish_ready"
    assert approval["final_decision"]["publishable"] is True
    assert approval["publish_gate"]["status"] == "publish_approved"
    assert approval["publish_gate"]["final_status"] == "publish_ready"
    assert approval["publish_gate"]["technical_passed"] is True
    assert approval["publish_gate"]["creative_approved"] is True


def test_v2_human_approval_requires_passed_automated_review_for_publish_decisions(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    final_path = context.project.final_output_path
    final_path.parent.mkdir(parents=True)
    final_path.write_bytes(b"placeholder")
    state = PipelineState(
        assembly=AssemblyPlan(output_path="dist/final.mp4"),
        review=ReviewReport(passed=False, summary="Review failed."),
    )

    with pytest.raises(ValueError, match="Automated review must pass"):
        write_human_approval(context, state, decision="approve_with_notes", note="Looks okay anyway.")


def test_v2_revision_request_records_non_publishable_gate(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    final_path = context.project.final_output_path
    final_path.parent.mkdir(parents=True)
    final_path.write_bytes(b"placeholder")
    state = PipelineState(
        assembly=AssemblyPlan(output_path="dist/final.mp4"),
        review=ReviewReport(passed=True, summary="Review passed."),
    )

    path = write_human_approval(context, state, decision="revision_requested", note="Needs a stronger thumbnail.")

    approval = json.loads(path.read_text(encoding="utf-8"))
    assert approval["publishable"] is False
    assert approval["technical_passed"] is True
    assert approval["creative_approved"] is False
    assert approval["revision_requested"] is True
    assert approval["final_status"] == "needs_revision"
    assert approval["final_decision"]["status"] == "needs_revision"
    assert approval["publish_gate"]["status"] == "revision_requested"
    assert approval["publish_gate"]["final_status"] == "needs_revision"


def test_v2_publish_gate_can_report_awaiting_human_approval(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    final_path = context.project.final_output_path
    final_path.parent.mkdir(parents=True)
    final_path.write_bytes(b"placeholder")
    state = PipelineState(
        assembly=AssemblyPlan(output_path="dist/final.mp4"),
        review=ReviewReport(passed=True, summary="Review passed."),
    )

    gate = build_publish_gate(context, state)

    assert gate["technical_passed"] is True
    assert gate["creative_approved"] is False
    assert gate["publishable"] is False
    assert gate["status"] == "awaiting_human_approval"
    assert gate["final_status"] == "needs_human_approval"
    assert gate["final_decision"]["next_action"].startswith("Review the final video")


def test_v2_publish_gate_reports_reviewer_revision_as_needs_revision(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    final_path = context.project.final_output_path
    final_path.parent.mkdir(parents=True)
    final_path.write_bytes(b"placeholder")
    state = PipelineState(
        assembly=AssemblyPlan(output_path="dist/final.mp4"),
        review=ReviewReport(
            passed=True,
            summary="Review passed with reviewer revision.",
            metadata={
                "quality_reviewer_status": "revise",
                "quality_reviewer_reason": "Opening needs a stronger hook.",
            },
        ),
    )

    gate = build_publish_gate(context, state)

    assert gate["technical_passed"] is True
    assert gate["status"] == "awaiting_human_approval"
    assert gate["final_status"] == "needs_revision"
    assert gate["final_decision"]["reason"] == "Opening needs a stronger hook."


def test_v2_publish_gate_reports_blocked_for_technical_or_reviewer_failure(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    missing_output = PipelineState(
        assembly=AssemblyPlan(output_path="dist/final.mp4"),
        review=ReviewReport(passed=True, summary="Review passed."),
    )
    reviewer_blocked = PipelineState(
        assembly=AssemblyPlan(output_path="dist/final.mp4"),
        review=ReviewReport(
            passed=True,
            summary="Review blocked.",
            metadata={
                "quality_reviewer_status": "blocked",
                "quality_reviewer_reason": "Voiceover is unintelligible.",
            },
        ),
    )
    missing_gate = build_publish_gate(context, missing_output)
    final_path = context.project.final_output_path
    final_path.parent.mkdir(parents=True)
    final_path.write_bytes(b"placeholder")
    blocked_gate = build_publish_gate(context, reviewer_blocked)

    assert missing_gate["final_status"] == "blocked"
    assert "Final output file is missing." in missing_gate["final_decision"]["blockers"]
    assert blocked_gate["final_status"] == "blocked"
    assert "Voiceover is unintelligible." in blocked_gate["final_decision"]["blockers"]


def test_v2_readiness_policy_profiles_and_overrides_are_explicit() -> None:
    draft = readiness_policy_for_profile("draft")
    pilot = readiness_policy_for_profile("pilot")
    publish = readiness_policy_for_profile("publish")

    assert draft.require_human_approval is False
    assert draft.require_real_media is False
    assert pilot.require_zero_warning_review is True
    assert pilot.require_real_voiceover is True
    assert pilot.enforce_quality_reviewer is False
    assert pilot.require_source_grounding is False
    assert publish.require_media_ready is True
    assert publish.require_real_media is True
    assert publish.require_visual_quality_review is True
    assert publish.enforce_quality_reviewer is True
    assert publish.require_source_grounding is False

    default_policy = load_readiness_policy({})
    configured = load_readiness_policy(
        {
            "readiness": {
                "profile": "publish",
                "require_real_media": False,
                "enforce_quality_reviewer": False,
            }
        }
    )
    source_led = load_readiness_policy({"channel": {"mode": "source_led"}, "content": {"mode": "storytelling"}})
    creative = load_readiness_policy({"content": {"mode": "fiction", "default_format": "short_story"}})

    assert default_policy.require_human_approval is True
    assert default_policy.require_real_media is False
    assert configured.profile == "publish"
    assert configured.require_template_ready is True
    assert configured.require_real_media is False
    assert configured.enforce_quality_reviewer is False
    assert source_led.require_source_grounding is True
    assert source_led.require_media_ready is False
    assert source_led.require_real_media is False
    assert creative.require_source_grounding is False
    with pytest.raises(GenerationPolicyError, match="readiness.profile"):
        load_readiness_policy({"readiness": {"profile": "cinema"}})


def test_v2_readiness_policy_drives_standard_pipeline_enforcement() -> None:
    stages = production_stage_by_name(ProductionPipelineOptions(readiness_policy=readiness_policy_for_profile("publish")))

    assert stages["visual_repair"].enforce is True
    assert stages["template_readiness"].enforce is True
    assert stages["assembly"].require_rendered is True
    assert stages["review"].enforce_quality_reviewer is True


def test_v2_publish_gate_respects_draft_vs_publish_readiness_policy(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    state = _review_ready_state(context.project.root).with_review(
        ReviewReport(
            passed=True,
            summary="Review passed with 0 warning(s).",
            metadata={"template_readiness_status": "ready", "quality_reviewer_status": "approved"},
        )
    )

    draft_gate = build_publish_gate(context, state, policy=readiness_policy_for_profile("draft"))
    publish_gate = build_publish_gate(context, state, policy=readiness_policy_for_profile("publish"))

    assert draft_gate["final_status"] == "publish_ready"
    assert draft_gate["publishable"] is True
    assert publish_gate["final_status"] == "blocked"
    assert "Visual quality review approval is required." in publish_gate["final_decision"]["blockers"]


def test_v2_publish_policy_blocks_approval_when_zero_warning_required(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    final_path = context.project.final_output_path
    final_path.parent.mkdir(parents=True)
    final_path.write_bytes(b"placeholder")
    state = PipelineState(
        assembly=AssemblyPlan(output_path="dist/final.mp4"),
        review=ReviewReport(
            passed=True,
            findings=(ReviewFinding(severity="warning", message="Minor issue."),),
            summary="Review passed with 1 warning(s).",
        ),
    )

    with pytest.raises(ValueError, match="Zero-warning review required"):
        write_human_approval(
            context,
            state,
            decision="approve_with_notes",
            note="Approved.",
            policy=readiness_policy_for_profile(
                "draft",
                require_human_approval=True,
                require_zero_warning_review=True,
                require_rendered_assembly=True,
            ),
        )


def test_v2_publish_policy_blocks_source_grounded_approval_without_sources(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    state = _review_ready_state(context.project.root).with_review(
        ReviewReport(passed=True, summary="Review passed with 0 warning(s).")
    )

    with pytest.raises(ValueError, match="Source-grounded research is required"):
        write_human_approval(
            context,
            state,
            decision="approve_with_notes",
            note="Approved.",
            policy=readiness_policy_for_profile(
                "draft",
                require_human_approval=True,
                require_rendered_assembly=True,
                require_source_grounding=True,
            ),
        )


def test_v2_publish_policy_accepts_cited_source_grounding(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    state = (
        _review_ready_state(context.project.root)
        .with_research(
            ResearchDossier(
                topic="The Dry Brook",
                sources=(ResearchSource(source_id="src-001", title="1 Kings 17"),),
                claims=(
                    ResearchClaim(
                        claim_id="claim-001",
                        text="Elijah waited by the brook Cherith.",
                        source_ids=("src-001",),
                    ),
                ),
            )
        )
        .with_review(ReviewReport(passed=True, summary="Review passed with 0 warning(s)."))
    )

    path = write_human_approval(
        context,
        state,
        decision="approve_with_notes",
        note="Approved with cited source trail.",
        policy=readiness_policy_for_profile(
            "draft",
            require_human_approval=True,
            require_rendered_assembly=True,
            require_source_grounding=True,
        ),
    )

    approval = json.loads(path.read_text(encoding="utf-8"))
    assert approval["publishable"] is True
    assert approval["publish_gate"]["readiness_policy"]["require_source_grounding"] is True


def test_v2_publish_readiness_report_explains_required_checks(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    state = _review_ready_state(context.project.root).with_review(
        ReviewReport(
            passed=True,
            findings=(ReviewFinding(severity="warning", message="Minor issue."),),
            summary="Review passed with 1 warning(s).",
            metadata={"template_readiness_status": "needs_media", "quality_reviewer_status": "revise"},
        )
    )

    report = build_publish_readiness_report(context, state, policy=readiness_policy_for_profile("publish"))

    assert report["kind"] == "obify.v2.publish_readiness"
    assert report["profile"] == "publish"
    assert report["status"] == "blocked"
    assert report["failed_required_check_count"] >= 3
    failed_ids = {check["id"] for check in report["failed_required_checks"]}
    assert {"human_approval", "zero_warning_review", "template_readiness", "visual_quality", "quality_reviewer"} <= failed_ids
    assert report["next_action"] == "Fix blocking technical or creative issues, then rerun review."


def test_v2_publish_readiness_report_includes_source_grounding_check(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    state = _review_ready_state(context.project.root).with_review(
        ReviewReport(passed=True, summary="Review passed with 0 warning(s).")
    )

    report = build_publish_readiness_report(
        context,
        state,
        policy=readiness_policy_for_profile(
            "draft",
            require_human_approval=True,
            require_rendered_assembly=True,
            require_source_grounding=True,
        ),
    )

    source_check = next(check for check in report["checks"] if check["id"] == "source_grounding")
    assert source_check["required"] is True
    assert source_check["status"] == "failed"
    assert source_check["detail"] == "No research dossier."


def test_public_cli_inspect_prints_publish_readiness_explanation(tmp_path: Path) -> None:
    project = tmp_path / "episode-001"
    context = PipelineContext(
        project_root=project,
        episode_id="episode-001",
        settings={"readiness_policy": readiness_policy_for_profile("publish")},
    )
    state = _review_ready_state(context.project.root).with_review(
        ReviewReport(
            passed=True,
            summary="Review passed with 0 warning(s).",
            metadata={"template_readiness_status": "ready", "quality_reviewer_status": "approved"},
        )
    )
    PipelineStatePersistence().persist(context, state, stage_name="review")
    (project / "obify.yaml").write_text(
        "title: Episode 001\n"
        "prompt: Explain publish readiness.\n"
        "readiness:\n"
        "  profile: publish\n",
        encoding="utf-8",
    )

    result = CliRunner().invoke(public_cli, ["inspect", str(project)])

    assert result.exit_code == 0, result.output
    assert "publish readiness: profile=publish status=blocked" in result.output
    assert "publish next: Fix blocking technical or creative issues, then rerun review." in result.output
    assert "- failed: Human publish approval recorded" in result.output
    assert "- failed: Visual quality review approved" in result.output


def test_v2_production_acceptance_matrix_covers_profiles_and_render_modes(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="episode-001")
    state = _review_ready_state(context.project.root).with_review(
        ReviewReport(
            passed=True,
            summary="Review passed with 0 warning(s).",
            metadata={"template_readiness_status": "ready", "quality_reviewer_status": "approved"},
        )
    )

    matrix = build_production_acceptance_matrix(context, state)

    assert matrix["kind"] == "obify.v2.production_acceptance_matrix"
    assert matrix["case_count"] == 9
    cases = {(case["profile"], case["production_mode"]): case for case in matrix["cases"]}
    assert cases[("draft", "ffmpeg")]["status"] == "passed"
    assert cases[("draft", "hybrid")]["status"] == "passed"
    assert cases[("draft", "after_effects")]["status"] == "failed"
    assert cases[("draft", "after_effects")]["failed_checks"][0]["id"] == "renderer_available"
    assert cases[("publish", "ffmpeg")]["status"] == "failed"
    assert cases[("publish", "ffmpeg")]["readiness_failed_required_check_count"] > 0


def test_v2_production_acceptance_matrix_can_include_after_effects_shell(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="episode-001")
    state = _review_ready_state(context.project.root).with_review(
        ReviewReport(
            passed=True,
            summary="Review passed with 0 warning(s).",
            metadata={"template_readiness_status": "ready", "quality_reviewer_status": "approved"},
        )
    )

    matrix = build_production_acceptance_matrix(context, state, use_after_effects_renderer_shell=True)

    cases = {(case["profile"], case["production_mode"]): case for case in matrix["cases"]}
    assert cases[("draft", "after_effects")]["status"] == "passed"
    assert "after_effects" in cases[("draft", "after_effects")]["available_renderers"]


def test_public_cli_acceptance_matrix_writes_report(tmp_path: Path) -> None:
    project = tmp_path / "episode-001"
    context = PipelineContext(project_root=project, episode_id="episode-001")
    state = _review_ready_state(context.project.root).with_review(
        ReviewReport(
            passed=True,
            summary="Review passed with 0 warning(s).",
            metadata={"template_readiness_status": "ready", "quality_reviewer_status": "approved"},
        )
    )
    PipelineStatePersistence().persist(context, state, stage_name="review")
    (project / "obify.yaml").write_text("title: Episode 001\nprompt: Acceptance matrix.\n", encoding="utf-8")

    result = CliRunner().invoke(public_cli, ["acceptance", "matrix", str(project)])

    assert result.exit_code == 0, result.output
    assert "acceptance matrix: cases=9" in result.output
    assert "draft/ffmpeg: passed" in result.output
    assert "draft/after_effects: failed" in result.output
    report_path = context.cache.review_artifact("production-acceptance-matrix")
    assert report_path.exists()
    assert json.loads(report_path.read_text(encoding="utf-8"))["kind"] == "obify.v2.production_acceptance_matrix"


def test_v2_publish_profile_fixtures_materialize_known_projects(tmp_path: Path) -> None:
    fixtures = create_publish_profile_fixtures(tmp_path / "fixtures")

    assert [fixture.name for fixture in fixtures] == ["draft-ready", "pilot-ready", "publish-ready", "publish-failing"]
    for fixture in fixtures:
        assert fixture.path.joinpath("obify.yaml").exists()
        assert fixture.path.joinpath("cache", "plans", "review-report.json").exists()
        assert fixture.path.joinpath("dist", "final.mp4").exists()

    publish_ready = next(fixture for fixture in fixtures if fixture.name == "publish-ready")
    context = PipelineContext(project_root=publish_ready.path, episode_id=publish_ready.path.name)
    state = load_state_from_plans(context)
    matrix = build_production_acceptance_matrix(context, state, use_after_effects_renderer_shell=True)
    cases = {(case["profile"], case["production_mode"]): case for case in matrix["cases"]}

    assert cases[("publish", "ffmpeg")]["status"] == "passed"
    assert cases[("publish", "after_effects")]["status"] == "passed"
    assert cases[("publish", "hybrid")]["status"] == "passed"


def test_v2_publish_profile_fixtures_include_known_failing_publish_case(tmp_path: Path) -> None:
    fixtures = create_publish_profile_fixtures(tmp_path / "fixtures")
    failing = next(fixture for fixture in fixtures if fixture.name == "publish-failing")
    context = PipelineContext(project_root=failing.path, episode_id=failing.path.name)
    state = load_state_from_plans(context)
    matrix = build_production_acceptance_matrix(context, state, use_after_effects_renderer_shell=True)
    cases = {(case["profile"], case["production_mode"]): case for case in matrix["cases"]}

    assert cases[("publish", "ffmpeg")]["status"] == "failed"
    failed_ids = {check["id"] for check in cases[("publish", "ffmpeg")]["failed_checks"]}
    assert "publish_readiness" in failed_ids


def test_v2_acceptance_release_bar_passes_publish_ready_fixture(tmp_path: Path) -> None:
    fixtures = create_publish_profile_fixtures(tmp_path / "fixtures")
    publish_ready = next(fixture for fixture in fixtures if fixture.name == "publish-ready")
    context = PipelineContext(project_root=publish_ready.path, episode_id=publish_ready.path.name)
    state = load_state_from_plans(context)

    matrix = build_production_acceptance_matrix(context, state)
    release_bar = evaluate_acceptance_release_bar(matrix, target="publish")

    assert matrix["release_status"] == "passed"
    assert release_bar["status"] == "passed"
    assert release_bar["failed_required_case_count"] == 0
    assert {case["case_id"] for case in release_bar["required_cases"]} == {
        "draft/ffmpeg",
        "draft/hybrid",
        "pilot/ffmpeg",
        "pilot/hybrid",
        "publish/ffmpeg",
        "publish/hybrid",
    }
    assert "publish/after_effects" in {case["case_id"] for case in release_bar["optional_cases"]}


def test_v2_acceptance_release_bar_can_require_after_effects_shell(tmp_path: Path) -> None:
    fixtures = create_publish_profile_fixtures(tmp_path / "fixtures")
    publish_ready = next(fixture for fixture in fixtures if fixture.name == "publish-ready")
    context = PipelineContext(project_root=publish_ready.path, episode_id=publish_ready.path.name)
    state = load_state_from_plans(context)

    matrix = build_production_acceptance_matrix(context, state, use_after_effects_renderer_shell=True)
    release_bar = matrix["release_bars"]["publish"]

    assert release_bar["status"] == "passed"
    assert "publish/after_effects" in {case["case_id"] for case in release_bar["required_cases"]}


def test_v2_acceptance_release_bar_fails_known_failing_fixture(tmp_path: Path) -> None:
    fixtures = create_publish_profile_fixtures(tmp_path / "fixtures")
    failing = next(fixture for fixture in fixtures if fixture.name == "publish-failing")
    context = PipelineContext(project_root=failing.path, episode_id=failing.path.name)
    state = load_state_from_plans(context)

    matrix = build_production_acceptance_matrix(context, state)
    release_bar = matrix["release_bars"]["publish"]

    assert release_bar["status"] == "failed"
    assert "publish/ffmpeg" in {case["case_id"] for case in release_bar["failed_required_cases"]}
    assert release_bar["next_action"] == "Fix the failed required acceptance case(s), then rerun obify acceptance matrix."


def test_public_cli_acceptance_matrix_prints_release_bar(tmp_path: Path) -> None:
    fixtures = create_publish_profile_fixtures(tmp_path / "fixtures")
    publish_ready = next(fixture for fixture in fixtures if fixture.name == "publish-ready")

    result = CliRunner().invoke(public_cli, ["acceptance", "matrix", str(publish_ready.path)])

    assert result.exit_code == 0, result.output
    assert "release bar: target=publish status=passed" in result.output
    assert "release summary: publish-ready release bar passed." in result.output
    report_path = publish_ready.path / "cache" / "reviews" / "production-acceptance-matrix.json"
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["release_bars"]["publish"]["status"] == "passed"


def test_v2_release_candidate_runbook_builds_exact_command_path(tmp_path: Path) -> None:
    episode = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-001"

    runbook = build_release_candidate_runbook(
        episode,
        options=ReleaseCandidateOptions(
            production_mode="hybrid",
            target_release_bar="publish",
            use_after_effects_renderer_shell=True,
        ),
    )

    commands = {item["step"]: item["command"] for item in runbook["commands"]}
    assert runbook["kind"] == "obify.v2.release_candidate_runbook"
    assert runbook["recommended_readiness"]["profile"] == "publish"
    assert "--production-mode hybrid" in commands["run"]
    assert "--require-media-ready --require-template-ready" in commands["run"]
    assert commands["creator_review"].startswith("Open the final MP4")
    assert "--decision approve_with_notes" in commands["approve"]
    assert "--target-release-bar publish" in commands["matrix"]
    assert "--use-ae-renderer-shell" in commands["matrix"]
    assert any("creator requests any revision" in condition for condition in runbook["stop_conditions"])


def test_public_cli_pilot_release_candidate_prints_command_path(tmp_path: Path) -> None:
    episode = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-001"

    result = CliRunner().invoke(
        public_cli,
        [
            "pilot",
            "release-candidate",
            str(episode),
            "--production-mode",
            "ffmpeg",
            "--target-release-bar",
            "pilot",
        ],
    )

    assert result.exit_code == 0, result.output
    assert "release candidate:" in result.output
    assert "settings: mode=ffmpeg target=pilot ae_required=false" in result.output
    assert "recommended readiness: profile=pilot" in result.output
    assert "obify pilot run" in result.output
    assert "obify acceptance matrix" in result.output
    assert "success:" in result.output


def test_v2_real_channel_candidate_selection_accepts_publish_episode(tmp_path: Path) -> None:
    channel = tmp_path / "channels" / "the-footnoted"
    episode = channel / "videos" / "episode-001"
    episode.mkdir(parents=True)
    (channel / "channel.yaml").write_text(
        "readiness:\n"
        "  profile: publish\n"
        "generation:\n"
        "  image:\n"
        "    enabled: true\n"
        "    provider: fal\n"
        "    model: fal-ai/imagen4/preview\n"
        "  voice:\n"
        "    enabled: true\n"
        "    provider: elevenlabs\n"
        "    voice_id: voice-123\n"
        "    model: eleven_v3\n"
        "inputs:\n"
        "  inherit_channel_existing_assets: true\n",
        encoding="utf-8",
    )
    templates = channel / "templates"
    templates.mkdir()
    (templates / "template.library.yaml").write_text(
        "templates:\n"
        "  - id: documentary-card\n"
        "    renderer: ffmpeg\n"
        "    tags: [documentary]\n"
        "    slots:\n"
        "      - id: image\n"
        "        kind: image\n",
        encoding="utf-8",
    )
    (episode / "obify.yaml").write_text(
        "title: Episode 001\n"
        "prompt: A real release candidate about Elijah by the brook.\n",
        encoding="utf-8",
    )

    report = build_real_channel_candidate_selection(episode)

    assert report["status"] == "selected"
    assert report["ready_for_live_provider_approval"] is True
    assert report["readiness"]["profile"] == "publish"
    assert report["templates"]["template_count"] == 1
    assert report["media"]["inherit_channel_existing_assets"] is True
    assert report["next_action"] == "Ask the creator to approve this candidate before running live providers."


def test_v2_project_settings_inherit_channel_research_without_episode_config(tmp_path: Path) -> None:
    from obify.app.cli import commands as commands_module

    channel = tmp_path / "channels" / "history-lab"
    episode = channel / "videos" / "episode-001"
    episode.mkdir(parents=True)
    (channel / "channel.yaml").write_text(
        "title: History Lab\n"
        "prompt: Channel default documentary prompt.\n"
        "research:\n"
        "  provider: gpt_researcher\n"
        "  depth: standard\n"
        "  query: channel-level research query\n",
        encoding="utf-8",
    )

    settings = commands_module._v2_project_settings(episode)

    assert settings["title"] == "History Lab"
    assert settings["prompt"] == "Channel default documentary prompt."
    assert settings["research"]["provider"] == "gpt_researcher"
    assert settings["research"]["query"] == "channel-level research query"


def test_v2_project_settings_reads_episode_source_file(tmp_path: Path) -> None:
    from obify.app.cli import commands as commands_module

    episode = tmp_path / "channels" / "studio" / "videos" / "long-story"
    episode.mkdir(parents=True)
    (episode / "obify.yaml").write_text(
        "title: Long Story\n"
        "prompt: Turn this long story into a cinematic episode.\n"
        "source_file: input.md\n",
        encoding="utf-8",
    )
    (episode / "input.md").write_text(
        "Line one of a long source story.\n"
        "Line two adds more context.\n"
        "Line three explains the stakes.\n",
        encoding="utf-8",
    )

    settings = commands_module._v2_project_settings(episode)

    assert settings["title"] == "Long Story"
    assert not settings["prompt"].startswith("Turn this long story into a cinematic episode.")
    assert "Line two adds more context." in settings["prompt"]


def test_v2_project_settings_falls_back_to_input_markdown(tmp_path: Path) -> None:
    from obify.app.cli import commands as commands_module

    episode = tmp_path / "channels" / "studio" / "videos" / "input-fallback"
    episode.mkdir(parents=True)
    (episode / "obify.yaml").write_text("title: Input Fallback\n", encoding="utf-8")
    (episode / "input.md").write_text("A long source idea from input.md.", encoding="utf-8")

    settings = commands_module._v2_project_settings(episode)

    assert settings["prompt"] == "A long source idea from input.md."


def test_v2_project_settings_reports_missing_source_file(tmp_path: Path) -> None:
    from obify.app.cli import commands as commands_module

    episode = tmp_path / "channels" / "studio" / "videos" / "missing-source"
    episode.mkdir(parents=True)
    (episode / "obify.yaml").write_text(
        "title: Missing Source\n"
        "source_file: input.md\n",
        encoding="utf-8",
    )

    with pytest.raises(click.ClickException, match="source_file is missing"):
        commands_module._v2_project_settings(episode)


def test_v2_project_settings_cli_prompt_overrides_missing_source_file(tmp_path: Path) -> None:
    from obify.app.cli import commands as commands_module

    episode = tmp_path / "channels" / "studio" / "videos" / "prompt-override"
    episode.mkdir(parents=True)
    (episode / "obify.yaml").write_text(
        "title: Prompt Override\n"
        "source_file: input.md\n",
        encoding="utf-8",
    )

    settings = commands_module._v2_project_settings(episode, prompt="Use this direct prompt.")

    assert settings["prompt"] == "Use this direct prompt."


def test_v2_project_settings_falls_back_to_legacy_yaml_prompt_when_no_source_file(tmp_path: Path) -> None:
    from obify.app.cli import commands as commands_module

    episode = tmp_path / "channels" / "studio" / "videos" / "legacy-prompt"
    episode.mkdir(parents=True)
    (episode / "obify.yaml").write_text(
        "title: Legacy Prompt\n"
        "prompt: Use this old YAML prompt as a fallback.\n",
        encoding="utf-8",
    )

    settings = commands_module._v2_project_settings(episode)

    assert settings["prompt"] == "Use this old YAML prompt as a fallback."


def test_v2_project_settings_rejects_scaffold_input_guide_text(tmp_path: Path) -> None:
    from obify.app.cli import commands as commands_module

    episode = tmp_path / "channels" / "studio" / "videos" / "starter-guide"
    episode.mkdir(parents=True)
    (episode / "obify.yaml").write_text(
        "title: Starter Guide\n"
        "source_file: input.md\n",
        encoding="utf-8",
    )
    (episode / "input.md").write_text(
        commands_module._episode_input_markdown(title="Starter Guide"),
        encoding="utf-8",
    )

    with pytest.raises(click.ClickException, match="source_file still contains the starter guide"):
        commands_module._v2_project_settings(episode)


def test_v2_project_settings_episode_research_overrides_channel_defaults(tmp_path: Path) -> None:
    from obify.app.cli import commands as commands_module

    channel = tmp_path / "channels" / "history-lab"
    episode = channel / "videos" / "episode-001"
    episode.mkdir(parents=True)
    (channel / "channel.yaml").write_text(
        "research:\n"
        "  provider: gpt_researcher\n"
        "  depth: standard\n"
        "  query: channel-level research query\n",
        encoding="utf-8",
    )
    (episode / "obify.yaml").write_text(
        "title: Episode 001\n"
        "research:\n"
        "  depth: deep\n"
        "  query: episode-specific research query\n",
        encoding="utf-8",
    )

    settings = commands_module._v2_project_settings(episode)

    assert settings["research"]["provider"] == "gpt_researcher"
    assert settings["research"]["depth"] == "deep"
    assert settings["research"]["query"] == "episode-specific research query"


def test_v2_real_channel_candidate_selection_blocks_wrong_profile(tmp_path: Path) -> None:
    episode = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-001"
    episode.mkdir(parents=True)
    (episode / "obify.yaml").write_text(
        "title: Episode 001\n"
        "prompt: A real release candidate.\n"
        "readiness:\n"
        "  profile: draft\n",
        encoding="utf-8",
    )

    report = build_real_channel_candidate_selection(episode)

    assert report["status"] == "blocked"
    assert "readiness_profile" in {check["id"] for check in report["failed_required_checks"]}
    assert report["ready_for_live_provider_approval"] is False


def test_public_cli_pilot_select_candidate_prints_selection_report(tmp_path: Path) -> None:
    episode = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-001"
    episode.mkdir(parents=True)
    (episode / "obify.yaml").write_text(
        "title: Episode 001\n"
        "prompt: A real release candidate.\n"
        "readiness:\n"
        "  profile: publish\n",
        encoding="utf-8",
    )

    result = CliRunner().invoke(public_cli, ["pilot", "select-candidate", str(episode)])

    assert result.exit_code == 0, result.output
    assert "candidate selection: status=selected target=publish mode=hybrid" in result.output
    assert "readiness: profile=publish" in result.output
    assert "planned run: obify pilot run" in result.output
    assert "planned release bar: obify acceptance matrix" in result.output


def test_public_cli_pilot_select_candidate_strict_fails_blocked_candidate(tmp_path: Path) -> None:
    episode = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-001"
    episode.mkdir(parents=True)
    (episode / "obify.yaml").write_text(
        "title: Episode 001\n"
        "prompt: A real release candidate.\n"
        "readiness:\n"
        "  profile: draft\n",
        encoding="utf-8",
    )

    result = CliRunner().invoke(public_cli, ["pilot", "select-candidate", str(episode), "--strict"])

    assert result.exit_code == 1, result.output
    assert "candidate selection: status=blocked" in result.output
    assert "required readiness_profile: failed" in result.output


def test_v2_write_live_provider_approval_records_non_publish_checkpoint(tmp_path: Path) -> None:
    episode = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-001"
    episode.mkdir(parents=True)
    (episode / "obify.yaml").write_text(
        "title: Episode 001\n"
        "prompt: A selected release candidate.\n"
        "readiness:\n"
        "  profile: publish\n",
        encoding="utf-8",
    )

    path = write_live_provider_approval(
        episode,
        note="Creator approved live provider execution.",
        approved_by="Emmanuel",
    )

    approval = json.loads(path.read_text(encoding="utf-8"))
    assert approval["kind"] == "obify.v2.live_provider_approval"
    assert approval["decision"] == "approve_live_provider_run"
    assert approval["approved"] is True
    assert approval["not_publish_approval"] is True
    assert approval["approved_by"] == "Emmanuel"
    assert approval["candidate_status"] == "selected"
    assert approval["planned_run_command"].startswith("obify pilot run")
    assert approval["planned_release_bar_command"].startswith("obify acceptance matrix")


def test_v2_write_live_provider_approval_blocks_unselected_candidate(tmp_path: Path) -> None:
    episode = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-001"
    episode.mkdir(parents=True)
    (episode / "obify.yaml").write_text(
        "title: Episode 001\n"
        "prompt: A selected release candidate.\n"
        "readiness:\n"
        "  profile: draft\n",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="readiness_profile"):
        write_live_provider_approval(episode, note="Approved.")


def test_public_cli_pilot_approve_live_requires_confirm_spend(tmp_path: Path) -> None:
    episode = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-001"
    episode.mkdir(parents=True)
    (episode / "obify.yaml").write_text(
        "title: Episode 001\n"
        "prompt: A selected release candidate.\n"
        "readiness:\n"
        "  profile: publish\n",
        encoding="utf-8",
    )

    result = CliRunner().invoke(
        public_cli,
        ["pilot", "approve-live", str(episode), "--note", "Approved."],
    )

    assert result.exit_code != 0
    assert "--confirm-spend is required" in result.output


def test_public_cli_pilot_approve_live_writes_checkpoint(tmp_path: Path) -> None:
    episode = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-001"
    episode.mkdir(parents=True)
    (episode / "obify.yaml").write_text(
        "title: Episode 001\n"
        "prompt: A selected release candidate.\n"
        "readiness:\n"
        "  profile: publish\n",
        encoding="utf-8",
    )

    result = CliRunner().invoke(
        public_cli,
        [
            "pilot",
            "approve-live",
            str(episode),
            "--note",
            "Creator approved live provider execution.",
            "--confirm-spend",
        ],
    )

    assert result.exit_code == 0, result.output
    assert "live provider approval: recorded" in result.output
    assert "not publish approval: true" in result.output
    assert "planned run: obify pilot run" in result.output
    assert episode.joinpath("cache", "reviews", "live-provider-approval.json").exists()


def test_v2_release_candidate_fixture_dry_run_passes_publish_ready_fixture(tmp_path: Path) -> None:
    report = build_release_candidate_fixture_dry_run(tmp_path / "dry-run")

    assert report["kind"] == "obify.v2.release_candidate_fixture_dry_run"
    assert report["status"] == "passed"
    assert report["fixture"]["name"] == "publish-ready"
    assert report["release_bar"]["status"] == "passed"
    assert report["target_release_bar"] == "publish"
    assert report["matrix_report_path"] == "cache/reviews/production-acceptance-matrix.json"
    assert report["report_path"] == "cache/reviews/release-candidate-dry-run.json"
    assert Path(report["fixture"]["path"]).joinpath(report["report_path"]).exists()


def test_v2_release_candidate_fixture_dry_run_fails_known_failing_fixture(tmp_path: Path) -> None:
    report = build_release_candidate_fixture_dry_run(
        tmp_path / "dry-run",
        fixture_name="publish-failing",
    )

    assert report["status"] == "failed"
    assert report["fixture"]["name"] == "publish-failing"
    assert "publish/ffmpeg" in {case["case_id"] for case in report["release_bar"]["failed_required_cases"]}
    assert "Fix the dry-run fixture" in report["next_action"]


def test_public_cli_acceptance_release_candidate_dry_run_prints_verdict(tmp_path: Path) -> None:
    result = CliRunner().invoke(
        public_cli,
        ["acceptance", "release-candidate-dry-run", str(tmp_path / "dry-run")],
    )

    assert result.exit_code == 0, result.output
    assert "release candidate dry-run: status=passed fixture=publish-ready target=publish" in result.output
    assert "release bar: status=passed" in result.output
    assert "next: Use this same release-candidate command path on a real channel episode." in result.output


def test_public_cli_acceptance_fixtures_creates_profile_projects(tmp_path: Path) -> None:
    output_dir = tmp_path / "profile-fixtures"

    result = CliRunner().invoke(public_cli, ["acceptance", "fixtures", str(output_dir)])

    assert result.exit_code == 0, result.output
    assert "acceptance fixtures: 4 project(s)" in result.output
    assert "publish-ready: profile=publish expected=publish_ready" in result.output
    assert output_dir.joinpath("publish-ready", "cache", "plans", "approval-record.json").exists()
    assert output_dir.joinpath("publish-failing", "cache", "plans", "review-report.json").exists()


def test_v2_publish_package_writes_youtube_ready_handoff(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="episode-001")
    final_path = context.project.final_output_path
    final_path.parent.mkdir(parents=True)
    final_path.write_bytes(b"video")
    state = PipelineState(
        episode=EpisodePlan(
            episode_id="episode-001",
            title="Elijah And The Dry Brook",
            channel_id="the-footnoted",
            tone="cinematic documentary",
        ),
        editorial=EditorialPlan(title="Elijah And The Dry Brook", premise="Elijah obeys God beside a drying brook."),
        script=ScriptPlan(
            title="Elijah And The Dry Brook",
            segments=(ScriptSegment(segment_id="seg-001", scene_id="scene-001", text="Elijah waits."),),
        ),
        scenes=(
            ScenePlan(
                scene_id="scene-001",
                title="The brook dries",
                narration="Elijah waits.",
                role="intro",
                desired_template_tags=("documentary", "lower-third"),
            ),
        ),
        timing=TimingPlan(duration_sec=12.0),
        assets=AssetPlan(
            assets=(
                AssetRef(
                    asset_id="visual-001",
                    kind="image",
                    path="cache/assets/image/visual-001.png",
                    scene_id="scene-001",
                ),
            )
        ),
        render=RenderPlan(
            jobs=(
                RenderJob(
                    job_id="render-scene-001",
                    renderer="ffmpeg",
                    scene_id="scene-001",
                    output_path="cache/renders/scene-001.ffmpeg.mp4",
                    duration_sec=12.0,
                    status="rendered",
                ),
            )
        ),
        assembly=AssemblyPlan(
            output_path="dist/final.mp4",
            segment_paths=("cache/renders/scene-001.ffmpeg.mp4",),
            metadata={"audio_mix_status": "mixed", "audio_mean_volume_db": -18.6, "audio_max_volume_db": -1.2},
        ),
        review=ReviewReport(passed=True, summary="Review passed with 0 warning(s)."),
        approval=ApprovalRecord(decision="approve_with_notes", publishable=True, creative_approved=True),
    )

    package = build_publish_package(context, state)
    manifest_path, checklist_path = write_publish_package(context, state)

    assert package["status"] == "publish_approved"
    assert package["final_status"] == "publish_ready"
    assert package["final_decision"]["status"] == "publish_ready"
    assert package["publishable"] is True
    assert package["final_output_path"] == "dist/final.mp4"
    assert "Elijah And The Dry Brook" in package["title_options"][0]
    assert "documentary" in package["tags"]
    assert package["thumbnail_brief"]["headline"] == "Elijah And The Dry Brook"
    assert package["checklist"][-1]["passed"] is True
    assert json.loads(manifest_path.read_text(encoding="utf-8"))["status"] == "publish_approved"
    assert json.loads(manifest_path.read_text(encoding="utf-8"))["final_status"] == "publish_ready"
    assert "Publish Checklist" in checklist_path.read_text(encoding="utf-8")
    assert "Final decision: publish_ready" in checklist_path.read_text(encoding="utf-8")


def test_v2_review_stage_passes_complete_placeholder_pipeline_with_warnings(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={
            "title": "Elijah And The Dry Brook",
            "prompt": "Elijah is sent to a dry brook.\nThe brook runs out and a new command arrives.",
            "tone": "cinematic documentary",
        },
    )
    state = PipelineOrchestrator(
        [
            EditorialStage(),
            ScriptStage(),
            SceneStage(),
            VoiceoverStage(),
            TimingStage(),
            ClipPlanningStage(),
            TemplateDirectionStage(),
            VisualStage(),
            ContinuityStage(),
            SoundStage(),
            AssetDecisionStage(),
            AssetStage(),
            TemplateStage(),
            RenderStage(),
        ]
    ).run(context)
    state = RenderStage(renderers={"ffmpeg": FakeV2Renderer()}, execute=True).run(
        context,
        state,
    )
    state = AssemblyStage(require_rendered=True).run(context, state)
    state = AudioMixStage().run(context, state)

    result = ReviewStage().run(context, state)

    assert result.review is not None
    assert result.review.passed is True
    assert any(finding.severity == "warning" for finding in result.review.findings)
    assert any("placeholder" in finding.message for finding in result.review.findings)
    assert result.review.summary.startswith("Review passed")
    assert result.review.metadata["template_readiness_status"] == "ready"
    assert (context.project.root / "cache" / "plans" / "template-readiness.json").exists()


def test_v2_review_stage_does_not_warn_for_resolved_visual_repair(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    state = PipelineState(
        visual_quality=VisualQualityPlan(
            decisions=(
                VisualQualityDecision(
                    asset_id="visual-001",
                    status="retry",
                    reason="Flowing water remains.",
                    repair_prompt="Dry brook, no flowing water.",
                ),
                VisualQualityDecision(
                    asset_id="visual-001--repair-01",
                    status="approved",
                    reason="Approved dry brook.",
                    metadata={"root_request_id": "visual-001"},
                ),
            ),
            metadata={"selected_asset_ids": {"visual-001": "visual-001--repair-01"}},
        )
    )

    result = ReviewStage().run(context, state)

    assert result.review is not None
    assert not any(finding.artifact_id == "visual-001" for finding in result.review.findings)


def test_v2_review_stage_reuses_cached_report_when_inputs_match(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="episode-001")
    state = PipelineState(timing=TimingPlan(duration_sec=4.0))

    PipelineOrchestrator([ReviewStage()]).run(context, state)
    reused = PipelineOrchestrator([ReviewStage()]).run(context, state)

    assert reused.review is not None
    assert reused.review.metadata["stage_cache"]["stage"] == "review"
    assert reused.artifacts["review_stage_cache"]["status"] == "reused"


def _review_ready_state(project_root: Path) -> PipelineState:
    (project_root / "cache" / "assets" / "image").mkdir(parents=True)
    (project_root / "cache" / "rendered").mkdir(parents=True)
    (project_root / "dist").mkdir(parents=True)
    (project_root / "cache" / "assets" / "image" / "visual-001.png").write_bytes(b"fake-image")
    (project_root / "cache" / "rendered" / "scene-001.mp4").write_bytes(b"fake-segment")
    (project_root / "dist" / "final.mp4").write_bytes(b"fake-final")
    return PipelineState(
        episode=EpisodePlan(episode_id="episode-001", title="The Dry Brook", tone="cinematic documentary"),
        editorial=EditorialPlan(
            title="The Dry Brook",
            premise="Elijah waits beside a drying brook.",
            beats=(EditorialBeat(beat_id="beat-001", summary="Elijah waits.", purpose="opening"),),
        ),
        script=ScriptPlan(
            title="The Dry Brook",
            segments=(
                ScriptSegment(
                    segment_id="segment-001",
                    scene_id="scene-001",
                    text="Elijah waits beside the dry brook.",
                    estimated_duration_sec=6.0,
                ),
            ),
        ),
        scenes=(
            ScenePlan(
                scene_id="scene-001",
                title="The Dry Brook",
                narration="Elijah waits beside the dry brook.",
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
                    text="Elijah waits beside the dry brook.",
                ),
            ),
            voiceover=VoiceoverPlan(
                asset_id="voiceover-main",
                path="cache/assets/voiceover/main.mp3",
                duration_sec=6.0,
                provider="elevenlabs",
            ),
        ),
        clips=ClipPlan(
            clips=(
                Clip(
                    clip_id="clip-001",
                    scene_id="scene-001",
                    start_sec=0.0,
                    end_sec=6.0,
                    narration="Elijah waits beside the dry brook.",
                    visual_brief="Elijah beside a dry brook, cinematic documentary frame.",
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
                    kind="generate",
                    asset_kind="image",
                    reason="No approved image exists.",
                    scene_id="scene-001",
                    clip_id="clip-001",
                    provider="fake",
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
                    prompt="Elijah beside a dry brook.",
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
                ),
            ),
        ),
        continuity=ContinuityPlan(),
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
    )


def test_v2_source_grounding_report_accepts_research_handoff(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="episode-001")
    state = (
        _review_ready_state(context.project.root)
        .with_production_brief(
            ProductionBrief(
                title="The Dry Brook",
                premise="A researched documentary.",
                research_need="standard",
            )
        )
        .with_research(
            ResearchDossier(
                topic="The Dry Brook",
                sources=(ResearchSource(source_id="src-001", title="1 Kings 17"),),
                claims=(
                    ResearchClaim(
                        claim_id="claim-001",
                        text="Elijah waited by the brook Cherith.",
                        source_ids=("src-001",),
                    ),
                ),
                metadata={"status": "ready"},
            )
        )
        .with_editorial(
            EditorialPlan(
                title="The Dry Brook",
                premise="A researched documentary.",
                beats=(
                    EditorialBeat(
                        beat_id="beat-001",
                        summary="Elijah waited by the brook Cherith.",
                        metadata={"source_ids": ("src-001",), "claim_ids": ("claim-001",)},
                    ),
                ),
            )
        )
        .with_script(
            ScriptPlan(
                title="The Dry Brook",
                segments=(
                    ScriptSegment(
                        segment_id="segment-001",
                        scene_id="scene-001",
                        text="Elijah waited by the brook Cherith.",
                        metadata={"source_ids": ("src-001",), "claim_ids": ("claim-001",)},
                    ),
                ),
            )
        )
        .with_scenes(
            (
                ScenePlan(
                    scene_id="scene-001",
                    title="The Dry Brook",
                    narration="Elijah waited by the brook Cherith.",
                    metadata={"source_ids": ("src-001",), "claim_ids": ("claim-001",)},
                    beats=(
                        SceneBeat(
                            beat_id="beat-001",
                            purpose="establish",
                            description="Elijah beside the brook Cherith.",
                            metadata={"source_ids": ("src-001",), "claim_ids": ("claim-001",)},
                        ),
                    ),
                ),
            )
        )
        .with_assets(
            AssetPlan(
                requests=(
                    AssetRequest(
                        request_id="visual-001",
                        kind="image",
                        scene_id="scene-001",
                        prompt="Elijah beside the brook Cherith.",
                        metadata={"source_ids": ("src-001",), "claim_ids": ("claim-001",)},
                    ),
                )
            )
        )
    )

    report = build_source_grounding_report(state)

    assert report["status"] == "ready"
    assert report["ready"] is True
    assert report["issue_count"] == 0
    assert {check["stage"] for check in report["checks"]} >= {
        "producer",
        "editorial",
        "script",
        "scene",
        "visual",
        "review",
    }


def test_v2_review_stage_blocks_researched_script_without_evidence(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="episode-001")
    state = (
        _review_ready_state(context.project.root)
        .with_production_brief(
            ProductionBrief(
                title="The Dry Brook",
                premise="A researched documentary.",
                research_need="standard",
            )
        )
        .with_research(
            ResearchDossier(
                topic="The Dry Brook",
                sources=(ResearchSource(source_id="src-001", title="1 Kings 17"),),
                claims=(
                    ResearchClaim(
                        claim_id="claim-001",
                        text="Elijah waited by the brook Cherith.",
                        source_ids=("src-001",),
                    ),
                ),
                metadata={"status": "ready"},
            )
        )
    )

    result = ReviewStage().run(context, state)

    assert result.review is not None
    assert result.review.passed is False
    assert result.review.metadata["source_grounding_status"] == "blocked"
    assert result.review.metadata["source_grounding_ready"] == "false"
    assert any("without valid source_ids or claim_ids" in finding.message for finding in result.review.findings)
    report = json.loads(context.cache.review_artifact("source-grounding").read_text(encoding="utf-8"))
    assert report["required"] is True
    assert report["issue_count"] > 0


def test_v2_review_stage_adds_quality_reviewer_agent_findings(tmp_path: Path) -> None:
    class _FakeQualityReviewer:
        name = "fake_publish_quality_reviewer"
        role = "quality_reviewer"

        def run(self, inputs: AgentInput) -> AgentResult:
            assert inputs.context["scene_count"] == 1
            assert inputs.context["timing"]["duration_sec"] == 6.0
            return AgentResult(
                intent={
                    "status": "revise",
                    "reason": "The edit needs a stronger opening before publishing.",
                    "story_score": 0.64,
                    "visual_score": 0.7,
                    "audio_score": 0.8,
                    "template_score": 0.75,
                    "publishability_score": 0.62,
                    "strengths": ["Clear topic."],
                    "recommendations": ["Open with a sharper hook."],
                    "findings": [
                        {
                            "severity": "warning",
                            "category": "editorial",
                            "scene_id": "scene-001",
                            "message": "Opening scene lacks a strong curiosity hook.",
                            "fix_hint": "Rewrite the first line around the central mystery.",
                        }
                    ],
                },
                confidence=0.88,
            )

    state = PipelineState(
        scenes=(ScenePlan(scene_id="scene-001", title="The Dry Brook", narration="Elijah waits."),),
        timing=TimingPlan(duration_sec=6.0),
    )
    agents = AgentRegistry(agents={}).with_agent(_FakeQualityReviewer())

    result = ReviewStage(agents=agents, enforce_quality_reviewer=True).run(
        PipelineContext(project_root=tmp_path / "episode-001", episode_id="episode-001"),
        state,
    )

    assert result.review is not None
    assert result.review.passed is False
    assert result.review.metadata["quality_reviewer_used"] == "true"
    assert result.review.metadata["quality_reviewer_enforced"] == "true"
    assert result.review.metadata["quality_reviewer_status"] == "revise"
    assert result.review.metadata["quality_reviewer_scores"]["story_score"] == 0.64
    assert result.review.metadata["quality_reviewer_recommendations"] == ("Open with a sharper hook.",)
    assert any("curiosity hook" in finding.message for finding in result.review.findings)
    assert any("Quality reviewer status is revise" in finding.message for finding in result.review.findings)


def test_v2_review_stage_passes_reviewer_media_inputs_to_agent(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="episode-001")
    state = _review_ready_state(context.project.root)

    class _FakeQualityReviewer:
        name = "fake_publish_quality_reviewer"
        role = "quality_reviewer"

        def run(self, inputs: AgentInput) -> AgentResult:
            assert inputs.context["media_input_count"] == 3
            assert inputs.context["source_grounding"]["status"] == "ready"
            assert inputs.context["source_grounding"]["ready"] is True
            by_kind = {item["kind"]: item for item in inputs.context["media_inputs"]}
            assert by_kind["final_video"]["path"] == "dist/final.mp4"
            assert by_kind["final_video"]["exists"] is True
            assert by_kind["rendered_segment"]["job_id"] == "render-001"
            assert by_kind["asset"]["asset_id"] == "visual-001"
            assert by_kind["asset"]["width"] == 1920
            return AgentResult(intent={"status": "approved", "reason": "Ready to publish."}, confidence=0.9)

    result = ReviewStage(agents=AgentRegistry(agents={}).with_agent(_FakeQualityReviewer())).run(context, state)

    assert result.review is not None
    assert result.review.passed is True
    assert result.review.metadata["quality_reviewer_media_input_count"] == "3"


def test_v2_review_stage_only_blocks_revise_when_quality_reviewer_is_enforced(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="episode-001")
    state = _review_ready_state(context.project.root)

    class _ReviseQualityReviewer:
        name = "revise_publish_quality_reviewer"
        role = "quality_reviewer"

        def run(self, inputs: AgentInput) -> AgentResult:
            return AgentResult(
                intent={
                    "status": "revise",
                    "reason": "Improve the opening title.",
                    "findings": [
                        {
                            "severity": "warning",
                            "category": "editorial",
                            "message": "Opening title is clear but not compelling.",
                        }
                    ],
                },
                confidence=0.8,
            )

    agents = AgentRegistry(agents={}).with_agent(_ReviseQualityReviewer())

    advisory = ReviewStage(agents=agents).run(context, state)
    strict = ReviewStage(agents=agents, enforce_quality_reviewer=True).run(context, state)

    assert advisory.review is not None
    assert advisory.review.passed is True
    assert advisory.review.metadata["quality_reviewer_enforced"] == "false"
    assert strict.review is not None
    assert strict.review.passed is False
    assert strict.review.metadata["quality_reviewer_enforced"] == "true"


def test_v2_review_stage_falls_back_when_quality_reviewer_contract_is_invalid(tmp_path: Path) -> None:
    class _InvalidQualityReviewer:
        name = "invalid_publish_quality_reviewer"
        role = "quality_reviewer"

        def run(self, inputs: AgentInput) -> AgentResult:
            return AgentResult(intent={"status": "approved"}, confidence=0.2)

    agents = AgentRegistry(agents={}).with_agent(_InvalidQualityReviewer())

    result = ReviewStage(agents=agents).run(
        PipelineContext(project_root=tmp_path / "episode-001", episode_id="episode-001"),
        PipelineState(timing=TimingPlan(duration_sec=4.0)),
    )

    assert result.review is not None
    assert result.review.metadata["quality_reviewer_used"] == "true"
    assert result.review.metadata["quality_reviewer_status"] == "not_configured"
    assert result.review.metadata["agent_diagnostics"][0]["role"] == "quality_reviewer"


def test_v2_review_stage_warns_when_voiceover_is_placeholder(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    state = PipelineState(
        timing=TimingPlan(
            duration_sec=4.0,
            voiceover=VoiceoverPlan(
                asset_id="voiceover-main",
                path="cache/assets/voiceover/voiceover.fake.txt",
                duration_sec=4.0,
                provider="fake",
                voice_id="placeholder",
                metadata={"placeholder": True},
            ),
        )
    )

    result = ReviewStage().run(context, state)

    assert result.review is not None
    assert any(finding.artifact_id == "voiceover-main" and "placeholder" in finding.message for finding in result.review.findings)


def test_v2_review_stage_blocks_unresolved_production_contracts(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="episode-001")
    scene = ScenePlan(scene_id="scene-001", title="The Dry Brook", narration="Elijah waits.")
    state = PipelineState(
        episode=EpisodePlan(episode_id="episode-001", title="The Dry Brook"),
        editorial=EditorialPlan(title="The Dry Brook", premise="Elijah waits."),
        script=ScriptPlan(
            title="The Dry Brook",
            segments=(ScriptSegment(segment_id="seg-001", scene_id="scene-001", text="Elijah waits."),),
        ),
        scenes=(scene,),
        timing=TimingPlan(
            duration_sec=5.0,
            cues=(
                TimingCue(cue_id="cue-001", scene_id="scene-001", start_sec=0.0, end_sec=3.0),
                TimingCue(cue_id="cue-002", scene_id="scene-001", start_sec=2.5, end_sec=5.0),
            ),
        ),
        clips=ClipPlan(
            clips=(
                Clip(
                    clip_id="scene-001-clip-01",
                    scene_id="scene-001",
                    start_sec=0.0,
                    end_sec=5.0,
                    template_role="lower-third",
                ),
            )
        ),
        assets=AssetPlan(
            requests=(
                AssetRequest(
                    request_id="visual-001",
                    kind="image",
                    scene_id="scene-001",
                    metadata={"clip_id": "scene-001-clip-01", "character_ids": ("elijah",)},
                ),
            )
        ),
        asset_decisions=AssetDecisionPlan(
            decisions=(
                AssetDecision(
                    decision_id="asset-decision-001",
                    request_id="visual-001",
                    kind="blocked",
                    asset_kind="image",
                    reason="Explicit image is missing.",
                    scene_id="scene-001",
                ),
            )
        ),
        continuity=ContinuityPlan(),
        template_usage=TemplateUsagePlan(),
        render=RenderPlan(jobs=()),
        assembly=AssemblyPlan(segment_paths=(), output_path=""),
    )

    result = ReviewStage().run(context, state)

    assert result.review is not None
    assert result.review.passed is False
    messages = tuple(finding.message for finding in result.review.findings)
    assert "Timing cues overlap." in messages
    assert any("Asset decision is blocked" in message for message in messages)
    assert any("Character visual request(s) missing continuity binding" in message for message in messages)
    assert any("Template-directed clip(s) missing usage records" in message for message in messages)


def test_v2_scene_template_contract_passes_executed_assembled_pipeline(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={
            "title": "Elijah And The Dry Brook",
            "prompt": "Elijah waits by a dry brook.",
        },
    )
    state = run_production_pipeline(
        context,
        options=ProductionPipelineOptions(execute_render=True, require_rendered_assembly=True),
    )

    report = build_scene_template_contract_report(state)

    assert report["ready"] is True
    assert report["issue_count"] == 0
    assert report["scenes"][0]["template_assignment_id"] == "template-scene-001"
    assert report["scenes"][0]["render_job_id"] == "render-scene-001"
    assert report["scenes"][0]["render_status"] == "rendered"
    assert report["scenes"][0]["assembly_included"] is True
    assert (context.project.root / "cache" / "plans" / "scene-template-contract.json").exists()
    assert (context.project.root / "cache" / "plans" / "template-readiness.json").exists()
    assert state.review is not None
    assert state.review.metadata["scene_template_contract_ready"] == "true"
    assert state.review.metadata["template_readiness_status"] == "ready"


def test_v2_template_readiness_report_reuses_preview_contract(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={
            "title": "Elijah And The Dry Brook",
            "prompt": "Elijah waits by a dry brook.",
        },
    )
    state = PipelineOrchestrator(
        [
            EditorialStage(),
            ScriptStage(),
            SceneStage(),
            VoiceoverStage(),
            TimingStage(),
            VisualStage(),
            SoundStage(),
            AssetStage(),
            TemplateStage(),
        ]
    ).run(context)

    report = build_template_readiness_report(state)

    assert report["kind"] == "obify.v2.template_readiness"
    assert report["readiness"]["status"] == "ready"
    assert report["scene_coverage"]["status"] == "complete"
    assert report["slot_coverage"]["status"] == "complete"
    assert report["asset_source_coverage"]["filled_slot_count"] >= 2


def test_v2_template_readiness_contract_reports_ready_state() -> None:
    scene = ScenePlan(scene_id="scene-001", title="The Dry Brook", narration="The brook dries.")
    assignment = TemplateAssignment(
        assignment_id="template-scene-001",
        scene_id=scene.scene_id,
        template_id="documentary-photo-card",
        renderer="static",
        slot_fills=(
            TemplateSlotFill(slot_id="headline", kind="text", value="The Dry Brook"),
            TemplateSlotFill(
                slot_id="photo",
                kind="image",
                value="cache/assets/image/visual-001.png",
                asset_id="visual-001",
            ),
        ),
        metadata={
            "required_slot_ids": ("headline", "photo"),
            "optional_slot_ids": (),
            "filled_slot_ids": ("headline", "photo"),
            "missing_required_slot_ids": (),
            "missing_optional_slot_ids": (),
            "slot_kinds": {"headline": "text", "photo": "image"},
        },
    )
    state = PipelineState(
        scenes=(scene,),
        templates=TemplatePlan(assignments=(assignment,)),
        assets=AssetPlan(
            assets=(
                AssetRef(
                    asset_id="visual-001",
                    kind="image",
                    path="cache/assets/image/visual-001.png",
                    scene_id=scene.scene_id,
                    metadata={"creator_media": True},
                ),
            )
        ),
    )

    report = build_template_readiness_report(state)

    assert report["kind"] == "obify.v2.template_readiness"
    assert report["scene_count"] == 1
    assert report["assignment_count"] == 1
    assert report["warning_count"] == 0
    assert report["scene_coverage"]["status"] == "complete"
    assert report["slot_coverage"]["status"] == "complete"
    assert report["slot_coverage"]["by_kind"]["text"]["filled_required"] == 1
    assert report["slot_coverage"]["by_kind"]["image"]["filled_required"] == 1
    assert report["asset_source_coverage"]["by_source"]["creator_media"]["count"] == 1
    assert report["asset_source_coverage"]["by_source"]["text"]["count"] == 1
    assert report["readiness"] == {
        "status": "ready",
        "summary": "Template preview is ready to continue.",
        "blocker_count": 0,
        "warning_count": 0,
        "action_count": 0,
        "actions": [],
        "fixes": [],
    }
    assert template_readiness_findings(report) == ()


def test_v2_template_readiness_contract_reports_missing_required_media() -> None:
    scene = ScenePlan(scene_id="scene-001", title="The Dry Brook", narration="The brook dries.")
    assignment = TemplateAssignment(
        assignment_id="template-scene-001",
        scene_id=scene.scene_id,
        template_id="required-photo-card",
        renderer="static",
        slot_fills=(TemplateSlotFill(slot_id="headline", kind="text", value="The Dry Brook"),),
        metadata={
            "required_slot_ids": ("headline", "photo"),
            "optional_slot_ids": ("caption",),
            "filled_slot_ids": ("headline",),
            "missing_required_slot_ids": ("photo",),
            "missing_optional_slot_ids": ("caption",),
            "slot_kinds": {"headline": "text", "photo": "image", "caption": "text"},
        },
    )
    state = PipelineState(
        scenes=(scene,),
        templates=TemplatePlan(assignments=(assignment,)),
    )

    report = build_template_readiness_report(state)
    findings = template_readiness_findings(report)

    assert assignment_readiness(assignment)["status"] == "needs_media"
    assert report["slot_coverage"]["status"] == "missing_required"
    assert report["slot_coverage"]["missing_required_count"] == 1
    assert report["slot_coverage"]["missing_optional_count"] == 1
    assert report["slot_coverage"]["by_kind"]["image"]["missing_required_slots"] == [
        {
            "scene_id": "scene-001",
            "assignment_id": "template-scene-001",
            "template_id": "required-photo-card",
            "slot_id": "photo",
            "kind": "image",
        }
    ]
    assert report["readiness"]["status"] == "needs_media"
    assert report["readiness"]["actions"] == [
        "Add creator media or enable placeholder asset preview/generation for required slots."
    ]
    assert report["readiness"]["fixes"][0]["kind"] == "missing_required_slot"
    assert report["readiness"]["fixes"][0]["slot_id"] == "photo"
    assert findings[0]["code"] == "template_readiness_needs_media"
    assert findings[1]["code"] == "missing_required_slot"
    assert findings[1]["scene_id"] == "scene-001"


def test_v2_template_readiness_contract_reports_creative_recommendation_warnings() -> None:
    scene = ScenePlan(scene_id="scene-001", title="The War Timeline", narration="The conflict widened.")
    assignment = TemplateAssignment(
        assignment_id="template-scene-001",
        scene_id=scene.scene_id,
        template_id="fallback-card",
        renderer="static",
        slot_fills=(TemplateSlotFill(slot_id="headline", kind="text", value="The War Timeline"),),
        metadata={
            "required_slot_ids": ("headline",),
            "filled_slot_ids": ("headline",),
            "missing_required_slot_ids": (),
            "candidate_template_ids": ("fallback-card",),
            "creative_director": {
                "used": True,
                "preferred_template_id": "war-timeline",
                "avoid_template_ids": ("fallback-card",),
            },
        },
    )
    state = PipelineState(
        scenes=(scene,),
        templates=TemplatePlan(assignments=(assignment,)),
    )

    warnings = recommendation_warnings(assignment)
    report = build_template_readiness_report(state)

    assert [warning["code"] for warning in warnings] == [
        "preferred_template_unavailable_or_filtered",
        "preferred_template_not_selected",
        "avoided_template_selected",
    ]
    assert assignment_readiness(assignment)["status"] == "needs_template_config"
    assert report["warning_count"] == 3
    assert report["readiness"]["status"] == "needs_template_config"
    assert report["readiness"]["action_count"] == 1
    assert [fix["warning_code"] for fix in report["readiness"]["fixes"]] == [
        "preferred_template_unavailable_or_filtered",
        "preferred_template_not_selected",
        "avoided_template_selected",
    ]


def test_v2_template_readiness_contract_blocks_scene_assignment_drift() -> None:
    scenes = (
        ScenePlan(scene_id="scene-001", title="Opening", narration="Opening narration."),
        ScenePlan(scene_id="scene-002", title="Evidence", narration="Evidence narration."),
    )
    assignments = (
        TemplateAssignment(
            assignment_id="template-scene-001-a",
            scene_id="scene-001",
            template_id="photo-card",
            renderer="static",
        ),
        TemplateAssignment(
            assignment_id="template-scene-001-b",
            scene_id="scene-001",
            template_id="timeline-card",
            renderer="static",
        ),
        TemplateAssignment(
            assignment_id="template-scene-999",
            scene_id="scene-999",
            template_id="orphan-card",
            renderer="static",
        ),
    )
    state = PipelineState(scenes=scenes, templates=TemplatePlan(assignments=assignments))

    coverage = scene_coverage(state)
    report = build_template_readiness_report(state)

    assert coverage["status"] == "incomplete"
    assert coverage["missing_scene_ids"] == ["scene-002"]
    assert coverage["duplicate_scene_ids"] == ["scene-001"]
    assert coverage["orphaned_scene_ids"] == ["scene-999"]
    assert report["readiness"]["status"] == "blocked"
    assert report["readiness"]["fixes"][0]["kind"] == "missing_scene_assignment"
    assert report["readiness"]["fixes"][1]["kind"] == "duplicate_scene_assignment"
    assert report["readiness"]["fixes"][2]["kind"] == "orphaned_scene_assignment"
    assert template_readiness_findings(report)[0]["severity"] == "error"


def test_v2_template_readiness_contract_classifies_slot_sources() -> None:
    assignment = TemplateAssignment(
        assignment_id="template-scene-001",
        scene_id="scene-001",
        template_id="mixed-slots",
        renderer="static",
        slot_fills=(
            TemplateSlotFill(slot_id="headline", kind="text", value="The Dry Brook"),
            TemplateSlotFill(slot_id="photo", kind="image", value="cache/assets/image/creator.png", asset_id="creator-image"),
            TemplateSlotFill(
                slot_id="preview",
                kind="image",
                value="cache/assets/image/preview.png",
                asset_id="preview-image",
            ),
            TemplateSlotFill(slot_id="voiceover", kind="audio", value="cache/assets/voiceover/vo.txt", asset_id="voiceover-main"),
            TemplateSlotFill(slot_id="data", kind="data", value="{year: 1945}"),
        ),
    )
    assets = AssetPlan(
        assets=(
            AssetRef(
                asset_id="creator-image",
                kind="image",
                path="cache/assets/image/creator.png",
                metadata={"creator_media": True},
            ),
            AssetRef(
                asset_id="preview-image",
                kind="image",
                path="cache/assets/image/preview.png",
                metadata={"synthetic_placeholder": True},
            ),
        )
    )
    state = PipelineState(templates=TemplatePlan(assignments=(assignment,)), assets=assets)
    asset_by_id = {asset.asset_id: asset for asset in assets.assets}

    coverage = asset_source_coverage((assignment,), state)

    assert [slot_fill_source(fill, asset_by_id) for fill in assignment.slot_fills] == [
        "text",
        "creator_media",
        "synthetic_preview",
        "voiceover",
        "literal",
    ]
    assert coverage["filled_slot_count"] == 5
    assert coverage["by_source"]["creator_media"]["count"] == 1
    assert coverage["by_source"]["synthetic_preview"]["count"] == 1
    assert coverage["by_source"]["voiceover"]["count"] == 1
    assert coverage["by_kind"]["image"]["sources"] == {
        "creator_media": 1,
        "synthetic_preview": 1,
    }


def test_v2_template_readiness_contract_reports_slot_coverage_without_state() -> None:
    assignment = TemplateAssignment(
        assignment_id="template-scene-001",
        scene_id="scene-001",
        template_id="mixed-required-slots",
        renderer="static",
        slot_fills=(TemplateSlotFill(slot_id="headline", kind="text", value="The Dry Brook"),),
        metadata={
            "required_slot_ids": ("headline", "photo", "clip"),
            "optional_slot_ids": ("caption",),
            "filled_slot_ids": ("headline",),
            "missing_required_slot_ids": ("photo", "clip"),
            "missing_optional_slot_ids": ("caption",),
            "slot_kinds": {"headline": "text", "photo": "image", "clip": "video", "caption": "text"},
        },
    )

    coverage = slot_coverage((assignment,))

    assert coverage["status"] == "missing_required"
    assert coverage["required_count"] == 3
    assert coverage["filled_required_count"] == 1
    assert coverage["missing_required_count"] == 2
    assert coverage["optional_count"] == 1
    assert coverage["missing_optional_count"] == 1
    assert coverage["by_kind"]["image"]["missing_required_slots"][0]["slot_id"] == "photo"
    assert coverage["by_kind"]["video"]["missing_required_slots"][0]["slot_id"] == "clip"
    assert coverage["by_kind"]["text"]["missing_optional_slots"][0]["slot_id"] == "caption"


def test_v2_scene_template_contract_flags_missing_assembly_segment(tmp_path: Path) -> None:
    scene = ScenePlan(scene_id="scene-001", title="The Dry Brook", narration="The brook dries.")
    assignment = TemplateAssignment(
        assignment_id="template-scene-001",
        scene_id=scene.scene_id,
        template_id="documentary-photo-card",
        renderer="static",
        slot_fills=(
            TemplateSlotFill(
                slot_id="image",
                kind="image",
                value="cache/assets/image/visual-001.png",
                asset_id="visual-001",
            ),
        ),
    )
    state = PipelineState(
        scenes=(scene,),
        templates=TemplatePlan(assignments=(assignment,)),
        assets=AssetPlan(
            assets=(
                AssetRef(
                    asset_id="visual-001",
                    kind="image",
                    path="cache/assets/image/visual-001.png",
                    scene_id=scene.scene_id,
                ),
            )
        ),
        timing=TimingPlan(duration_sec=5.0),
        render=RenderPlan(
            jobs=(
                RenderJob(
                    job_id="render-scene-001",
                    renderer="ffmpeg",
                    scene_id=scene.scene_id,
                    output_path="cache/renders/scene-001.ffmpeg.mp4",
                    duration_sec=5.0,
                    template_assignment_id="template-scene-001",
                    input_asset_ids=("visual-001",),
                    status="rendered",
                ),
            )
        ),
        assembly=AssemblyPlan(segment_paths=(), output_path="dist/final.mp4"),
    )

    report = build_scene_template_contract_report(state)

    assert report["ready"] is False
    assert report["issue_count"] == 1
    assert report["scenes"][0]["issues"][0]["code"] == "assembly_missing_scene_segment"


def test_v2_scene_template_contract_flags_missing_required_template_slots(tmp_path: Path) -> None:
    scene = ScenePlan(scene_id="scene-001", title="The Dry Brook", narration="The brook dries.")
    assignment = TemplateAssignment(
        assignment_id="template-scene-001",
        scene_id=scene.scene_id,
        template_id="image-required",
        renderer="static",
        slot_fills=(TemplateSlotFill(slot_id="headline", kind="text", value="The Dry Brook"),),
        metadata={
            "required_slot_ids": ("headline", "photo"),
            "optional_slot_ids": ("subtitle",),
            "filled_slot_ids": ("headline",),
            "missing_required_slot_ids": ("photo",),
            "missing_optional_slot_ids": ("subtitle",),
        },
    )
    state = PipelineState(
        scenes=(scene,),
        templates=TemplatePlan(assignments=(assignment,)),
        render=RenderPlan(
            jobs=(
                RenderJob(
                    job_id="render-scene-001",
                    renderer="ffmpeg",
                    scene_id=scene.scene_id,
                    output_path="cache/renders/scene-001.ffmpeg.mp4",
                    duration_sec=5.0,
                    template_assignment_id="template-scene-001",
                    status="ready",
                ),
            )
        ),
    )

    report = build_scene_template_contract_report(state)

    issue_codes = {issue["code"] for issue in report["scenes"][0]["issues"]}
    assert "template_missing_required_slots" in issue_codes
    assert "template_missing_optional_slots" in issue_codes
    assert report["scenes"][0]["missing_required_slot_ids"] == ("photo",)


def test_v2_review_stage_fails_incomplete_pipeline(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")

    result = ReviewStage().run(context, PipelineState())

    assert result.review is not None
    assert result.review.passed is False
    assert any(finding.message == "Missing required episode plan." for finding in result.review.findings)
    assert any(finding.message == "No scenes were planned." for finding in result.review.findings)


def test_v2_production_pipeline_preset_runs_planning_mode(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={
            "title": "Elijah And The Dry Brook",
            "prompt": "Elijah is sent to a dry brook.\nThe brook runs out and a new command arrives.",
            "tone": "cinematic documentary",
        },
    )

    result = run_production_pipeline(context)

    assert result.review is not None
    assert result.review.passed is True
    assert result.render is not None
    assert result.render.metadata["execution"] == "planned"
    assert result.assembly is not None
    assert result.assembly.segment_paths[0] == "cache/renders/scene-001.ffmpeg.mp4"
    assert (context.project.root / "cache" / "plans" / "episode-plan.json").exists()
    assert (context.project.root / "cache" / "plans" / "editorial-plan.json").exists()
    assert (context.project.root / "cache" / "plans" / "script-plan.json").exists()
    script_markdown = context.project.root / "script.md"
    assert script_markdown.exists()
    assert not (context.project.root / "cache" / "plans" / "script.md").exists()
    script_text = script_markdown.read_text(encoding="utf-8")
    assert script_text.startswith("# Elijah And The Dry Brook")
    assert "## Script" in script_text
    assert "### Scene 1:" in script_text
    assert "Narration:" in script_text
    assert "Visual Direction:" in script_text
    assert "Elijah is sent to a dry brook." in script_text
    assert "**Visual:**" not in script_text
    assert "Template Tags" not in script_text
    production_notes = context.project.root / "production-notes.md"
    assert production_notes.exists()
    production_notes_text = production_notes.read_text(encoding="utf-8")
    assert "## Scene Notes" in production_notes_text
    assert "**Visual:**" in production_notes_text
    assert "**Template Tags:**" in production_notes_text
    assert (context.project.root / "cache" / "plans" / "scene-plan.json").exists()
    assert (context.project.root / "cache" / "plans" / "template-plan.json").exists()
    latest = context.manifests.read_json(context.cache.pipeline_artifact("latest"))
    assert latest["stage"] == "review"
    assert latest["state"]["review"] is True


def test_v2_production_pipeline_preset_can_execute_render_jobs(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={
            "title": "Elijah And The Dry Brook",
            "prompt": "Elijah waits by a dry brook.",
        },
    )

    result = run_production_pipeline(
        context,
        options=ProductionPipelineOptions(execute_render=True, require_rendered_assembly=True),
    )

    assert result.render is not None
    assert result.render.jobs[0].status == "rendered"
    assert result.assembly is not None
    assert result.assembly.segment_paths == ("cache/renders/scene-001.ffmpeg.mp4",)
    assert result.review is not None
    assert result.review.passed is True
    assert (context.project.root / result.assembly.segment_paths[0]).exists()


def test_v2_agent_and_storage_boundaries_construct() -> None:
    result = AgentResult(intent={"tone": "cinematic"}, notes=("draft",))
    project = ProjectRef(root=Path("."), episode_id="ep-001")
    artifact = ArtifactRef(artifact_id="voiceover", path=Path("cache/voiceover.wav"), kind="audio")

    assert result.intent["tone"] == "cinematic"
    assert project.episode_id == "ep-001"
    assert artifact.kind == "audio"


def test_v2_agent_registry_runs_creative_intent_by_role() -> None:
    registry = AgentRegistry(agents={}).with_agent(_FakeVisualAgent())
    inputs = AgentInput(
        role="visual_director",
        task="Create visual intent for a scene beat.",
        context={"scene_title": "The Dry Brook"},
        constraints=("no readable text",),
    )

    result = registry.run(inputs)

    assert result.intent["prompt"] == "The Dry Brook cinematic establishing image"
    assert result.confidence == 0.9
    assert result.messages[0].code == "visual.intent"
    assert result.has_errors is False


def test_v2_storage_layout_and_manifest_round_trip(tmp_path: Path) -> None:
    project = ProjectRef(root=tmp_path / "episode-001", episode_id="ep-001")
    project.ensure_layout()
    cache = CacheLayout(project)
    store = ManifestStore()
    artifact = ArtifactRef(
        artifact_id="voiceover-001",
        path=cache.asset_artifact("voiceover", "voiceover.wav"),
        kind="audio",
        stage="voiceover",
        metadata={"duration_sec": 4.2},
    )
    registry = ArtifactRegistry().add(artifact)

    manifest_path = project.manifest_path("artifacts")
    store.write_json(
        manifest_path,
        {
            "artifacts": registry.as_manifest(root=project.root),
            "sample_text": "The village’s presence—its maps remain.",
        },
    )
    raw_manifest = manifest_path.read_text(encoding="utf-8")
    loaded = store.read_json(manifest_path)
    restored = ArtifactRegistry.from_manifest(loaded["artifacts"], root=project.root)

    assert project.cache_dir.exists()
    assert project.dist_dir.exists()
    assert cache.pipeline_artifact("timing") == project.pipeline_dir / "timing" / "state.json"
    assert "village’s presence—its" in raw_manifest
    assert "\\u2019" not in raw_manifest
    assert "\\u2014" not in raw_manifest
    assert loaded["artifacts"][0]["path"] == "cache/assets/voiceover/voiceover.wav"
    assert restored.get("voiceover-001") == artifact


def test_v2_skeleton_modules_import_cleanly() -> None:
    modules = (
        "obify.app",
        "obify.app.api",
        "obify.app.cli",
        "obify.app.cli.root",
        "obify.app.projects",
        "obify.app.desktop",
        "obify.app.mcp",
        "obify.agents.roles.producer",
        "obify.agents.roles.story_editor",
        "obify.agents.roles.retention_director",
        "obify.agents.roles.scene_writer",
        "obify.agents.roles.creative_director",
        "obify.agents.roles.visual_director",
        "obify.agents.roles.sound_director",
        "obify.agents.roles.copy_director",
        "obify.agents.roles.timing_director",
        "obify.agents.roles.quality_reviewer",
        "obify.agents.roles.publisher",
        "obify.agents.providers.configured",
        "obify.agents.providers.fake",
        "obify.agents.providers.openai",
        "obify.agents.providers.anthropic",
        "obify.domain",
        "obify.domain.voiceover",
        "obify.pipeline",
        "obify.pipeline.persistence",
        "obify.pipeline.presets",
        "obify.pipeline.stages.asset_stage",
        "obify.pipeline.stages.scene_stage",
        "obify.pipeline.stages.script_stage",
        "obify.pipeline.stages.editorial_stage",
        "obify.pipeline.stages.voiceover_direction_stage",
        "obify.pipeline.stages.voiceover_stage",
        "obify.pipeline.stages.timing_stage",
        "obify.pipeline.stages.visual_stage",
        "obify.pipeline.stages.sound_stage",
        "obify.pipeline.stages.template_stage",
        "obify.pipeline.stages.render_stage",
        "obify.pipeline.stages.assembly_stage",
        "obify.pipeline.stages.review_stage",
        "obify.quality",
            "obify.renderers.v2",
            "obify.renderers.ffmpeg",
            "obify.renderers.ffmpeg.v2",
            "obify.renderers.after_effects",
            "obify.templates.ae_v2",
        "obify.storage",
        "obify.storage.artifacts",
        "obify.storage.cache",
        "obify.storage.manifests",
        "obify.storage.projects",
        "obify.templates.ae_adapter_v2",
        "obify.templates.abstraction",
        "obify.templates.library_v2",
    )

    for module in modules:
        assert importlib.import_module(module)


def test_public_cli_exposes_only_the_v2_command_surface() -> None:
    result = CliRunner().invoke(public_cli, ["--help"])

    assert result.exit_code == 0, result.output
    for command in (
        "acceptance",
        "approve",
        "discover",
        "init",
        "inspect",
        "media",
        "pilot",
        "plan",
        "prepare",
        "produce",
        "proof",
        "render",
        "resume",
        "research",
        "review",
        "run",
        "templates",
    ):
        assert command in result.output
    for retired in ("generate", "build", "ae"):
        assert f"  {retired} " not in result.output


def test_init_channel_creates_a_professional_creator_workspace(tmp_path: Path) -> None:
    result = CliRunner().invoke(
        public_cli,
        ["--content-root", str(tmp_path), "init", "channel", "the-footnoted"],
    )

    assert result.exit_code == 0, result.output
    channel = tmp_path / "channels" / "the-footnoted"
    assert (channel / "channel.yaml").exists()
    assert (channel / "README.md").exists()
    assert (channel / "assets" / "stills").is_dir()
    assert (channel / "assets" / "video").is_dir()
    assert (channel / "assets" / "music").is_dir()
    assert (channel / "assets" / "sfx").is_dir()
    assert (channel / "templates" / "template.library.yaml").exists()
    assert (channel / "videos" / "README.md").exists()
    config = yaml.safe_load((channel / "channel.yaml").read_text(encoding="utf-8"))
    readme = (channel / "README.md").read_text(encoding="utf-8")
    assert config["channel_id"] == "the-footnoted"
    assert config["audience"] == "viewers looking for clear explanations and strong storytelling"
    assert config["format"] == "documentary explainer"
    assert config["visual_style"] == "cinematic documentary, realistic, high contrast, no readable text in generated images"
    assert config["template_strategy"] == "use templates when they improve the scene; fall back to ffmpeg when timing or fit is better"
    assert config["discovery"]["provider"] == "tavily"
    assert config["discovery"]["max_results"] == 8
    assert config["discovery"]["idea_prompt_template"] is None
    assert config["models"]["default_provider"] == "openai"
    assert config["models"]["creative"]["model"] == "gpt-4.1"
    assert config["models"]["creative"]["temperature"] == 0.3
    assert config["models"]["research"]["scanner"] == "gpt-4.1-mini"
    assert config["models"]["research"]["reasoning"] == "gpt-4.1"
    assert config["models"]["research"]["synthesis"] == "gpt-4.1"
    assert config["models"]["research"]["embedding"] == "text-embedding-3-small"
    assert config["research"]["engine"] == "gpt_researcher"
    assert config["research"]["missing_policy"] == "placeholder"
    assert config["research"]["profile"] == "standard"
    assert config["research"]["report_type"] == "deep"
    assert config["research"]["freshness"] == "none"
    assert config["research"]["custom_prompt"] is None
    assert config["research"]["sources"]["trusted_domains"] == []
    assert config["research"]["sources"]["seed_urls"] == []
    assert config["research"]["sources"]["documents"] == []
    assert config["research"]["sources"]["complement_seed_urls"] is True
    assert config["research"]["limits"]["timeout_sec"] == 600
    assert config["research"]["limits"]["max_iterations"] is None
    assert config["research"]["limits"]["max_results_per_query"] is None
    assert config["inputs"]["inherit_channel_existing_assets"] is True
    assert config["clip_planning"]["max_clip_duration_sec"] == 7.0
    assert config["clip_planning"]["min_clip_duration_sec"] == 2.0
    assert config["voiceover"]["mode"] == "chunked"
    assert config["voiceover"]["chunking"]["target_duration_sec"] == 60
    assert config["voiceover"]["chunking"]["max_duration_sec"] == 90
    assert "performance" not in config["voiceover"]
    assert config["voiceover"]["assembly"]["stitch_master"] is True
    assert config["voiceover"]["assembly"]["loudness_lufs"] == -16
    assert config["agents"]["enabled"] is True
    assert config["agents"]["fallback_policy"] == "block"
    assert "timeouts" not in config["agents"]
    assert config["agents"]["roles"]["producer"] is True
    assert config["agents"]["roles"]["story_editor"] is True
    assert config["agents"]["roles"]["retention_director"] is True
    assert config["agents"]["roles"]["scene_writer"] is True
    assert config["agents"]["roles"]["voice_director"] is True
    assert config["agents"]["roles"]["creative_director"] is True
    assert config["agents"]["roles"]["visual_director"] is True
    assert config["agents"]["roles"]["sound_director"] is True
    assert config["agents"]["roles"]["copy_director"] is True
    assert config["agents"]["roles"]["quality_reviewer"] is False
    assert config["generation"]["image"]["enabled"] is True
    assert config["generation"]["image"]["model"] == "openai/gpt-image-2"
    assert config["generation"]["image"]["reference_model"] == "openai/gpt-image-2/edit"
    assert config["generation"]["image"]["reference_argument"] == "image_urls"
    assert config["generation"]["image"]["reference_mode"] == "list"
    assert config["generation"]["voice"]["enabled"] is True
    assert config["generation"]["voice"]["voice_id"] is None
    assert config["generation"]["voice"]["model"] == "eleven_v3"
    assert config["generation"]["music"]["enabled"] is True
    assert config["generation"]["sfx"]["enabled"] is True
    assert config["quality"]["visual"]["enabled"] is False
    assert config["quality"]["visual"]["provider"] == "openai"
    assert config["quality"]["visual"]["enforce"] is False
    assert config["stage_cache"]["enabled"] is True
    channel_yaml = (channel / "channel.yaml").read_text(encoding="utf-8")
    assert "# Channel Identity" in channel_yaml
    assert "profile: standard # quick | standard | deep" in channel_yaml
    assert "freshness: none # none | recent | breaking" in channel_yaml
    assert "split_on: sequence # sequence | scene | beat" in channel_yaml
    assert "fallback_policy: block # block | warn" in channel_yaml
    assert "voice_director_sec:" not in channel_yaml
    assert "retention_director: true" in channel_yaml
    assert "voice_director: true" in channel_yaml
    assert "tag_density" not in channel_yaml
    assert "production_mode: ffmpeg # ffmpeg | after_effects | hybrid" in channel_yaml
    assert "obify init episode the-footnoted the-hidden-cost" in readme
    assert "obify plan videos/the-hidden-cost" in readme
    assert "obify prepare videos/the-hidden-cost" in readme
    assert "obify render videos/the-hidden-cost" in readme
    assert "obify review videos/the-hidden-cost" in readme
    assert "obify proof assembly-dry-run videos/the-hidden-cost" in readme
    assert "Autopilot shortcut" in readme
    assert "obify produce videos/the-hidden-cost" in readme
    assert "research_need" in readme
    assert "For allowed setting values, read the comments inside `channel.yaml` and each episode's `obify.yaml`." in readme
    assert "obify discover ideas the-footnoted" in readme
    assert "engine: gpt_researcher" in readme
    assert "Common values:" not in readme
    assert "quick     Light source support." not in readme
    assert "clip_planning:" not in readme
    assert "quality.visual:" not in readme
    assert "Advanced: Run One Step At A Time" in readme
    assert "obify run videos/the-hidden-cost --stop-after script" in readme
    assert "obify resume videos/the-hidden-cost --execute-next-stage" in readme
    assert 'obify templates import-ae "C:\\Downloads\\template.zip" --channel the-footnoted --confirm-use' in readme
    assert "template.library.yaml" not in readme


def test_public_cli_discover_ideas_can_create_episode_from_selected_topic(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from obify.app.cli import commands as commands_module
    from obify.discovery import DiscoveryIdea, DiscoveryResult

    class _FakeDiscoveryProvider:
        def __init__(self, *, api_key: str | None, search_depth: str = "advanced") -> None:
            self.api_key = api_key
            self.search_depth = search_depth

        def discover(
            self,
            *,
            channel_id: str,
            prompt: str,
            max_results: int,
            search_query: str | None = None,
        ) -> DiscoveryResult:
            assert "Format: documentary explainer" in str(search_query)
            assert "User prompt: strange forgotten historical events" in str(search_query)
            return DiscoveryResult(
                channel_id=channel_id,
                prompt=prompt,
                ideas=(
                    DiscoveryIdea(
                        idea_id="idea-001",
                        title="The Island That Never Was",
                        summary="A phantom island appeared on maps for decades before being disproven.",
                        angle="A story about trust in maps and institutions.",
                        source_urls=("https://example.test/phantom-island",),
                    ),
                ),
                metadata={"provider": "fake", "max_results": max_results, "search_query": search_query},
            )

    monkeypatch.setattr(commands_module, "TavilyTopicDiscoveryProvider", _FakeDiscoveryProvider)
    runner = CliRunner()

    result = runner.invoke(public_cli, ["--content-root", str(tmp_path), "init", "channel", "the-footnoted"])
    assert result.exit_code == 0, result.output

    result = runner.invoke(
        public_cli,
        [
            "--content-root",
            str(tmp_path),
            "discover",
            "ideas",
            "the-footnoted",
            "--prompt",
            "strange forgotten historical events",
        ],
    )

    assert result.exit_code == 0, result.output
    assert "ideas discovered: the-footnoted" in result.output
    assert "search query:" in result.output
    assert "1. The Island That Never Was" in result.output
    ideas_path = tmp_path / "channels" / "the-footnoted" / "cache" / "discovery" / "ideas.json"
    assert ideas_path.exists()

    result = runner.invoke(
        public_cli,
        [
            "--content-root",
            str(tmp_path),
            "discover",
            "use",
            "the-footnoted",
            "1",
            "--episode",
            "the-island-that-never-was",
        ],
    )

    assert result.exit_code == 0, result.output
    episode = tmp_path / "channels" / "the-footnoted" / "videos" / "the-island-that-never-was"
    input_text = (episode / "input.md").read_text(encoding="utf-8")
    config = yaml.safe_load((episode / "obify.yaml").read_text(encoding="utf-8"))
    assert "episode ready from idea: the-island-that-never-was" in result.output
    assert "# The Island That Never Was" in input_text
    assert "Initial discovery links:" in input_text
    assert config["source_file"] == "input.md"
    assert "prompt" not in config


def test_v2_tavily_discovery_provider_uses_supplied_search_query() -> None:
    from obify.discovery.providers.tavily import TavilyTopicDiscoveryProvider

    captured: dict[str, object] = {}

    def _fake_search(payload: dict, api_key: str) -> dict:
        captured["api_key"] = api_key
        captured["payload"] = payload
        return {
            "results": [
                {
                    "title": "Forgotten Map Mystery",
                    "url": "https://example.test/map-mystery",
                    "content": "A strong documentary topic with evidence potential.",
                }
            ]
        }

    result = TavilyTopicDiscoveryProvider(api_key="tvly-test", search_client=_fake_search).discover(
        channel_id="history",
        prompt="raw user prompt",
        search_query="custom channel-aware search query",
        max_results=3,
    )

    assert captured["api_key"] == "tvly-test"
    assert captured["payload"]["query"] == "custom channel-aware search query"
    assert result.prompt == "raw user prompt"
    assert result.metadata["search_query"] == "custom channel-aware search query"
    assert result.ideas[0].title == "Forgotten Map Mystery"


def test_public_cli_templates_import_ae_registers_ready_template(tmp_path: Path) -> None:
    runner = CliRunner()
    result = runner.invoke(public_cli, ["--content-root", str(tmp_path), "init", "channel", "the-footnoted"])
    assert result.exit_code == 0, result.output

    zip_path = tmp_path / "history-timeline.zip"
    _write_fake_aepx_zip(zip_path, arc_prefix="history-timeline")
    result = runner.invoke(
        public_cli,
        [
            "--content-root",
            str(tmp_path),
            "templates",
            "import-ae",
            str(zip_path),
            "--channel",
            "the-footnoted",
            "--tag",
            "timeline",
            "--confirm-use",
        ],
    )

    assert result.exit_code == 0, result.output
    assert "AE template import: ready" in result.output
    assert "template: history-timeline" in result.output
    assert "slots: total=3 text=1 media=2" in result.output
    channel = tmp_path / "channels" / "the-footnoted"
    package = channel / "templates" / "vendor" / "history-timeline"
    assert (package / "template.obify.yaml").exists()
    assert (package / "template.mapping.yaml").exists()
    assert (package / "import-report.json").exists()

    registry = load_template_registry((channel / "templates" / "template.library.yaml",))
    spec = registry.get("history-timeline")
    assert spec is not None
    assert spec.renderer == "after_effects"
    assert spec.supports_scene is True
    assert spec.tags == ("after-effects", "imported", "ready", "timeline")
    assert spec.metadata["import_status"] == "ready"
    assert spec.metadata["requires_permission"] is False
    assert [slot.kind for slot in spec.slots] == ["text", "image", "video"]

    list_result = runner.invoke(public_cli, ["--content-root", str(tmp_path), "templates", "list", str(channel)])
    assert list_result.exit_code == 0, list_result.output
    assert "history-timeline [after_effects]" in list_result.output


def test_public_cli_templates_import_ae_requires_permission_until_approved(tmp_path: Path) -> None:
    runner = CliRunner()
    result = runner.invoke(public_cli, ["--content-root", str(tmp_path), "init", "channel", "the-footnoted"])
    assert result.exit_code == 0, result.output

    template_dir = tmp_path / "downloads" / "lower-third-pack"
    _write_fake_aepx(template_dir / "lower-third-pack.aepx")
    result = runner.invoke(
        public_cli,
        [
            "--content-root",
            str(tmp_path),
            "templates",
            "import-ae",
            str(template_dir),
            "--channel",
            "the-footnoted",
            "--tag",
            "lower-third",
        ],
    )

    assert result.exit_code == 0, result.output
    assert "AE template import: needs_permission" in result.output
    assert "obify templates approve lower-third-pack --channel <channel-id> --confirm-use" in result.output
    channel = tmp_path / "channels" / "the-footnoted"
    registry = load_template_registry((channel / "templates" / "template.library.yaml",))
    spec = registry.get("lower-third-pack")
    assert spec is not None
    assert spec.supports_scene is False
    assert spec.metadata["requires_permission"] is True

    approve_result = runner.invoke(
        public_cli,
        [
            "--content-root",
            str(tmp_path),
            "templates",
            "approve",
            "lower-third-pack",
            "--channel",
            "the-footnoted",
            "--confirm-use",
        ],
    )

    assert approve_result.exit_code == 0, approve_result.output
    assert "AE template approved: ready" in approve_result.output
    registry = load_template_registry((channel / "templates" / "template.library.yaml",))
    spec = registry.get("lower-third-pack")
    assert spec is not None
    assert spec.supports_scene is True
    assert spec.metadata["import_status"] == "ready"
    assert spec.metadata["requires_permission"] is False


def test_after_effects_inspector_resolves_install_directory(tmp_path: Path) -> None:
    install = tmp_path / "Adobe After Effects 2025"
    app = install / "Support Files" / "AfterFX.com"
    app.parent.mkdir(parents=True)
    app.write_text("fake executable", encoding="utf-8")
    nested_app = install / "Adobe After Effects 2025" / "Support Files" / "AfterFX.com"
    nested_app.parent.mkdir(parents=True)
    nested_app.write_text("fake executable", encoding="utf-8")

    assert resolve_after_effects_app(install) == app
    app.unlink()
    assert resolve_after_effects_app(install) == nested_app


def test_ae_import_binary_aep_can_use_after_effects_inspection_data(tmp_path: Path) -> None:
    runner = CliRunner()
    result = runner.invoke(public_cli, ["--content-root", str(tmp_path), "init", "channel", "the-footnoted"])
    assert result.exit_code == 0, result.output
    channel = tmp_path / "channels" / "the-footnoted"
    template_dir = tmp_path / "downloads" / "binary-pack"
    template_dir.mkdir(parents=True)
    (template_dir / "binary-pack.aep").write_bytes(b"fake binary aep")

    def _fake_inspector(project: Path, output_dir: Path) -> dict:
        assert project.name == "binary-pack.aep"
        assert output_dir.name == "inspection"
        return {
            "projectPath": project.as_posix(),
            "compositions": [
                {
                    "name": "Main Render",
                    "duration": 8.0,
                    "layers": [
                        {"name": "Main Title", "type": "text"},
                        {"name": "Photo Placeholder", "type": "image", "inPoint": 0.0, "outPoint": 4.0},
                        {"name": "Video Replace", "type": "video", "inPoint": 4.0, "outPoint": 8.0},
                    ],
                }
            ],
            "missingFootage": [],
            "errors": [],
        }

    import_result = import_after_effects_template(
        AEImportOptions(
            source=template_dir,
            channel_dir=channel,
            confirm_use=True,
            ae_inspector=_fake_inspector,
        )
    )

    assert import_result.status == "ready"
    assert import_result.inspection_source == "after_effects_script"
    assert import_result.slot_count == 3
    assert import_result.text_layer_count == 1
    assert import_result.media_layer_count == 2
    package = channel / "templates" / "vendor" / "binary-pack"
    assert (package / "inspection" / "after-effects-inspection.json").exists()
    mapping = yaml.safe_load((package / "template.mapping.yaml").read_text(encoding="utf-8"))
    assert mapping["render_comp"] == "Main Render"
    assert [slot["kind"] for slot in mapping["slots"]] == ["text", "image", "video"]
    registry = load_template_registry((channel / "templates" / "template.library.yaml",))
    spec = registry.get("binary-pack")
    assert spec is not None
    assert spec.supports_scene is True
    assert spec.metadata["import_status"] == "ready"
    assert spec.metadata["requires_help"] is False
    assert spec.metadata["slot_timings"]["photo-placeholder"] == {"start_sec": 0.0, "end_sec": 4.0}
    assert spec.metadata["slot_timings"]["video-replace"] == {"start_sec": 4.0, "end_sec": 8.0}
    assert spec.slots[1].metadata["start_sec"] == 0.0
    assert spec.slots[1].metadata["end_sec"] == 4.0


def test_ae_import_prefers_nested_media_placeholders_over_render_controls(tmp_path: Path) -> None:
    runner = CliRunner()
    result = runner.invoke(public_cli, ["--content-root", str(tmp_path), "init", "channel", "the-footnoted"])
    assert result.exit_code == 0, result.output
    channel = tmp_path / "channels" / "the-footnoted"
    template_dir = tmp_path / "downloads" / "mixkit-like"
    template_dir.mkdir(parents=True)
    (template_dir / "mixkit-like.aep").write_bytes(b"fake binary aep")

    def _fake_inspector(project: Path, output_dir: Path) -> dict:
        return {
            "projectPath": project.as_posix(),
            "compositions": [
                {
                    "name": "Render me!",
                    "duration": 55.0,
                    "layers": [
                        {"name": "CC", "type": "image", "sourceName": "Adjustment Layer 1", "inPoint": 0, "outPoint": 55},
                        {"name": "Black Out", "type": "image", "sourceName": "Black In", "inPoint": 53, "outPoint": 55},
                        {"name": "Scene_01", "type": "composition", "sourceName": "Scene_01", "inPoint": 0, "outPoint": 5},
                        {"name": "Scene_02", "type": "composition", "sourceName": "Scene_02", "inPoint": 5, "outPoint": 10},
                        {"name": "BG", "type": "image", "sourceName": "BG", "inPoint": 0, "outPoint": 55},
                    ],
                },
                {
                    "name": "Scene_01",
                    "duration": 5.0,
                    "layers": [
                        {"name": "Main Media_01", "type": "composition", "sourceName": "Main Media_01", "inPoint": 0, "outPoint": 5},
                    ],
                },
                {
                    "name": "Scene_02",
                    "duration": 5.0,
                    "layers": [
                        {"name": "Main Media_02", "type": "composition", "sourceName": "Main Media_02", "inPoint": 0, "outPoint": 5},
                    ],
                },
                {
                    "name": "Main Media_01",
                    "duration": 30.0,
                    "layers": [
                        {"name": "Frame", "type": "composition", "sourceName": "Frame", "inPoint": 0, "outPoint": 30},
                        {
                            "name": "mixkit-original-01.mp4",
                            "type": "video",
                            "sourceName": "mixkit-original-01.mp4",
                            "sourcePath": "C:/template/mixkit-original-01.mp4",
                            "inPoint": 0,
                            "outPoint": 21.0,
                        },
                    ],
                },
                {
                    "name": "Main Media_02",
                    "duration": 30.0,
                    "layers": [
                        {"name": "Frame", "type": "composition", "sourceName": "Frame", "inPoint": 0, "outPoint": 30},
                        {
                            "name": "mixkit-original-02.mp4",
                            "type": "video",
                            "sourceName": "mixkit-original-02.mp4",
                            "sourcePath": "C:/template/mixkit-original-02.mp4",
                            "inPoint": 0,
                            "outPoint": 22.0,
                        },
                    ],
                },
            ],
            "missingFootage": [],
            "errors": [],
        }

    import_result = import_after_effects_template(
        AEImportOptions(
            source=template_dir,
            channel_dir=channel,
            confirm_use=True,
            ae_inspector=_fake_inspector,
        )
    )

    assert import_result.status == "ready"
    assert import_result.slot_count == 2
    package = channel / "templates" / "vendor" / "mixkit-like"
    mapping = yaml.safe_load((package / "template.mapping.yaml").read_text(encoding="utf-8"))
    assert mapping["render_comp"] == "Render me!"
    assert [(slot["slot_id"], slot["kind"], slot["comp"], slot["layer"]) for slot in mapping["slots"]] == [
        ("main-media-01", "image", "Main Media_01", "mixkit-original-01.mp4"),
        ("main-media-02", "image", "Main Media_02", "mixkit-original-02.mp4"),
    ]
    assert "CC" not in {slot["layer"] for slot in mapping["slots"]}
    registry = load_template_registry((channel / "templates" / "template.library.yaml",))
    spec = registry.get("mixkit-like")
    assert spec is not None
    assert [slot.slot_id for slot in spec.slots] == ["main-media-01", "main-media-02"]
    assert spec.metadata["slot_timings"]["main-media-01"] == {"start_sec": 0.0, "end_sec": 21.0}


def test_public_cli_templates_import_ae_marks_binary_aep_as_needs_help(tmp_path: Path) -> None:
    runner = CliRunner()
    result = runner.invoke(public_cli, ["--content-root", str(tmp_path), "init", "channel", "the-footnoted"])
    assert result.exit_code == 0, result.output

    template_dir = tmp_path / "downloads" / "binary-pack"
    template_dir.mkdir(parents=True)
    (template_dir / "binary-pack.aep").write_bytes(b"fake binary aep")
    result = runner.invoke(
        public_cli,
        [
            "--content-root",
            str(tmp_path),
            "templates",
            "import-ae",
            str(template_dir),
            "--channel",
            "the-footnoted",
            "--confirm-use",
            "--skip-ae-inspect",
        ],
    )

    assert result.exit_code == 0, result.output
    assert "AE template import: needs_help" in result.output
    assert "Binary .aep project imported" in result.output
    channel = tmp_path / "channels" / "the-footnoted"
    registry = load_template_registry((channel / "templates" / "template.library.yaml",))
    spec = registry.get("binary-pack")
    assert spec is not None
    assert spec.supports_scene is False
    assert spec.metadata["requires_help"] is True


def test_public_cli_templates_import_ae_rejects_unsafe_zip_paths(tmp_path: Path) -> None:
    runner = CliRunner()
    result = runner.invoke(public_cli, ["--content-root", str(tmp_path), "init", "channel", "the-footnoted"])
    assert result.exit_code == 0, result.output
    zip_path = tmp_path / "unsafe-template.zip"
    with zipfile.ZipFile(zip_path, "w") as archive:
        archive.writestr("../escape.aepx", "<Project />")

    result = runner.invoke(
        public_cli,
        ["--content-root", str(tmp_path), "templates", "import-ae", str(zip_path), "--channel", "the-footnoted"],
    )

    assert result.exit_code != 0
    assert "unsafe zip member path" in result.output


def test_init_episode_creates_a_ready_to_produce_episode_workspace(tmp_path: Path) -> None:
    runner = CliRunner()
    channel_result = runner.invoke(public_cli, ["--content-root", str(tmp_path), "init", "channel", "the-footnoted"])
    assert channel_result.exit_code == 0, channel_result.output

    result = runner.invoke(
        public_cli,
        [
            "--content-root",
            str(tmp_path),
            "init",
            "episode",
            "the-footnoted",
            "the-hidden-cost",
            "--title",
            "The Hidden Cost",
            "--prompt",
            "A cinematic documentary-style video about unseen tradeoffs.",
            "--production-mode",
            "hybrid",
        ],
    )

    assert result.exit_code == 0, result.output
    assert "input:" in result.output
    assert "next:" in result.output
    assert "1. Edit" in result.output
    assert "2. Run: obify plan" in result.output
    assert "proof assembly-dry-run" not in result.output
    episode = tmp_path / "channels" / "the-footnoted" / "videos" / "the-hidden-cost"
    assert (episode / "obify.yaml").exists()
    assert (episode / "input.md").exists()
    assert (episode / "README.md").exists()
    assert (episode / "assets" / "stills").is_dir()
    assert (episode / "assets" / "video").is_dir()
    assert (episode / "assets" / "music").is_dir()
    assert (episode / "assets" / "sfx").is_dir()
    assert (episode / "templates" / "template.library.yaml").exists()
    assert (episode / "cache").is_dir()
    assert (episode / "dist").is_dir()
    config = yaml.safe_load((episode / "obify.yaml").read_text(encoding="utf-8"))
    input_text = (episode / "input.md").read_text(encoding="utf-8")
    readme = (episode / "README.md").read_text(encoding="utf-8")
    assert config["channel_id"] == "the-footnoted"
    assert config["episode_id"] == "the-hidden-cost"
    assert config["title"] == "The Hidden Cost"
    assert "prompt" not in config
    assert config["source_file"] == "input.md"
    assert "A cinematic documentary-style video about unseen tradeoffs." in input_text
    assert "Write or paste the source material" not in input_text
    assert config["production_mode"] == "hybrid"
    assert config["research_need"] == "auto"
    assert config["format"] == "documentary explainer"
    assert config["visual_style"] == "inherit"
    assert config["template_strategy"] == "inherit"
    assert config["clip_planning"]["max_clip_duration_sec"] == 7.0
    assert config["clip_planning"]["min_clip_duration_sec"] == 2.0
    assert config["characters"]["characters"] == []
    assert config["generation"]["image"]["enabled"] is True
    assert config["generation"]["image"]["model"] == "openai/gpt-image-2"
    assert config["generation"]["image"]["reference_model"] == "openai/gpt-image-2/edit"
    assert config["generation"]["voice"]["enabled"] is True
    assert config["generation"]["voice"]["model"] == "eleven_v3"
    assert config["generation"]["music"]["enabled"] is True
    assert config["generation"]["sfx"]["enabled"] is True
    assert config["quality"]["visual"]["enabled"] is False
    assert config["quality"]["visual"]["enforce"] is False
    assert config["quality"]["visual"]["max_repair_attempts"] == 1
    assert "input.md" in readme
    assert "For setting explanations and allowed values, open the channel-level `README.md`." in readme
    assert "Most episodes only need you to edit `input.md`, `title`, `target_duration_sec`, `production_mode`, and `research_need`." in readme
    assert "Common `obify.yaml` values" not in readme
    assert "readiness.profile:" not in readme
    assert "quality.visual:" not in readme
    assert "obify produce ." in readme
    assert "obify proof video ." in readme
    assert "Advanced: Run One Step At A Time" in readme
    assert "obify run . --stop-after script" in readme
    assert "obify resume . --execute-next-stage" in readme


def test_init_episode_requires_an_existing_channel(tmp_path: Path) -> None:
    result = CliRunner().invoke(
        public_cli,
        ["--content-root", str(tmp_path), "init", "episode", "missing-channel", "episode-001"],
    )

    assert result.exit_code != 0
    assert "Run: obify init channel missing-channel" in result.output


def test_v2_docs_include_provider_acceptance_runbook_and_fixture_boundaries() -> None:
    index = Path("docs/index.md").read_text(encoding="utf-8")
    creative_plan = Path("CREATIVE_ENGINE_PLAN.md").read_text(encoding="utf-8")
    contract_map = Path("docs/37-production-contract-map.md").read_text(encoding="utf-8")
    production_runbook = Path("docs/34-v2-production-runbook.md").read_text(encoding="utf-8")
    provider_runbook = Path("docs/35-provider-acceptance-runbook.md").read_text(encoding="utf-8")
    pilot_runbook = Path("docs/36-production-channel-pilot-runbook.md").read_text(encoding="utf-8")
    release_candidate_runbook = Path("docs/39-real-channel-release-candidate-runbook.md").read_text(
        encoding="utf-8"
    )
    clean_fixture_path = Path("scratch/provider-acceptance-template/videos/episode-004/obify.yaml")
    repair_fixture_path = Path("scratch/provider-acceptance-template/videos/episode-002/obify.yaml")
    clean_fixture = (
        clean_fixture_path.read_text(encoding="utf-8")
        if clean_fixture_path.exists()
        else "short clean publish-ready fixture"
    )
    repair_fixture = (
        repair_fixture_path.read_text(encoding="utf-8")
        if repair_fixture_path.exists()
        else "adversarial visual-repair stress fixture"
    )

    assert "Creative engine vision and execution plan" in index
    assert "Production contract map" in index
    assert "Active plan: CREATIVE_ENGINE_PLAN.md" in creative_plan
    assert "Current gate: Gate" in creative_plan
    assert "ProductionBrief" in contract_map
    assert "AssetDecisionPlan" in contract_map
    assert "Provider acceptance runbook" in index
    assert "Production channel pilot runbook" in index
    assert "Real channel release candidate runbook" in index
    assert "obify produce <episode>" in production_runbook
    assert "visual repair attempts" in production_runbook
    assert "provider acceptance runbook" in production_runbook
    assert "production channel pilot runbook" in production_runbook
    assert "real channel release candidate runbook" in production_runbook
    assert "episode-004" in provider_runbook
    assert "obify pilot run" in pilot_runbook
    assert "zero-warning review required" in pilot_runbook
    assert "obify pilot select-candidate" in release_candidate_runbook
    assert "obify pilot approve-live" in release_candidate_runbook
    assert "live-provider-approval.json" in release_candidate_runbook
    assert "obify pilot release-candidate" in release_candidate_runbook
    assert "obify acceptance release-candidate-dry-run" in release_candidate_runbook
    assert "creator review passed" in release_candidate_runbook
    assert "publish release bar passed" in release_candidate_runbook
    assert "short clean publish-ready fixture" in clean_fixture
    assert "episode-002" in provider_runbook
    assert "adversarial visual-repair stress fixture" in repair_fixture
    assert "run failed by provider" in provider_runbook
    assert "publish_approved" in provider_runbook


def test_public_cli_runs_the_pipeline_without_a_v2_namespace(tmp_path: Path) -> None:
    result = CliRunner().invoke(
        public_cli,
        ["run", str(tmp_path / "episode-001"), "--prompt", "A documentary opening.", "--stop-after", "script"],
    )

    assert result.exit_code == 0, result.output
    assert "stopped after: script" in result.output


def test_public_cli_produce_writes_creator_review_summary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from obify.app.cli import commands as commands_module

    episode = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-001"

    def _fake_settings(project: Path, **kwargs) -> dict:
        return {
            "title": kwargs.get("title") or project.name,
            "prompt": kwargs.get("prompt") or "A documentary opening.",
            "production_mode": kwargs.get("production_mode") or "ffmpeg",
        }

    def _fake_run(context: PipelineContext, options: ProductionPipelineOptions):
        assert options.execute_render is True
        assert options.require_rendered_assembly is True
        assert options.include_review is True
        assert options.production_mode == "ffmpeg"
        return PipelineState(
            render=RenderPlan(
                jobs=(
                        RenderJob(
                            job_id="render-001",
                            renderer="ffmpeg",
                            scene_id="scene-001",
                            output_path="cache/renders/scene-001.mp4",
                            duration_sec=6.0,
                            status="rendered",
                        ),
                )
            ),
            assembly=AssemblyPlan(
                segment_paths=("cache/renders/scene-001.mp4",),
                output_path="dist/final.mp4",
                metadata={
                    "audio_mix_status": "mixed",
                    "audio_mean_volume_db": -18.0,
                    "audio_max_volume_db": -1.5,
                },
            ),
            copy=CopyPlan(metadata={"repair_count": 1}),
            visual_quality=VisualQualityPlan(
                metadata={
                    "repair_attempt_count": 2,
                    "selected_asset_ids": {"visual-001": "visual-001--repair-01"},
                },
            ),
            review=ReviewReport(
                passed=True,
                summary="Review passed with 1 warning(s).",
                findings=(
                    ReviewFinding(
                        severity="warning",
                        category="audio",
                        message="Final audio mix should be reviewed on headphones.",
                        fix_hint="Listen before publishing.",
                    ),
                ),
            ),
        )

    monkeypatch.setattr(commands_module, "_v2_project_settings", _fake_settings)
    monkeypatch.setattr(commands_module, "run_production_pipeline", _fake_run)

    result = CliRunner().invoke(
        public_cli,
        ["produce", str(episode), "--prompt", "A documentary opening.", "--production-mode", "ffmpeg"],
    )

    assert result.exit_code == 0, result.output
    assert "Producing: episode-001" in result.output
    assert "status: needs_creator_review" in result.output
    assert "final video: dist/final.mp4" in result.output
    assert "auto repairs: visual_attempts=2 selected_visual_repairs=1 copy_repairs=1 audio_mix=mixed" in result.output
    assert "unresolved issues: 1" in result.output
    assert "warning audio: Final audio mix should be reviewed on headphones." in result.output
    assert "summary: cache/reviews/produce-summary.json" in result.output
    summary_path = episode / "cache" / "reviews" / "produce-summary.json"
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    assert summary["kind"] == "obify.v2.produce_summary"
    assert summary["status"] == "needs_creator_review"
    assert summary["review"]["status"] == "passed"
    assert summary["auto_repair"]["visual_attempt_count"] == 2
    assert summary["auto_repair"]["selected_visual_repair_count"] == 1
    assert summary["auto_repair"]["copy_repair_count"] == 1
    assert summary["unresolved_issue_count"] == 1
    assert summary["unresolved_issues"][0]["suggested_action"] == "Let Obify remix audio or inspect the audio mix report."
    assert summary["creator_review_next_action"] == "Watch the final video, then approve it or request revisions."
    assert any(action["id"] == "approve" and action["enabled"] for action in summary["creator_review_actions"])
    assert any(action["id"] == "remix_audio" and action["enabled"] for action in summary["creator_review_actions"])


def test_v2_creator_review_actions_recommend_plain_next_steps(tmp_path: Path) -> None:
    episode = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-001"
    summary_dir = episode / "cache" / "reviews"
    summary_dir.mkdir(parents=True)
    (summary_dir / "produce-summary.json").write_text(
        json.dumps(
            {
                "kind": "obify.v2.produce_summary",
                "status": "needs_creator_review",
                "episode": "episode-001",
                "final_output_path": "dist/final.mp4",
                "review": {"status": "passed", "summary": "Review passed.", "warning_count": 1, "error_count": 0},
                "auto_repair": {"visual_attempt_count": 0, "audio_mix_status": "mixed"},
                "unresolved_issue_count": 1,
                "unresolved_issues": [
                    {"severity": "warning", "category": "audio", "message": "Listen before publishing."}
                ],
            }
        )
        + "\n",
        encoding="utf-8",
    )

    actions = build_creator_review_actions(episode)

    by_id = {action["id"]: action for action in actions["actions"]}
    assert actions["kind"] == "obify.v2.creator_review_actions"
    assert actions["next_action"] == "Watch the final video, then approve it or request revisions."
    assert by_id["approve"]["enabled"] is True
    assert by_id["request_revision"]["enabled"] is True
    assert by_id["remix_audio"]["enabled"] is True
    assert by_id["repair_visuals"]["enabled"] is False


def test_public_cli_review_actions_show_creator_commands(tmp_path: Path) -> None:
    episode = tmp_path / "episode-001"
    summary_dir = episode / "cache" / "reviews"
    summary_dir.mkdir(parents=True)
    (summary_dir / "produce-summary.json").write_text(
        json.dumps(
            {
                "kind": "obify.v2.produce_summary",
                "status": "needs_creator_review",
                "episode": "episode-001",
                "final_output_path": "dist/final.mp4",
                "review": {"status": "passed", "summary": "Review passed.", "warning_count": 0, "error_count": 0},
                "auto_repair": {"visual_attempt_count": 1, "audio_mix_status": "mixed"},
                "unresolved_issue_count": 0,
                "unresolved_issues": [],
            }
        )
        + "\n",
        encoding="utf-8",
    )

    result = CliRunner().invoke(public_cli, ["review", "actions", str(episode)])

    assert result.exit_code == 0, result.output
    assert "creator review: episode-001" in result.output
    assert "approve: ready" in result.output
    assert "request_revision: ready" in result.output
    assert "repair_visuals: not now" in result.output
    assert "Watch the final video, then approve it or request revisions." in result.output


def test_public_cli_review_actions_enable_visual_repair_for_unresolved_visual_issue(tmp_path: Path) -> None:
    episode = tmp_path / "episode-001"
    summary_dir = episode / "cache" / "reviews"
    summary_dir.mkdir(parents=True)
    (summary_dir / "produce-summary.json").write_text(
        json.dumps(
            {
                "kind": "obify.v2.produce_summary",
                "status": "needs_revision",
                "episode": "episode-001",
                "final_output_path": "dist/final.mp4",
                "review": {"status": "failed", "summary": "Review failed.", "warning_count": 0, "error_count": 1},
                "auto_repair": {"visual_attempt_count": 1, "audio_mix_status": "mixed"},
                "unresolved_issue_count": 1,
                "unresolved_issues": [
                    {"severity": "error", "category": "visual", "message": "Visual does not match narration."}
                ],
            }
        )
        + "\n",
        encoding="utf-8",
    )

    result = CliRunner().invoke(public_cli, ["review", "actions", str(episode)])

    assert result.exit_code == 0, result.output
    assert "approve: not now" in result.output
    assert "repair_visuals: ready" in result.output


def test_public_cli_review_approve_wraps_human_approval(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from obify.app.cli import commands as commands_module

    episode = tmp_path / "episode-001"
    calls: dict[str, object] = {}

    def _fake_write(context: PipelineContext, state: PipelineState, *, decision: str, note: str, policy) -> Path:
        calls["decision"] = decision
        calls["note"] = note
        path = context.cache.review_artifact("human-approval")
        path.parent.mkdir(parents=True)
        path.write_text("{}\n", encoding="utf-8")
        return path

    monkeypatch.setattr(commands_module, "_v2_project_settings", lambda project: {})
    monkeypatch.setattr(commands_module, "load_state_from_plans", lambda context: PipelineState())
    monkeypatch.setattr(commands_module, "write_human_approval", _fake_write)
    monkeypatch.setattr(commands_module, "_print_publish_gate_summary", lambda context: commands_module.click.echo("publish gate: ok"))

    result = CliRunner().invoke(
        public_cli,
        ["review", "approve", str(episode), "--note", "Watched final video."],
    )

    assert result.exit_code == 0, result.output
    assert "creator review: approved" in result.output
    assert "publish gate: ok" in result.output
    assert calls == {"decision": "approve_with_notes", "note": "Watched final video."}


def test_public_cli_review_request_revision_wraps_human_approval(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from obify.app.cli import commands as commands_module

    episode = tmp_path / "episode-001"
    calls: dict[str, object] = {}

    def _fake_write(context: PipelineContext, state: PipelineState, *, decision: str, note: str, policy) -> Path:
        calls["decision"] = decision
        calls["note"] = note
        path = context.cache.review_artifact("human-approval")
        path.parent.mkdir(parents=True)
        path.write_text("{}\n", encoding="utf-8")
        return path

    monkeypatch.setattr(commands_module, "_v2_project_settings", lambda project: {})
    monkeypatch.setattr(commands_module, "load_state_from_plans", lambda context: PipelineState())
    monkeypatch.setattr(commands_module, "write_human_approval", _fake_write)

    result = CliRunner().invoke(
        public_cli,
        ["review", "request-revision", str(episode), "--note", "Opening needs more energy."],
    )

    assert result.exit_code == 0, result.output
    assert "creator review: revision requested" in result.output
    assert "next: obify produce" in result.output
    assert calls == {"decision": "revision_requested", "note": "Opening needs more energy."}


def test_public_cli_research_import_and_inspect_persist_dossier(tmp_path: Path) -> None:
    episode = tmp_path / "episode-001"
    source = tmp_path / "research.yaml"
    source.write_text(
        "topic: The Dry Brook\n"
        "summary: Elijah waits at Cherith during drought.\n"
        "sources:\n"
        "  - source_id: src-001\n"
        "    title: 1 Kings 17\n"
        "    source_type: primary_text\n"
        "claims:\n"
        "  - claim_id: claim-001\n"
        "    text: Elijah stayed beside the brook Cherith.\n"
        "    source_ids: [src-001]\n"
        "uncertainties:\n"
        "  - Exact visual geography is interpretive.\n"
        "visual_opportunities:\n"
        "  - Dry brook and ravens in a wilderness frame.\n",
        encoding="utf-8",
    )

    imported = CliRunner().invoke(public_cli, ["research", "import", str(episode), str(source)])

    assert imported.exit_code == 0, imported.output
    assert "research imported: episode-001" in imported.output
    assert "source grounding ready: true" in imported.output
    assert "path: cache/plans/research-dossier.json" in imported.output
    persisted = json.loads((episode / "cache" / "plans" / "research-dossier.json").read_text(encoding="utf-8"))
    assert persisted["topic"] == "The Dry Brook"
    assert persisted["metadata"]["source"] == "manual_import"

    inspected = CliRunner().invoke(public_cli, ["research", "inspect", str(episode)])

    assert inspected.exit_code == 0, inspected.output
    assert "research: episode-001" in inspected.output
    assert "sources: 1" in inspected.output
    assert "claims: 1" in inspected.output
    assert "source grounding ready: true" in inspected.output


def test_public_cli_research_import_reports_source_grounding_issues(tmp_path: Path) -> None:
    episode = tmp_path / "episode-001"
    source = tmp_path / "research.yaml"
    source.write_text(
        "topic: The Dry Brook\n"
        "summary: Notes without source trail.\n",
        encoding="utf-8",
    )

    result = CliRunner().invoke(public_cli, ["research", "import", str(episode), str(source)])

    assert result.exit_code == 0, result.output
    assert "status: needs_sources" in result.output
    assert "source grounding ready: false" in result.output
    assert "required research dossier has no sources" in result.output
    assert "required research dossier has no claims" in result.output


def test_v2_manual_research_provider_reuses_persisted_dossier(tmp_path: Path) -> None:
    episode = tmp_path / "episode-001"
    context = PipelineContext(project_root=episode, episode_id="episode-001")
    context.manifests.write_json(
        context.cache.plan_artifact("research-dossier"),
        ResearchDossier(
            topic="The Dry Brook",
            sources=(ResearchSource(source_id="src-001", title="1 Kings 17"),),
            claims=(ResearchClaim(claim_id="claim-001", text="The brook dried up.", source_ids=("src-001",)),),
            metadata={"source": "manual_import"},
        ),
    )

    dossier = ManualResearchProvider().research(context, PipelineState())

    assert dossier is not None
    assert dossier.topic == "The Dry Brook"
    assert dossier.sources[0].source_id == "src-001"
    assert dossier.claims[0].source_ids == ("src-001",)


def test_v2_tavily_response_normalizes_to_research_dossier() -> None:
    dossier = tavily_response_to_dossier(
        {
            "answer": "The brook Cherith is described in 1 Kings 17.",
            "results": [
                {
                    "title": "1 Kings 17",
                    "url": "https://example.test/1-kings-17",
                    "content": "Elijah is told to hide by the brook Cherith.",
                },
                {
                    "title": "Historical context",
                    "url": "https://example.test/context",
                    "content": "The drought setting frames the wilderness narrative.",
                },
            ],
        },
        topic="The Dry Brook",
        query="Elijah brook Cherith sources",
    )

    assert dossier.topic == "The Dry Brook"
    assert dossier.sources[0].source_id == "src-001"
    assert dossier.sources[0].title == "1 Kings 17"
    assert dossier.claims == ()
    assert dossier.metadata["provider"] == "tavily"
    assert dossier.metadata["status"] == "needs_synthesis"
    assert dossier.metadata["dossier_role"] == "source_discovery"
    assert dossier.metadata["result_count"] == 2
    assert dossier.summary is None
    assert dossier.visual_opportunities == ()


def test_v2_tavily_research_provider_calls_injected_search_client(tmp_path: Path) -> None:
    calls: list[dict] = []

    def _fake_search(payload: dict, api_key: str) -> dict:
        calls.append({"payload": payload, "api_key": api_key})
        return {
            "results": [
                {
                    "title": "Source",
                    "url": "https://example.test/source",
                    "content": "A source-backed result.",
                }
            ]
        }

    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="episode-001",
        settings={"title": "The Dry Brook", "prompt": "Research Elijah and the brook Cherith."},
    )

    dossier = TavilyResearchProvider(api_key="tvly-test", search_client=_fake_search).research(context, PipelineState())

    assert dossier is not None
    assert dossier.sources[0].url == "https://example.test/source"
    assert calls[0]["api_key"] == "tvly-test"
    assert calls[0]["payload"]["query"] == "Research Elijah and the brook Cherith."
    assert calls[0]["payload"]["include_answer"] is False
    assert calls[0]["payload"]["include_raw_content"] is False


def test_v2_gpt_researcher_output_normalizes_to_intermediate_dossier() -> None:
    dossier = gpt_researcher_output_to_dossier(
        {
            "report": "# The Dry Brook\n\nElijah is sent to Cherith.",
            "context": "Research notes.",
            "sources": [
                {
                    "title": "1 Kings 17",
                    "url": "https://example.test/1-kings-17",
                    "raw_content": "Elijah is told to hide by the brook Cherith. " * 300,
                }
            ],
            "images": [{"url": "https://example.test/image.jpg"}],
            "costs": 0.42,
        },
        topic="The Dry Brook",
        query="Elijah brook Cherith",
        artifact_path="cache/research/gpt-researcher-output.json",
    )

    assert dossier.topic == "The Dry Brook"
    assert dossier.summary.startswith("# The Dry Brook")
    assert dossier.sources[0].source_id == "src-001"
    assert dossier.sources[0].url == "https://example.test/1-kings-17"
    assert dossier.sources[0].notes is not None
    assert dossier.sources[0].notes.startswith("Elijah is told to hide by the brook Cherith.")
    assert len(dossier.sources[0].notes) <= 4000
    assert dossier.claims == ()
    assert dossier.metadata["provider"] == "gpt_researcher"
    assert dossier.metadata["status"] == "needs_normalization"
    assert dossier.metadata["dossier_role"] == "deep_research"
    assert dossier.metadata["artifact_path"] == "cache/research/gpt-researcher-output.json"
    assert dossier.metadata["image_count"] == 1


def test_v2_gpt_researcher_provider_calls_injected_researcher(tmp_path: Path) -> None:
    calls: list[dict] = []

    class _FakeResearcher:
        def __init__(
            self,
            query: str,
            report_type: str,
            tone: str | None = None,
            source_urls=None,
            complement_source_urls: bool = False,
            config_path: str | None = None,
        ):
            calls.append(
                {
                    "query": query,
                    "report_type": report_type,
                    "tone": tone,
                    "source_urls": tuple(source_urls or ()),
                    "complement_source_urls": complement_source_urls,
                    "config_path": config_path,
                }
            )

        async def conduct_research(self) -> None:
            calls.append({"method": "conduct_research"})

        async def write_report(self, custom_prompt: str = "") -> str:
            calls.append({"method": "write_report", "custom_prompt": custom_prompt})
            return "Deep report."

        def get_research_context(self) -> str:
            return "Deep context."

        def get_research_sources(self):
            return [{"title": "Context source", "url": "https://example.test/context"}]

        def get_research_images(self):
            return [{"url": "https://example.test/image.jpg"}]

        def get_costs(self):
            return {"total": 0.1}

    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="episode-001",
        settings={"title": "The Dry Brook", "prompt": "Research Elijah and Cherith."},
    )
    source_state = PipelineState().with_research(
        ResearchDossier(
            topic="Discovery",
            sources=(ResearchSource(source_id="src-001", title="Prior", url="https://example.test/prior"),),
            metadata={"provider": "tavily", "status": "needs_synthesis"},
        )
    )

    dossier = GPTResearcherProvider(
        query="Elijah brook Cherith",
        tone="objective",
        deep_research_breadth=4,
        deep_research_depth=2,
        deep_research_concurrency=2,
        total_words=2500,
        researcher_factory=_FakeResearcher,
    ).research(context, source_state)

    assert dossier is not None
    assert dossier.metadata["status"] == "needs_normalization"
    assert dossier.claims == ()
    assert calls[0]["query"] == "Elijah brook Cherith"
    assert calls[0]["report_type"] == "deep"
    assert calls[0]["tone"] == "objective"
    assert calls[0]["source_urls"] == ("https://example.test/prior",)
    assert calls[0]["complement_source_urls"] is True
    assert calls[0]["config_path"] is not None
    config_path = Path(calls[0]["config_path"])
    assert config_path.exists()
    assert json.loads(config_path.read_text(encoding="utf-8")) == {
        "DEEP_RESEARCH_BREADTH": 4,
        "DEEP_RESEARCH_CONCURRENCY": 2,
        "DEEP_RESEARCH_DEPTH": 2,
        "TOTAL_WORDS": 2500,
    }
    assert calls[2]["method"] == "write_report"
    assert "Do not write a video script" in calls[2]["custom_prompt"]
    artifact_path = context.project.cache_path("research", "gpt-researcher-output.json")
    assert artifact_path.exists()
    artifact = json.loads(artifact_path.read_text(encoding="utf-8"))
    assert artifact["provider"] == "gpt_researcher"
    assert artifact["config_path"] == "cache/research/gpt-researcher-config.json"
    assert artifact["deep_research"]["breadth"] == 4
    assert artifact["deep_research"]["depth"] == 2
    assert artifact["deep_research"]["concurrency"] == 2
    assert artifact["deep_research"]["total_words"] == 2500
    assert artifact["artifact"]["report"] == "Deep report."


def test_v2_gpt_researcher_provider_shapes_producer_brief_into_evidence_query(tmp_path: Path) -> None:
    calls: list[dict] = []

    class _FakeResearcher:
        def __init__(self, query: str, report_type: str):
            calls.append({"query": query, "report_type": report_type})

        async def conduct_research(self) -> None:
            pass

        async def write_report(self, custom_prompt: str = "") -> str:
            return "Evidence dossier."

        def get_research_sources(self):
            return [{"title": "Archive", "url": "https://example.test/archive"}]

    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="episode-001",
        settings={
            "title": "The Vanishing Village",
            "prompt": "Create a cinematic documentary mystery explainer with strong visual moments.",
        },
    )
    state = PipelineState(
        production_brief=ProductionBrief(
            title="The Vanishing Village",
            premise="A village appears in old records, disappears from maps, and leaves conflicting accounts.",
            research_need="standard",
        )
    )

    dossier = GPTResearcherProvider(researcher_factory=_FakeResearcher).research(context, state)

    assert dossier is not None
    assert calls[0]["report_type"] == "deep"
    assert calls[0]["query"].startswith("Research source-backed factual evidence for the episode concept: The Vanishing Village")
    assert "Do not assume the episode title is the name of a real person, place, or event" in calls[0]["query"]
    assert "Producer premise to fact-check" in calls[0]["query"]
    assert "Create a cinematic documentary" not in calls[0]["query"]


def test_v2_research_normalizer_converts_tavily_discovery_to_ready_dossier() -> None:
    source = tavily_response_to_dossier(
        {
            "results": [
                {
                    "title": "1 Kings 17",
                    "url": "https://example.test/1-kings-17",
                    "content": "Elijah is told to hide by the brook Cherith during a drought.",
                }
            ]
        },
        topic="The Dry Brook",
        query="Elijah brook Cherith",
    )

    normalized = normalize_research_dossier(source)

    assert normalized.metadata["status"] == "ready"
    assert normalized.metadata["previous_status"] == "needs_synthesis"
    assert normalized.metadata["dossier_role"] == "source_grounded"
    assert normalized.sources[0].source_id == "src-001"
    assert normalized.claims[0].status == "verified"
    assert normalized.claims[0].source_ids == ("src-001",)
    assert normalized.claims[0].text == "Elijah is told to hide by the brook Cherith during a drought."
    assert research_validation_issues(normalized, required=True) == ()


def test_v2_research_normalizer_extracts_cited_report_claims() -> None:
    dossier = ResearchDossier(
        topic="The Vanishing Village",
        summary=(
            "# Report\n\n"
            "Historical-map experiments can reveal population changes and shifting settlement patterns "
            "when old maps are compared digitally ([HIS 218 Maps](https://example.test/maps)).\n\n"
            "Uncited atmosphere should not become a verified claim.\n\n"
            "## References\n\n"
            "1. Retrieved from [Maps](https://example.test/maps)"
        ),
        sources=(
            ResearchSource(
                source_id="maps",
                title="HIS 218 Maps",
                url="https://example.test/maps",
            ),
        ),
        metadata={"source": "gpt_researcher", "status": "needs_normalization"},
    )

    normalized = normalize_research_dossier(dossier)

    assert normalized.metadata["status"] == "ready"
    assert normalized.claims == (
        ResearchClaim(
            claim_id="claim-001",
            text="Historical-map experiments can reveal population changes and shifting settlement patterns when old maps are compared digitally.",
            status="verified",
            source_ids=("maps",),
            notes="Extracted from cited deep-research report text.",
        ),
    )
    assert research_validation_issues(normalized, required=True) == ()


def test_v2_research_normalizer_extracts_sources_from_markdown_only_gpt_report() -> None:
    intermediate = gpt_researcher_output_to_dossier(
        {
            "report": (
                "# Evidence Dossier\n\n"
                "Last-mile delivery is frequently described as one of the most expensive logistics stages "
                "([Capgemini last-mile report](https://example.test/capgemini-last-mile)).\n\n"
                "Frictionless payments can make spending feel less salient "
                "([Payment psychology study](https://example.test/payment-psychology)).\n\n"
                "## References\n\n"
                "- Capgemini last-mile report. [capgemini.com](https://example.test/capgemini-last-mile)\n"
                "- Payment psychology study. [journal.example](https://example.test/payment-psychology)\n"
            ),
            "sources": [],
        },
        topic="The Hidden Cost",
        query="hidden cost of convenience",
    )

    normalized = normalize_research_dossier(intermediate)

    assert normalized.metadata["status"] == "ready"
    assert len(normalized.sources) == 2
    assert normalized.sources[0].url == "https://example.test/capgemini-last-mile"
    assert normalized.sources[1].url == "https://example.test/payment-psychology"
    assert len(normalized.claims) == 2
    assert normalized.claims[0].source_ids == ("src-001",)
    assert normalized.claims[1].source_ids == ("src-002",)
    assert research_validation_issues(normalized, required=True) == ()


def test_v2_research_normalizer_skips_production_report_sentences_and_cleans_source_notes() -> None:
    dossier = ResearchDossier(
        topic="The Vanishing Village",
        summary=(
            "The documentary will use digital maps and expert interviews "
            "([Archive Film](https://example.test/archive-film))."
        ),
        sources=(
            ResearchSource(
                source_id="archive-film",
                title="Archive Film",
                url="https://example.test/archive-film",
                notes=(
                    "Source: Title: Archive Film Content: Drawing on forensic research, "
                    "the film uses digital maps and citizen archives to reconstruct hidden events."
                ),
            ),
        ),
        metadata={"source": "gpt_researcher", "status": "needs_normalization"},
    )

    normalized = normalize_research_dossier(dossier)

    assert normalized.metadata["status"] == "ready"
    assert normalized.claims[0].text == (
        "Drawing on forensic research, the film uses digital maps and citizen archives to reconstruct hidden events."
    )
    assert normalized.claims[0].source_ids == ("archive-film",)


def test_v2_research_normalizer_rejects_working_title_entity_claims_without_source_support() -> None:
    dossier = ResearchDossier(
        topic="The Vanishing Village",
        summary=(
            "The Vanishing Village appeared in medieval tax records before disappearing from maps "
            "([Lost Villages Gazetteer](https://example.test/lost-villages)).\n\n"
            "Deserted medieval villages in England were often abandoned after economic and environmental changes "
            "([Lost Villages Gazetteer](https://example.test/lost-villages))."
        ),
        sources=(
            ResearchSource(
                source_id="gazetteer",
                title="Lost Villages Gazetteer",
                url="https://example.test/lost-villages",
            ),
        ),
        metadata={"source": "gpt_researcher", "status": "needs_normalization"},
    )

    normalized = normalize_research_dossier(dossier)

    assert normalized.metadata["status"] == "ready"
    assert len(normalized.claims) == 1
    assert normalized.claims[0].text == (
        "Deserted medieval villages in England were often abandoned after economic and environmental changes."
    )
    assert normalized.claims[0].source_ids == ("gazetteer",)


def test_v2_research_normalizer_preserves_source_backed_manual_claims() -> None:
    dossier = ResearchDossier(
        topic="The Dry Brook",
        sources=(ResearchSource(source_id="source-a", title="1 Kings 17"),),
        claims=(
            ResearchClaim(
                claim_id="manual-claim",
                text="The brook eventually dried up.",
                source_ids=("source-a",),
            ),
        ),
        metadata={"source": "manual_import"},
    )

    normalized = normalize_research_dossier(dossier)

    assert normalized.metadata["status"] == "ready"
    assert normalized.claims[0].claim_id == "claim-001"
    assert normalized.claims[0].text == "The brook eventually dried up."
    assert normalized.claims[0].source_ids == ("source-a",)


def test_v2_research_validation_requires_source_backed_claims() -> None:
    dossier = ResearchDossier(
        topic="The Dry Brook",
        sources=(ResearchSource(source_id="src-001", title="1 Kings 17"),),
        claims=(ResearchClaim(claim_id="claim-001", text="A loose claim.", status="uncertain"),),
    )

    issues = research_validation_issues(dossier, required=True)

    assert "required research dossier has no verified source-backed claims" in issues
    assert "claim claim-001 has no source_ids" in issues


def test_public_cli_research_discover_persists_tavily_dossier(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from obify.app.cli import commands as commands_module

    episode = tmp_path / "episode-001"

    class _FakeTavilyProvider:
        def __init__(self, api_key, query=None, max_results=8, search_depth="advanced"):
            assert api_key == "tvly-test"
            assert query == "Elijah brook Cherith"
            assert max_results == 3
            assert search_depth == "basic"

        def research(self, context: PipelineContext, state: PipelineState) -> ResearchDossier:
            return ResearchDossier(
                topic="The Dry Brook",
                sources=(ResearchSource(source_id="src-001", title="1 Kings 17"),),
                claims=(),
                metadata={"source": "tavily", "provider": "tavily", "status": "needs_synthesis"},
            )

    monkeypatch.setattr(commands_module, "TavilyResearchProvider", _FakeTavilyProvider)
    monkeypatch.setattr(
        commands_module,
        "project_settings",
        lambda ctx: Settings(providers=ProviderSettings(tavily=TavilySettings(api_key="tvly-test"))),
    )

    result = CliRunner().invoke(
        public_cli,
        [
            "research",
            "discover",
            str(episode),
            "--query",
            "Elijah brook Cherith",
            "--max-results",
            "3",
            "--search-depth",
            "basic",
        ],
    )

    assert result.exit_code == 0, result.output
    assert "research discovered: episode-001" in result.output
    assert "status: needs_synthesis" in result.output
    assert "source grounding ready: false" in result.output
    assert "required research dossier has no claims" in result.output
    assert "next: obify research deep <episode>" in result.output
    persisted = json.loads((episode / "cache" / "plans" / "research-dossier.json").read_text(encoding="utf-8"))
    assert persisted["metadata"]["provider"] == "tavily"


def test_public_cli_research_normalize_persists_ready_dossier(tmp_path: Path) -> None:
    episode = tmp_path / "episode-001"
    context = PipelineContext(project_root=episode, episode_id=episode.name)
    context.manifests.write_json(
        context.cache.plan_artifact("research-dossier"),
        ResearchDossier(
            topic="The Dry Brook",
            sources=(
                ResearchSource(
                    source_id="src-001",
                    title="1 Kings 17",
                    notes="Elijah is told to hide by the brook Cherith during a drought.",
                ),
            ),
            metadata={"provider": "tavily", "status": "needs_synthesis"},
        ),
    )

    result = CliRunner().invoke(public_cli, ["research", "normalize", str(episode)])

    assert result.exit_code == 0, result.output
    assert "research normalized: episode-001" in result.output
    assert "status: ready" in result.output
    assert "source grounding ready: true" in result.output
    assert "next: obify produce <episode>" in result.output
    persisted = json.loads((episode / "cache" / "plans" / "research-dossier.json").read_text(encoding="utf-8"))
    assert persisted["metadata"]["status"] == "ready"
    assert persisted["claims"][0]["source_ids"] == ["src-001"]


def test_public_cli_research_inspect_recommends_normalize_for_intermediate_dossier(tmp_path: Path) -> None:
    episode = tmp_path / "episode-001"
    context = PipelineContext(project_root=episode, episode_id=episode.name)
    context.manifests.write_json(
        context.cache.plan_artifact("research-dossier"),
        ResearchDossier(
            topic="The Dry Brook",
            sources=(ResearchSource(source_id="src-001", title="1 Kings 17"),),
            metadata={"provider": "tavily", "status": "needs_synthesis"},
        ),
    )

    result = CliRunner().invoke(public_cli, ["research", "inspect", str(episode)])

    assert result.exit_code == 0, result.output
    assert "status: needs_synthesis" in result.output
    assert "next: obify research normalize <episode>" in result.output


def test_public_cli_research_deep_persists_gpt_researcher_intermediate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from obify.app.cli import commands as commands_module

    episode = tmp_path / "episode-001"
    context = PipelineContext(project_root=episode, episode_id=episode.name)
    context.manifests.write_json(
        context.cache.plan_artifact("research-dossier"),
        ResearchDossier(
            topic="Discovery",
            sources=(
                ResearchSource(
                    source_id="src-001",
                    title="Discovery source",
                    url="https://example.test/source",
                ),
            ),
            metadata={"provider": "tavily", "status": "needs_synthesis"},
        ),
    )

    class _FakeGPTResearcherProvider:
        def __init__(
            self,
            query=None,
            report_type="deep",
            tone=None,
            source_urls=(),
            document_urls=(),
            query_domains=(),
            complement_source_urls=True,
            custom_prompt=None,
            profile=None,
            freshness=None,
            timeout_sec=None,
            deep_research_breadth=None,
            deep_research_depth=None,
            deep_research_concurrency=None,
            total_words=None,
            max_iterations=None,
            max_results_per_query=None,
            scanner_model=None,
            reasoning_model=None,
            synthesis_model=None,
            embedding_model=None,
            report_format=None,
            openai_api_key=None,
            anthropic_api_key=None,
            tavily_api_key=None,
        ):
            assert query == "Elijah brook Cherith"
            assert report_type == "deep"
            assert tone == "objective"
            assert source_urls == ()
            assert document_urls == ()
            assert query_domains == ()
            assert complement_source_urls is True
            assert custom_prompt is None
            assert profile is None
            assert freshness is None
            assert timeout_sec == 120
            assert deep_research_breadth is None
            assert deep_research_depth is None
            assert deep_research_concurrency is None
            assert total_words is None
            assert max_iterations is None
            assert max_results_per_query is None
            assert scanner_model is None
            assert reasoning_model is None
            assert synthesis_model is None
            assert embedding_model is None
            assert report_format is None
            assert openai_api_key == "sk-test"
            assert anthropic_api_key == "anthropic-test"
            assert tavily_api_key == "tvly-test"

        def research(self, context: PipelineContext, state: PipelineState) -> ResearchDossier:
            assert state.research is not None
            assert state.research.sources[0].url == "https://example.test/source"
            return ResearchDossier(
                topic="The Dry Brook",
                summary="Deep report.",
                sources=(ResearchSource(source_id="src-001", title="1 Kings 17"),),
                claims=(),
                metadata={
                    "source": "gpt_researcher",
                    "provider": "gpt_researcher",
                    "status": "needs_normalization",
                    "dossier_role": "deep_research",
                },
            )

    monkeypatch.setattr(commands_module, "GPTResearcherProvider", _FakeGPTResearcherProvider)
    monkeypatch.setattr(
        commands_module,
        "project_settings",
        lambda ctx: Settings(
            providers=ProviderSettings(
                openai=OpenAISettings(api_key="sk-test"),
                anthropic=AnthropicSettings(api_key="anthropic-test"),
                tavily=TavilySettings(api_key="tvly-test"),
            )
        ),
    )

    result = CliRunner().invoke(
        public_cli,
        [
            "research",
            "deep",
            str(episode),
            "--query",
            "Elijah brook Cherith",
            "--tone",
            "objective",
            "--timeout-sec",
            "120",
        ],
    )

    assert result.exit_code == 0, result.output
    assert "research deep artifact: episode-001" in result.output
    assert "status: needs_normalization" in result.output
    assert "source grounding ready: false" in result.output
    assert "next: normalize this deep research into a publish-ready ResearchDossier" in result.output
    persisted = json.loads((episode / "cache" / "plans" / "research-dossier.json").read_text(encoding="utf-8"))
    assert persisted["metadata"]["provider"] == "gpt_researcher"
    assert persisted["metadata"]["status"] == "needs_normalization"


def test_v2_research_provider_uses_nested_model_and_research_settings() -> None:
    from obify.app.cli import commands as commands_module

    provider = commands_module._v2_research_provider_for_settings(
        {
            "models": {
                "default_provider": "openai",
                "research": {
                    "scanner": "gpt-5.4-mini",
                    "reasoning": "gpt-5.4",
                    "synthesis": "gpt-5.4",
                    "embedding": "text-embedding-3-small",
                }
            },
            "research": {
                "engine": "gpt_researcher",
                "profile": "deep",
                "freshness": "weekly",
                "report_type": "deep",
                "tone": "objective",
                "sources": {
                    "trusted_domains": ["archive.org"],
                    "seed_urls": ["https://example.test/source"],
                    "documents": ["https://example.test/file.pdf"],
                    "complement_seed_urls": False,
                },
                "limits": {
                    "timeout_sec": 900,
                    "max_iterations": 5,
                    "max_results_per_query": 9,
                },
            },
        },
        Settings(
            providers=ProviderSettings(
                openai=OpenAISettings(api_key="sk-test"),
                anthropic=AnthropicSettings(api_key="anthropic-test"),
                tavily=TavilySettings(api_key="tvly-test"),
            )
        ),
    )

    assert isinstance(provider, GPTResearcherProvider)
    assert provider.profile == "deep"
    assert provider.freshness == "weekly"
    assert provider.source_urls == ("https://example.test/source",)
    assert provider.document_urls == ("https://example.test/file.pdf",)
    assert provider.query_domains == ("archive.org",)
    assert provider.complement_source_urls is False
    assert provider.timeout_sec == 900
    assert provider.max_iterations == 5
    assert provider.max_results_per_query == 9
    assert provider.scanner_model == "openai:gpt-5.4-mini"
    assert provider.reasoning_model == "openai:gpt-5.4"
    assert provider.synthesis_model == "openai:gpt-5.4"
    assert provider.embedding_model == "openai:text-embedding-3-small"


def test_v2_research_provider_keeps_legacy_ai_provider_model_keys_readable() -> None:
    from obify.app.cli import commands as commands_module

    provider = commands_module._v2_research_provider_for_settings(
        {
            "ai": {
                "provider": "openai",
                "research": {
                    "scanner_model": "openai:gpt-4.1-mini",
                    "reasoning_model": "openai:gpt-4.1",
                    "synthesis_model": "openai:gpt-4.1",
                    "embedding_model": "openai:text-embedding-3-small",
                },
            },
            "research": {"provider": "gpt_researcher"},
        },
        Settings(providers=ProviderSettings(openai=OpenAISettings(api_key="sk-test"))),
    )

    assert isinstance(provider, GPTResearcherProvider)
    assert provider.scanner_model == "openai:gpt-4.1-mini"
    assert provider.reasoning_model == "openai:gpt-4.1"
    assert provider.synthesis_model == "openai:gpt-4.1"
    assert provider.embedding_model == "openai:text-embedding-3-small"


def test_public_cli_inspect_summarizes_provider_acceptance_status(tmp_path: Path) -> None:
    project = tmp_path / "episode-004"
    context = PipelineContext(project_root=project, episode_id="episode-004")
    context.ensure_layout()
    context.manifests.write_json(
        context.cache.pipeline_artifact("latest"),
        {
            "stage": "review",
            "state": {"scene_count": 1, "artifact_count": 4, "review": True},
        },
    )
    context.manifests.write_json(
        context.cache.plan_artifact("asset-plan"),
        {
            "assets": [
                {"asset_id": "visual-001", "kind": "image", "metadata": {"provider": "fal", "placeholder": False}},
                {
                    "asset_id": "sound-music-001",
                    "kind": "music",
                    "metadata": {"provider": "elevenlabs", "placeholder": False},
                },
                {
                    "asset_id": "sound-sfx-001",
                    "kind": "sfx",
                    "metadata": {"provider": "elevenlabs", "placeholder": False},
                },
            ],
            "requests": [],
            "metadata": {},
        },
    )
    context.manifests.write_json(
        context.cache.plan_artifact("visual-quality-plan"),
        {
            "decisions": [{"asset_id": "visual-001", "status": "approved", "reason": "Looks good."}],
            "metadata": {"reviewer": "openai_vision", "repair_attempt_count": 0, "selected_asset_ids": {}},
        },
    )
    context.manifests.write_json(
        context.cache.review_artifact("audio-mix"),
        {
            "status": "mixed",
            "output_path": str(project / "dist" / "final.audio.mp4"),
            "inputs": [{"kind": "voiceover"}, {"kind": "music"}, {"kind": "sfx"}],
        },
    )
    context.manifests.write_json(
        context.cache.plan_artifact("review-report"),
        {
            "passed": True,
            "findings": [],
            "summary": "Review passed with 0 warning(s).",
            "metadata": {},
        },
    )
    context.manifests.write_json(
        context.cache.review_artifact("human-approval"),
        {
            "decision": "approve_with_notes",
            "publish_gate": {
                "status": "publish_approved",
                "final_status": "publish_ready",
                "technical_passed": True,
                "creative_approved": True,
                "publishable": True,
            },
        },
    )

    result = CliRunner().invoke(public_cli, ["inspect", str(project)])

    assert result.exit_code == 0, result.output
    assert "provider assets: total=3 placeholders=0" in result.output
    assert "visual quality: decisions=1 statuses=approved=1 reviewer=openai_vision repairs=0 selected_repairs=0" in result.output
    assert "audio mix: status=mixed inputs=3 kinds=music=1, sfx=1, voiceover=1" in result.output
    assert "review: passed - Review passed with 0 warning(s)." in result.output
    assert "publish gate: status=publish_approved final=publish_ready technical=true creative=true publishable=true" in result.output


def test_public_cli_acceptance_clean_requires_zero_warning_review(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from obify.app.cli import commands as commands_module

    channel = tmp_path / "provider-acceptance"
    episode = channel / "videos" / "episode-004"
    episode.mkdir(parents=True)
    (episode / "obify.yaml").write_text("title: Acceptance\nprompt: Clean fixture.\n", encoding="utf-8")

    def _fake_settings(project: Path, **kwargs) -> dict:
        return {"title": project.name, "prompt": "Clean fixture.", "production_mode": "ffmpeg"}

    def _fake_run(context: PipelineContext, options: ProductionPipelineOptions):
        return PipelineState(
            assembly=AssemblyPlan(output_path="dist/final.mp4"),
            review=ReviewReport(
                passed=True,
                summary="Review passed with 1 warning(s).",
                findings=(ReviewFinding(severity="warning", message="Still has a warning."),),
            ),
        )

    monkeypatch.setattr(commands_module, "_v2_project_settings", _fake_settings)
    monkeypatch.setattr(commands_module, "run_production_pipeline", _fake_run)

    result = CliRunner().invoke(public_cli, ["acceptance", "clean", str(channel)])

    assert result.exit_code == 1
    assert "acceptance failed: zero-warning review required" in result.output


def test_public_cli_acceptance_clean_can_approve_after_zero_warning_review(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from obify.app.cli import commands as commands_module

    channel = tmp_path / "provider-acceptance"
    episode = channel / "videos" / "episode-004"
    episode.mkdir(parents=True)
    (episode / "obify.yaml").write_text("title: Acceptance\nprompt: Clean fixture.\n", encoding="utf-8")
    final_path = episode / "dist" / "final.mp4"
    final_path.parent.mkdir()
    final_path.write_bytes(b"final")

    def _fake_settings(project: Path, **kwargs) -> dict:
        return {"title": project.name, "prompt": "Clean fixture.", "production_mode": "ffmpeg"}

    def _fake_run(context: PipelineContext, options: ProductionPipelineOptions):
        state = PipelineState(
            assembly=AssemblyPlan(output_path="dist/final.mp4"),
            review=ReviewReport(passed=True, summary="Review passed with 0 warning(s)."),
        )
        context.manifests.write_json(
            context.cache.plan_artifact("assembly-plan"),
            {"segment_paths": ("cache/renders/scene-001.ffmpeg.mp4",), "output_path": "dist/final.mp4"},
        )
        context.manifests.write_json(
            context.cache.plan_artifact("review-report"),
            {
                "passed": True,
                "findings": [],
                "summary": "Review passed with 0 warning(s).",
                "metadata": {},
            },
        )
        return state

    monkeypatch.setattr(commands_module, "_v2_project_settings", _fake_settings)
    monkeypatch.setattr(commands_module, "run_production_pipeline", _fake_run)

    result = CliRunner().invoke(public_cli, ["acceptance", "clean", str(channel), "--approve", "--note", "Approved."])

    assert result.exit_code == 0, result.output
    assert "run: completed assembly=dist/final.mp4" in result.output
    assert "review: passed warnings=0 errors=0" in result.output
    assert "approval: cache/reviews/human-approval.json" in result.output
    assert "publish gate: status=publish_approved" in result.output


def test_public_cli_acceptance_fal_upload_uses_configured_key_and_masks_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from obify.app.cli import commands as commands_module

    settings = tmp_path / "settings.yaml"
    settings.write_text("providers:\n  fal:\n    api_key: fal-test-secret-1234\n", encoding="utf-8")
    reference = tmp_path / "reference.png"
    reference.write_bytes(b"reference")
    calls: list[dict] = []

    def _fake_check_reference_upload(self, reference_image: str) -> str:
        calls.append({"api_key": self.api_key, "reference_image": reference_image})
        return "https://fal.example/private-reference-token"

    monkeypatch.setattr(commands_module.FalSdkImageClient, "check_reference_upload", _fake_check_reference_upload)

    result = CliRunner().invoke(public_cli, ["--settings", str(settings), "acceptance", "fal-upload", str(reference)])

    assert result.exit_code == 0, result.output
    assert calls == [{"api_key": "fal-test-secret-1234", "reference_image": reference.as_posix()}]
    assert "fal upload readiness: ready" in result.output
    assert "last4=1234" in result.output
    assert "fal-test-secret-1234" not in result.output
    assert "private-reference-token" not in result.output
    assert "https://fal.example/..." in result.output


def test_v2_settings_loads_tavily_provider_key(tmp_path: Path) -> None:
    settings_path = tmp_path / "settings.yaml"
    settings_path.write_text(
        "providers:\n"
        "  tavily:\n"
        "    api_key: tvly-test-secret\n",
        encoding="utf-8",
    )

    settings = load_settings(settings_path)

    assert settings.providers.tavily.api_key == "tvly-test-secret"


def test_v2_settings_example_only_contains_global_runtime_settings() -> None:
    example = Path("config/settings.example.yaml")
    raw = yaml.safe_load(example.read_text(encoding="utf-8"))

    assert set(raw) <= {"content_root", "ffmpeg", "after_effects", "providers"}
    assert "research" not in raw
    assert "generation" not in raw
    assert "planning" not in raw
    assert "renderer" not in raw

    settings = load_settings(example)

    assert settings.after_effects.nexrender_min_free_gb == 10.0
    assert settings.providers.openai.api_key is None
    assert settings.providers.tavily.api_key is None


def test_public_cli_pilot_run_requires_zero_warning_review_by_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from obify.app.cli import commands as commands_module

    episode = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-pilot"
    episode.mkdir(parents=True)
    (episode / "obify.yaml").write_text("title: Pilot\nprompt: Real channel pilot.\n", encoding="utf-8")

    def _fake_settings(project: Path, **kwargs) -> dict:
        return {
            "title": project.name,
            "prompt": "Real channel pilot.",
            "production_mode": kwargs.get("production_mode") or "ffmpeg",
        }

    def _fake_run(context: PipelineContext, options: ProductionPipelineOptions):
        assert options.execute_render is True
        assert options.require_rendered_assembly is True
        assert options.include_review is True
        return PipelineState(
            assembly=AssemblyPlan(output_path="dist/final.mp4"),
            review=ReviewReport(
                passed=True,
                summary="Review passed with 1 warning(s).",
                findings=(ReviewFinding(severity="warning", message="Needs one manual check."),),
            ),
        )

    monkeypatch.setattr(commands_module, "_v2_project_settings", _fake_settings)
    monkeypatch.setattr(commands_module, "run_production_pipeline", _fake_run)

    result = CliRunner().invoke(public_cli, ["pilot", "run", str(episode)])

    assert result.exit_code == 1
    assert "pilot failed: zero-warning review required" in result.output


def test_public_cli_pilot_run_research_backed_requires_normalized_research(tmp_path: Path) -> None:
    episode = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-pilot"
    episode.mkdir(parents=True)
    (episode / "obify.yaml").write_text(
        "title: Pilot\n"
        "prompt: Research-backed pilot.\n"
        "generation:\n"
        "  voice:\n"
        "    enabled: false\n",
        encoding="utf-8",
    )

    result = CliRunner().invoke(public_cli, ["pilot", "run", str(episode), "--research-backed"])

    assert result.exit_code == 1
    assert "research-backed pilot: blocked" in result.output
    assert "pilot failed: normalized source-grounded research is required" in result.output
    report = json.loads((episode / "cache" / "reviews" / "research-backed-pilot.json").read_text(encoding="utf-8"))
    assert report["status"] == "blocked"
    assert report["research_missing_policy"] == "block"
    assert report["research_need"] == "standard"


def test_public_cli_pilot_run_research_backed_sets_source_grounding_policy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from obify.app.cli import commands as commands_module

    episode = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-pilot"
    episode.mkdir(parents=True)
    (episode / "obify.yaml").write_text(
        "title: Pilot\n"
        "prompt: Research-backed pilot.\n"
        "generation:\n"
        "  voice:\n"
        "    enabled: false\n",
        encoding="utf-8",
    )
    context = PipelineContext(project_root=episode, episode_id=episode.name)
    PipelineStatePersistence().persist(
        context,
        PipelineState(
            research=ResearchDossier(
                topic="Research-backed pilot",
                summary="A source-grounded pilot dossier.",
                sources=(ResearchSource(source_id="src-001", title="Source"),),
                claims=(ResearchClaim(claim_id="claim-001", text="Supported claim.", source_ids=("src-001",)),),
                metadata={"status": "ready"},
            )
        ),
        stage_name="research",
        prune_missing_plans=False,
    )

    captured: dict[str, object] = {}

    def _fake_run(context: PipelineContext, options: ProductionPipelineOptions):
        captured["settings"] = context.settings
        captured["readiness_policy"] = options.readiness_policy
        return PipelineState(
            assembly=AssemblyPlan(output_path="dist/final.mp4"),
            review=ReviewReport(passed=True, summary="Review passed with 0 warning(s)."),
        )

    monkeypatch.setattr(commands_module, "run_production_pipeline", _fake_run)

    result = CliRunner().invoke(public_cli, ["pilot", "run", str(episode), "--research-backed"])

    assert result.exit_code == 0, result.output
    assert "research-backed pilot: ready" in result.output
    settings = captured["settings"]
    readiness = captured["readiness_policy"]
    assert isinstance(settings, dict)
    assert settings["research_missing_policy"] == "block"
    assert settings["research_need"] == "standard"
    assert readiness.require_source_grounding is True


def test_public_cli_pilot_run_can_approve_after_zero_warning_review(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from obify.app.cli import commands as commands_module

    episode = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-pilot"
    episode.mkdir(parents=True)
    (episode / "obify.yaml").write_text("title: Pilot\nprompt: Real channel pilot.\n", encoding="utf-8")
    final_path = episode / "dist" / "final.mp4"
    final_path.parent.mkdir()
    final_path.write_bytes(b"final")

    def _fake_settings(project: Path, **kwargs) -> dict:
        return {
            "title": project.name,
            "prompt": "Real channel pilot.",
            "production_mode": kwargs.get("production_mode") or "ffmpeg",
        }

    def _fake_run(context: PipelineContext, options: ProductionPipelineOptions):
        state = PipelineState(
            assembly=AssemblyPlan(output_path="dist/final.mp4"),
            review=ReviewReport(passed=True, summary="Review passed with 0 warning(s)."),
        )
        context.manifests.write_json(
            context.cache.plan_artifact("assembly-plan"),
            {"segment_paths": ("cache/renders/scene-001.ffmpeg.mp4",), "output_path": "dist/final.mp4"},
        )
        context.manifests.write_json(
            context.cache.plan_artifact("review-report"),
            {
                "passed": True,
                "findings": [],
                "summary": "Review passed with 0 warning(s).",
                "metadata": {},
            },
        )
        return state

    monkeypatch.setattr(commands_module, "_v2_project_settings", _fake_settings)
    monkeypatch.setattr(commands_module, "run_production_pipeline", _fake_run)

    result = CliRunner().invoke(public_cli, ["pilot", "run", str(episode), "--approve", "--note", "Pilot approved."])

    assert result.exit_code == 0, result.output
    assert "pilot:" in result.output
    assert "run: completed assembly=dist/final.mp4" in result.output
    assert "review: passed warnings=0 errors=0" in result.output
    assert "approval: cache/reviews/human-approval.json" in result.output
    assert "publish gate: status=publish_approved" in result.output


def test_proof_video_gate_passes_only_with_full_publish_ready_contract(tmp_path: Path) -> None:
    episode = tmp_path / "episode-proof"
    final_path = episode / "dist" / "final.mp4"
    final_path.parent.mkdir(parents=True)
    final_path.write_bytes(b"final video")
    context = PipelineContext(project_root=episode, episode_id="episode-proof")
    state = _proof_video_state(duration_sec=420.0)

    PipelineStatePersistence().persist(context, state, stage_name="review")
    write_human_approval(context, state, decision="approve_with_notes", note="Watched and approved.")

    report = evaluate_proof_video_gate(context)

    assert report.passed is True
    assert report.duration_sec == 420.0
    assert report.final_output_path == "dist/final.mp4"
    assert report.metadata["error_count"] == 0


def test_proof_video_gate_rejects_short_technical_pilot(tmp_path: Path) -> None:
    episode = tmp_path / "episode-pilot"
    final_path = episode / "dist" / "final.mp4"
    final_path.parent.mkdir(parents=True)
    final_path.write_bytes(b"final video")
    context = PipelineContext(project_root=episode, episode_id="episode-pilot")
    state = _proof_video_state(duration_sec=26.8)

    PipelineStatePersistence().persist(context, state, stage_name="review")
    write_human_approval(context, state, decision="approve_with_notes", note="Technical pilot approved.")

    report = evaluate_proof_video_gate(context)

    assert report.passed is False
    assert report.metadata["error_count"] == 1
    assert "expected 360-600s" in report.findings[0].message


def test_proof_video_gate_rejects_placeholder_visuals_and_missing_audio_mix(tmp_path: Path) -> None:
    episode = tmp_path / "episode-proof"
    final_path = episode / "dist" / "final.mp4"
    final_path.parent.mkdir(parents=True)
    final_path.write_bytes(b"final video")
    context = PipelineContext(project_root=episode, episode_id="episode-proof")
    state = _proof_video_state(duration_sec=420.0)
    assert state.assets is not None
    assert state.assembly is not None
    state = state.with_assets(
        replace(
            state.assets,
            assets=(
                replace(
                    state.assets.assets[0],
                    metadata={"provider": "deterministic_png", "placeholder": True},
                ),
            ),
        )
    ).with_assembly(
        replace(
            state.assembly,
            metadata={"final_output_status": "written", "audio_mix_status": "skipped"},
        )
    )

    PipelineStatePersistence().persist(context, state, stage_name="review")
    write_human_approval(context, state, decision="approve_with_notes", note="Watched and approved.")

    report = evaluate_proof_video_gate(context)

    assert report.passed is False
    assert report.metadata["media"]["placeholder_visual_asset_count"] == 1
    assert report.metadata["audio_mix"]["status"] == "skipped"
    assert any("placeholder visual" in finding.message for finding in report.findings)
    assert any("audio mix is not finalized" in finding.message for finding in report.findings)


def test_public_cli_proof_video_reports_gate_failures(tmp_path: Path) -> None:
    episode = tmp_path / "episode-pilot"
    final_path = episode / "dist" / "final.mp4"
    final_path.parent.mkdir(parents=True)
    final_path.write_bytes(b"final video")
    context = PipelineContext(project_root=episode, episode_id="episode-pilot")
    state = _proof_video_state(duration_sec=26.8)
    PipelineStatePersistence().persist(context, state, stage_name="review")
    write_human_approval(context, state, decision="approve_with_notes", note="Technical pilot approved.")

    result = CliRunner().invoke(public_cli, ["proof", "video", str(episode)])

    assert result.exit_code == 1
    assert "proof video: episode-pilot" in result.output
    assert "status: failed" in result.output
    assert "Use a real 6-10 minute proof episode" in result.output


def test_public_cli_proof_video_writes_media_review_report(tmp_path: Path) -> None:
    episode = tmp_path / "episode-proof"
    final_path = episode / "dist" / "final.mp4"
    final_path.parent.mkdir(parents=True)
    final_path.write_bytes(b"final video")
    context = PipelineContext(project_root=episode, episode_id="episode-proof")
    state = _proof_video_state(duration_sec=420.0)
    PipelineStatePersistence().persist(context, state, stage_name="review")
    write_human_approval(context, state, decision="approve_with_notes", note="Watched and approved.")

    result = CliRunner().invoke(public_cli, ["proof", "video", str(episode)])

    assert result.exit_code == 0, result.output
    assert "voiceover: voiceover" in result.output
    assert "visual media: real=1 placeholder=0" in result.output
    assert "visual quality: present" in result.output
    assert "audio mix: mixed" in result.output
    assert "proof report: cache/reviews/proof-video.json" in result.output
    report = json.loads((episode / "cache" / "reviews" / "proof-video.json").read_text(encoding="utf-8"))
    assert report["status"] == "passed"
    assert report["metadata"]["media"]["real_visual_asset_count"] == 1
    assert report["metadata"]["audio_mix"]["status"] == "mixed"


def test_v2_external_proof_visual_asset_is_reused_before_generation(tmp_path: Path) -> None:
    episode = tmp_path / "channels" / "history" / "videos" / "episode-proof"
    source = episode / "assets" / "stills" / "elijah-dry-brook.png"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"external-proof-visual")
    context = PipelineContext(
        project_root=episode,
        episode_id=episode.name,
        settings={
            "title": "Elijah And The Dry Brook",
            "prompt": "Elijah waits beside a dry brook.",
            "inputs": {"inherit_channel_existing_assets": True},
        },
    )

    result = PipelineOrchestrator(
        [
            EditorialStage(),
            ScriptStage(),
            SceneStage(),
            VoiceoverStage(),
            TimingStage(),
            VisualStage(),
            AssetDecisionStage(),
            AssetStage(),
        ]
    ).run(context)

    assert result.assets is not None
    assert result.asset_decisions is not None
    decision = result.asset_decisions.decisions[0]
    asset = result.assets.assets[0]
    assert decision.kind == "import"
    assert decision.metadata["import_source"] == "media_library"
    assert decision.metadata["media_library_scope"] == "episode"
    assert asset.metadata["imported"] is True
    assert asset.metadata["placeholder"] is False
    assert asset.metadata["source_path"] == source.as_posix()
    assert Path(asset.path).name.endswith(".png")


def test_public_cli_proof_assembly_dry_run_reuses_external_visual(tmp_path: Path) -> None:
    episode = tmp_path / "channels" / "history" / "videos" / "episode-proof"
    source = episode / "assets" / "stills" / "elijah-dry-brook.png"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"external-proof-visual")
    episode.mkdir(parents=True, exist_ok=True)
    (episode / "obify.yaml").write_text(
        "title: Elijah And The Dry Brook\n"
        "prompt: Elijah waits beside a dry brook.\n"
        "inputs:\n"
        "  inherit_channel_existing_assets: true\n",
        encoding="utf-8",
    )

    result = CliRunner().invoke(public_cli, ["proof", "assembly-dry-run", str(episode)])

    assert result.exit_code == 0, result.output
    assert "proof assembly dry-run: ready_for_provider_render" in result.output
    assert "visual media: real=1 placeholder=0 imported=1 cached=0" in result.output
    assert "asset decisions: import=1 generate=0 cache=0 blocked=0" in result.output
    report = json.loads((episode / "cache" / "reviews" / "proof-assembly-dry-run.json").read_text(encoding="utf-8"))
    assert report["status"] == "ready_for_provider_render"
    assert report["media"]["imported_visual_asset_count"] == 1
    assert report["source_paths"] == [source.as_posix()]
    assert report["blocking_issues"] == []
    assert report["expected_full_proof_blockers"]


def test_public_cli_proof_assembly_dry_run_blocks_without_external_visual(tmp_path: Path) -> None:
    episode = tmp_path / "channels" / "history" / "videos" / "episode-proof"
    episode.mkdir(parents=True)
    (episode / "obify.yaml").write_text(
        "title: Elijah And The Dry Brook\n"
        "prompt: Elijah waits beside a dry brook.\n",
        encoding="utf-8",
    )

    result = CliRunner().invoke(public_cli, ["proof", "assembly-dry-run", str(episode), "--strict"])

    assert result.exit_code == 1
    assert "proof assembly dry-run: blocked" in result.output
    assert "No external or existing visual media was selected before generation." in result.output
    report = json.loads((episode / "cache" / "reviews" / "proof-assembly-dry-run.json").read_text(encoding="utf-8"))
    assert report["status"] == "blocked"
    assert report["media"]["placeholder_visual_asset_count"] == 1
    assert report["asset_decisions"]["generate_count"] == 1


def _proof_video_state(duration_sec: float) -> PipelineState:
    return PipelineState(
        episode=EpisodePlan(episode_id="episode-proof", title="Proof Episode"),
        production_brief=ProductionBrief(
            title="Proof Episode",
            premise="A complete proof video.",
            target_duration_sec=duration_sec,
        ),
        script=ScriptPlan(
            title="Proof Episode",
            segments=(
                ScriptSegment(
                    segment_id="seg-001",
                    scene_id="scene-001",
                    text="A complete proof video.",
                    estimated_duration_sec=duration_sec,
                ),
            ),
        ),
        scenes=(
            ScenePlan(
                scene_id="scene-001",
                title="Opening",
                narration="A complete proof video.",
                beats=(
                    SceneBeat(
                        beat_id="beat-001",
                        purpose="intro",
                        description="Opening proof beat.",
                        start_sec=0.0,
                        end_sec=duration_sec,
                        script_segment_id="seg-001",
                        asset_ids=("visual-001",),
                    ),
                ),
                actual_duration_sec=duration_sec,
                script_segment_ids=("seg-001",),
            ),
        ),
        timing=TimingPlan(
            duration_sec=duration_sec,
            source="voiceover",
            voiceover=VoiceoverPlan(
                asset_id="voiceover",
                path="cache/assets/voiceover/voiceover.mp3",
                duration_sec=duration_sec,
                provider="elevenlabs",
            ),
            cues=(
                TimingCue(
                    cue_id="cue-001",
                    scene_id="scene-001",
                    start_sec=0.0,
                    end_sec=duration_sec,
                    source="voiceover",
                    script_segment_id="seg-001",
                    text="A complete proof video.",
                ),
            ),
        ),
        clips=ClipPlan(
            clips=(
                Clip(
                    clip_id="clip-001",
                    scene_id="scene-001",
                    start_sec=0.0,
                    end_sec=duration_sec,
                    narration="A complete proof video.",
                    visual_brief="Cinematic documentary proof visual.",
                    asset_request_ids=("visual-001",),
                ),
            ),
        ),
        continuity=ContinuityPlan(metadata={"stage": "continuity"}),
        asset_decisions=AssetDecisionPlan(
            decisions=(
                AssetDecision(
                    decision_id="asset-decision-001",
                    request_id="visual-001",
                    kind="cache",
                    asset_kind="image",
                    reason="Cached proof image.",
                    scene_id="scene-001",
                    clip_id="clip-001",
                    source_path="cache/assets/image/visual-001.png",
                ),
            ),
        ),
        assets=AssetPlan(
            requests=(
                AssetRequest(
                    request_id="visual-001",
                    kind="image",
                    scene_id="scene-001",
                    prompt="Cinematic documentary proof visual.",
                    duration_sec=duration_sec,
                    metadata={"clip_id": "clip-001", "asset_decision_kind": "cache"},
                ),
            ),
            assets=(
                AssetRef(
                    asset_id="visual-001",
                    kind="image",
                    path="cache/assets/image/visual-001.png",
                    scene_id="scene-001",
                    duration_sec=duration_sec,
                    metadata={"cached": True, "placeholder": False},
                ),
            ),
        ),
        template_usage=TemplateUsagePlan(
            usages=(
                TemplateUsage(
                    usage_id="template-usage-001",
                    template_id="documentary-photo-card",
                    renderer="static",
                    scene_id="scene-001",
                    clip_id="clip-001",
                    role="photo-card",
                    slot_ids=("image",),
                ),
            ),
        ),
        templates=TemplatePlan(
            assignments=(
                TemplateAssignment(
                    assignment_id="template-assignment-001",
                    scene_id="scene-001",
                    template_id="documentary-photo-card",
                    renderer="static",
                    slot_fills=(TemplateSlotFill(slot_id="image", kind="image", value="visual-001", asset_id="visual-001"),),
                ),
            ),
        ),
        render=RenderPlan(
            jobs=(
                RenderJob(
                    job_id="render-001",
                    renderer="ffmpeg",
                    scene_id="scene-001",
                    output_path="cache/renders/scene-001.mp4",
                    duration_sec=duration_sec,
                    status="rendered",
                    input_asset_ids=("visual-001",),
                ),
            ),
        ),
        assembly=AssemblyPlan(
            segment_paths=("cache/renders/scene-001.mp4",),
            output_path="dist/final.mp4",
            metadata={
                "final_output_status": "written",
                "audio_mix_status": "mixed",
                "audio_target_lufs": -16.0,
                "audio_mean_volume_db": -18.0,
                "audio_max_volume_db": -1.2,
            },
        ),
        visual_quality=VisualQualityPlan(
            decisions=(
                VisualQualityDecision(
                    asset_id="visual-001",
                    status="approved",
                    reason="Proof visual approved.",
                ),
            ),
            metadata={"reviewer": "proof_fixture", "approved_count": 1},
        ),
        review=ReviewReport(passed=True, findings=(), summary="Review passed with 0 warning(s)."),
    )


def test_public_cli_validates_and_explicitly_trusts_an_ae_package(tmp_path: Path) -> None:
    package = tmp_path / "ae-history-timeline"
    _write_nexrender_ready_template_package(package)
    runner = CliRunner()

    validate = runner.invoke(public_cli, ["templates", "ae", "validate", str(package)])
    missing_confirmation = runner.invoke(public_cli, ["templates", "ae", "trust", str(package)])
    trusted = runner.invoke(
        public_cli,
        ["templates", "ae", "trust", str(package), "--confirm-license"],
    )

    assert validate.exit_code == 0, validate.output
    assert "AE package valid" in validate.output
    assert missing_confirmation.exit_code != 0
    assert trusted.exit_code == 0, trusted.output
    assert "AE package trusted" in trusted.output


class _RecordingFalImageClient:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    def generate_image(self, *, model: str, prompt: str, output_path: Path, reference_images: tuple[str, ...]) -> dict:
        self.calls.append(
            {
                "model": model,
                "prompt": prompt,
                "reference_images": reference_images,
            }
        )
        output_path.write_bytes(b"generated-image")
        return {"request_id": "fal-test-001"}


def test_v2_continuity_stage_blocks_high_lock_without_approved_references(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="episode-001",
        settings={
            "characters": {
                "elijah": {"lock": "high"},
            }
        },
    )
    state = PipelineState(
        assets=AssetPlan(
            requests=(
                AssetRequest(
                    request_id="visual-001",
                    kind="image",
                    prompt="Elijah by a dry brook",
                    metadata={"character_ids": ("elijah",)},
                ),
            )
        )
    )

    with pytest.raises(ContinuityError, match="require approved reference_images"):
        ContinuityStage().run(context, state)


def test_v2_character_registry_accepts_empty_scaffolded_character_list(tmp_path: Path) -> None:
    from obify.characters.registry import load_character_registry

    registry = load_character_registry(tmp_path, {"characters": []})

    assert registry.characters == ()


def test_v2_character_registry_accepts_character_list_items_with_ids(tmp_path: Path) -> None:
    from obify.characters.registry import load_character_registry

    registry = load_character_registry(
        tmp_path,
        {
            "characters": [
                {
                    "id": "elijah",
                    "lock": "soft",
                    "description": "Ancient prophet in a rough mantle.",
                    "traits": ["weathered face"],
                }
            ]
        },
    )

    assert registry.characters[0].character_id == "elijah"
    assert registry.characters[0].traits == ("weathered face",)


def test_v2_continuity_stage_infers_character_plan_from_clips_and_binds_requests(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="episode-001")
    state = PipelineState(
        script=ScriptPlan(
            title="The Dry Brook",
            segments=(
                ScriptSegment(
                    segment_id="seg-001",
                    scene_id="scene-001",
                    text="Elijah waits beside the dry brook.",
                    metadata={
                        "character_ids": ("elijah",),
                        "visual_anchor": "Elijah in a rough mantle beside a dry brook",
                        "wardrobe": "rough prophet mantle",
                        "age": "older adult",
                        "setting": "ancient Israel",
                    },
                ),
            ),
        ),
        clips=ClipPlan(
            clips=(
                Clip(
                    clip_id="scene-001-clip-01",
                    scene_id="scene-001",
                    start_sec=0.0,
                    end_sec=4.0,
                    visual_brief="Elijah waits beside a dry brook.",
                    character_ids=("elijah",),
                ),
                Clip(
                    clip_id="scene-001-clip-02",
                    scene_id="scene-001",
                    start_sec=4.0,
                    end_sec=8.0,
                    visual_brief="Elijah looks toward the distance.",
                    character_ids=("elijah",),
                ),
            )
        ),
        assets=AssetPlan(
            requests=(
                AssetRequest(
                    request_id="visual-001",
                    kind="image",
                    scene_id="scene-001",
                    prompt="Elijah beside a dry brook",
                    metadata={"clip_id": "scene-001-clip-01", "character_ids": ("elijah",)},
                ),
            )
        ),
    )

    guarded = ContinuityStage().run(context, state)

    assert guarded.continuity is not None
    assert guarded.continuity.characters[0].character_id == "elijah"
    assert guarded.continuity.characters[0].lock == "soft"
    assert guarded.continuity.characters[0].source == "inferred"
    assert guarded.continuity.characters[0].wardrobe == "rough prophet mantle"
    assert guarded.continuity.metadata["inferred_character_ids"] == ("elijah",)
    assert guarded.continuity.metadata["review"]["soft_lock_without_reference_ids"] == ("elijah",)
    request = guarded.assets.requests[0]  # type: ignore[union-attr]
    assert request.metadata["continuity_lock"] == "soft"
    assert request.metadata["continuity_profile_sources"] == ("inferred",)
    proof = guarded.artifacts["continuity_proof"]
    assert proof["status"] == "advisory"
    assert proof["ready"] is True
    assert proof["inferred_character_ids"] == ("elijah",)
    assert any(issue["code"] == "soft_lock_without_reference" for issue in proof["issues"])
    assert (context.project.root / "cache" / "plans" / "continuity-proof.json").exists()


def test_v2_continuity_proof_is_ready_when_no_characters_are_present(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="episode-001")
    state = PipelineState(
        assets=AssetPlan(
            requests=(
                AssetRequest(
                    request_id="visual-001",
                    kind="image",
                    prompt="Empty desert road at dusk.",
                    metadata={"stage": "visual"},
                ),
            )
        )
    )

    guarded = ContinuityStage().run(context, state)

    proof = guarded.artifacts["continuity_proof"]
    assert proof["status"] == "ready"
    assert proof["required"] is False
    assert proof["character_request_count"] == 0
    assert proof["issues"] == ()


def test_v2_visual_stage_tags_configured_characters_from_narration(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="episode-001",
        settings={
            "characters": {
                "elijah": {
                    "lock": "high",
                    "description": "Ancient prophet in rough desert clothing.",
                }
            }
        },
    )
    state = PipelineState(
        episode=EpisodePlan(episode_id="episode-001", title="The Dry Brook"),
        timing=TimingPlan(duration_sec=8.0),
        scenes=(ScenePlan(scene_id="scene-001", title="The Dry Brook", narration="Elijah waits."),),
        clips=ClipPlan(
            clips=(
                Clip(
                    clip_id="clip-001",
                    scene_id="scene-001",
                    start_sec=0.0,
                    end_sec=8.0,
                    narration="Elijah waits beside the dry brook.",
                    visual_brief="Elijah in a rocky wilderness.",
                ),
            )
        ),
    )

    visualized = VisualStage().run(context, state)

    assert visualized.assets is not None
    assert visualized.assets.requests[0].metadata["character_ids"] == ("elijah",)
    assert "characters: elijah" in visualized.assets.requests[0].prompt


def test_v2_character_reference_stage_generates_reference_before_continuity(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="episode-001",
        settings={
            "characters": {
                "elijah": {
                    "lock": "high",
                    "description": "Ancient prophet in rough desert clothing.",
                    "traits": ("weathered", "solemn"),
                    "reference_count": 3,
                    "reference_styles": ("front portrait", "full body", "profile"),
                    "approved": False,
                }
            }
        },
    )
    state = PipelineState(
        assets=AssetPlan(
            requests=(
                AssetRequest(
                    request_id="visual-001",
                    kind="image",
                    prompt="Elijah waits beside the dry brook.",
                    scene_id="scene-001",
                    metadata={"character_ids": ("elijah",)},
                ),
            )
        )
    )

    referenced = CharacterReferenceStage(provider=DeterministicImageProvider()).run(context, state)
    guarded = ContinuityStage().run(context, referenced)

    assert (context.project.root / "cache" / "assets" / "characters" / "elijah-reference-01.png").exists()
    assert (context.project.root / "cache" / "assets" / "characters" / "elijah-reference-02.png").exists()
    assert (context.project.root / "cache" / "assets" / "characters" / "elijah-reference-03.png").exists()
    assert (context.project.root / "cache" / "plans" / "character-reference-plan.json").exists()
    assert guarded.continuity is not None
    assert guarded.continuity.bindings[0].character_ids == ("elijah",)
    assert guarded.continuity.bindings[0].lock == "high"
    assert len(guarded.continuity.bindings[0].reference_images) == 3
    assert guarded.assets.requests[0].metadata["reference_images"]
    proof = guarded.artifacts["continuity_proof"]
    assert proof["status"] == "ready"
    assert proof["required"] is True
    assert proof["approved_reference_character_ids"] == ("elijah",)
    assert proof["requests"][0]["reference_count"] == 3


def test_v2_continuity_binds_multiple_characters_and_reference_images(tmp_path: Path) -> None:
    elijah_refs = []
    widow_refs = []
    for name in ("front", "profile"):
        path = tmp_path / "refs" / f"elijah-{name}.png"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"reference")
        elijah_refs.append(path.as_posix())
    widow = tmp_path / "refs" / "widow-front.png"
    widow.write_bytes(b"reference")
    widow_refs.append(widow.as_posix())
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="episode-001",
        settings={
            "characters": {
                "elijah": {
                    "lock": "high",
                    "reference_images": tuple(elijah_refs),
                    "reference_set_id": "elijah-v1",
                },
                "widow": {
                    "lock": "high",
                    "reference_images": tuple(widow_refs),
                    "reference_set_id": "widow-v1",
                },
            }
        },
    )
    request = AssetRequest(
        request_id="visual-001",
        kind="image",
        prompt="Elijah meets the widow.",
        metadata={"character_ids": ("elijah", "widow")},
    )

    guarded = ContinuityStage().run(context, PipelineState(assets=AssetPlan(requests=(request,))))

    assert guarded.continuity is not None
    binding = guarded.continuity.bindings[0]
    assert binding.character_ids == ("elijah", "widow")
    assert binding.reference_set_ids == ("elijah-v1", "widow-v1")
    assert binding.reference_images == (*elijah_refs, *widow_refs)
    assert guarded.assets.requests[0].metadata["reference_images"] == (*elijah_refs, *widow_refs)
    assert guarded.artifacts["continuity_proof"]["status"] == "ready"


def test_v2_continuity_stage_binds_references_and_fal_uses_reference_model(tmp_path: Path) -> None:
    reference = tmp_path / "approved" / "elijah-v1.png"
    reference.parent.mkdir(parents=True)
    reference.write_bytes(b"reference")
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="episode-001",
        settings={
            "characters": {
                "elijah": {
                    "lock": "high",
                    "reference_set_id": "elijah-v1",
                    "reference_images": (reference.as_posix(),),
                }
            }
        },
    )
    request = AssetRequest(
        request_id="visual-001",
        kind="image",
        prompt="Elijah by a dry brook",
        metadata={"visible_characters": ("elijah",)},
    )

    guarded = ContinuityStage().run(context, PipelineState(assets=AssetPlan(requests=(request,))))

    assert guarded.continuity is not None
    assert guarded.continuity.characters[0].approved is True
    assert guarded.continuity.bindings[0].lock == "high"
    assert guarded.continuity.metadata["approved_reference_character_ids"] == ("elijah",)
    assert guarded.artifacts["continuity_proof"]["high_lock_character_ids"] == ("elijah",)
    assert guarded.artifacts["continuity_proof"]["status"] == "ready"
    bound_request = guarded.assets.requests[0]  # type: ignore[union-attr]
    client = _RecordingFalImageClient()
    asset = FalImageProvider(
        client=client,
        model="fal-ai/flux/dev",
        reference_model="openai/gpt-image-2/edit",
    ).generate(bound_request, tmp_path / "generated.png")

    assert client.calls[0]["model"] == "openai/gpt-image-2/edit"
    assert client.calls[0]["reference_images"] == (reference.as_posix(),)
    assert asset.metadata["reference_model_used"] is True
    assert asset.metadata["reference_set_ids"] == ("elijah-v1",)
    assert asset.metadata["continuity_lock"] == "high"


def test_v2_fal_sdk_client_sets_key_for_reference_uploads(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from obify.generation.providers import fal as fal_module

    reference = tmp_path / "reference.png"
    reference.write_bytes(b"reference")
    output = tmp_path / "generated.png"
    calls: list[dict] = []

    class _FakeFalClient:
        @staticmethod
        def upload_file(path: str) -> str:
            calls.append({"stage": "upload", "key": os.environ.get("FAL_KEY"), "path": path})
            return "https://fal.example/reference.png"

        @staticmethod
        def subscribe(model: str, *, arguments: dict, with_logs: bool) -> dict:
            calls.append({"stage": "subscribe", "key": os.environ.get("FAL_KEY"), "arguments": arguments})
            return {"images": [{"url": "https://fal.example/generated.png"}]}

    class _FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb) -> None:
            return None

        def read(self) -> bytes:
            return b"generated"

    monkeypatch.setattr(fal_module.importlib, "import_module", lambda name: _FakeFalClient)
    monkeypatch.setattr(fal_module, "urlopen", lambda url, timeout: _FakeResponse())
    monkeypatch.delenv("FAL_KEY", raising=False)

    client = FalSdkImageClient(api_key="fal-test-key")
    client.generate_image(
        model="openai/gpt-image-2/edit",
        prompt="Elijah reference-bound visual",
        output_path=output,
        reference_images=(reference.as_posix(),),
    )
    second_output = tmp_path / "generated-2.png"
    client.generate_image(
        model="openai/gpt-image-2/edit",
        prompt="Second Elijah reference-bound visual",
        output_path=second_output,
        reference_images=(reference.as_posix(),),
    )

    assert calls[0]["stage"] == "upload"
    assert calls[0]["key"] == "fal-test-key"
    assert calls[1]["stage"] == "subscribe"
    assert calls[1]["key"] == "fal-test-key"
    assert [call["stage"] for call in calls].count("upload") == 1
    assert [call["stage"] for call in calls].count("subscribe") == 2
    assert os.environ.get("FAL_KEY") is None
    assert output.read_bytes() == b"generated"
    assert second_output.read_bytes() == b"generated"


def test_v2_fal_sdk_client_check_reference_upload_sets_key(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from obify.generation.providers import fal as fal_module

    reference = tmp_path / "reference.png"
    reference.write_bytes(b"reference")
    calls: list[dict] = []

    class _FakeFalClient:
        @staticmethod
        def upload_file(path: str) -> str:
            calls.append({"key": os.environ.get("FAL_KEY"), "path": path})
            return "https://fal.example/reference.png"

    monkeypatch.setattr(fal_module.importlib, "import_module", lambda name: _FakeFalClient)
    monkeypatch.delenv("FAL_KEY", raising=False)

    uploaded = FalSdkImageClient(api_key="fal-test-key").check_reference_upload(reference.as_posix())

    assert uploaded == "https://fal.example/reference.png"
    assert calls == [{"key": "fal-test-key", "path": reference.as_posix()}]
    assert os.environ.get("FAL_KEY") is None


def test_v2_generation_policy_keeps_models_in_channel_config() -> None:
    policy = load_generation_policy(
        {
            "generation": {
                "image": {
                    "provider": "fal",
                    "model": "fal-ai/flux/dev",
                    "reference_model": "openai/gpt-image-2/edit",
                }
            }
        }
    )

    assert policy.image.provider == "fal"
    assert policy.image.enabled is True
    assert policy.image.model == "fal-ai/flux/dev"
    assert policy.image.reference_model == "openai/gpt-image-2/edit"
    with pytest.raises(GenerationPolicyError, match="must be fal"):
        load_generation_policy({"generation": {"image": {"provider": "openai"}}})


def test_v2_generation_policy_supports_fal_reference_arguments_and_elevenlabs_voice() -> None:
    policy = load_generation_policy(
        {
            "generation": {
                "image": {
                    "enabled": True,
                    "model": "fal-ai/flux/dev",
                    "reference_model": "openai/gpt-image-2/edit",
                    "reference_argument": "image_urls",
                    "reference_mode": "list",
                },
                "voice": {"enabled": True, "voice_id": "voice-123", "model": "eleven_multilingual_v2"},
                "music": {"enabled": True},
                "sfx": {"enabled": True},
            }
        }
    )

    assert policy.image.enabled is True
    assert policy.image.reference_argument == "image_urls"
    assert policy.image.reference_mode == "list"
    assert policy.voice.enabled is True
    assert policy.voice.voice_id == "voice-123"
    assert policy.voice.model == "eleven_multilingual_v2"
    assert policy.music.enabled is True
    assert policy.sfx.enabled is True


def test_v2_generation_policy_accepts_voiceover_alias_for_creator_config() -> None:
    policy = load_generation_policy(
        {
            "generation": {
                "voiceover": {"enabled": True, "voice": "voice-456", "model": "eleven_v3"},
            }
        }
    )

    assert policy.voice.enabled is True
    assert policy.voice.voice_id == "voice-456"
    assert policy.voice.model == "eleven_v3"


def test_v2_generation_policy_defaults_to_live_generation_models() -> None:
    policy = load_generation_policy({})

    assert policy.image.enabled is True
    assert policy.image.model == "openai/gpt-image-2"
    assert policy.image.reference_model == "openai/gpt-image-2/edit"
    assert policy.voice.enabled is True
    assert policy.voice.model == "eleven_v3"

    with pytest.raises(GenerationPolicyError, match="generation.image.enabled"):
        load_generation_policy({"generation": {"image": {"enabled": "yes"}}})
    with pytest.raises(GenerationPolicyError, match="generation.voice.enabled"):
        load_generation_policy({"generation": {"voice": {"enabled": "yes"}}})


def test_v2_live_generation_providers_can_be_disabled_explicitly(tmp_path: Path) -> None:
    from obify.app.cli import commands as commands_module

    disabled_policy = load_generation_policy(
        {
            "generation": {
                "image": {"enabled": False},
                "voice": {"enabled": False},
                "music": {"enabled": False},
                "sfx": {"enabled": False},
            }
        }
    )
    disabled_settings = {"generation_policy": disabled_policy}

    asset_provider = commands_module._v2_asset_provider_for_settings(disabled_settings, Settings())
    voice_provider = commands_module._v2_voiceover_provider_for_settings(disabled_settings, Settings())

    assert asset_provider is None
    assert voice_provider is None

    enabled_voice_missing_id = load_generation_policy({"generation": {"voice": {"enabled": True}}})
    with pytest.raises(click.ClickException, match="voice_id is required"):
        commands_module._v2_voiceover_provider_for_settings(
            {"generation_policy": enabled_voice_missing_id},
            Settings(),
        )


def test_v2_generation_policy_uses_explicit_visual_quality_enabled_switch() -> None:
    disabled = load_generation_policy(
        {
            "quality": {
                "visual": {
                    "enabled": False,
                    "provider": "openai",
                    "model": "gpt-4.1",
                    "enforce": True,
                }
            }
        }
    )

    assert disabled.visual_quality.enabled is False
    assert disabled.visual_quality.provider == "openai"
    assert disabled.visual_quality.model == "gpt-4.1"
    assert disabled.visual_quality.enforce is True

    implicit_enabled = load_generation_policy({"quality": {"visual": {"provider": "openai", "model": "gpt-4.1"}}})

    assert implicit_enabled.visual_quality.enabled is True

    with pytest.raises(GenerationPolicyError, match="quality.visual.enabled"):
        load_generation_policy({"quality": {"visual": {"enabled": "yes"}}})


def test_v2_project_settings_expose_raw_generation_for_asset_decisions(tmp_path: Path) -> None:
    from obify.app.cli import commands as commands_module

    episode = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-001"
    episode.mkdir(parents=True)
    (episode / "obify.yaml").write_text(
        "\n".join(
            (
                "title: Proof",
                "generation:",
                "  image:",
                "    enabled: true",
                "    provider: fal",
                "    model: openai/gpt-image-2",
                "  voiceover:",
                "    enabled: true",
                "    provider: elevenlabs",
                "    voice: voice-123",
                "    model: eleven_v3",
            )
        )
        + "\n",
        encoding="utf-8",
    )

    settings = commands_module._v2_project_settings(episode)

    assert settings["generation"]["image"]["provider"] == "fal"
    assert settings["generation_policy"].image.enabled is True
    assert settings["generation_policy"].voice.enabled is True
    assert settings["generation_policy"].voice.voice_id == "voice-123"


def test_v2_project_config_null_episode_values_inherit_channel_defaults(tmp_path: Path) -> None:
    channel = tmp_path / "channels" / "ghost"
    episode = channel / "videos" / "episode-001"
    episode.mkdir(parents=True)
    (channel / "channel.yaml").write_text(
        "\n".join(
            (
                "generation:",
                "  voice:",
                "    enabled: true",
                "    voice_id: voice-channel",
                "    model: eleven_v3",
            )
        )
        + "\n",
        encoding="utf-8",
    )
    (episode / "obify.yaml").write_text(
        "\n".join(
            (
                "title: Proof",
                "generation:",
                "  voice:",
                "    enabled: true",
                "    voice_id: null",
            )
        )
        + "\n",
        encoding="utf-8",
    )

    project = load_project_config(episode)

    assert project.effective_config["generation"]["voice"]["voice_id"] == "voice-channel"
    assert project.effective_config["generation"]["voice"]["model"] == "eleven_v3"


def test_v2_project_settings_expose_agent_config(tmp_path: Path) -> None:
    from obify.app.cli import commands as commands_module

    episode = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-001"
    episode.mkdir(parents=True)
    (episode / "obify.yaml").write_text(
        "\n".join(
            (
                "title: Proof",
                "agents:",
                "  provider: openai",
                "  model: gpt-default",
                "  roles:",
                "    producer:",
                "      model: gpt-producer",
                "    visual_director: true",
            )
        )
        + "\n",
        encoding="utf-8",
    )

    settings = commands_module._v2_project_settings(episode)

    assert settings["agents"]["model"] == "gpt-default"
    assert settings["agents"]["roles"]["producer"]["model"] == "gpt-producer"


def test_v2_agent_registry_builds_configured_model_backed_roles() -> None:
    from obify.app.cli import commands as commands_module

    settings = {
        "agents": {
            "provider": "openai",
            "model": "gpt-default",
            "temperature": 0.25,
            "roles": {
                "producer": {"model": "gpt-producer", "temperature": 0.1},
                "visual_director": True,
                "unknown_role": True,
            },
        }
    }
    system_settings = Settings(providers=ProviderSettings(openai=OpenAISettings(api_key="sk-test")))

    registry = commands_module._v2_agent_registry_for_settings(settings, system_settings)

    assert registry is not None
    producer = registry.get("producer")
    visual = registry.get("visual_director")
    assert isinstance(producer, OpenAICreativeAgent)
    assert isinstance(visual, OpenAICreativeAgent)
    assert producer.model == "gpt-producer"
    assert producer.temperature == 0.1
    assert visual.model == "gpt-default"
    assert visual.temperature == 0.25
    assert registry.get("story_editor") is None


def test_v2_agent_registry_builds_anthropic_provider_roles() -> None:
    from obify.app.cli import commands as commands_module

    settings = {
        "agents": {
            "provider": "anthropic",
            "model": "claude-sonnet-test",
            "roles": ["producer"],
        }
    }
    system_settings = Settings(providers=ProviderSettings(anthropic=AnthropicSettings(api_key="sk-ant-test")))

    registry = commands_module._v2_agent_registry_for_settings(settings, system_settings)

    assert registry is not None
    producer = registry.get("producer")
    assert isinstance(producer, AnthropicCreativeAgent)
    assert producer.model == "claude-sonnet-test"


def test_v2_agent_registry_requires_key_for_model_backed_roles() -> None:
    from obify.app.cli import commands as commands_module

    settings = {"agents": {"provider": "openai", "model": "gpt-default", "roles": ["producer"]}}

    with pytest.raises(Exception, match="providers.openai.api_key"):
        commands_module._v2_agent_registry_for_settings(settings, Settings())


def test_v2_agent_acceptance_probe_accepts_contract_valid_agents(tmp_path: Path) -> None:
    from obify.app.cli import commands as commands_module

    registry = (
        AgentRegistry(agents={})
        .with_agent(_FakeProducerAgent())
        .with_agent(_FakeStoryEditorAgent())
        .with_agent(_FakeSceneWriterAgent())
        .with_agent(_FakeVisualAgent())
    )

    report = commands_module._run_agent_acceptance_probe(
        registry=registry,
        topic="A historical documentary opening about Elijah.",
        project_root=tmp_path / "agent-acceptance",
    )

    assert "producer: accepted" in report
    assert "story_editor: accepted" in report
    assert "scene_writer: accepted" in report
    assert "visual_director: accepted" in report
    assert any(line.strip() == "editorial_beats: 2" for line in report)
    assert any(line.strip() == "script_segments: 1" for line in report)
    assert any(line.strip() == "first_asset_action: generate" for line in report)


def test_v2_agent_acceptance_probe_accepts_research_grounded_agents(tmp_path: Path) -> None:
    from obify.app.cli import commands as commands_module

    registry = (
        AgentRegistry(agents={})
        .with_agent(_FakeProducerAgent())
        .with_agent(_FakeStoryEditorAgent())
        .with_agent(_FakeSceneWriterAgent())
        .with_agent(_FakeVisualAgent())
    )

    report = commands_module._run_agent_acceptance_probe(
        registry=registry,
        topic="A historical documentary opening about Elijah.",
        project_root=tmp_path / "agent-acceptance",
        with_research=True,
    )

    assert "research: accepted" in report
    assert any(line.strip() == "sources: 1" for line in report)
    assert any(line.strip().startswith("normalized_source_ids:") for line in report)
    assert any(line.strip().startswith("script_source_ids:") for line in report)
    assert any(line.strip().startswith("script_claim_ids:") for line in report)
    assert any(line.strip().startswith("visual_requests:") for line in report)
    assert "source_grounding: ready" in report
    assert "  source_grounding_issues: 0" in report
    assert any(line.strip().startswith("source_grounding_report:") for line in report)
    assert any(line.strip().startswith("acceptance_report:") for line in report)

    acceptance = json.loads(
        (tmp_path / "agent-acceptance" / "cache" / "reviews" / "agent-acceptance.json").read_text(encoding="utf-8")
    )
    source_grounding = json.loads(
        (tmp_path / "agent-acceptance" / "cache" / "reviews" / "source-grounding.json").read_text(encoding="utf-8")
    )
    assert acceptance["status"] == "accepted"
    assert acceptance["with_research"] is True
    assert acceptance["source_grounding"]["ready"] is True
    assert acceptance["source_grounding"]["issue_count"] == 0
    assert source_grounding["status"] == "ready"
    assert source_grounding["issue_count"] == 0


def test_v2_agent_acceptance_probe_rejects_unknown_research_ids(tmp_path: Path) -> None:
    from obify.app.cli import commands as commands_module

    class _BadSourceSceneWriterAgent:
        name = "bad_source_scene_writer"
        role = "scene_writer"

        def run(self, inputs: AgentInput) -> AgentResult:
            return AgentResult(
                intent={
                    "title": "Bad Source Script",
                    "segments": [
                            {
                                "text": "Free trials quietly become recurring monthly charges.",
                                "visual_anchor": "Phone showing subscription charges",
                                "source_ids": ["fake-source"],
                                "claim_ids": ["fake-claim"],
                            }
                    ],
                },
                confidence=0.8,
            )

    registry = (
        AgentRegistry(agents={})
        .with_agent(_FakeProducerAgent())
        .with_agent(_FakeStoryEditorAgent())
        .with_agent(_BadSourceSceneWriterAgent())
        .with_agent(_FakeVisualAgent())
    )

    with pytest.raises(click.ClickException, match="scene writer segments did not normalize to research evidence IDs"):
        commands_module._run_agent_acceptance_probe(
            registry=registry,
            topic="A historical documentary opening about Elijah.",
            project_root=tmp_path / "agent-acceptance",
            with_research=True,
        )


def test_v2_visual_director_acceptance_probe_accepts_structured_visual_agent(tmp_path: Path) -> None:
    from obify.app.cli import commands as commands_module

    registry = AgentRegistry(agents={}).with_agent(_FakeVisualAgent())

    report = commands_module._run_visual_director_acceptance_probe(
        registry=registry,
        topic="A historical documentary opening about Elijah.",
        project_root=tmp_path / "agent-acceptance",
    )

    assert "visual_director: accepted" in report
    assert any(line.strip() == "visual_requests: 1" for line in report)
    assert any(line.strip() == "first_asset_action: generate" for line in report)


def test_public_cli_acceptance_agents_dry_run_reports_provider() -> None:
    result = CliRunner().invoke(
        public_cli,
        ["acceptance", "agents", "--provider", "openai", "--model", "gpt-test", "--with-research", "--dry-run"],
    )

    assert result.exit_code == 0
    assert "agent acceptance: provider=openai model=gpt-test" in result.output
    assert (
        "dry-run: configured producer, story_editor, scene_writer, and visual_director roles "
        "with research-backed source-grounding dossier"
    ) in result.output


def test_public_cli_acceptance_agents_visual_scope_dry_run_reports_visual_role() -> None:
    result = CliRunner().invoke(
        public_cli,
        ["acceptance", "agents", "--provider", "openai", "--model", "gpt-test", "--scope", "visual", "--dry-run"],
    )

    assert result.exit_code == 0
    assert "agent acceptance: provider=openai model=gpt-test scope=visual" in result.output
    assert "dry-run: configured visual_director role" in result.output


def test_v2_fal_sdk_client_requires_key_in_settings(tmp_path: Path) -> None:
    with pytest.raises(Exception, match="missing Fal API key"):
        FalSdkImageClient().generate_image(
            model="fal-ai/flux/dev",
            prompt="A dry brook",
            output_path=tmp_path / "image.png",
            reference_images=(),
        )


class _FakeElevenLabsVoiceClient:
    def synthesize(self, *, text: str, voice_id: str, model: str, output_path: Path) -> None:
        assert voice_id == "voice-123"
        assert model == "eleven_multilingual_v2"
        assert "Dry brook" in text
        output_path.write_bytes(b"fake-mp3")

    def align(self, *, text: str, audio_path: Path) -> dict[str, object] | None:
        assert audio_path.exists()
        return {
            "words": [
                {"text": "Dry", "start": 0.1, "end": 0.3},
                {"text": "brook", "start": 0.31, "end": 0.65},
                {"text": "narration.", "start": 0.66, "end": 1.1},
            ],
            "loss": 0.01,
        }


class _FailingAlignmentElevenLabsVoiceClient:
    def synthesize(self, *, text: str, voice_id: str, model: str, output_path: Path) -> None:
        output_path.write_bytes(b"fake-mp3")

    def align(self, *, text: str, audio_path: Path) -> dict[str, object] | None:
        raise ElevenLabsProviderError("ElevenLabs forced alignment request failed: HTTP 401")


def test_v2_elevenlabs_voice_provider_measures_generated_audio(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from obify.generation.providers import elevenlabs as elevenlabs_module
    from obify.pipeline.stages import voiceover_stage as voiceover_stage_module

    class _Completed:
        stdout = "7.125\n"

    monkeypatch.setattr(elevenlabs_module.subprocess, "run", lambda *args, **kwargs: _Completed())
    monkeypatch.setattr(voiceover_stage_module.subprocess, "run", lambda *args, **kwargs: _Completed())
    plan = ElevenLabsVoiceoverProvider(
        client=_FakeElevenLabsVoiceClient(),
        voice_id="voice-123",
        model="eleven_multilingual_v2",
    ).synthesize(
        ScriptPlan(
            title="The Dry Brook",
            segments=(ScriptSegment(segment_id="seg-001", scene_id="scene-001", text="Dry brook narration."),),
        ),
        tmp_path / "voiceover.mp3",
    )

    assert plan.duration_sec == 7.125
    assert plan.metadata["duration_source"] == "ffprobe"
    assert plan.metadata["placeholder"] is False
    assert plan.metadata["alignment_source"] == "elevenlabs_forced_alignment"
    assert plan.metadata["forced_alignment"]["words"][0]["text"] == "Dry"
    assert (tmp_path / "voiceover.mp3.alignment.json").exists()


def test_v2_voiceover_stage_recovers_required_alignment_for_cached_audio(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from obify.generation.providers import elevenlabs as elevenlabs_module
    from obify.pipeline.stages import voiceover_stage as voiceover_stage_module

    class _Completed:
        stdout = "1.100\n"

    monkeypatch.setattr(elevenlabs_module.subprocess, "run", lambda *args, **kwargs: _Completed())
    monkeypatch.setattr(voiceover_stage_module.subprocess, "run", lambda *args, **kwargs: _Completed())
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="episode-001")
    cached_path = context.cache.asset_artifact("voiceover", "voiceover.mp3")
    cached_path.parent.mkdir(parents=True)
    cached_path.write_bytes(b"cached-mp3")
    provider = ElevenLabsVoiceoverProvider(
        client=_FakeElevenLabsVoiceClient(),
        voice_id="voice-123",
        model="eleven_multilingual_v2",
    )
    state = PipelineState(
        script=ScriptPlan(
            title="The Dry Brook",
            segments=(ScriptSegment(segment_id="seg-001", scene_id="scene-001", text="Dry brook narration."),),
        )
    )

    result = VoiceoverStage(provider=provider).run(context, state)

    assert result.voiceover_alignment is not None
    assert result.require_timing().metadata["alignment_source"] == "elevenlabs_forced_alignment"
    assert result.require_timing().voiceover.metadata["cached"] is True
    assert (cached_path.with_suffix(".mp3.alignment.json")).exists()


def test_v2_elevenlabs_voice_provider_keeps_alignment_strict_by_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from obify.generation.providers import elevenlabs as elevenlabs_module

    class _Completed:
        stdout = "7.125\n"

    monkeypatch.setattr(elevenlabs_module.subprocess, "run", lambda *args, **kwargs: _Completed())
    with pytest.raises(ElevenLabsProviderError, match="HTTP 401"):
        ElevenLabsVoiceoverProvider(
            client=_FailingAlignmentElevenLabsVoiceClient(),
            voice_id="voice-123",
            model="eleven_v3",
        ).synthesize(
            ScriptPlan(
                title="The Dry Brook",
                segments=(ScriptSegment(segment_id="seg-001", scene_id="scene-001", text="Dry brook narration."),),
            ),
            tmp_path / "voiceover.mp3",
        )


class _FakeElevenLabsAudioClient:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    def generate(self, *, kind: str, prompt: str, duration_sec: float | None, output_path: Path) -> None:
        self.calls.append({"kind": kind, "prompt": prompt, "duration_sec": duration_sec})
        output_path.write_bytes(b"fake-audio")


def test_v2_audio_provider_routes_music_and_sfx_without_changing_asset_stage(tmp_path: Path) -> None:
    client = _FakeElevenLabsAudioClient()
    provider = RoutedAssetProvider(
        fallback=PlaceholderAssetProvider(),
        providers={
            "music": ElevenLabsAudioProvider(client=client, kind="music"),
            "sfx": ElevenLabsAudioProvider(client=client, kind="sfx"),
        },
    )
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="episode-001")
    state = PipelineState(
        assets=AssetPlan(
            requests=(
                AssetRequest(request_id="music-001", kind="music", prompt="Subtle score", duration_sec=12.0),
                AssetRequest(request_id="sfx-001", kind="sfx", prompt="Dry wind", duration_sec=3.0),
            )
        )
    )

    result = AssetStage(provider=provider).run(context, state)

    assert [call["kind"] for call in client.calls] == ["music", "sfx"]
    assert [asset.path for asset in result.assets.assets] == [
        "cache/assets/music/music-001.mp3",
        "cache/assets/sfx/sfx-001.mp3",
    ]
    assert result.assets.assets[0].metadata["generator"] == "elevenlabs_music"
    assert result.assets.assets[1].metadata["generator"] == "elevenlabs_sfx"
    assert result.assets.metadata["routed_asset_providers"] == "music:elevenlabs,sfx:elevenlabs"


def test_v2_elevenlabs_sfx_request_caps_provider_duration() -> None:
    from obify.generation.providers.elevenlabs_audio import _request_for

    endpoint, payload = _request_for("sfx", "Dry desert wind", 31.86)

    assert endpoint == "/sound-generation"
    assert payload["duration_seconds"] == 30.0


class _RetryVisualReviewer:
    name = "test_visual_reviewer"

    def review(self, request, asset) -> VisualQualityDecision:
        return VisualQualityDecision(
            asset_id=asset.asset_id,
            status="retry",
            reason="The brook is visibly flowing instead of dry.",
            repair_prompt="Nearly dry streambed with only shallow puddles; no flowing water.",
            hard_constraint_misses=("dry_brook",),
        )


def test_v2_visual_quality_stage_persists_retry_decision_and_can_enforce(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="episode-001")
    state = PipelineState(
        assets=AssetPlan(
            requests=(AssetRequest(request_id="visual-001", kind="image", prompt="A dry brook"),),
            assets=(AssetRef(asset_id="visual-001", kind="image", path="cache/assets/image/visual-001.png"),),
        )
    )

    reviewed = VisualQualityStage(reviewer=_RetryVisualReviewer()).run(context, state)

    assert reviewed.visual_quality is not None
    assert reviewed.visual_quality.decisions[0].status == "retry"
    assert reviewed.visual_quality.decisions[0].hard_constraint_misses == ("dry_brook",)
    assert reviewed.visual_quality.metadata["reviewer"] == "test_visual_reviewer"
    with pytest.raises(VisualQualityError, match="visual-001"):
        VisualQualityStage(reviewer=_RetryVisualReviewer(), enforce=True).run(context, state)


def test_v2_visual_quality_enabled_false_skips_review_and_repair(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="episode-001")
    state = PipelineState(
        assets=AssetPlan(
            requests=(AssetRequest(request_id="visual-001", kind="image", prompt="A dry brook"),),
            assets=(AssetRef(asset_id="visual-001", kind="image", path="cache/assets/image/visual-001.png"),),
        )
    )

    reviewed = VisualQualityStage(reviewer=_RetryVisualReviewer(), enabled=False, enforce=True).run(context, state)
    repaired = VisualRepairStage(
        provider=DeterministicImageProvider(),
        reviewer=_RetryVisualReviewer(),
        enabled=False,
        enforce=True,
    ).run(context, reviewed)

    assert reviewed.visual_quality is not None
    assert reviewed.visual_quality.decisions == ()
    assert reviewed.visual_quality.metadata["enabled"] is False
    assert reviewed.visual_quality.metadata["reviewer"] == "disabled"
    assert repaired.visual_quality is not None
    assert repaired.visual_quality.metadata["repair_enabled"] is False
    assert repaired.visual_quality.metadata["repair_attempt_count"] == 0


class _ApproveVisualReviewer:
    name = "approve_visual_reviewer"

    def review(self, request, asset) -> VisualQualityDecision:
        return VisualQualityDecision(asset_id=asset.asset_id, status="approved", reason="Matches brief.")


def test_v2_visual_quality_cache_invalidates_when_reviewer_changes(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="episode-001")
    state = PipelineState(
        assets=AssetPlan(
            requests=(AssetRequest(request_id="visual-001", kind="image", prompt="A dry brook"),),
            assets=(AssetRef(asset_id="visual-001", kind="image", path="cache/assets/image/visual-001.png"),),
        )
    )

    PipelineOrchestrator([VisualQualityStage(reviewer=_RetryVisualReviewer())]).run(context, state)
    reviewed = PipelineOrchestrator([VisualQualityStage(reviewer=_ApproveVisualReviewer())]).run(context, state)

    assert reviewed.visual_quality is not None
    assert reviewed.visual_quality.decisions[0].status == "approved"
    assert reviewed.visual_quality.metadata["reviewer"] == "approve_visual_reviewer"
    assert "visual_quality_stage_cache" not in reviewed.artifacts


class _RepairThenApproveReviewer:
    name = "repair_then_approve"

    def review(self, request, asset) -> VisualQualityDecision:
        if "--repair-" in asset.asset_id:
            return VisualQualityDecision(asset_id=asset.asset_id, status="approved", reason="Repair matches brief.")
        return VisualQualityDecision(
            asset_id=asset.asset_id,
            status="retry",
            reason="Too much flowing water.",
            repair_prompt="Nearly dry streambed, only shallow puddles, no flowing water.",
            hard_constraint_misses=("dry_brook",),
        )


def test_v2_visual_repair_creates_auditable_attempt_and_selects_approved_asset(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="episode-001")
    original = AssetRequest(
        request_id="visual-001",
        kind="image",
        scene_id="scene-001",
        prompt="Elijah by a dry brook",
    )
    state = AssetStage(provider=DeterministicImageProvider()).run(
        context,
        PipelineState(
            asset_decisions=AssetDecisionPlan(
                decisions=(
                    AssetDecision(
                        decision_id="asset-decision-001",
                        request_id="visual-001",
                        kind="generate",
                        asset_kind="image",
                        scene_id="scene-001",
                        reason="Generate the original visual.",
                    ),
                )
            ),
            assets=AssetPlan(requests=(original,)),
        ),
    )
    reviewed = VisualQualityStage(reviewer=_RepairThenApproveReviewer()).run(context, state)
    reviewed = (
        reviewed.with_templates(TemplatePlan())
        .with_render(RenderPlan())
        .with_assembly(AssemblyPlan(output_path="dist/old.mp4"))
        .with_review(ReviewReport(passed=True))
    )

    repaired = VisualRepairStage(
        provider=DeterministicImageProvider(),
        reviewer=_RepairThenApproveReviewer(),
        max_attempts=1,
    ).run(context, reviewed)

    assert repaired.assets is not None
    assert [asset.asset_id for asset in repaired.assets.assets] == ["visual-001", "visual-001--repair-01"]
    assert repaired.visual_quality is not None
    assert repaired.visual_quality.metadata["selected_asset_ids"] == {"visual-001": "visual-001--repair-01"}
    assert repaired.visual_quality.metadata["repair_attempt_count"] == 1
    assert repaired.visual_quality.decisions[-1].status == "approved"
    assert repaired.asset_decisions is not None
    repair_decision = repaired.asset_decisions.decisions[-1]
    assert repair_decision.request_id == "visual-001--repair-01"
    assert repair_decision.kind == "repair"
    assert repair_decision.metadata["root_request_id"] == "visual-001"
    assert repaired.asset_decisions.metadata["repair_decision_count"] == 1
    repair_request = repaired.assets.requests[-1]
    assert repair_request.request_id == "visual-001--repair-01"
    assert "Regenerate this visual from scratch" in repair_request.prompt
    assert "NO flowing water" in repair_request.prompt
    assert "dry streambed" in repair_request.prompt
    assert "river, stream, current" in repair_request.prompt
    assert repair_request.metadata["repair_prompt_version"] == "v1"
    assert repair_request.metadata["repair_prompt_source"] == "compiled_from_quality_decision"
    assert "NO flowing water." in repair_request.metadata["repair_negative_constraints"]
    assert repaired.templates is None
    assert repaired.render is None
    assert repaired.assembly is None
    assert repaired.review is None
    enforced = VisualRepairStage(
        provider=DeterministicImageProvider(),
        reviewer=_RepairThenApproveReviewer(),
        max_attempts=1,
        enforce=True,
    ).run(context, reviewed)
    assert enforced.visual_quality is not None


def test_v2_visual_repair_prompt_preserves_template_hints_and_strips_import_source(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="episode-001")
    original = AssetRequest(
        request_id="visual-001",
        kind="image",
        scene_id="scene-001",
        prompt="Generate Elijah by a dry brook with empty lower-left space.",
        metadata={
            "source_path": "C:/bad/flowing-brook.png",
            "imported": True,
            "template_composition_hints": ("subject on the right third", "leave lower left clear"),
        },
    )
    state = AssetStage(provider=DeterministicImageProvider()).run(
        context,
        PipelineState(assets=AssetPlan(requests=(original,))),
    )
    reviewed = VisualQualityStage(reviewer=_RepairThenApproveReviewer()).run(context, state)

    repaired = VisualRepairStage(
        provider=DeterministicImageProvider(),
        reviewer=_RepairThenApproveReviewer(),
        max_attempts=1,
    ).run(context, reviewed)

    repair_request = repaired.assets.requests[-1]  # type: ignore[union-attr]
    assert "subject on the right third" in repair_request.prompt
    assert "leave lower left clear" in repair_request.prompt
    assert "NO flowing water" in repair_request.prompt
    assert "source_path" not in repair_request.metadata
    assert "imported" not in repair_request.metadata
    assert repair_request.metadata["repair_prompt_inputs"]["original_prompt"] == original.prompt


class _FakeQualityReviewerAgent:
    name = "fake_quality_reviewer"
    role = "quality_reviewer"

    def run(self, inputs: AgentInput) -> AgentResult:
        assert inputs.context["asset_path"] == "cache/assets/image/visual-001.png"
        return AgentResult(
            intent={
                "status": "retry",
                "reason": "The image contains a flowing stream instead of a dry brook.",
                "repair_prompt": "Nearly dry streambed with scattered puddles; no flowing water.",
                "hard_constraint_misses": ("dry_brook",),
            },
            confidence=0.94,
        )


def test_v2_agent_visual_quality_reviewer_returns_structured_repair_decision() -> None:
    reviewer = AgentVisualQualityReviewer(AgentRegistry(agents={}).with_agent(_FakeQualityReviewerAgent()))
    decision = reviewer.review(
        AssetRequest(request_id="visual-001", kind="image", prompt="A dry brook"),
        AssetRef(asset_id="visual-001", kind="image", path="cache/assets/image/visual-001.png"),
    )

    assert decision.status == "retry"
    assert decision.hard_constraint_misses == ("dry_brook",)
    assert "no flowing water" in decision.repair_prompt


def test_v2_agent_visual_quality_reviewer_rejects_invalid_decision() -> None:
    class _InvalidQualityReviewerAgent:
        name = "invalid_quality_reviewer"
        role = "quality_reviewer"

        def run(self, inputs: AgentInput) -> AgentResult:
            return AgentResult(intent={"status": "approved"}, confidence=0.1)

    reviewer = AgentVisualQualityReviewer(AgentRegistry(agents={}).with_agent(_InvalidQualityReviewerAgent()))
    decision = reviewer.review(
        AssetRequest(request_id="visual-001", kind="image", prompt="A dry brook"),
        AssetRef(asset_id="visual-001", kind="image", path="cache/assets/image/visual-001.png"),
    )

    assert decision.status == "needs_human_review"
    assert "missing required key" in decision.reason


class _FakeOpenAIVisionClient:
    def review(self, *, model: str, prompt: str, image_path: Path) -> dict[str, object]:
        assert model == "vision-model"
        assert image_path.name == "visual-001.png"
        assert "dry brook" in prompt
        return {
            "status": "retry",
            "reason": "Water is visibly flowing.",
            "repair_prompt": "Dry streambed, scattered puddles only, no flowing water.",
            "hard_constraint_misses": ["dry_brook"],
        }


def test_v2_openai_vision_reviewer_maps_structured_decision(tmp_path: Path) -> None:
    image = tmp_path / "cache" / "assets" / "image" / "visual-001.png"
    image.parent.mkdir(parents=True)
    image.write_bytes(b"not-a-real-image-for-mocked-client")
    reviewer = OpenAIVisionQualityReviewer(
        client=_FakeOpenAIVisionClient(), model="vision-model", project_root=tmp_path
    )

    decision = reviewer.review(
        AssetRequest(request_id="visual-001", kind="image", prompt="Elijah at a dry brook"),
        AssetRef(asset_id="visual-001", kind="image", path="cache/assets/image/visual-001.png"),
    )

    assert decision.status == "retry"
    assert decision.hard_constraint_misses == ("dry_brook",)
    assert "no flowing water" in decision.repair_prompt


def test_v2_template_direction_guides_visual_prompt_and_late_template_selection(tmp_path: Path) -> None:
    registry = TemplateRegistry(
        templates=(
            TemplateSpec(
                template_id="lower-third-safe",
                name="Lower Third Safe",
                renderer="static",
                slots=(TemplateSlot(slot_id="photo", kind="image"),),
                metadata={"composition_hints": ("subject on the right third", "leave lower left clear")},
            ),
        )
    )
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="episode-001")
    scene = ScenePlan(
        scene_id="scene-001",
        title="The Dry Brook",
        narration="Elijah waits beside the dry brook.",
        beats=(SceneBeat(beat_id="beat-001", purpose="setting", description="Elijah at the brook"),),
    )
    state = PipelineState(
        episode=EpisodePlan(episode_id="episode-001", title="The Dry Brook"),
        timing=TimingPlan(duration_sec=5.0),
        scenes=(scene,),
    )

    directed = TemplateDirectionStage(registry=registry).run(context, state)
    visualized = VisualStage().run(context, directed)

    request = visualized.assets.requests[0]  # type: ignore[union-attr]
    assert request.metadata["template_id"] == "lower-third-safe"
    assert request.metadata["template_role"] == "photo-card"
    assert request.metadata["template_repeatable"] is True
    assert request.metadata["template_composition_hints"] == (
        "subject on the right third",
        "leave lower left clear",
    )
    assert "subject on the right third" in request.prompt


def test_v2_template_direction_cache_invalidates_when_registry_changes(tmp_path: Path) -> None:
    first_registry = TemplateRegistry(
        templates=(
            TemplateSpec(
                template_id="first-photo-card",
                name="First Photo Card",
                renderer="static",
                slots=(TemplateSlot(slot_id="photo", kind="image"),),
                metadata={"composition_hints": ("first safe area",)},
            ),
        )
    )
    second_registry = TemplateRegistry(
        templates=(
            TemplateSpec(
                template_id="second-photo-card",
                name="Second Photo Card",
                renderer="static",
                slots=(TemplateSlot(slot_id="photo", kind="image"),),
                metadata={"composition_hints": ("second safe area",)},
            ),
        )
    )
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="episode-001")
    state = PipelineState(
        scenes=(
            ScenePlan(
                scene_id="scene-001",
                title="The Dry Brook",
                narration="Elijah waits beside the dry brook.",
            ),
        )
    )

    PipelineOrchestrator([TemplateDirectionStage(registry=first_registry)]).run(context, state)
    rerouted = PipelineOrchestrator([TemplateDirectionStage(registry=second_registry)]).run(context, state)

    assert rerouted.template_direction is not None
    assert rerouted.template_direction.directions[0].template_id == "second-photo-card"
    assert "template_direction_stage_cache" not in rerouted.artifacts
