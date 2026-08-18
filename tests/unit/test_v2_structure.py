from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import replace
from pathlib import Path
from threading import Lock
from typing import get_args

import pytest
import yaml
import click
from click.testing import CliRunner

from obify.agents import AgentInput, AgentMedia, AgentRegistry, AgentResult
from obify.agents.compliance import CompliantAgent
from obify.agents.providers import (
    AnthropicMessagesClient,
    OpenAIResponsesClient,
    FakeModelClient,
    ModelRoleAgent,
)
from obify.agents.structured_outputs import (
    ProducerAgentOutput,
    output_model_for_input,
    output_model_for_role,
    output_schema_for_input,
    output_schema_for_role,
)
from obify.app.production import (
    GenerationPolicyError,
    load_generation_policy,
    load_output_spec,
)
from obify.app.projects import load_project_config
from obify.app.creator_review import build_creator_review_actions
from obify.app.release_candidate import (
    build_release_candidate_fixture_dry_run,
    build_real_channel_candidate_selection,
    write_live_provider_approval,
)
from obify.app.settings import (
    AnthropicSettings,
    FalSettings,
    OpenAISettings,
    ProviderSettings,
    Settings,
    TavilySettings,
    load_settings,
)
from obify.domain import (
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
    ContinuityQualityDecision,
    EditorialBeat,
    EditorialPlan,
    MotionClip,
    MotionPlan,
    MotionProviderRequest,
    MotionProviderResult,
    MotionQualityReport,
    MotionSegment,
    ProductionBrief,
    PublishChapter,
    PublishPackage,
    ThumbnailConcept,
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
    CliProgressReporter,
    PipelineContext,
    PipelineOrchestrator,
    PipelineRehydrationError,
    PipelineState,
    PipelineStatePersistence,
    ProductionPipelineOptions,
    build_production_stages,
    create_cli_progress_reporter,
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
from obify.progress import (
    ProgressRunContext,
    ProgressStageSnapshot,
    ProgressStateStore,
    RichProductionProgressReporter,
    progress_theme,
    progress_event,
    stage_progress_copy,
)
from obify.pipeline.stages import (
    AssetDecisionStage,
    AssetStage,
    AssemblyStage,
    BriefResearchStage,
    AudioMixStage,
    CharacterReferenceStage,
    CharacterReferenceQualityStage,
    CharacterPlanningStage,
    ClipPlanningStage,
    DeterministicImageProvider,
    ImportedImageProvider,
    ImportedVideoProvider,
    EvidenceBinderStage,
    MotionQualityStage,
    MotionQualityStageError,
    MotionRenderStage,
    MotionStage,
    PlaceholderAssetProvider,
    PlanQualityStage,
    PlanningBundleStage,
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
    SequencePlanningStage,
    SoundStage,
    SubtitleStage,
    EditorialStage,
    TimingAlignmentError,
    TimingStage,
    UploadPackageStage,
    VisualStage,
    VisualQualityError,
    VisualQualityStage,
    VisualRepairStage,
    VoiceoverDirectionStage,
    VoiceoverStage,
)


class _ApproveCharacterContinuityReviewer:
    name = "approve-character-continuity"

    def review_reference(
        self,
        profile,
        reference_path,
        *,
        comparison_paths=(),
        attempt=1,
    ):
        return ContinuityQualityDecision(
            subject_id=reference_path,
            subject_kind="reference",
            status="approved",
            reason="Reference is visually approved for the structural fixture.",
            character_ids=(profile.character_id,),
            attempt=attempt,
        )

    def review_shot(self, request, asset, *, reference_paths, attempt=1):
        return ContinuityQualityDecision(
            subject_id=asset.asset_id,
            subject_kind="shot",
            status="approved",
            reason="Shot is visually approved for the structural fixture.",
            character_ids=tuple(request.metadata.get("character_ids") or ()),
            attempt=attempt,
        )


def _approve_character_references(context, state):
    return CharacterReferenceQualityStage(
        provider=DeterministicImageProvider(),
        reviewer=_ApproveCharacterContinuityReviewer(),
    ).run(context, state)


from obify.quality.publisher import publish_markdown
from obify.quality.thumbnails import publish_package_with_thumbnail_assets
from obify.quality.source_grounding import build_source_grounding_report
from obify.quality.visual_review import AgentVisualQualityReviewer
from obify.quality.approval import (
    build_publish_gate,
    build_publish_readiness_report,
    readiness_policy_for_profile,
    write_human_approval,
)
from obify.quality.acceptance import (
    build_production_acceptance_matrix,
)
from obify.quality.fixtures import create_publish_profile_fixtures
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
from obify.storage import ArtifactRef, ManifestStore, ProjectRef
from obify.renderers.v2 import FakeV2Renderer, RenderJobRequest, RendererContext
from obify.renderers.ffmpeg import FFmpegV2Renderer
from obify.generation.providers.elevenlabs import (
    DEFAULT_VOICE_SETTINGS,
    ElevenLabsHttpVoiceClient,
    ElevenLabsProviderError,
    ElevenLabsVoiceoverProvider,
)
from obify.generation.providers.elevenlabs import ElevenLabsAudioProvider
from obify.generation.providers.elevenlabs.tags import elevenlabs_v3_tag_guide_for_agent
from obify.generation.providers.fal import (
    FalImageProvider,
    FalImageProviderError,
    FalProviderError,
    FalSdkImageClient,
)
from obify.motion.providers.fal import FalMotionProvider, FalMotionProviderError, FalSdkMotionClient
from obify.motion.duration import MotionDurationFitResult, split_target_duration
from obify.motion.quality import MotionOutputInspection
from obify.generation.providers.openai_vision import OpenAIVisionQualityReviewer
from obify.generation.subtitles import (
    SubtitleCue,
    build_subtitle_cues,
    format_ass,
    format_srt,
    write_subtitle_files,
)
from obify.app.cli.main import cli as public_cli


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
            .with_intent(
                prompt=f"{inputs.context['scene_title']} cinematic establishing image",
                visible_character_ids=[],
            )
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
        end_sec = (
            scene.get("end_sec") if isinstance(scene, dict) else inputs.context.get("duration_sec")
        )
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
                        "start_sec": scene.get("start_sec", 0.0)
                        if isinstance(scene, dict)
                        else 0.0,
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
                        "duck_under_voiceover": False,
                        "target_lufs": -19,
                        "mix_priority": "accent",
                        "intent": "story_punctuation",
                        "required": False,
                    },
                ),
                mix_notes={
                    "voice_priority": "highest",
                    "music_lufs": -24,
                    "ambience_lufs": -30,
                    "sfx_lufs": -19,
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
        return AgentResult(intent=self.intent, confidence=self.confidence).with_message(
            "Visual recommendation created.", code="visual.recommendation"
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
                "visual_language": "Use full-screen documentary visuals for source-grounded moments.",
                "viewer_promise": "The viewer sees why the opening mystery matters to them.",
                "click_trigger": "A mystery opens before the evidence explains the cost.",
                "title_angle": "The mystery that changes how the viewer reads the evidence",
                "thumbnail_angle": "One concrete clue that makes the mystery feel personal",
                "visual_click_object": "a highlighted source document beside a worried face",
                "retention_promise": "The payoff explains what the first clue was hiding.",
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


class _ProgressRecorder:
    def __init__(self) -> None:
        self.events = []

    def emit(self, event) -> None:
        self.events.append(event)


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


def test_v2_pipeline_orchestrator_runs_stages() -> None:
    context = PipelineContext(project_root=Path("."), episode_id="ep-001")
    result = PipelineOrchestrator([_RecordingStage()], persist_state=False).run(context)

    assert result.artifacts["episode_id"] == "ep-001"


def test_v2_cli_progress_defaults_to_minimal_live_reporter() -> None:
    reporter = create_cli_progress_reporter(label="plan", settings={}, enabled=True)

    assert isinstance(reporter, CliProgressReporter)
    assert reporter.enabled is False
    assert isinstance(reporter.event_reporter, RichProductionProgressReporter)
    assert reporter.event_reporter.refresh_per_second == 4.0
    assert reporter.event_reporter.theme.value == "magenta"


def test_v2_cli_progress_accepts_classic_theme() -> None:
    reporter = create_cli_progress_reporter(
        label="plan",
        settings={"progress": {"theme": "classic"}},
        enabled=True,
    )

    assert isinstance(reporter, CliProgressReporter)
    assert isinstance(reporter.event_reporter, RichProductionProgressReporter)
    assert reporter.event_reporter.theme.value == "cyan"


def test_v2_progress_catalog_covers_full_production_pipeline() -> None:
    stages = build_production_stages(ProductionPipelineOptions(include_review=True))

    for stage in stages:
        copy = stage_progress_copy(stage.name)
        assert copy.title
        assert copy.purpose
        assert copy.group in {"Planning", "Preparation", "Rendering", "Review", "Pipeline"}
        assert copy.idle_work

    assert stage_progress_copy("assets").idle_work == "producing or loading media assets"
    assert stage_progress_copy("motion").title == "Motion Director"
    assert stage_progress_copy("character_planning").title == "Character Planning"


def test_v2_progress_theme_supports_pink_and_classic() -> None:
    assert progress_theme("pink").value == "magenta"
    assert progress_theme("reddish-pink").good == "bright_magenta"
    assert progress_theme("classic").value == "cyan"


def test_v2_cli_progress_writes_snapshot_and_event_journal(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="episode-001")
    reporter = CliProgressReporter(label="prepare", enabled=False)

    reporter.run_started(context, ("assets",), label="prepare")
    reporter.stage_started("assets", index=1, total=1)
    reporter.emit(
        progress_event(
            "asset_request_started",
            "Asset 1/2 generate started: visual-001 [image]",
            command="prepare",
            stage="assets",
            metadata={
                "request_id": "visual-001",
                "kind": "image",
                "action": "generate",
                "index": 1,
                "total": 2,
                "scene_id": "scene-001",
                "clip_id": "clip-001",
                "provider": "fal",
                "output_path": "cache/assets/image/visual-001.png",
            },
        )
    )

    snapshot_path = context.cache.plan_artifact("pipeline-progress")
    log_path = context.project.logs_dir / "progress.ndjson"
    snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
    events = [json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines()]

    assert snapshot["kind"] == "obify.v2.pipeline_progress"
    assert snapshot["progress_log"] == "cache/logs/progress.ndjson"
    assert snapshot["status"] == "running"
    assert snapshot["current_stage"] == "assets"
    assert snapshot["resume_stage"] == "assets"
    assert snapshot["current_work"] == {
        "kind": "asset",
        "action": "generate",
        "request_id": "visual-001",
        "asset_kind": "image",
        "scene_id": "scene-001",
        "clip_id": "clip-001",
        "provider": "fal",
        "output_path": "cache/assets/image/visual-001.png",
        "completed": 0,
        "skipped": 0,
        "failed": 0,
        "total": 2,
    }
    assert snapshot["latest_event"]["event_type"] == "asset_request_started"
    assert [event["event_type"] for event in events] == [
        "run_started",
        "stage_started",
        "asset_request_started",
    ]


def test_v2_progress_state_preserves_stage_position_after_finish() -> None:
    store = ProgressStateStore()
    run = ProgressRunContext(command="plan", episode_id="ep-001", project_root=".", stage_count=2)

    store.apply(
        progress_event(
            "stage_started",
            "Scene Writer started",
            command="plan",
            stage="script",
            run=run,
            stage_snapshot=ProgressStageSnapshot(
                name="script",
                title="Scene Writer",
                group="Planning",
                status="running",
                index=2,
                total=2,
                detail="Writing the narrated script.",
            ),
        )
    )
    state = store.apply(
        progress_event(
            "stage_finished",
            "Scene Writer done",
            command="plan",
            stage="script",
            run=run,
            stage_snapshot=ProgressStageSnapshot(
                name="script",
                title="Scene Writer",
                group="Planning",
                status="done",
                duration_sec=12.3,
            ),
        )
    )

    snapshot = state.stages["script"]
    assert snapshot.status == "done"
    assert snapshot.index == 2
    assert snapshot.total == 2
    assert snapshot.detail == "Writing the narrated script."


def test_v2_rich_progress_reporter_renders_fixed_focus_block() -> None:
    from rich.console import Console

    console = Console(width=72, record=True, color_system=None)
    reporter = RichProductionProgressReporter(console=console)
    run = ProgressRunContext(
        command="prepare", episode_id="ep-001", project_root=".", stage_count=3
    )
    reporter.emit(progress_event("run_started", "prepare started", run=run, command="prepare"))
    reporter.emit(
        progress_event(
            "stage_started",
            "Asset Generation started",
            command="prepare",
            stage="assets",
            run=run,
            stage_snapshot=ProgressStageSnapshot(
                name="assets",
                title="Asset Generation",
                group="Preparation",
                status="running",
                index=2,
                total=3,
                detail="Producing or loading media assets.",
            ),
        )
    )
    reporter.emit(
        progress_event(
            "asset_request_started",
            "Asset 1/4 generate started: visual-001 [image]",
            stage="assets",
            metadata={
                "request_id": "visual-001",
                "kind": "image",
                "action": "generate",
                "index": 1,
                "total": 4,
                "scene_id": "scene-001",
                "clip_id": "clip-001",
                "provider": "fal",
                "output_path": "cache/assets/image/visual-001.png",
            },
        )
    )

    renderable = reporter.renderable()
    render_lines = list(renderable.renderables)
    bar_plain = render_lines[1].plain.split("  ", 1)[0]

    assert render_lines[0].spans == []
    assert all(0 <= span.start and span.end <= len(bar_plain) for span in render_lines[1].spans)
    assert "#" not in bar_plain
    assert "=" not in bar_plain
    assert bar_plain
    assert set(bar_plain) <= {"━", "─", "-", "."}
    assert len(render_lines[2].spans) == 1
    assert render_lines[3].spans == []
    assert render_lines[4].spans == []

    console.print(renderable)
    lines = console.export_text(styles=False).rstrip("\n").splitlines()

    assert len(lines) == 5
    assert lines[0].startswith("Preparing  ep-001")
    assert "0/3" in lines[0]
    assert "0.0%" in lines[0]
    assert lines[1].endswith("Asset Generation")
    assert lines[2].startswith("Now   ")
    assert lines[2].endswith("Producing or loading media assets.")
    assert lines[3].startswith("Work  asset 0/4: generate visual-001 [image]")
    assert lines[4] == "Last  Asset 1/4 generate started: visual-001 [image]"
    assert all(len(line) <= 72 for line in lines)


def test_v2_rich_progress_reporter_uses_encoding_safe_bar(monkeypatch: pytest.MonkeyPatch) -> None:
    class _LegacyConsole:
        width = 72
        encoding = "cp1252"

    monkeypatch.delenv("OBIFY_PROGRESS_UNICODE", raising=False)
    reporter = RichProductionProgressReporter(console=_LegacyConsole())
    run = ProgressRunContext(command="plan", episode_id="ep-001", project_root=".", stage_count=3)
    reporter.emit(progress_event("run_started", "plan started", run=run, command="plan"))
    reporter.emit(
        progress_event(
            "stage_started",
            "Plan Director started",
            command="plan",
            stage="production_brief",
            run=run,
            stage_snapshot=ProgressStageSnapshot(
                name="production_brief",
                title="Plan Director",
                group="Planning",
                status="running",
                index=1,
                total=3,
                detail="bundling producer, retention, and story structure",
            ),
        )
    )

    bar_plain = list(reporter.renderable().renderables)[1].plain.split("  ", 1)[0]

    assert bar_plain
    assert set(bar_plain) <= {"-", "."}
    assert "#" not in bar_plain
    assert "=" not in bar_plain


def test_v2_rich_progress_reporter_uses_encoding_safe_spinner(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _LegacyConsole:
        width = 72
        encoding = "cp1252"

    monkeypatch.delenv("OBIFY_PROGRESS_UNICODE", raising=False)
    reporter = RichProductionProgressReporter(console=_LegacyConsole())
    run = ProgressRunContext(command="plan", episode_id="ep-001", project_root=".", stage_count=3)
    detail = "collecting or normalizing source-grounded research"
    reporter.emit(progress_event("run_started", "plan started", run=run, command="plan"))
    reporter.emit(
        progress_event(
            "stage_started",
            "Deep Research started",
            command="plan",
            stage="brief_research",
            run=run,
            stage_snapshot=ProgressStageSnapshot(
                name="brief_research",
                title="Deep Research",
                group="Planning",
                status="running",
                index=1,
                total=3,
                detail=detail,
            ),
        )
    )

    now_plain = list(reporter.renderable().renderables)[2].plain
    spinner_slot = now_plain[len("Now   ") : len("Now   ") + 3]

    assert now_plain.startswith("Now   ")
    assert spinner_slot in {".  ", " . ", "  ."}
    assert spinner_slot.count(".") == 1
    assert now_plain.endswith(detail)


def test_v2_rich_progress_reporter_prefers_unicode_line_bar_when_supported(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _UtfConsole:
        width = 72
        encoding = "utf-8"

    monkeypatch.delenv("OBIFY_PROGRESS_UNICODE", raising=False)
    reporter = RichProductionProgressReporter(console=_UtfConsole())
    run = ProgressRunContext(command="plan", episode_id="ep-001", project_root=".", stage_count=3)
    reporter.emit(progress_event("run_started", "plan started", run=run, command="plan"))
    reporter.emit(
        progress_event(
            "stage_started",
            "Plan Director started",
            command="plan",
            stage="production_brief",
            run=run,
            stage_snapshot=ProgressStageSnapshot(
                name="production_brief",
                title="Plan Director",
                group="Planning",
                status="running",
                index=1,
                total=3,
                detail="bundling producer, retention, and story structure",
            ),
        )
    )

    bar_plain = list(reporter.renderable().renderables)[1].plain.split("  ", 1)[0]

    assert bar_plain
    assert set(bar_plain) <= {"━", "─"}
    assert "#" not in bar_plain
    assert "=" not in bar_plain


def test_v2_rich_progress_reporter_prefers_unicode_spinner_when_supported(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import obify.progress.rich_reporter as rich_reporter_module

    class _UtfConsole:
        width = 72
        encoding = "utf-8"

    monkeypatch.setenv("OBIFY_PROGRESS_UNICODE", "unicode")
    reporter = RichProductionProgressReporter(console=_UtfConsole())
    run = ProgressRunContext(command="plan", episode_id="ep-001", project_root=".", stage_count=3)
    detail = "collecting or normalizing source-grounded research"
    reporter.emit(progress_event("run_started", "plan started", run=run, command="plan"))
    reporter.emit(
        progress_event(
            "stage_started",
            "Deep Research started",
            command="plan",
            stage="brief_research",
            run=run,
            stage_snapshot=ProgressStageSnapshot(
                name="brief_research",
                title="Deep Research",
                group="Planning",
                status="running",
                index=1,
                total=3,
                detail=detail,
            ),
        )
    )

    now_plain = list(reporter.renderable().renderables)[2].plain

    assert now_plain.startswith("Now   ")
    assert now_plain[len("Now   ")] in rich_reporter_module._SPINNER_DOTS
    assert now_plain.endswith(detail)


def test_v2_rich_progress_reporter_uses_braille_dots_spinner_on_utf_windows_by_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import obify.progress.rich_reporter as rich_reporter_module

    class _UtfConsole:
        width = 72
        encoding = "utf-8"

    monkeypatch.setattr(rich_reporter_module.os, "name", "nt")
    monkeypatch.delenv("OBIFY_PROGRESS_UNICODE", raising=False)

    frame = rich_reporter_module._spinner_frame(_UtfConsole(), started_at=0.0)

    assert frame in rich_reporter_module._SPINNER_DOTS


def test_v2_rich_progress_reporter_configures_windows_streams_for_line_bar(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import obify.progress.rich_reporter as rich_reporter_module

    class _Stream:
        def __init__(self) -> None:
            self.calls: list[dict[str, str]] = []

        def reconfigure(self, **kwargs) -> None:
            self.calls.append(kwargs)

    stdout = _Stream()
    stderr = _Stream()
    monkeypatch.setattr(rich_reporter_module.os, "name", "nt")
    monkeypatch.delenv("OBIFY_PROGRESS_UNICODE", raising=False)
    monkeypatch.setattr(rich_reporter_module.sys, "stdout", stdout)
    monkeypatch.setattr(rich_reporter_module.sys, "stderr", stderr)

    rich_reporter_module._configure_progress_stream_encoding()

    assert stdout.calls == [{"encoding": "utf-8", "errors": "replace"}]
    assert stderr.calls == [{"encoding": "utf-8", "errors": "replace"}]


def test_v2_rich_progress_reporter_uses_direct_windows_console_when_interactive(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import builtins
    import io
    import obify.progress.rich_reporter as rich_reporter_module

    class _Stdout:
        encoding = "utf-8"

        def isatty(self) -> bool:
            return True

    opened: dict[str, object] = {}

    def fake_open(path, mode="r", encoding=None, errors=None, buffering=-1):
        opened["path"] = path
        opened["mode"] = mode
        opened["encoding"] = encoding
        opened["errors"] = errors
        opened["buffering"] = buffering
        return io.StringIO()

    monkeypatch.setattr(rich_reporter_module.os, "name", "nt")
    monkeypatch.setattr(rich_reporter_module.sys, "stdout", _Stdout())
    monkeypatch.setattr(builtins, "open", fake_open)

    console = rich_reporter_module._progress_console()

    assert opened == {
        "path": "CONOUT$",
        "mode": "w",
        "encoding": "utf-8",
        "errors": "replace",
        "buffering": 1,
    }
    assert console.is_terminal is True


def test_v2_rich_progress_reporter_refreshes_live_display_immediately() -> None:
    class _Live:
        def __init__(self) -> None:
            self.updates: list[dict[str, object]] = []

        def update(self, renderable, *, refresh: bool = False) -> None:
            self.updates.append({"renderable": renderable, "refresh": refresh})

    live = _Live()
    reporter = RichProductionProgressReporter(live=True)
    reporter._live = live
    run = ProgressRunContext(command="plan", episode_id="ep-001", project_root=".", stage_count=1)

    reporter.emit(progress_event("run_started", "plan started", run=run, command="plan"))

    assert live.updates
    assert live.updates[-1]["refresh"] is True


def test_v2_rich_progress_reporter_live_rebuilds_renderable_for_spinner(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import rich.live as rich_live_module

    created: dict[str, object] = {}

    class _Live:
        def __init__(self, renderable, **kwargs) -> None:
            created["renderable"] = renderable
            created["kwargs"] = kwargs
            self.updates: list[dict[str, object]] = []

        def start(self) -> None:
            created["started"] = True

        def stop(self) -> None:
            created["stopped"] = True

        def update(self, renderable, *, refresh: bool = False) -> None:
            self.updates.append({"renderable": renderable, "refresh": refresh})

    monkeypatch.setattr(rich_live_module, "Live", _Live)
    reporter = RichProductionProgressReporter(live=True, refresh_per_second=4.0)

    reporter.start()
    reporter.stop()

    kwargs = created["kwargs"]
    assert kwargs["auto_refresh"] is True
    assert kwargs["get_renderable"] == reporter.renderable
    assert kwargs["refresh_per_second"] == 4.0
    assert created["started"] is True
    assert created["stopped"] is True


def test_v2_rich_progress_reporter_spinner_frame_advances(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import obify.progress.rich_reporter as rich_reporter_module

    class _UtfConsole:
        width = 72
        encoding = "utf-8"

    now = 100.0
    monkeypatch.setattr(rich_reporter_module.time, "perf_counter", lambda: now)
    line = rich_reporter_module._AnimatedNowLine(
        detail="waiting for provider response",
        active=True,
        width=72,
        theme=rich_reporter_module.RichProgressTheme(),
        console=_UtfConsole(),
        started_at=100.0,
    )

    first = line.plain
    now = 100.2
    second = line.plain

    assert first != second
    assert first.endswith("waiting for provider response")
    assert second.endswith("waiting for provider response")


def test_v2_rich_progress_reporter_does_not_repeat_now_text_as_work() -> None:
    from rich.console import Console

    console = Console(width=96, record=True, color_system=None)
    reporter = RichProductionProgressReporter(console=console)
    run = ProgressRunContext(command="plan", episode_id="ep-001", project_root=".", stage_count=3)
    detail = "collecting or normalizing source-grounded research"
    reporter.emit(progress_event("run_started", "plan started", run=run, command="plan"))
    reporter.emit(
        progress_event(
            "stage_started",
            "Deep Research started",
            command="plan",
            stage="brief_research",
            run=run,
            stage_snapshot=ProgressStageSnapshot(
                name="brief_research",
                title="Deep Research",
                group="Planning",
                status="running",
                index=3,
                total=3,
                detail=detail,
            ),
        )
    )

    console.print(reporter.renderable())
    lines = console.export_text(styles=False).rstrip("\n").splitlines()

    assert lines[2].startswith("Now   ")
    assert lines[2].endswith(detail)
    assert lines[2] != f"Now   {detail}"
    assert lines[3] == "Work  waiting for detailed activity"


def test_v2_rich_progress_reporter_replaces_stale_work_when_run_finishes() -> None:
    from rich.console import Console

    console = Console(width=96, record=True, color_system=None)
    reporter = RichProductionProgressReporter(console=console)
    run = ProgressRunContext(command="plan", episode_id="ep-001", project_root=".", stage_count=1)
    reporter.emit(progress_event("run_started", "plan started", run=run, command="plan"))
    reporter.emit(
        progress_event(
            "stage_started",
            "Checkpoint started",
            command="plan",
            stage="preproduction_checkpoint",
            run=run,
            stage_snapshot=ProgressStageSnapshot(
                name="preproduction_checkpoint",
                title="Preproduction Checkpoint",
                group="Planning",
                status="running",
                index=1,
                total=1,
                detail="running production stage",
            ),
        )
    )
    reporter.emit(progress_event("run_finished", "plan finished", run=run, command="plan"))

    console.print(reporter.renderable())
    lines = console.export_text(styles=False).rstrip("\n").splitlines()

    assert lines[2] == "Now   plan finished"
    assert lines[3] == "Work  all stages complete"


def test_v2_rich_progress_reporter_formats_deep_research_activity() -> None:
    from rich.console import Console

    console = Console(width=110, record=True, color_system=None)
    reporter = RichProductionProgressReporter(console=console)
    run = ProgressRunContext(command="plan", episode_id="ep-001", project_root=".", stage_count=3)
    reporter.emit(progress_event("run_started", "plan started", run=run, command="plan"))
    reporter.emit(
        progress_event(
            "stage_started",
            "Deep Research started",
            command="plan",
            stage="brief_research",
            run=run,
            stage_snapshot=ProgressStageSnapshot(
                name="brief_research",
                title="Deep Research",
                group="Planning",
                status="running",
                index=3,
                total=3,
                detail="collecting source-grounded research",
            ),
        )
    )
    reporter.emit(
        progress_event(
            "stage_message",
            "Deep Research discovering and reading sources: searching, scraping, and summarizing",
            stage="brief_research",
            metadata={
                "stage": "brief_research",
                "action": "discovering and reading sources",
                "subject": "searching, scraping, and summarizing",
                "progress": "elapsed=42s",
                "detail": "captured=18.0KB",
            },
        )
    )

    console.print(reporter.renderable())
    lines = console.export_text(styles=False).rstrip("\n").splitlines()

    assert (
        lines[3]
        == "Work  discovering and reading sources: searching, scraping, and summarizing (elapsed=42s) - captured=18.0KB"
    )


def test_v2_stage_message_updates_snapshot_and_four_line_dashboard(tmp_path: Path) -> None:
    from rich.console import Console

    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="episode-001")
    reporter = CliProgressReporter(label="prepare", enabled=False)

    reporter.run_started(context, ("visual",), label="prepare")
    reporter.stage_started("visual", index=1, total=1)
    reporter.emit(
        progress_event(
            "stage_message",
            "Visual Director asking visual director scene-001 (1/3) - 2 clip(s)",
            command="prepare",
            stage="visual",
            metadata={
                "stage": "visual",
                "action": "asking visual director",
                "subject": "scene-001",
                "progress": "1/3",
                "detail": "2 clip(s)",
            },
        )
    )

    snapshot = json.loads(
        context.cache.plan_artifact("pipeline-progress").read_text(encoding="utf-8")
    )
    assert snapshot["current_work"] == {
        "kind": "stage_activity",
        "stage": "visual",
        "action": "asking visual director",
        "subject": "scene-001",
        "progress": "1/3",
        "detail": "2 clip(s)",
        "status": None,
    }
    assert snapshot["stage_activity"]["action"] == "asking visual director"

    console = Console(width=80, record=True, color_system=None)
    rich_reporter = RichProductionProgressReporter(console=console)
    for event in reporter.journal.events:
        rich_reporter.emit(event)
    console.print(rich_reporter.renderable())
    lines = console.export_text(styles=False).rstrip("\n").splitlines()

    assert len(lines) == 5
    assert lines[3].startswith("Work  visual: asking visual director scene-001 (1/3) - 2")


def test_v2_rich_progress_reporter_keeps_focus_block_stable_when_text_changes() -> None:
    from rich.console import Console

    console = Console(width=110, record=True, color_system=None)
    reporter = RichProductionProgressReporter(console=console)
    run = ProgressRunContext(
        command="prepare", episode_id="episode-001", project_root=".", stage_count=1
    )
    reporter.emit(progress_event("run_started", "prepare started", run=run, command="prepare"))
    reporter.emit(
        progress_event(
            "stage_started",
            "Visual Director started",
            command="prepare",
            stage="visual",
            run=run,
            stage_snapshot=ProgressStageSnapshot(
                name="visual",
                title="Visual Director",
                group="Preparation",
                status="running",
                index=1,
                total=1,
                detail="designing image and video prompts",
            ),
        )
    )
    reporter.emit(
        progress_event(
            "stage_message",
            "short action",
            command="prepare",
            stage="visual",
            metadata={"stage": "visual", "action": "ask", "subject": "scene-a", "progress": "1/3"},
        )
    )
    short_lines = [line.plain for line in list(reporter.renderable().renderables)]

    reporter.emit(
        progress_event(
            "stage_message",
            "longer action",
            command="prepare",
            stage="visual",
            metadata={
                "stage": "visual",
                "action": "asking visual director",
                "subject": "scene-with-a-long-name",
                "progress": "123/456",
            },
        )
    )
    long_lines = [line.plain for line in list(reporter.renderable().renderables)]

    assert len(short_lines) == len(long_lines) == 5
    assert short_lines[0].startswith("Preparing")
    assert long_lines[0].startswith("Preparing")
    assert short_lines[2].startswith("Now   ")
    assert long_lines[2].startswith("Now   ")
    assert short_lines[3].startswith("Work  visual:")
    assert long_lines[3].startswith("Work  visual:")
    assert short_lines[4].startswith("Last  ")
    assert long_lines[4].startswith("Last  ")


def test_v2_visual_subprogress_emits_structured_stage_message(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from obify.pipeline.stages.prepare.visual_stage import _visual_subprogress

    recorder = _ProgressRecorder()
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="episode-001",
        progress=recorder,
    )

    _visual_subprogress(context, "RUN", "scene-001", progress="1/2", detail="3 clip(s)")

    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == ""
    assert len(recorder.events) == 1
    event = recorder.events[0]
    assert event.event_type == "stage_message"
    assert event.stage == "visual"
    assert event.metadata == {
        "stage": "visual",
        "status": "run",
        "action": "asking visual director",
        "subject": "scene-001",
        "progress": "1/2",
        "detail": "3 clip(s)",
    }


def test_v2_stage_activity_helper_updates_progress_state(tmp_path: Path) -> None:
    from obify.pipeline.stage_activity import emit_file_written, emit_stage_activity

    recorder = _ProgressRecorder()
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="episode-001",
        progress=recorder,
    )
    report_path = context.cache.review_artifact("audio-mix")

    emit_stage_activity(
        context,
        stage="audio_mix",
        action="mixing audio",
        subject="3 input(s)",
        progress="1/1",
        detail="dist/final.audio.mp4",
        prefix="Audio Mix",
    )
    emit_file_written(context, stage="audio_mix", kind="log", path=report_path)

    store = ProgressStateStore()
    state = store.apply(recorder.events[0])
    state = store.apply(recorder.events[1])

    assert (
        recorder.events[0].message
        == "Audio Mix mixing audio: 3 input(s) (1/1) - dist/final.audio.mp4"
    )
    assert state.activity.stage == "audio_mix"
    assert state.activity.action == "mixing audio"
    assert state.activity.subject == "3 input(s)"
    assert state.activity.progress == "1/1"
    assert state.files.log_path == "cache/reviews/audio-mix.json"


def test_v2_progress_state_clears_activity_when_new_stage_starts() -> None:
    store = ProgressStateStore()
    run = ProgressRunContext(
        command="produce", episode_id="ep-001", project_root=".", stage_count=2
    )

    store.apply(
        progress_event(
            "stage_started",
            "Visual Director started",
            command="produce",
            stage="visual",
            run=run,
            stage_snapshot=ProgressStageSnapshot(
                name="visual",
                title="Visual Director",
                group="Preparation",
                status="running",
                index=1,
                total=2,
            ),
        )
    )
    store.apply(
        progress_event(
            "stage_message",
            "Visual Director asking visual director scene-001",
            stage="visual",
            metadata={
                "stage": "visual",
                "action": "asking visual director",
                "subject": "scene-001",
            },
        )
    )
    state = store.apply(
        progress_event(
            "stage_started",
            "Sound Director started",
            command="produce",
            stage="sound",
            run=run,
            stage_snapshot=ProgressStageSnapshot(
                name="sound",
                title="Sound Director",
                group="Preparation",
                status="running",
                index=2,
                total=2,
            ),
        )
    )

    assert state.current_stage == "sound"
    assert state.activity.stage is None


def test_v2_motion_domain_contracts_construct_provider_agnostic_plan() -> None:
    segment = MotionSegment(
        segment_id="clip-001-motion-001",
        clip_id="clip-001",
        provider="fal",
        output_path="cache/motion/clips/clip-001-motion-001.mp4",
        start_sec=0.0,
        duration_sec=5.0,
        status="rendered",
    )
    clip = MotionClip(
        clip_id="clip-001",
        source_asset_id="visual-001",
        provider="fal",
        output_path="cache/motion/clips/clip-001.motion.mp4",
        start_sec=0.0,
        end_sec=6.25,
        duration_sec=6.25,
        motion_intent="subtle anxious phone-checking moment",
        status="ready",
        segments=(segment,),
        params={
            "prompt": "Slow cinematic push-in on a tired person checking a phone.",
            "negative_prompt": "distorted hands, extra fingers, text, watermark",
            "model": "fal-ai/kling-video/v2.1/master/image-to-video",
        },
    )
    request = MotionProviderRequest(
        request_id="motion-request-001",
        clip_id=clip.clip_id,
        provider="fal",
        source_path="cache/assets/image/visual-001.png",
        output_path=segment.output_path,
        duration_sec=segment.duration_sec,
        params=clip.params,
    )
    result = MotionProviderResult(
        request_id=request.request_id,
        clip_id=clip.clip_id,
        provider="fal",
        output_path=segment.output_path,
        status="rendered",
        duration_sec=segment.duration_sec,
        report_path="cache/motion/provider/clip-001.fal.json",
    )
    quality = MotionQualityReport(status="passed", checked_clip_ids=(clip.clip_id,))
    plan = MotionPlan(
        provider="fal",
        clips=(clip,),
        requests=(request,),
        results=(result,),
        quality=quality,
        metadata={"source": "motion_director"},
    )

    assert plan.provider == "fal"
    assert plan.clips[0].params["model"].startswith("fal-ai/")
    assert plan.clips[0].segments[0].status == "rendered"
    assert plan.quality is not None
    assert plan.quality.status == "passed"


def test_v2_motion_plan_persists_and_rehydrates(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="episode-001")
    motion = MotionPlan(
        provider="fal",
        clips=(
            MotionClip(
                clip_id="clip-001",
                source_asset_id="visual-001",
                provider="fal",
                output_path="cache/motion/clips/clip-001.motion.mp4",
                start_sec=0.0,
                end_sec=4.2,
                duration_sec=4.2,
                motion_intent="slow investigative push-in",
                params={
                    "prompt": "Slow push-in on a phone screen.",
                    "negative_prompt": "text, watermark",
                },
            ),
        ),
        requests=(
            MotionProviderRequest(
                request_id="motion-request-001",
                clip_id="clip-001",
                provider="fal",
                source_path="cache/assets/image/visual-001.png",
                output_path="cache/motion/clips/clip-001.motion.mp4",
                duration_sec=4.2,
            ),
        ),
    )
    state = PipelineState(motion=motion)

    PipelineStatePersistence().persist(context, state, stage_name="motion")
    loaded = load_state_from_plans(context)

    assert loaded.motion is not None
    assert loaded.motion.provider == "fal"
    assert loaded.motion.clips[0].clip_id == "clip-001"
    assert loaded.motion.requests[0].provider == "fal"
    assert (context.project.plans_dir / "motion-plan.json").exists()


def test_v2_motion_provider_registry_resolves_capabilities() -> None:
    from obify.motion import available_motion_provider_ids, resolve_motion_provider_capabilities

    fal_capabilities = resolve_motion_provider_capabilities("fal")
    depthflow_capabilities = resolve_motion_provider_capabilities("depthflow")

    assert available_motion_provider_ids() == ("depthflow", "fal")
    assert fal_capabilities.provider_id == "fal"
    assert fal_capabilities.supports_prompts is True
    assert fal_capabilities.supports_negative_prompts is True
    assert fal_capabilities.runs_locally is False
    assert fal_capabilities.source_asset_kinds == ("image",)
    assert fal_capabilities.duration.split_longer_clips is True
    assert fal_capabilities.output_format == "mp4"
    assert "prompt" in fal_capabilities.guidance
    assert "negative_prompt" in fal_capabilities.guidance

    assert depthflow_capabilities.provider_id == "depthflow"
    assert depthflow_capabilities.supports_prompts is False
    assert depthflow_capabilities.supports_negative_prompts is False
    assert depthflow_capabilities.runs_locally is True
    assert depthflow_capabilities.source_asset_kinds == ("image",)
    assert depthflow_capabilities.duration.trim_to_requested_duration is True
    assert depthflow_capabilities.output_format == "mp4"
    assert "provider_params" in depthflow_capabilities.guidance


def test_v2_motion_provider_registry_rejects_unknown_provider() -> None:
    from obify.motion import MotionProviderRegistryError, resolve_motion_provider_capabilities

    with pytest.raises(
        MotionProviderRegistryError, match="motion.provider must be one of: depthflow, fal"
    ):
        resolve_motion_provider_capabilities("unknown")


def test_v2_motion_director_uses_provider_specific_structured_output_schema() -> None:
    from obify.motion.providers.depthflow.presets import DepthFlowPresetName, depthflow_preset_names

    inputs = AgentInput(
        role="motion_director", task="Direct motion.", context={"provider": "depthflow"}
    )
    output_model = output_model_for_input(inputs)
    output_schema = output_schema_for_input(inputs)

    assert output_model is not None
    assert output_model.__name__ == "DepthFlowMotionDirectorAgentOutput"
    assert output_schema is not None
    intent_props = output_schema["$defs"]["DepthFlowMotionDirectorIntentOutput"]["properties"]
    clip_props = output_schema["$defs"]["DepthFlowMotionDirectorClipOutput"]["properties"]
    assert set(intent_props) == {"clip_directions"}
    assert set(clip_props) == {"clip_id", "reason", "preset"}
    assert "provider" not in clip_props
    assert get_args(DepthFlowPresetName) == depthflow_preset_names()
    assert clip_props["preset"]["enum"] == list(depthflow_preset_names())


def test_v2_motion_director_structured_output_rejects_unknown_depthflow_preset() -> None:
    from pydantic import ValidationError

    output_model = output_model_for_input(
        AgentInput(role="motion_director", task="Direct motion.", context={"provider": "depthflow"})
    )
    assert output_model is not None

    with pytest.raises(ValidationError, match="Input should be"):
        output_model.model_validate(
            {
                "intent": {
                    "clip_directions": [
                        {
                            "clip_id": "clip-001",
                            "preset": "static_hold",
                            "reason": "Keep the evidence still.",
                        }
                    ],
                }
            }
        )


def test_v2_motion_director_structured_output_keeps_only_executable_fields() -> None:
    output_model = output_model_for_input(
        AgentInput(role="motion_director", task="Direct motion.", context={"provider": "depthflow"})
    )
    assert output_model is not None

    parsed = output_model.model_validate(
        {
            "intent": {
                "clip_directions": [
                    {
                        "clip_id": "clip-001",
                        "preset": "ambient_depth_drift",
                        "reason": "Keep it atmospheric.",
                    }
                ],
            }
        }
    )

    assert parsed.intent.clip_directions[0].preset == "ambient_depth_drift"
    assert "provider" not in parsed.intent.model_dump()


def test_v2_retired_creative_and_slim_sound_director_schemas() -> None:
    creative_model = output_model_for_role("creative_director")
    creative_schema = output_schema_for_role("creative_director")
    sound_model = output_model_for_role("sound_director")
    sound_schema = output_schema_for_role("sound_director")
    publisher_model = output_model_for_role("publisher")
    publisher_schema = output_schema_for_role("publisher")

    assert creative_model is None
    assert creative_schema is None

    assert sound_model is not None
    assert sound_model.__name__ == "SoundDirectorAgentOutput"
    assert sound_schema is not None
    sound_props = sound_schema["$defs"]["SoundDirectorIntentOutput"]["properties"]
    assert set(sound_props) == {"music_beds", "ambience_beds", "sfx_moments"}

    assert publisher_model is not None
    assert publisher_model.__name__ == "PublisherAgentOutput"
    assert publisher_schema is not None
    publisher_props = publisher_schema["$defs"]["PublisherIntentOutput"]["properties"]
    assert {"title", "description", "thumbnail_concepts", "alternate_titles"}.issubset(
        publisher_props
    )


def test_v2_publisher_prompt_defines_upload_packaging_boundary() -> None:
    prompt = (Path("src/obify/agents/prompts/publisher.md")).read_text(encoding="utf-8")

    assert "title, description, thumbnail concepts" in prompt
    assert "Do not generate image files" in prompt
    assert "Do not invent facts" in prompt
    assert "viewer-centered" in prompt
    assert "documentary explainer" in prompt
    assert "Packaging Psychology" in prompt
    assert "truth-bound click strategist" in prompt
    assert "Do not put Chapters, Sources, Links, hashtags, subscribe CTAs" in prompt


def test_v2_prompt_polish_pack_reinforces_concrete_non_generic_output() -> None:
    producer = Path("src/obify/agents/prompts/producer.md").read_text(encoding="utf-8")
    scene_writer = Path("src/obify/agents/prompts/scene_writer.md").read_text(encoding="utf-8")
    visual_director = Path("src/obify/agents/prompts/visual_director.md").read_text(
        encoding="utf-8"
    )
    publisher = Path("src/obify/agents/prompts/publisher.md").read_text(encoding="utf-8")

    assert "concrete object, number, document, location, or image" in producer
    assert "generic YouTube framing" in producer
    assert "Open on pressure, contradiction, evidence, or a concrete object" in scene_writer
    assert "let's dive in" in scene_writer
    assert "inspectable objects and evidence over vague mood" in visual_director
    assert "abstract mood boards" in visual_director
    assert "avoid format labels as the main hook" in publisher
    assert "one inspectable visual object or human reaction" in publisher
    assert "THE TRUTH" in publisher


def test_v2_visual_director_prompt_treats_character_references_as_identity_anchors() -> None:
    prompt = (Path("src/obify/agents/prompts/visual_director.md")).read_text(encoding="utf-8")

    assert "identity anchors only" in prompt
    assert (
        "Obify appends character-reference control rules separately under a dedicated heading"
        in prompt
    )
    assert "look_id" in prompt
    assert "moment_id" in prompt
    assert "state_tags" in prompt
    assert "held_props" in prompt
    assert "Do not rely on a separate look reference image" in prompt
    assert "cast appearance metadata" in prompt
    assert (
        "Never show, redraw, collage, panel, grid, or pin the reference image/sheet itself"
        in prompt
    )
    assert (
        "Panel or grid scenes may contain only requested scene content or abstract unreadable UI shapes"
        in prompt
    )


def test_v2_visual_director_prompt_contract_includes_prompt_hygiene_rules() -> None:
    prompt = (Path("src/obify/agents/prompts/visual_director.md")).read_text(encoding="utf-8")

    assert (
        "do not use photo, photographic, photorealistic, or photorealism as positive style language"
        in prompt
    )
    assert "Keep the repeated style anchor compact" in prompt
    assert "one hero subject, two to four supporting props" in prompt
    assert "stray lower-frame hands" in prompt
    assert "two-left-hands errors" in prompt
    assert "distinct natural poses" in prompt
    assert "Use readable text when it supports the scene" in prompt
    assert "specify whether text should be legible, abstract, or partially obscured" in prompt


def test_v2_motion_director_prompt_is_provider_neutral() -> None:
    prompt = (Path("src/obify/agents/prompts/motion_director.md")).read_text(encoding="utf-8")

    assert "For Fal" not in prompt
    assert "supplied production guidance" in prompt
    assert "clip purpose and narration drive the motion decision" in prompt
    assert "validated motion vocabulary" in prompt
    assert "context" not in prompt.lower()
    assert "provider_guidance" not in prompt
    assert "preset_options" not in prompt
    assert "`clip_id`" not in prompt
    assert "`provider`" not in prompt
    assert "`preset`" not in prompt
    assert "`reason`" not in prompt
    assert "prefer subject_focus_push" not in prompt.lower()
    assert "choose from the supplied preset list" not in prompt
    assert "`motion_intent`" not in prompt


def test_v2_motion_director_intent_validation_accepts_fal_clip_directions() -> None:
    from obify.motion import resolve_motion_provider_capabilities, validate_motion_director_intent

    intent = {
        "provider": "fal",
        "overall_direction": "Subtle investigative camera motion.",
        "clip_directions": [
            {
                "clip_id": "clip-001",
                "provider": "fal",
                "prompt": "Slow documentary push-in on a tired person holding a phone; keep face and hands stable.",
                "negative_prompt": "distorted hands, extra fingers, readable text, watermark",
                "options": {"model": "fal-ai/kling-video/v2.1/master/image-to-video"},
                "reason": "Close phone/face shot, so keep motion subtle and identity stable.",
            }
        ],
    }

    validated = validate_motion_director_intent(
        intent,
        capabilities=resolve_motion_provider_capabilities("fal"),
        expected_clip_ids=("clip-001",),
    )

    assert (
        validated["clip_directions"][0]["options"]["model"]
        == "fal-ai/kling-video/v2.1/master/image-to-video"
    )


def test_v2_motion_director_intent_validation_accepts_depthflow_preset() -> None:
    from obify.motion import resolve_motion_provider_capabilities, validate_motion_director_intent

    intent = {
        "provider": "depthflow",
        "overall_direction": "Local cinematic camera movement.",
        "clip_directions": [
            {
                "clip_id": "clip-001",
                "provider": "depthflow",
                "preset": "subject_focus_push",
                "reason": "Close phone/face shot, so use a validated subject-focused push-in.",
            }
        ],
    }

    validated = validate_motion_director_intent(
        intent,
        capabilities=resolve_motion_provider_capabilities("depthflow"),
        expected_clip_ids=("clip-001",),
    )

    assert validated["clip_directions"][0]["preset"] == "subject_focus_push"


def test_v2_motion_director_intent_validation_rejects_depthflow_text_video_fields() -> None:
    from pydantic import ValidationError

    output_model = output_model_for_input(
        AgentInput(role="motion_director", task="Direct motion.", context={"provider": "depthflow"})
    )
    assert output_model is not None
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        output_model.model_validate(
            {
                "intent": {
                    "clip_directions": [
                        {
                            "clip_id": "clip-001",
                            "preset": "subject_focus_push",
                            "reason": "Use restrained parallax.",
                            "negative_prompt": "watermark",
                        }
                    ]
                }
            }
        )


def test_v2_motion_director_intent_validation_rejects_depthflow_provider_params() -> None:
    from pydantic import ValidationError

    output_model = output_model_for_input(
        AgentInput(role="motion_director", task="Direct motion.", context={"provider": "depthflow"})
    )
    assert output_model is not None
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        output_model.model_validate(
            {
                "intent": {
                    "clip_directions": [
                        {
                            "clip_id": "clip-001",
                            "preset": "subject_focus_push",
                            "reason": "Use restrained parallax.",
                            "provider_params": {"camera": {"zoom_end": 4.0}},
                        }
                    ]
                }
            }
        )


def test_v2_motion_director_intent_validation_rejects_raw_depthflow_camera_values() -> None:
    from pydantic import ValidationError

    output_model = output_model_for_input(
        AgentInput(role="motion_director", task="Direct motion.", context={"provider": "depthflow"})
    )
    assert output_model is not None
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        output_model.model_validate(
            {
                "intent": {
                    "clip_directions": [
                        {
                            "clip_id": "clip-001",
                            "preset": "subject_focus_push",
                            "reason": "Use restrained parallax.",
                            "camera": {"offset_x": 0.2},
                        }
                    ]
                }
            }
        )


def test_v2_motion_director_intent_validation_rejects_unapproved_depthflow_preset() -> None:
    from obify.motion import (
        MotionDirectionValidationError,
        resolve_motion_provider_capabilities,
        validate_motion_director_intent,
    )

    intent = {
        "provider": "depthflow",
        "clip_directions": [
            {
                "clip_id": "clip-001",
                "provider": "depthflow",
                "preset": "micro_parallax_left",
                "reason": "Use parallax.",
            }
        ],
    }

    with pytest.raises(MotionDirectionValidationError, match="must be one of"):
        validate_motion_director_intent(
            intent, capabilities=resolve_motion_provider_capabilities("depthflow")
        )


def test_v2_motion_director_intent_validation_rejects_depthflow_preset_alias() -> None:
    from obify.motion import (
        MotionDirectionValidationError,
        resolve_motion_provider_capabilities,
        validate_motion_director_intent,
    )

    intent = {
        "provider": "depthflow",
        "clip_directions": [
            {
                "clip_id": "clip-001",
                "provider": "depthflow",
                "preset": "gentle_reveal",
                "reason": "A gentle reveal supports the narration.",
            }
        ],
    }

    with pytest.raises(MotionDirectionValidationError, match="must be one of"):
        validate_motion_director_intent(
            intent, capabilities=resolve_motion_provider_capabilities("depthflow")
        )


def test_v2_motion_director_intent_validation_rejects_depthflow_fake_camera_controls() -> None:
    from pydantic import ValidationError

    output_model = output_model_for_input(
        AgentInput(role="motion_director", task="Direct motion.", context={"provider": "depthflow"})
    )
    assert output_model is not None
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        output_model.model_validate(
            {
                "intent": {
                    "clip_directions": [
                        {
                            "clip_id": "clip-001",
                            "preset": "subject_focus_push",
                            "reason": "Use restrained parallax.",
                            "provider": "depthflow",
                        }
                    ]
                }
            }
        )


def test_v2_motion_director_intent_validation_uses_context_owned_provider() -> None:
    from obify.motion import resolve_motion_provider_capabilities, validate_motion_director_intent

    intent = {
        "clip_directions": [
            {
                "clip_id": "clip-001",
                "reason": "Use the selected text-to-video provider.",
                "prompt": "Restrained documentary push.",
            }
        ],
    }

    validated = validate_motion_director_intent(
        intent, capabilities=resolve_motion_provider_capabilities("fal")
    )
    assert validated["clip_directions"][0]["prompt"] == "Restrained documentary push."


def test_v2_motion_stage_creates_requests_from_resolved_image_assets(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="episode-001",
        settings={
            "motion": {
                "enabled": True,
                "provider": "fal",
                "fal": {
                    "model": "fal-ai/kling-video/v2.1/master/image-to-video",
                    "negative_prompt": "distorted hands, text, watermark",
                },
            }
        },
    )
    state = PipelineState(
        clips=ClipPlan(
            clips=(
                Clip(
                    clip_id="clip-001",
                    scene_id="scene-001",
                    start_sec=1.0,
                    end_sec=5.25,
                    narration="The phone lights up again.",
                    visual_brief="A tired person looking at a phone in a dark room.",
                    motion_style="slow investigative push-in",
                ),
            )
        ),
        assets=AssetPlan(
            assets=(
                AssetRef(
                    asset_id="visual-001",
                    kind="image",
                    path="cache/assets/image/visual-001.png",
                    beat_id="clip-001",
                    metadata={"clip_id": "clip-001"},
                ),
            )
        ),
    )

    result = MotionStage().run(context, state)

    assert result.motion is not None
    assert result.motion.provider == "fal"
    assert len(result.motion.clips) == 1
    assert result.motion.clips[0].duration_sec == 4.25
    assert result.motion.clips[0].source_asset_id == "visual-001"
    assert result.motion.clips[0].params["model"] == "fal-ai/kling-video/v2.1/master/image-to-video"
    assert result.motion.clips[0].params["negative_prompt"] == "distorted hands, text, watermark"
    assert result.motion.requests[0].source_path == "cache/assets/image/visual-001.png"
    assert result.motion.requests[0].duration_sec == 4.25


def test_v2_motion_stage_depthflow_deterministic_default_uses_visible_push(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="episode-001",
        settings={"motion": {"enabled": True, "provider": "depthflow"}},
    )
    image = context.project.root / "cache" / "assets" / "image" / "visual-001.png"
    image.parent.mkdir(parents=True)
    image.write_bytes(b"image")
    state = PipelineState(
        clips=ClipPlan(
            clips=(
                Clip(
                    clip_id="clip-001",
                    scene_id="scene-001",
                    start_sec=0.0,
                    end_sec=3.0,
                    narration="One more check.",
                    visual_brief="A person checking a phone.",
                ),
            )
        ),
        assets=AssetPlan(
            assets=(
                AssetRef(
                    asset_id="visual-001",
                    kind="image",
                    path="cache/assets/image/visual-001.png",
                    beat_id="clip-001",
                    metadata={"clip_id": "clip-001"},
                ),
            )
        ),
    )

    result = MotionStage().run(context, state)

    assert result.motion is not None
    assert result.motion.provider == "depthflow"
    assert result.motion.clips[0].params["preset"] == "subject_focus_push"
    assert result.motion.clips[0].params["depthflow_scene"] == "subject_focus_push"
    assert "camera" not in result.motion.clips[0].params
    assert "preset_safe_crop" not in result.motion.clips[0].params
    assert result.motion.requests[0].params["preset"] == "subject_focus_push"
    assert result.motion.clips[0].metadata["direction_source"] == "deterministic"


def test_v2_motion_stage_depthflow_uses_output_spec_dimensions(tmp_path: Path) -> None:
    output_spec = {"aspect": "landscape", "quality": "2k", "width": 1920, "height": 1080, "fps": 30}
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="episode-001",
        settings={"output_spec": output_spec, "motion": {"enabled": True, "provider": "depthflow"}},
    )
    state = PipelineState(
        clips=ClipPlan(
            clips=(
                Clip(
                    clip_id="clip-001",
                    scene_id="scene-001",
                    start_sec=0.0,
                    end_sec=3.0,
                    narration="One more check.",
                    visual_brief="A person checking a phone.",
                ),
            )
        ),
        assets=AssetPlan(
            assets=(
                AssetRef(
                    asset_id="visual-001",
                    kind="image",
                    path="cache/assets/image/visual-001.png",
                    beat_id="clip-001",
                    width=1536,
                    height=1024,
                    metadata={"clip_id": "clip-001"},
                ),
            )
        ),
    )

    result = MotionStage().run(context, state)

    assert result.motion is not None
    request = result.motion.requests[0]
    assert request.params["width"] == 1920
    assert request.params["height"] == 1080
    assert request.params["fps"] == 30
    assert request.params["output_size_source"] == "output_spec"
    assert request.params["output_aspect"] == "landscape"
    assert request.params["output_quality"] == "2k"
    assert request.metadata["output_spec"] == output_spec
    assert result.motion.clips[0].metadata["output_spec"] == output_spec
    assert result.motion.metadata["output_spec"] == output_spec


def test_v2_motion_stage_fal_carries_output_spec_dimensions(tmp_path: Path) -> None:
    output_spec = {"aspect": "portrait", "quality": "2k", "width": 1080, "height": 1920, "fps": 30}
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="episode-001",
        settings={
            "output_spec": output_spec,
            "motion": {
                "enabled": True,
                "provider": "fal",
                "fal": {"model": "fal-ai/kling-video/v2.1/master/image-to-video"},
            },
        },
    )
    state = PipelineState(
        clips=ClipPlan(
            clips=(
                Clip(
                    clip_id="clip-001",
                    scene_id="scene-001",
                    start_sec=0.0,
                    end_sec=4.0,
                    narration="One more check.",
                    visual_brief="A person checking a phone.",
                ),
            )
        ),
        assets=AssetPlan(
            assets=(
                AssetRef(
                    asset_id="visual-001",
                    kind="image",
                    path="cache/assets/image/visual-001.png",
                    beat_id="clip-001",
                    width=1536,
                    height=1024,
                    metadata={"clip_id": "clip-001"},
                ),
            )
        ),
    )

    result = MotionStage().run(context, state)

    assert result.motion is not None
    request = result.motion.requests[0]
    assert request.params["width"] == 1080
    assert request.params["height"] == 1920
    assert request.params["fps"] == 30
    assert request.params["output_size_source"] == "output_spec"
    assert request.params["output_aspect"] == "portrait"
    assert request.params["output_quality"] == "2k"
    assert request.metadata["output_spec"] == output_spec


def test_v2_motion_stage_uses_motion_director_agent_directions(tmp_path: Path) -> None:
    class _FakeMotionDirectorAgent:
        name = "fake_motion_director"
        role = "motion_director"

        def run(self, inputs: AgentInput) -> AgentResult:
            assert inputs.context["provider"] == "fal"
            assert inputs.context["provider_guidance"]["prompt"]
            assert inputs.context["clips"][0]["clip_id"] == "clip-001"
            assert len(inputs.media) == 1
            assert inputs.media[0].kind == "image"
            assert inputs.media[0].label == "clip-001"
            assert Path(inputs.media[0].path) == expected_image_path
            assert inputs.media[0].mime_type == "image/png"
            assert inputs.media[0].metadata["asset_id"] == "visual-001"
            assert inputs.media[0].metadata["clip_id"] == "clip-001"
            return AgentResult(
                intent={
                    "provider": "fal",
                    "clip_directions": [
                        {
                            "clip_id": "clip-001",
                            "provider": "fal",
                            "prompt": "A restrained push-in that makes the phone feel heavier in the hand.",
                            "negative_prompt": "distorted hands, watermark",
                            "options": {"seed": 12},
                            "reason": "Close phone/face shot, so use a slow push-in without changing identity.",
                        }
                    ],
                }
            )

    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="episode-001",
        settings={"motion": {"enabled": True, "provider": "fal", "fal": {"model": "fal-model"}}},
    )
    expected_image_path = context.project.root / "cache" / "assets" / "image" / "visual-001.png"
    expected_image_path.parent.mkdir(parents=True)
    expected_image_path.write_bytes(b"image")
    state = PipelineState(
        clips=ClipPlan(
            clips=(
                Clip(
                    clip_id="clip-001",
                    scene_id="scene-001",
                    start_sec=0.0,
                    end_sec=3.0,
                    narration="One more check.",
                    visual_brief="A person checking a phone.",
                ),
            )
        ),
        assets=AssetPlan(
            assets=(
                AssetRef(
                    asset_id="visual-001",
                    kind="image",
                    path="cache/assets/image/visual-001.png",
                    beat_id="clip-001",
                    metadata={"clip_id": "clip-001"},
                ),
            )
        ),
    )
    registry = AgentRegistry(agents={}).with_agent(_FakeMotionDirectorAgent())

    result = MotionStage(agents=registry).run(context, state)

    assert result.motion is not None
    assert (
        result.motion.clips[0].motion_intent
        == "Close phone/face shot, so use a slow push-in without changing identity."
    )
    assert (
        result.motion.clips[0].params["prompt"]
        == "A restrained push-in that makes the phone feel heavier in the hand."
    )
    assert result.motion.clips[0].params["seed"] == 12
    assert "camera_behavior" not in result.motion.clips[0].params
    assert "stage" not in result.motion.clips[0].metadata
    assert (
        result.motion.clips[0].metadata["reason"]
        == "Close phone/face shot, so use a slow push-in without changing identity."
    )
    assert result.motion.clips[0].metadata["direction_source"] == "motion_director"


def test_v2_motion_stage_uses_depthflow_motion_director_camera_params(tmp_path: Path) -> None:
    class _FakeMotionDirectorAgent:
        name = "fake_motion_director"
        role = "motion_director"

        def run(self, inputs: AgentInput) -> AgentResult:
            assert inputs.context["provider"] == "depthflow"
            assert inputs.context["provider_capabilities"]["runs_locally"] is True
            assert "prompt" not in inputs.context["provider_guidance"]
            assert "camera_limits" not in inputs.context["provider_guidance"]
            assert "provider_params" not in inputs.context["provider_guidance"]
            assert "camera_behavior" not in inputs.context["provider_guidance"]
            assert (
                inputs.context["provider_guidance"]["preset_selection"]["mode"]
                == "validated_depthflow_presets"
            )
            preset_options = inputs.context["provider_guidance"]["preset_options"]
            expected_names = [
                "subject_focus_push",
                "horizontal_parallax",
                "vertical_parallax",
                "slow_reveal_push",
                "ambient_depth_drift",
                "diagonal_parallax",
                "pressure_drift_push",
                "breathing_depth_sway",
                "orbital_parallax",
            ]
            assert inputs.context["provider_guidance"]["allowed_preset_names"] == tuple(
                expected_names
            )
            assert [item["name"] for item in preset_options] == expected_names
            assert all("camera" not in item for item in preset_options)
            assert all("approved" not in item for item in preset_options)
            assert inputs.context["clips"][0]["clip_id"] == "clip-001"
            assert len(inputs.media) == 1
            assert inputs.media[0].kind == "image"
            assert inputs.media[0].label == "clip-001"
            assert Path(inputs.media[0].path) == expected_image_path
            assert inputs.media[0].metadata["asset_id"] == "visual-001"
            return AgentResult(
                intent={
                    "provider": "depthflow",
                    "clip_directions": [
                        {
                            "clip_id": "clip-001",
                            "provider": "depthflow",
                            "preset": "subject_focus_push",
                            "reason": "Close phone/face shot, so use validated subject-focused push-in.",
                        }
                    ],
                }
            )

    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="episode-001",
        settings={
            "motion": {
                "enabled": True,
                "provider": "depthflow",
                "depthflow": {
                    "estimator": "depth_anything_v2",
                    "fps": 30,
                    "width": 1920,
                    "height": 1080,
                    "ssaa": 1.5,
                    "camera": {
                        "zoom_start": 1.0,
                        "zoom_end": 1.02,
                        "offset_x": 0.0,
                        "offset_y": 0.0,
                        "steady": 0.95,
                    },
                },
            }
        },
    )
    expected_image_path = context.project.root / "cache" / "assets" / "image" / "visual-001.png"
    expected_image_path.parent.mkdir(parents=True)
    expected_image_path.write_bytes(b"image")
    state = PipelineState(
        clips=ClipPlan(
            clips=(
                Clip(
                    clip_id="clip-001",
                    scene_id="scene-001",
                    start_sec=0.0,
                    end_sec=3.0,
                    narration="One more check.",
                    visual_brief="A person checking a phone.",
                ),
            )
        ),
        assets=AssetPlan(
            assets=(
                AssetRef(
                    asset_id="visual-001",
                    kind="image",
                    path="cache/assets/image/visual-001.png",
                    beat_id="clip-001",
                    width=1536,
                    height=1024,
                    metadata={"clip_id": "clip-001"},
                ),
            )
        ),
    )
    registry = AgentRegistry(agents={}).with_agent(_FakeMotionDirectorAgent())

    result = MotionStage(agents=registry).run(context, state)

    assert result.motion is not None
    assert result.motion.provider == "depthflow"
    assert (
        result.motion.clips[0].motion_intent
        == "Close phone/face shot, so use validated subject-focused push-in."
    )
    assert result.motion.clips[0].params["estimator"] == "depth_anything_v2"
    assert result.motion.clips[0].params["preset"] == "subject_focus_push"
    assert result.motion.clips[0].params["depthflow_scene"] == "subject_focus_push"
    assert "camera" not in result.motion.clips[0].params
    assert result.motion.clips[0].params["quality"] == 0.65
    assert result.motion.clips[0].params["preset_render"] == {
        "ssaa": 1.5,
        "quality": 0.65,
        "encoder_preset": "slow",
    }
    assert "camera" not in result.motion.requests[0].params
    assert result.motion.requests[0].params["preset"] == "subject_focus_push"
    assert result.motion.requests[0].params["estimator"] == "depth_anything_v2"
    assert result.motion.requests[0].params["width"] == 1536
    assert result.motion.requests[0].params["height"] == 1024
    assert result.motion.requests[0].params["ssaa"] == 1.5
    assert "safe_crop" not in result.motion.requests[0].params
    assert "preset_requires_overscan" not in result.motion.requests[0].params
    assert "preset_safe_crop" not in result.motion.requests[0].params
    assert "preset_risk" not in result.motion.requests[0].params
    assert "camera_behavior" not in result.motion.clips[0].params
    assert "camera_behavior" not in result.motion.requests[0].params
    assert "stage" not in result.motion.clips[0].metadata
    assert (
        result.motion.clips[0].metadata["reason"]
        == "Close phone/face shot, so use validated subject-focused push-in."
    )
    assert result.motion.clips[0].metadata["preset"] == "subject_focus_push"
    assert "preset_requires_overscan" not in result.motion.clips[0].metadata
    assert "preset_safe_crop" not in result.motion.clips[0].metadata
    assert "preset_risk" not in result.motion.clips[0].metadata
    assert "prompt" not in result.motion.clips[0].params
    assert "negative_prompt" not in result.motion.clips[0].params
    assert result.motion.clips[0].metadata["direction_source"] == "motion_director"


def test_v2_motion_stage_batches_multimodal_motion_director_inputs(tmp_path: Path) -> None:
    class _BatchingMotionDirectorAgent:
        name = "batching_motion_director"
        role = "motion_director"

        def __init__(self) -> None:
            self.calls: list[tuple[tuple[str, ...], tuple[str | None, ...], dict]] = []
            self.active_calls = 0
            self.max_active_calls = 0
            self.lock = Lock()

        def run(self, inputs: AgentInput) -> AgentResult:
            clip_ids = tuple(str(clip["clip_id"]) for clip in inputs.context["clips"])
            with self.lock:
                self.active_calls += 1
                self.max_active_calls = max(self.max_active_calls, self.active_calls)
            try:
                time.sleep(0.05)
                self.calls.append(
                    (
                        clip_ids,
                        tuple(media.label for media in inputs.media),
                        inputs.context["batch"],
                    )
                )
                return AgentResult(
                    intent={
                        "provider": "depthflow",
                        "clip_directions": [
                            {
                                "clip_id": clip_id,
                                "provider": "depthflow",
                                "reason": "Image supports gentle parallax.",
                                "preset": "subject_focus_push",
                            }
                            for clip_id in clip_ids
                        ],
                    }
                )
            finally:
                with self.lock:
                    self.active_calls -= 1

    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="episode-001",
        settings={
            "agents": {"motion_director": {"max_parallel_batches": 2}},
            "motion": {
                "enabled": True,
                "provider": "depthflow",
                "director": {"max_batch_clips": 2},
            },
        },
    )
    clips = []
    assets = []
    for index in range(5):
        clip_id = f"clip-{index + 1:03d}"
        asset_path = f"cache/assets/image/visual-{index + 1:03d}.png"
        resolved_path = context.project.root / asset_path
        resolved_path.parent.mkdir(parents=True, exist_ok=True)
        resolved_path.write_bytes(b"image")
        clips.append(
            Clip(
                clip_id=clip_id,
                scene_id="scene-001",
                start_sec=float(index),
                end_sec=float(index + 1),
                narration=f"Narration {index + 1}",
                visual_brief=f"Visual {index + 1}",
            )
        )
        assets.append(
            AssetRef(
                asset_id=f"visual-{index + 1:03d}",
                kind="image",
                path=asset_path,
                beat_id=clip_id,
                metadata={"clip_id": clip_id},
            )
        )
    agent = _BatchingMotionDirectorAgent()
    registry = AgentRegistry(agents={}).with_agent(agent)
    state = PipelineState(
        clips=ClipPlan(clips=tuple(clips)), assets=AssetPlan(assets=tuple(assets))
    )

    result = MotionStage(agents=registry).run(context, state)

    calls = sorted(agent.calls, key=lambda call: call[2]["index"])
    assert agent.max_active_calls == 2
    assert [call[0] for call in calls] == [
        ("clip-001", "clip-002"),
        ("clip-003", "clip-004"),
        ("clip-005",),
    ]
    assert [call[1] for call in calls] == [
        ("clip-001", "clip-002"),
        ("clip-003", "clip-004"),
        ("clip-005",),
    ]
    assert [call[2] for call in calls] == [
        {"index": 1, "total": 3},
        {"index": 2, "total": 3},
        {"index": 3, "total": 3},
    ]
    assert result.motion is not None
    assert len(result.motion.clips) == 5
    assert all(
        clip.metadata["direction_source"] == "motion_director" for clip in result.motion.clips
    )
    assert (context.project.plans_dir / "motion-director-clips" / "clip-001.json").exists()

    agent.calls.clear()
    cached_result = MotionStage(agents=registry).run(context, state)

    assert agent.calls == []
    assert cached_result.motion is not None
    assert len(cached_result.motion.clips) == 5
    assert all(
        clip.metadata["direction_source"] == "motion_director"
        for clip in cached_result.motion.clips
    )


def test_v2_motion_stage_reuses_stale_depthflow_direction_cache(tmp_path: Path) -> None:
    class _MotionDirectorAgent:
        name = "motion_director"
        role = "motion_director"

        def __init__(self) -> None:
            self.calls = 0

        def run(self, inputs: AgentInput) -> AgentResult:
            self.calls += 1
            return AgentResult(
                intent={
                    "provider": "depthflow",
                    "clip_directions": [
                        {
                            "clip_id": "clip-001",
                            "provider": "depthflow",
                            "reason": "A gentle push keeps the source image stable.",
                            "preset": "subject_focus_push",
                        }
                    ],
                }
            )

    class _ExplodingMotionDirectorAgent(_MotionDirectorAgent):
        def run(self, inputs: AgentInput) -> AgentResult:
            raise AssertionError("stale DepthFlow direction cache should be reused")

    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="episode-001",
        settings={"motion": {"enabled": True, "provider": "depthflow"}},
    )
    asset_path = "cache/assets/image/visual-001.png"
    resolved_path = context.project.root / asset_path
    resolved_path.parent.mkdir(parents=True, exist_ok=True)
    resolved_path.write_bytes(b"image")
    state = PipelineState(
        clips=ClipPlan(
            clips=(
                Clip(
                    clip_id="clip-001",
                    scene_id="scene-001",
                    start_sec=0.0,
                    end_sec=3.0,
                    narration="One more check.",
                    visual_brief="A person checking a phone.",
                ),
            )
        ),
        assets=AssetPlan(
            assets=(
                AssetRef(
                    asset_id="visual-001",
                    kind="image",
                    path=asset_path,
                    beat_id="clip-001",
                    metadata={"clip_id": "clip-001"},
                ),
            )
        ),
    )
    agent = _MotionDirectorAgent()
    MotionStage(agents=AgentRegistry(agents={}).with_agent(agent)).run(context, state)

    resolved_path.write_bytes(b"changed-image")
    stale_result = MotionStage(
        agents=AgentRegistry(agents={}).with_agent(_ExplodingMotionDirectorAgent())
    ).run(context, state)

    assert agent.calls == 1
    assert stale_result.motion is not None
    assert stale_result.motion.clips[0].params["preset"] == "subject_focus_push"
    assert (
        stale_result.motion.clips[0].metadata["direction_source"] == "motion_director_stale_cache"
    )


def test_v2_motion_stage_skips_video_assets(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="episode-001",
        settings={"motion": {"enabled": True, "provider": "fal"}},
    )
    state = PipelineState(
        clips=ClipPlan(
            clips=(
                Clip(
                    clip_id="clip-001",
                    scene_id="scene-001",
                    start_sec=0.0,
                    end_sec=3.0,
                    kind="video",
                    visual_brief="Existing b-roll.",
                ),
            )
        ),
        assets=AssetPlan(
            assets=(
                AssetRef(
                    asset_id="visual-001",
                    kind="video",
                    path="cache/assets/video/visual-001.mp4",
                    beat_id="clip-001",
                    metadata={"clip_id": "clip-001"},
                ),
            )
        ),
    )

    result = MotionStage().run(context, state)

    assert result.motion is not None
    assert result.motion.requests == ()
    assert result.motion.metadata["skipped_clip_count"] == 1
    assert result.motion.metadata["skipped_clips"][0]["reason"] == "video_asset"


def test_v2_standard_pipeline_runs_motion_after_visual_repair() -> None:
    names = tuple(stage.name for stage in build_production_stages(ProductionPipelineOptions()))

    assert "motion" in names
    assert "character_reference_quality" not in names
    assert names.index("character_reference") < names.index("continuity")
    assert (
        names.index("assets")
        < names.index("visual_quality")
        < names.index("visual_repair")
        < names.index("motion")
    )
    assert names.index("motion") < names.index("depth_maps") < names.index("motion_render")
    assert (
        names.index("assembly")
        < names.index("audio_mix")
        < names.index("subtitles")
        < names.index("review")
    )
    assert names[-1] == "review"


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


def test_v2_load_state_from_plans_rehydrates_render_artifacts_after_execution(
    tmp_path: Path,
) -> None:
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
    context.ensure_structure()
    context.manifests.write_json(
        context.cache.plan_artifact("episode-plan"), {"title": "Missing id"}
    )

    with pytest.raises(PipelineRehydrationError, match="missing required field 'episode_id'"):
        load_state_from_plans(context)


def test_v2_read_json_accepts_utf8_bom(tmp_path: Path) -> None:
    from obify.pipeline.persistence import _read_json

    path = tmp_path / "plan.json"
    path.write_text('{"kind":"test"}', encoding="utf-8-sig")

    assert _read_json(path) == {"kind": "test"}


def test_v2_manifest_store_read_json_accepts_utf8_bom(tmp_path: Path) -> None:
    path = tmp_path / "manifest.json"
    path.write_text('{"kind":"test"}', encoding="utf-8-sig")

    assert ManifestStore().read_json(path) == {"kind": "test"}


def test_v2_load_state_from_plans_migrates_legacy_clip_reference_fields(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    context.ensure_structure()
    context.manifests.write_json(
        context.cache.plan_artifact("clip-plan"),
        {
            "clips": [
                {
                    "clip_id": "clip-001",
                    "scene_id": "scene-001",
                    "start_sec": 0.0,
                    "end_sec": 4.0,
                    "metadata": {"existing": True},
                    "character_reference_mode": "identity_only",
                    "character_reference_rule": "Character reference rule: identity continuity only.",
                }
            ]
        },
    )
    context.manifests.write_json(
        context.cache.plan_artifact("continuity-plan"),
        {
            "characters": [
                {
                    "character_id": "elijah",
                    "character_reference_mode": "identity_only",
                    "character_reference_rule": "Character reference rule: identity continuity only.",
                }
            ],
            "bindings": [
                {
                    "request_id": "visual-001",
                    "character_ids": ["elijah"],
                    "lock": "high",
                    "character_reference_mode": "identity_only",
                    "character_reference_rule": "Character reference rule: identity continuity only.",
                }
            ],
        },
    )

    state = load_state_from_plans(context)

    assert state.clips is not None
    clip = state.clips.clips[0]
    assert clip.metadata["existing"] is True
    assert clip.metadata["character_reference_mode"] == "identity_only"
    assert (
        clip.metadata["character_reference_rule"]
        == "Character reference rule: identity continuity only."
    )
    assert state.continuity is not None
    assert state.continuity.characters[0].character_id == "elijah"
    assert state.continuity.bindings[0].request_id == "visual-001"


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


def test_v2_stage_cache_reuses_existing_outputs_when_inputs_change(tmp_path: Path) -> None:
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

    result = PipelineOrchestrator(
        [ProductionBriefStage(agents=AgentRegistry(agents={"producer": producer}))]
    ).run(second_context)

    assert producer.calls == 0
    assert result.production_brief is not None
    assert result.production_brief.title == "Agent Brief"
    assert result.artifacts["production_brief_stage_cache"]["status"] == "reused"
    assert result.artifacts["production_brief_stage_cache"]["fingerprint_match"] is False


def test_v2_planning_bundle_cache_reuses_split_planning_outputs(tmp_path: Path) -> None:
    project_root = tmp_path / "episode-001"
    first_context = PipelineContext(
        project_root=project_root,
        episode_id="ep-001",
        settings={"title": "The Dry Brook", "prompt": "Elijah waits beside a dry brook."},
    )
    split_agents = (
        AgentRegistry(agents={})
        .with_agent(_FakeProducerAgent())
        .with_agent(_FakeRetentionDirectorAgent())
        .with_agent(_FakeStoryEditorAgent())
    )
    PipelineOrchestrator(
        [
            ProductionBriefStage(agents=split_agents),
            RetentionStage(agents=split_agents),
            EditorialStage(agents=split_agents),
        ]
    ).run(first_context)

    class _ExplodingPlanDirector:
        name = "exploding_plan_director"
        role = "plan_director"

        def run(self, inputs: AgentInput) -> AgentResult:
            raise AssertionError("planning bundle should reuse split planning cache")

    second_context = PipelineContext(
        project_root=project_root,
        episode_id="ep-001",
        settings={
            "title": "Changed Brief",
            "prompt": "A different story seed.",
            "agents": {"prompt_overrides": {"plan_director": "Changed direction."}},
        },
    )

    result = PipelineOrchestrator(
        [
            PlanningBundleStage(
                agents=AgentRegistry(agents={"plan_director": _ExplodingPlanDirector()})
            )
        ]
    ).run(second_context)

    assert result.production_brief is not None
    assert result.retention is not None
    assert result.editorial is not None
    assert result.artifacts["planning_bundle_stage_cache"]["status"] == "reused"
    assert result.artifacts["planning_bundle_stage_cache"]["attrs"] == (
        "episode",
        "production_brief",
        "retention",
        "editorial",
    )


def test_v2_stage_cache_reuses_outputs_when_prompt_override_changes(tmp_path: Path) -> None:
    project_root = tmp_path / "episode-001"
    first_context = PipelineContext(
        project_root=project_root,
        episode_id="ep-001",
        settings={
            "title": "The Dry Brook",
            "prompt": "Elijah waits beside a dry brook.",
            "agents": {"prompt_overrides": {"producer": "Use quiet tension."}},
        },
    )
    PipelineOrchestrator(
        [ProductionBriefStage(agents=AgentRegistry(agents={"producer": _FakeProducerAgent()}))]
    ).run(first_context)

    class _CountingProducerAgent(_FakeProducerAgent):
        def __init__(self) -> None:
            self.calls = 0

        def run(self, inputs: AgentInput) -> AgentResult:
            self.calls += 1
            return super().run(inputs)

    producer = _CountingProducerAgent()
    second_context = PipelineContext(
        project_root=project_root,
        episode_id="ep-001",
        settings={
            "title": "The Dry Brook",
            "prompt": "Elijah waits beside a dry brook.",
            "agents": {"prompt_overrides": {"producer": "Use dry humor."}},
        },
    )

    result = PipelineOrchestrator(
        [ProductionBriefStage(agents=AgentRegistry(agents={"producer": producer}))]
    ).run(second_context)

    assert producer.calls == 0
    assert result.production_brief is not None
    assert result.production_brief.title == "Agent Brief"
    assert result.artifacts["production_brief_stage_cache"]["status"] == "reused"
    assert result.artifacts["production_brief_stage_cache"]["fingerprint_match"] is False


def test_v2_character_planning_reuses_physical_plan_without_rerunning_agent(
    tmp_path: Path,
) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    state = PipelineState(
        assets=AssetPlan(
            requests=(
                AssetRequest(
                    request_id="visual-001",
                    kind="image",
                    prompt="A recurring viewer at a desk.",
                    metadata={
                        "stage": "visual",
                        "clip_id": "clip-001",
                        "character_ids": ("viewer",),
                    },
                ),
            )
        )
    )
    PipelineOrchestrator([CharacterPlanningStage()]).run(context, state)
    context.cache.plan_artifact("pipeline-artifacts").unlink()

    class _CharacterDirectorThatMustNotRun:
        name = "character-director-that-must-not-run"
        role = "character_director"
        calls = 0

        def run(self, inputs: AgentInput) -> AgentResult:
            self.calls += 1
            raise AssertionError("character director reran despite a physical character plan")

    agent = _CharacterDirectorThatMustNotRun()
    reused = PipelineOrchestrator(
        [CharacterPlanningStage(agents=AgentRegistry(agents={"character_director": agent}))]
    ).run(context, state)

    assert agent.calls == 0
    assert reused.character_plan is not None
    assert reused.artifacts["character_planning_stage_cache"]["status"] == "reused"
    assert reused.artifacts["character_planning_stage_cache"]["fingerprint"] is None
    assert reused.assets.requests[0].metadata["character_ids"] == ("viewer",)  # type: ignore[union-attr]


def test_v2_sequence_direction_reuses_physical_plan_without_rerunning_agent(
    tmp_path: Path,
) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    state = PipelineState(
        assets=AssetPlan(
            requests=(
                AssetRequest(
                    request_id=f"visual-{index}",
                    kind="image",
                    scene_id="scene-001",
                    prompt=f"Continuous visual beat {index}.",
                    metadata={"stage": "visual", "clip_id": f"clip-{index}"},
                )
                for index in (1, 2)
            )
        )
    )
    PipelineOrchestrator([SequencePlanningStage()]).run(context, state)
    context.cache.plan_artifact("pipeline-artifacts").unlink()

    class _SequenceDirectorThatMustNotRun:
        name = "sequence-director-that-must-not-run"
        role = "sequence_director"
        calls = 0

        def run(self, inputs: AgentInput) -> AgentResult:
            self.calls += 1
            raise AssertionError("sequence director reran despite a physical sequence plan")

    agent = _SequenceDirectorThatMustNotRun()
    reused = PipelineOrchestrator(
        [SequencePlanningStage(agents=AgentRegistry(agents={"sequence_director": agent}))]
    ).run(context, state)

    assert agent.calls == 0
    assert reused.sequence_plan is not None
    assert reused.artifacts["sequence_direction_stage_cache"]["status"] == "reused"
    assert reused.artifacts["sequence_direction_stage_cache"]["fingerprint"] is None


def test_v2_stage_cache_fingerprint_is_stable_for_same_inputs(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={"title": "The Dry Brook", "prompt": "Elijah waits beside a dry brook."},
    )
    state = PipelineState(
        production_brief=ProductionBrief(title="The Dry Brook", premise="Elijah waits.")
    )

    assert stage_cache_fingerprint(context, state, "editorial") == stage_cache_fingerprint(
        context, state, "editorial"
    )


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


def test_v2_resume_dry_run_reports_subtitles_after_audio_mix() -> None:
    state = PipelineState(
        assembly=AssemblyPlan(
            segment_paths=("cache/renders/scene.mp4",),
            output_path="dist/final.audio.mp4",
            metadata={"audio_mix_status": "mixed"},
        ),
    )

    dry_run = plan_resume_dry_run(state, stage_order=("audio_mix", "subtitles", "review"))

    assert dry_run.next_stage == "subtitles"
    assert dry_run.remaining_stages[0] == "subtitles"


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

    context.ensure_structure()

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
                "sources": [
                    {
                        "source_id": "src-001",
                        "title": "Archive Record",
                        "url": "https://example.test",
                    }
                ],
                "claims": [
                    {
                        "claim_id": "claim-001",
                        "text": "The event began at dawn.",
                        "source_ids": ["src-001"],
                    }
                ],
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
    creative = result.production_brief.metadata["creative_brief"]
    assert creative["viewer_promise"] == "The viewer sees why the opening mystery matters to them."
    assert creative["visual_click_object"] == "a highlighted source document beside a worried face"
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

    result = PipelineOrchestrator(
        [ProductionBriefStage(agents=AgentRegistry(agents={"producer": agent}))]
    ).run(context, state)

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
    client = FakeModelClient(
        {
            "intent": {"title": "Model Brief", "premise": "A model-shaped premise."},
            "notes": ["Keep it source grounded."],
            "messages": [{"level": "info", "message": "Brief ready.", "code": "brief.ready"}],
            "confidence": 0.74,
            "metadata": {"request_id": "req-001"},
        }
    )
    agent = ModelRoleAgent(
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
    assert client.calls[0]["output_schema"]["properties"]["intent"]["$ref"].endswith(
        "ProducerIntentOutput"
    )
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
    )
    client = FakeModelClient(response=output)
    agent = ModelRoleAgent(
        role="producer",
        model="gpt-test",
        client=client,
        provider="test_agent_sdk",
    )

    result = agent.run(AgentInput(role="producer", task="Create a brief."))

    assert result.intent["title"] == "Typed Brief"
    assert result.intent["story_arc"] == ["hook", "evidence"]
    assert result.confidence is None
    assert result.metadata["provider"] == "test_agent_sdk"


def test_v2_provider_backed_creative_agent_passes_media_manifest_to_provider() -> None:
    client = FakeModelClient(
        {
            "intent": {
                "provider": "depthflow",
                "clip_directions": [
                    {
                        "clip_id": "clip-001",
                        "provider": "depthflow",
                        "motion_intent": "subtle push-in based on the final still",
                    }
                ],
            },
        }
    )
    agent = ModelRoleAgent(
        role="motion_director",
        model="gpt-test",
        client=client,
        provider="test_agent_sdk",
    )
    media = (
        AgentMedia(
            kind="image",
            path="cache/assets/image/visual-001.png",
            label="clip-001",
            mime_type="image/png",
            metadata={"asset_id": "visual-001"},
        ),
    )

    result = agent.run(
        AgentInput(
            role="motion_director",
            task="Create provider-aware motion direction.",
            context={"provider": "depthflow"},
            media=media,
        )
    )

    prompt_payload = json.loads(client.calls[0]["prompt"])
    assert result.intent["provider"] == "depthflow"
    assert client.calls[0]["media"] == media
    assert prompt_payload["media"][0]["kind"] == "image"
    assert prompt_payload["media"][0]["label"] == "clip-001"
    assert prompt_payload["media"][0]["path"] == "cache/assets/image/visual-001.png"
    assert prompt_payload["media"][0]["metadata"]["asset_id"] == "visual-001"


def test_v2_openai_responses_input_keeps_text_only_prompt() -> None:
    from obify.agents.providers.openai import _response_input

    assert _response_input("plain prompt", media=()) == "plain prompt"


def test_v2_openai_responses_input_encodes_image_media(tmp_path: Path) -> None:
    from obify.agents.providers.openai import _response_input

    image_path = tmp_path / "visual-001.png"
    image_path.write_bytes(b"image-bytes")

    payload = _response_input(
        "motion prompt",
        media=(
            AgentMedia(
                kind="image",
                path=image_path.as_posix(),
                label="clip-001",
                mime_type="image/png",
            ),
        ),
    )

    assert isinstance(payload, list)
    content = payload[0]["content"]
    assert content[0] == {"type": "input_text", "text": "motion prompt"}
    assert content[1] == {"type": "input_text", "text": "Attached image: clip-001"}
    assert content[2]["type"] == "input_image"
    assert content[2]["image_url"] == "data:image/png;base64,aW1hZ2UtYnl0ZXM="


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
                "claims": [
                    {
                        "claim_id": "claim-001",
                        "text": "The brook dried up.",
                        "source_ids": ["src-001"],
                    }
                ],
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
    raw_research = context.manifests.read_json(
        context.project.cache_path("research", "raw-research.json")
    )
    assert raw_research["raw"]["topic"] == "The Dry Brook"
    evidence_packets = context.manifests.read_json(
        context.cache.plan_artifact("research-evidence-packets")
    )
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


def test_v2_research_stage_does_not_call_configured_provider_when_initial_need_is_none(
    tmp_path: Path,
) -> None:
    class _ExplodingResearchProvider:
        name = "exploding_research"

        def research(self, context: PipelineContext, state: PipelineState) -> ResearchDossier:
            raise AssertionError(
                "early research provider should not run without an initial research requirement"
            )

    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={"title": "Original Fiction Story", "research_need": "none"},
    )

    result = ResearchStage(provider=_ExplodingResearchProvider()).run(context, PipelineState())

    assert result.research is None


def test_v2_brief_research_stage_collects_and_normalizes_after_producer_decision(
    tmp_path: Path,
) -> None:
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
    agents = AgentRegistry(
        agents={"producer": _FakeProducerAgent(), "story_editor": _FakeStoryEditorAgent()}
    )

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
    context = PipelineContext(
        project_root=tmp_path / "episode-001", episode_id="ep-001", settings={}
    )
    state = PipelineState(
        production_brief=ProductionBrief(
            title="The Vanishing Village",
            premise="A source-grounded mystery documentary.",
            research_need="standard",
        ),
        research=ResearchDossier(
            topic="The Vanishing Village",
            sources=(
                ResearchSource(
                    source_id="src-001",
                    title="Loose search result",
                    url="https://example.test/loose",
                ),
            ),
            metadata={"status": "needs_sources"},
        ),
    )

    result = BriefResearchStage(provider=provider).run(context, state)

    assert provider.calls == 1
    assert result.research is not None
    assert result.research.metadata["status"] == "ready"
    assert result.research.claims[0].source_ids == ("maps",)


def test_v2_brief_research_stage_emits_normalization_progress(tmp_path: Path) -> None:
    class _FakeBriefResearchProvider:
        name = "fake_brief_research"

        def research(self, context: PipelineContext, state: PipelineState) -> ResearchDossier:
            return ResearchDossier(
                topic="The Vanishing Village",
                summary="A cited report claim is supported by the archive ([Archive](https://example.test/archive)).",
                sources=(
                    ResearchSource(
                        source_id="archive", title="Archive", url="https://example.test/archive"
                    ),
                ),
                metadata={"status": "needs_normalization"},
            )

    recorder = _ProgressRecorder()
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={},
        progress=recorder,
    )
    state = PipelineState(
        production_brief=ProductionBrief(
            title="The Vanishing Village",
            premise="A source-grounded mystery documentary.",
            research_need="standard",
        ),
    )

    result = BriefResearchStage(provider=_FakeBriefResearchProvider()).run(context, state)

    subjects = [
        event.metadata.get("subject")
        for event in recorder.events
        if event.event_type == "stage_message"
    ]
    actions = [
        event.metadata.get("action")
        for event in recorder.events
        if event.event_type == "stage_message"
    ]
    assert result.research is not None
    assert "research_normalizer" in actions
    assert "evidence_packets" in actions
    assert "converting report into claims and source IDs" in subjects
    assert "writing producer, script, and visual handoff packets" in subjects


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
                sources=(
                    ResearchSource(
                        source_id="archive", title="Archive", url="https://example.test/archive"
                    ),
                ),
                metadata={"status": "needs_normalization"},
            )

    provider = _FakeBriefResearchProvider()
    context = PipelineContext(
        project_root=tmp_path / "episode-001", episode_id="ep-001", settings={}
    )
    state = PipelineState(
        production_brief=ProductionBrief(
            title="The Vanishing Village",
            premise="A source-grounded mystery documentary.",
            research_need="standard",
        ),
        research=ResearchDossier(
            topic="The Vanishing Village",
            sources=(
                ResearchSource(source_id="old", title="Old Source", url="https://example.test/old"),
            ),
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
            {
                "title": "The Clockwork Moon",
                "prompt": "Create an original fictional fantasy story.",
                "genre": "fiction",
            },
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
    context = PipelineContext(
        project_root=tmp_path / "episode-001", episode_id="ep-001", settings=settings
    )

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
        (
            {"title": "The Hidden History Of A Battlefield", "prompt": "Create a documentary."},
            "standard",
        ),
        ({"title": "The Widow Of Zarephath", "prompt": "Create a cinematic Bible story."}, "quick"),
        (
            {
                "title": "The Clockwork Moon",
                "prompt": "Create an original fictional fantasy story.",
                "genre": "fiction",
            },
            "none",
        ),
    ),
)
def test_v2_production_brief_infers_research_need_by_genre(
    tmp_path: Path,
    settings: dict,
    expected_need: str,
) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001", episode_id="ep-001", settings=settings
    )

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
    assert (
        result.require_editorial().beats[0].metadata["visual_anchor"]
        == "Elijah beside the shrinking brook"
    )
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

    result = PipelineOrchestrator(
        [
            EditorialStage(),
            ScriptStage(),
            SceneStage(),
            VoiceoverStage(),
            TimingStage(),
            ClipPlanningStage(),
        ]
    ).run(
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
        production_brief=ProductionBrief(
            title="History", premise="A researched premise.", research_need="standard"
        ),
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
        production_brief=ProductionBrief(
            title="The Dry Brook", premise="A researched premise.", research_need="quick"
        ),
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

    result = PipelineOrchestrator([EditorialStage(agents=agents), ScriptStage()]).run(
        context, state
    )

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
        production_brief=ProductionBrief(
            title="The Dry Brook", premise="A produced story.", research_need="quick"
        ),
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


def test_v2_script_stage_passes_promise_alignment_to_scene_writer(tmp_path: Path) -> None:
    class _PromiseAwareSceneWriter:
        name = "promise_aware_scene_writer"
        role = "scene_writer"

        def __init__(self) -> None:
            self.promise_alignment = None

        def run(self, inputs: AgentInput) -> AgentResult:
            self.promise_alignment = inputs.context.get("promise_alignment")
            return AgentResult(
                intent={
                    "title": "Promise Script",
                    "segments": [
                        {
                            "text": "The receipt shows the missing money before the explanation begins.",
                            "visual_anchor": "A highlighted receipt beside a worried face",
                        }
                    ],
                },
                confidence=0.86,
            )

    creative_brief = {
        "viewer_promise": "The viewer sees why $200 disappeared from their monthly budget.",
        "click_trigger": "$200 gone before payday.",
        "title_angle": "Why your paycheck feels smaller",
        "thumbnail_angle": "$200 gone",
        "visual_click_object": "a highlighted receipt beside a worried face",
        "retention_promise": "The ending shows the hidden leak and how to spot it.",
    }
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    agent = _PromiseAwareSceneWriter()
    state = PipelineState(
        episode=EpisodePlan(episode_id="ep-001", title="The Missing $200"),
        production_brief=ProductionBrief(
            title="The Missing $200",
            premise="A personal finance explainer.",
            metadata={"creative_brief": creative_brief},
        ),
    )

    result = ScriptStage(agents=AgentRegistry(agents={"scene_writer": agent})).run(context, state)

    assert agent.promise_alignment["viewer_promise"] == creative_brief["viewer_promise"]
    assert agent.promise_alignment["visual_click_object"] == creative_brief["visual_click_object"]
    assert result.require_script().metadata["promise_alignment"]["thumbnail_angle"] == "$200 gone"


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
        production_brief=ProductionBrief(
            title="The Hidden Cost", premise="A sourced explainer.", research_need="standard"
        ),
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


def test_v2_evidence_binder_is_advisory_when_research_is_disabled(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    state = PipelineState(
        episode=EpisodePlan(
            episode_id="ep-001", title="Original Opinion", target_duration_sec=90.0
        ),
        production_brief=ProductionBrief(
            title="Original Opinion", premise="A source-free opinion.", research_need="none"
        ),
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
                beats=(
                    SceneBeat(
                        beat_id="beat-001",
                        purpose="setup",
                        description="Person checking a phone at night",
                    ),
                ),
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
    assert not any(
        finding["severity"] == "error" and finding["category"] == "evidence_binder"
        for finding in plan_quality["findings"]
    )
    assert context.cache.plan_artifact("evidence-binder").exists()


def test_v2_evidence_binder_blocks_researched_script_without_bindings(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    state = PipelineState(
        episode=EpisodePlan(episode_id="ep-001", title="The Hidden Cost", target_duration_sec=90.0),
        production_brief=ProductionBrief(
            title="The Hidden Cost", premise="A sourced explainer.", research_need="standard"
        ),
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
                beats=(
                    SceneBeat(
                        beat_id="beat-001",
                        purpose="setup",
                        description="Phone showing subscription charge",
                    ),
                ),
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
        production_brief=ProductionBrief(
            title="The Hidden Cost", premise="A sourced explainer.", research_need="standard"
        ),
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
                beats=(
                    SceneBeat(
                        beat_id="beat-001",
                        purpose="setup",
                        description="Phone showing subscription charge",
                    ),
                ),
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
            claims=(
                ResearchClaim(
                    claim_id="claim-001", text="The brook dried up.", source_ids=("src-001",)
                ),
            ),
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
            claims=(
                ResearchClaim(
                    claim_id="claim-001", text="The brook dried up.", source_ids=("src-001",)
                ),
            ),
        ),
    )

    result = PipelineOrchestrator([ScriptStage(agents=agents)]).run(context, state)

    script = result.require_script()
    assert script.metadata["source"] == "editorial"
    diagnostic = script.metadata["agent_diagnostics"][0]
    assert diagnostic["role"] == "scene_writer"
    assert "must not include claim/source IDs" in diagnostic["reason"]


def test_v2_visual_director_prompt_contract_includes_clip_rhythm_context() -> None:
    from obify.agents.providers.role_agent import prompt_for_input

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


def test_v2_script_quality_stage_flags_generic_opening_before_scene_planning(
    tmp_path: Path,
) -> None:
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


def test_v2_script_quality_accepts_open_loop_pattern_interrupt_as_hook(
    tmp_path: Path,
) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    state = PipelineState(
        episode=EpisodePlan(episode_id="ep-001", title="The Hidden Cost", target_duration_sec=20.0),
        retention=RetentionPlan(
            core_question="What hidden assumption changed the timeline?",
            opening_hook="The timeline changed before the bill arrived.",
            viewer_implication="The viewer may be planning against an old date.",
            reveal_ladder=("timeline", "bill", "decision"),
            closing_payoff="The safest plan is the one that survives the new timeline.",
        ),
        script=ScriptPlan(
            title="The Hidden Cost",
            segments=(
                ScriptSegment(
                    segment_id="seg-001",
                    scene_id="scene-001",
                    text="The timeline changed before the bill arrived, and one quiet assumption now controls the next decision.",
                    estimated_duration_sec=10.0,
                    metadata={
                        "visual_anchor": "Calendar deadline over a tuition invoice",
                        "retention_role": "pattern interrupt and open loop",
                        "viewer_question": "What hidden assumption changed the timeline?",
                    },
                ),
                ScriptSegment(
                    segment_id="seg-002",
                    scene_id="scene-002",
                    text="The safest plan is the one that survives the new timeline, even if the old path looked cheaper.",
                    estimated_duration_sec=10.0,
                    metadata={"visual_anchor": "Budget plan beside revised departure date"},
                ),
            ),
            metadata={"source": "scene_writer_agent", "retention": {}},
        ),
    )

    result = ScriptQualityStage().run(context, state)

    report = result.artifacts["script_quality"]
    assert report["status"] == "approved"
    assert not any(item["code"] == "opening_role_mismatch" for item in report["findings"])
    assert "rewrite" not in report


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
        episode=EpisodePlan(episode_id="ep-001", title="The Hidden Cost", target_duration_sec=18.0),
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


def test_v2_script_quality_stage_reuses_cached_review_without_rewrite_agent(tmp_path: Path) -> None:
    project_root = tmp_path / "episode-001"
    context = PipelineContext(project_root=project_root, episode_id="ep-001")
    state = PipelineState(
        episode=EpisodePlan(episode_id="ep-001", title="The Hidden Cost", target_duration_sec=18.0),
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
    PipelineOrchestrator([ScriptQualityStage(max_rewrite_attempts=0)]).run(context, state)

    class _ExplodingSceneWriterAgent:
        name = "exploding_scene_writer"
        role = "scene_writer"

        def run(self, inputs: AgentInput) -> AgentResult:
            raise AssertionError("script quality should be reused from stage cache")

    rerun_context = PipelineContext(
        project_root=project_root,
        episode_id="ep-001",
        settings={
            "prompt": "Changed prompt",
            "agents": {"prompt_overrides": {"scene_writer": "New direction."}},
        },
    )

    result = PipelineOrchestrator(
        [
            ScriptQualityStage(
                agents=AgentRegistry(agents={"scene_writer": _ExplodingSceneWriterAgent()})
            )
        ]
    ).run(rerun_context)

    assert result.artifacts["script_quality"]["status"] == "revise"
    assert result.artifacts["script_quality_stage_cache"]["status"] == "reused"
    assert result.artifacts["script_quality_stage_cache"]["attrs"] == ("script",)
    assert result.artifacts["script_quality_stage_cache"]["artifacts"] == ("script_quality",)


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

    result = PipelineOrchestrator(
        [EditorialStage(), ScriptStage(), SceneStage(), VoiceoverStage()]
    ).run(context)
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
    assert (
        result.voiceover_chunks.metadata["elevenlabs_best_practice"]["normalize_text_for_speech"]
        is True
    )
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


def test_v2_voiceover_direction_stage_blocks_voice_director_fallback_when_policy_requires_it(
    tmp_path: Path,
) -> None:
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
            "agents": {"fallback_policy": "block", "timeout_sec": 0.01},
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
    assert (
        voiceover.metadata["chunks"][0]["path"] == "cache/assets/voiceover/chunks/vo-001.fake.txt"
    )
    assert (
        context.project.root / "cache" / "assets" / "voiceover" / "chunks" / "vo-001.fake.txt"
    ).exists()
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


def test_v2_voiceover_stage_reuses_unchanged_chunks_and_regenerates_changed_chunk(
    tmp_path: Path,
) -> None:
    class _CountingChunkProvider:
        name = "counting"
        voice_id = "voice-123"

        def __init__(self) -> None:
            self.calls: list[str] = []

        def output_suffix(self) -> str:
            return ".fake.txt"

        def synthesize(self, script: ScriptPlan, output_path: Path) -> VoiceoverPlan:
            text = " ".join(
                segment.metadata.get("tts_text", segment.text) for segment in script.segments
            )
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
    assert second.require_timing().voiceover.metadata["chunk_cache"] == {
        "reused": 1,
        "generated": 1,
    }
    assert second.require_timing().voiceover.metadata["chunks"][0]["cached"] is True
    assert second.require_timing().voiceover.metadata["chunks"][1]["cached"] is False
    assert (
        context.project.root
        / "cache"
        / "assets"
        / "voiceover"
        / "chunks"
        / "vo-001.fake.txt.obify.json"
    ).exists()
    assert (
        context.project.root / "cache" / "assets" / "voiceover" / "voiceover.fake.txt.chunks.json"
    ).exists()
    transcript = context.project.resolve(second.require_timing().voiceover.path).read_text(
        encoding="utf-8"
    )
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
            output_path.write_text(
                " ".join(segment.text for segment in script.segments), encoding="utf-8"
            )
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
    assert (
        context.project.root
        / "cache"
        / "assets"
        / "voiceover"
        / "voiceover.fake.txt.alignment.json"
    ).exists()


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

    result = PipelineOrchestrator(
        [VoiceoverStage(provider=_AlignedVoiceoverProvider()), TimingStage()]
    ).run(context, state)

    assert result.voiceover_alignment is not None
    assert result.voiceover_alignment.source == "elevenlabs_forced_alignment"
    assert result.voiceover_alignment.segments[0].start_sec == 0.1
    assert result.voiceover_alignment.segments[1].end_sec == 2.7
    assert result.require_timing().metadata["allocation"] == "voiceover_alignment"
    assert result.require_timing().cues[0].start_sec == 0.1
    assert result.require_timing().cues[1].start_sec == 1.35


def test_v2_subtitle_cues_prefer_word_alignment() -> None:
    alignment = VoiceoverAlignment(
        voiceover_asset_id="voiceover-main",
        duration_sec=4.0,
        source="elevenlabs_forced_alignment",
        segments=(
            VoiceoverAlignmentSegment(
                segment_id="alignment-001",
                scene_id="scene-001",
                script_segment_id="seg-001",
                start_sec=0.1,
                end_sec=3.1,
                text="First scene opens softly before the reveal lands.",
                metadata={
                    "word_timings": (
                        {"text": "First", "start_sec": 0.1, "end_sec": 0.35},
                        {"text": "scene", "start_sec": 0.4, "end_sec": 0.65},
                        {"text": "opens", "start_sec": 0.7, "end_sec": 1.0},
                        {"text": "softly", "start_sec": 1.05, "end_sec": 1.35},
                        {"text": "before", "start_sec": 1.5, "end_sec": 1.85},
                        {"text": "the", "start_sec": 1.9, "end_sec": 2.05},
                        {"text": "reveal", "start_sec": 2.1, "end_sec": 2.45},
                        {"text": "lands.", "start_sec": 2.5, "end_sec": 3.1},
                    )
                },
            ),
        ),
    )

    cues = build_subtitle_cues(voiceover_alignment=alignment, max_words_per_cue=4)

    assert [cue.source for cue in cues] == ["word_alignment", "word_alignment"]
    assert cues[0].start_sec == 0.1
    assert cues[0].end_sec == 1.35
    assert cues[0].text == "First scene opens softly"
    assert cues[1].text == "before the reveal lands."
    assert cues[0].metadata["alignment_source"] == "elevenlabs_forced_alignment"
    assert cues[0].metadata["word_timings"] == [
        {"text": "First", "start_sec": 0.1, "end_sec": 0.35},
        {"text": "scene", "start_sec": 0.4, "end_sec": 0.65},
        {"text": "opens", "start_sec": 0.7, "end_sec": 1.0},
        {"text": "softly", "start_sec": 1.05, "end_sec": 1.35},
    ]


def test_v2_subtitle_cues_keep_sentence_ending_words_with_the_sentence() -> None:
    words = (
        ("Maybe", 0.0, 0.2),
        ("you", 0.2, 0.35),
        ("just", 0.35, 0.5),
        ("checked", 0.5, 0.7),
        ("it", 0.7, 0.82),
        ("a", 0.82, 0.9),
        ("minute", 0.9, 1.1),
        ("ago.", 1.1, 1.25),
        ("You", 1.45, 1.6),
        ("know", 1.6, 1.8),
        ("nothing", 1.8, 2.05),
        ("urgent", 2.05, 2.25),
        ("waits.", 2.25, 2.5),
    )
    alignment = VoiceoverAlignment(
        voiceover_asset_id="voiceover-main",
        duration_sec=2.5,
        source="elevenlabs_forced_alignment",
        segments=(
            VoiceoverAlignmentSegment(
                segment_id="alignment-001",
                scene_id="scene-001",
                script_segment_id="seg-001",
                start_sec=0.0,
                end_sec=2.5,
                text="Maybe you just checked it a minute ago. You know nothing urgent waits.",
                metadata={
                    "word_timings": tuple(
                        {"text": text, "start_sec": start_sec, "end_sec": end_sec}
                        for text, start_sec, end_sec in words
                    )
                },
            ),
        ),
    )

    cues = build_subtitle_cues(
        voiceover_alignment=alignment, max_words_per_cue=7, max_duration_sec=3.0
    )

    assert cues[0].text == "Maybe you just checked it a minute ago."
    assert cues[1].text == "You know nothing urgent waits."


def test_v2_subtitle_cues_fall_back_to_segment_alignment() -> None:
    alignment = VoiceoverAlignment(
        voiceover_asset_id="voiceover-main",
        duration_sec=6.0,
        source="elevenlabs_character_alignment",
        segments=(
            VoiceoverAlignmentSegment(
                segment_id="alignment-001",
                scene_id="scene-001",
                script_segment_id="seg-001",
                start_sec=0.0,
                end_sec=6.0,
                text="A longer narration line needs readable caption chunks for the final video.",
            ),
        ),
    )

    cues = build_subtitle_cues(voiceover_alignment=alignment, max_words_per_cue=6)

    assert [cue.source for cue in cues] == ["segment_alignment", "segment_alignment"]
    assert cues[0].start_sec == 0.0
    assert cues[-1].end_sec == 6.0
    assert cues[0].script_segment_id == "seg-001"
    assert cues[0].metadata["alignment_segment_id"] == "alignment-001"


def test_v2_subtitle_cues_can_use_script_estimates_without_alignment() -> None:
    script = ScriptPlan(
        title="Estimated Subtitles",
        segments=(
            ScriptSegment(
                segment_id="seg-001",
                scene_id="scene-001",
                text="Estimated captions still give the review video something useful.",
                estimated_duration_sec=4.0,
            ),
        ),
    )

    cues = build_subtitle_cues(script=script, max_words_per_cue=6)

    assert cues
    assert cues[0].source == "script_estimate"
    assert cues[0].start_sec == 0.0
    assert cues[-1].end_sec == 4.0
    assert cues[0].metadata["estimated_duration_sec"] == 4.0


def test_v2_subtitle_srt_formatter_outputs_subrip_blocks() -> None:
    cues = (
        SubtitleCue(
            cue_id="subtitle-001",
            start_sec=0.12,
            end_sec=2.345,
            text="First caption line.",
            source="word_alignment",
        ),
        SubtitleCue(
            cue_id="subtitle-002",
            start_sec=62.0,
            end_sec=64.5,
            text="Second line\ncontinues cleanly.",
            source="word_alignment",
        ),
    )

    output = format_srt(cues)

    assert output == (
        "1\n"
        "00:00:00,120 --> 00:00:02,345\n"
        "First caption line.\n\n"
        "2\n"
        "00:01:02,000 --> 00:01:04,500\n"
        "Second line\n"
        "continues cleanly.\n"
    )


def test_v2_subtitle_ass_formatter_outputs_styled_events() -> None:
    cues = (
        SubtitleCue(
            cue_id="subtitle-001",
            start_sec=0.12,
            end_sec=2.345,
            text="First {caption}\nline.",
            source="word_alignment",
        ),
    )

    output = format_ass(cues)

    assert "[V4+ Styles]" in output
    assert "Style: ObifyCaption,Arial,64" in output
    assert "Dialogue: 0,0:00:00.12,0:00:02.35,ObifyCaption" in output
    assert r"First \{caption\}\Nline." in output


def test_v2_subtitle_ass_formatter_outputs_dynamic_word_highlights() -> None:
    cues = (
        SubtitleCue(
            cue_id="subtitle-001",
            start_sec=0.0,
            end_sec=1.7,
            text="to expect rewards without effort.",
            source="word_alignment",
            metadata={
                "word_timings": [
                    {"text": "to", "start_sec": 0.0, "end_sec": 0.12},
                    {"text": "expect", "start_sec": 0.12, "end_sec": 0.45},
                    {"text": "rewards", "start_sec": 0.45, "end_sec": 0.9},
                    {"text": "without", "start_sec": 0.9, "end_sec": 1.25},
                    {"text": "effort.", "start_sec": 1.25, "end_sec": 1.7},
                ]
            },
        ),
    )

    output = format_ass(cues)

    assert "Dialogue: 0,0:00:00.00,0:00:01.70,ObifyCaption" in output
    assert "Dialogue: 1,0:00:00.45,0:00:00.90,ObifyCaption" in output
    assert "Dialogue: 1,0:00:00.00,0:00:00.12,ObifyCaption" not in output
    assert "Dialogue: 1,0:00:00.90,0:00:01.25,ObifyCaption" not in output
    assert r"{\fad(60,60)\alpha&H00&\1c&H005ABFFF&\bord5}rewards{\alpha&HFF&}" in output


def test_v2_subtitle_ass_formatter_uses_caption_highlight_settings() -> None:
    cues = (
        SubtitleCue(
            cue_id="subtitle-001",
            start_sec=0.0,
            end_sec=1.0,
            text="tiny reward now",
            source="word_alignment",
            metadata={
                "word_timings": [
                    {"text": "tiny", "start_sec": 0.0, "end_sec": 0.1},
                    {"text": "reward", "start_sec": 0.2, "end_sec": 0.3},
                    {"text": "now", "start_sec": 0.7, "end_sec": 0.8},
                ]
            },
        ),
    )

    output = format_ass(
        cues,
        caption_settings={
            "enabled": True,
            "highlight": {
                "enabled": True,
                "color": "#112233",
                "min_duration_sec": 0.4,
                "fade_ms": 90,
                "mode": "all",
            },
        },
    )

    assert "Dialogue: 1,0:00:00.00,0:00:00.20,ObifyCaption" in output
    assert "Dialogue: 1,0:00:00.20,0:00:00.60,ObifyCaption" in output
    assert r"{\fad(90,90)\alpha&H00&\1c&H00332211&\bord5}reward{\alpha&HFF&}" in output


def test_v2_subtitle_file_writer_creates_srt_and_ass(tmp_path: Path) -> None:
    cues = (
        SubtitleCue(
            cue_id="subtitle-001",
            start_sec=0.0,
            end_sec=1.5,
            text="Ready for review.",
            source="segment_alignment",
        ),
    )
    srt_path = tmp_path / "episode-001" / "dist" / "final.srt"
    ass_path = tmp_path / "episode-001" / "dist" / "final.ass"

    result = write_subtitle_files(cues, srt_path=srt_path, ass_path=ass_path)

    assert result.cue_count == 1
    assert result.srt_path == srt_path
    assert result.ass_path == ass_path
    assert srt_path.read_text(encoding="utf-8").startswith("1\n00:00:00,000 --> 00:00:01,500")
    assert "Ready for review." in ass_path.read_text(encoding="utf-8")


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

    result = PipelineOrchestrator(
        [EditorialStage(), ScriptStage(), SceneStage(), VoiceoverStage(), TimingStage()]
    ).run(context)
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
        [
            EditorialStage(),
            ScriptStage(),
            SceneStage(),
            VoiceoverStage(),
            TimingStage(),
            VisualStage(),
        ]
    ).run(context)

    assert result.assets is not None
    assert len(result.assets.requests) == 2
    assert result.assets.requests[0].kind == "image"
    assert result.assets.requests[0].scene_id == result.scenes[0].scene_id
    assert result.assets.requests[0].duration_sec == result.scenes[0].actual_duration_sec
    assert "no modern objects unless explicitly required" in result.assets.requests[0].prompt
    assert "cinematic documentary" in result.assets.requests[0].style_tags
    assert result.assets.metadata["request_count"] == 2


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
        {
            "word": word,
            "start_sec": round(index * 0.55, 2),
            "end_sec": round(index * 0.55 + 0.45, 2),
        }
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
        scenes=(
            ScenePlan(scene_id="scene-001", title="The Hidden Cost", narration=text, role="intro"),
        ),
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
                    "scene_visual_identity": {"style": "cold blue documentary interiors"},
                    "clip_directions": [
                        {
                            "clip_id": clip["clip_id"],
                            "prompt": (
                                f"Directed prompt for {clip['clip_id']} "
                                f"({clip['visual_beat_role']}): {clip['visual_brief']}"
                            ),
                            "asset_action": "generate",
                            "visible_character_ids": [],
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
        episode=EpisodePlan(
            episode_id="ep-001", title="The Hidden Cost", tone="cinematic documentary"
        ),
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
    assert (
        agent.calls[0].context["clips"][1]["visual_beat_reason"]
        == "narration explains cause or consequence"
    )
    assert (
        agent.calls[0].context["clips"][2]["visual_moment"]
        == "warehouse system reveals hidden labor"
    )
    assert result.assets is not None
    assert result.assets.metadata["visual_agent_call_count"] == 1
    assert [request.prompt for request in result.assets.requests] == [
        "Directed prompt for scene-001-clip-01 (opening_hook): Close-up of a hand tapping a generic app. "
        "Anatomy guard: each visible person has no more than two visible hands; every hand connects to a "
        "believable wrist and arm; left/right handedness must match the attached arm; no mirrored duplicate "
        "hands, two-left-hands errors, stray lower-frame hands, or extra limbs. If both hands are visible, give "
        "them distinct natural poses instead of matching curls or mirrored grips.",
        "Directed prompt for scene-001-clip-02 (consequence): Delivery rider phone glowing at night.",
        "Directed prompt for scene-001-clip-03 (evidence): Warehouse conveyor belt in cold light.",
    ]
    assert "visual_director_composition_notes" not in result.assets.requests[0].metadata


def test_v2_visual_stage_invalidates_scene_cache_when_fingerprint_is_stale(tmp_path: Path) -> None:
    class _BatchVisualAgent:
        name = "batch_visual_director"
        role = "visual_director"

        def __init__(self) -> None:
            self.calls = 0

        def run(self, inputs: AgentInput) -> AgentResult:
            self.calls += 1
            clips = inputs.context["clips"]
            return AgentResult(
                intent={
                    "clip_directions": [
                        {
                            "clip_id": clip["clip_id"],
                            "prompt": f"Cached prompt for {clip['clip_id']}",
                            "asset_action": "generate",
                            "visible_character_ids": [],
                        }
                        for clip in clips
                    ],
                },
                confidence=0.9,
            )

    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    scene = ScenePlan(scene_id="scene-001", title="Original Scene", narration="Original narration.")
    clip = Clip(
        clip_id="scene-001-clip-01",
        scene_id="scene-001",
        start_sec=0.0,
        end_sec=4.0,
        narration="Original narration.",
        visual_brief="Original visual brief.",
    )
    first_state = PipelineState(
        episode=EpisodePlan(episode_id="ep-001", title="Original Episode"),
        scenes=(scene,),
        timing=TimingPlan(duration_sec=4.0),
        clips=ClipPlan(clips=(clip,)),
    )
    first_agent = _BatchVisualAgent()

    VisualStage(agents=AgentRegistry(agents={}).with_agent(first_agent)).run(context, first_state)

    changed_state = PipelineState(
        episode=EpisodePlan(episode_id="ep-001", title="Changed Episode"),
        scenes=(
            ScenePlan(scene_id="scene-001", title="Changed Scene", narration="Changed narration."),
        ),
        timing=TimingPlan(duration_sec=4.0),
        clips=ClipPlan(clips=(clip,)),
        research=ResearchDossier(topic="Changed research"),
    )

    changed_agent = _BatchVisualAgent()
    result = VisualStage(agents=AgentRegistry(agents={}).with_agent(changed_agent)).run(
        context,
        changed_state,
    )

    assert first_agent.calls == 1
    assert changed_agent.calls == 1
    assert result.assets is not None
    assert result.assets.requests[0].prompt == "Cached prompt for scene-001-clip-01"
    assert result.assets.metadata["visual_agent_call_count"] == 1


def test_v2_visual_stage_sanitizes_visual_director_prompt_hygiene(tmp_path: Path) -> None:
    class _MessyVisualAgent:
        name = "messy_visual_director"
        role = "visual_director"

        def run(self, inputs: AgentInput) -> AgentResult:
            return AgentResult(
                intent={
                    "prompt": (
                        "Mature editorial documentary illustration, psychological explainer style: stylized "
                        "semi-realistic recurring viewer avatar, crisp black ink outlines, cinematic contrast, "
                        "soft shadow depth, clean negative space, muted blues, charcoal, warm skin tones, "
                        "restrained currency green and red accents. Avoid photorealism, anime, childish cartoon, "
                        "fashion model poses, glamour lighting, luxury imagery, and cluttered readable text. "
                        "Realistic documentary photo of a bank app, payslip, and calendar on a desk."
                    ),
                    "negative_prompt": "photorealism, readable text, logos",
                    "asset_action": "generate",
                    "visible_character_ids": [],
                },
                confidence=0.7,
            )

    scene = ScenePlan(
        scene_id="scene-001",
        title="Salary Shock",
        narration="The bank app changes how payday feels.",
        beats=(SceneBeat(beat_id="beat-001", purpose="hook", description="Payday phone moment."),),
    )
    state = PipelineState(
        episode=EpisodePlan(episode_id="ep-001", title="Salary Shock"),
        scenes=(scene,),
        timing=TimingPlan(duration_sec=4.0),
    )

    result = VisualStage(agents=AgentRegistry(agents={}).with_agent(_MessyVisualAgent())).run(
        PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001"),
        state,
    )

    request = result.assets.requests[0]  # type: ignore[union-attr]
    assert request.prompt is not None
    assert request.prompt.startswith(
        "Mature editorial documentary illustration: crisp ink outlines"
    )
    assert "documentary photo" not in request.prompt.lower()
    assert "observational documentary-style illustration" in request.prompt
    assert "photorealism" not in request.prompt.lower()
    assert "bank app, payslip, and calendar" in request.prompt
    assert "blank blocks or unreadable marks" not in request.prompt
    assert "Anatomy guard: each visible person has no more than two visible hands" in request.prompt
    assert "left/right handedness must match the attached arm" in request.prompt
    assert "distinct natural poses" in request.prompt
    assert request.metadata["visual_director_prompt"] == request.prompt
    assert "visual_director_negative_prompt" not in request.metadata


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
        settings={"agents": {"fallback_policy": "warn", "timeout_sec": 0.01}},
    )
    scene = ScenePlan(
        scene_id="scene-001", title="The Hidden Cost", narration="A hidden chain begins."
    )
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

    result = VisualStage(agents=AgentRegistry(agents={}).with_agent(_SlowVisualAgent())).run(
        context, state
    )

    request = result.assets.requests[0]  # type: ignore[union-attr]
    assert request.prompt != "This should not be used."
    assert "Phone tap at night" in request.prompt
    assert (
        request.metadata["agent_diagnostics"][0]["reason"]
        == "visual_director agent timed out after 0.01s"
    )
    assert result.assets.metadata["agent_diagnostics"][0]["scene_id"] == "scene-001"  # type: ignore[union-attr]


def test_v2_visual_stage_blocks_visual_director_fallback_when_policy_requires_it(
    tmp_path: Path,
) -> None:
    class _SlowVisualAgent:
        name = "slow_visual_director"
        role = "visual_director"

        def run(self, inputs: AgentInput) -> AgentResult:
            time.sleep(0.2)
            return AgentResult(intent={"prompt": "Too late."}, confidence=0.2)

    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={"agents": {"fallback_policy": "block", "timeout_sec": 0.01}},
    )
    scene = ScenePlan(
        scene_id="scene-001", title="The Hidden Cost", narration="A hidden chain begins."
    )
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
        VisualStage(agents=AgentRegistry(agents={}).with_agent(_SlowVisualAgent())).run(
            context, state
        )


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
        [
            EditorialStage(),
            ScriptStage(),
            SceneStage(),
            VoiceoverStage(),
            TimingStage(),
            VisualStage(agents=agents),
        ]
    ).run(context)

    assert result.assets is not None
    assert (
        result.assets.requests[0].prompt
        == "Elijah waits by a dry brook cinematic establishing image"
    )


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
                    "prompt": "Cinematic archival-map inspired village visual with a legible village label.",
                    "visible_character_ids": [],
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
    assert "visual_director_composition_notes" not in request.metadata


def test_v2_visual_stage_reuses_cached_asset_requests_without_rerunning_agent(
    tmp_path: Path,
) -> None:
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


def test_v2_visual_stage_cache_reuses_existing_requests_when_scene_inputs_change(
    tmp_path: Path,
) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    first_scene = ScenePlan(
        scene_id="scene-001",
        title="The Dry Brook",
        narration="Elijah waits by a dry brook.",
        beats=(
            SceneBeat(
                beat_id="beat-001", purpose="establish", description="Elijah beside the brook."
            ),
        ),
    )
    first_state = PipelineState(
        episode=EpisodePlan(episode_id="ep-001", title="The Dry Brook"),
        scenes=(first_scene,),
        timing=TimingPlan(duration_sec=6.0),
    )
    PipelineOrchestrator(
        [VisualStage(agents=AgentRegistry(agents={}).with_agent(_FakeVisualAgent()))]
    ).run(context, first_state)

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
        beats=(
            SceneBeat(
                beat_id="beat-001",
                purpose="establish",
                description="Elijah approaches the city gate.",
            ),
        ),
    )
    changed_state = PipelineState(
        episode=EpisodePlan(episode_id="ep-001", title="The Dry Brook"),
        scenes=(changed_scene,),
        timing=TimingPlan(duration_sec=6.0),
    )
    agent = _CountingVisualAgent()

    result = PipelineOrchestrator(
        [VisualStage(agents=AgentRegistry(agents={}).with_agent(agent))]
    ).run(context, changed_state)

    assert agent.calls == 0
    assert result.assets is not None
    assert result.assets.requests[0].prompt == "The Dry Brook cinematic establishing image"
    assert result.artifacts["visual_stage_cache"]["status"] == "reused"


def test_v2_visual_stage_keeps_existing_requests_when_fingerprint_is_stale(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    request = AssetRequest(
        request_id="visual-001",
        kind="image",
        scene_id="scene-001",
        prompt="Use the already generated image request.",
        metadata={
            "stage": "visual",
            "stage_cache": {"stage": "visual", "input_fingerprint": "old"},
        },
    )
    state = PipelineState(assets=AssetPlan(requests=(request,)))

    class _ExplodingVisualAgent(_FakeVisualAgent):
        def run(self, inputs: AgentInput) -> AgentResult:
            raise AssertionError("visual_director should not rerun when output media exists")

    result = VisualStage(agents=AgentRegistry(agents={}).with_agent(_ExplodingVisualAgent())).run(
        context, state
    )

    assert result.assets is not None
    assert result.assets.requests == (request,)
    assert "visual_stage_cache" not in result.artifacts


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
        [
            EditorialStage(),
            ScriptStage(),
            SceneStage(),
            VoiceoverStage(),
            TimingStage(),
            VisualStage(agents=agents),
        ]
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
        [
            EditorialStage(),
            ScriptStage(),
            SceneStage(),
            VoiceoverStage(),
            TimingStage(),
            VisualStage(agents=agents),
        ]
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


def test_v2_scene_stage_selects_episode_media_before_generation_when_inherited(
    tmp_path: Path,
) -> None:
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


def test_v2_scene_stage_keeps_explicit_visual_sources_ahead_of_media_library(
    tmp_path: Path,
) -> None:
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


def test_v2_scene_stage_leaves_generation_open_when_no_existing_media_matches(
    tmp_path: Path,
) -> None:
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
        [
            EditorialStage(),
            ScriptStage(),
            SceneStage(),
            VoiceoverStage(),
            TimingStage(),
            VisualStage(),
            SoundStage(),
        ]
    ).run(context)

    assert result.assets is not None
    visual_requests = [
        request for request in result.assets.requests if request.metadata.get("stage") == "visual"
    ]
    sound_requests = [
        request for request in result.assets.requests if request.metadata.get("stage") == "sound"
    ]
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

    result = SoundStage().run(
        PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001"), state
    )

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
        [
            EditorialStage(),
            ScriptStage(),
            SceneStage(),
            VoiceoverStage(),
            TimingStage(),
            SoundStage(agents=agents),
        ]
    ).run(context)
    sound_requests = [
        request for request in result.assets.requests if request.metadata.get("stage") == "sound"
    ]

    assert tuple(request.metadata["audio_role"] for request in sound_requests) == (
        "music_bed",
        "ambience_bed",
        "sfx_moment",
    )
    assert sound_requests[0].prompt.startswith("restrained investigative music arc under narration")
    assert "Instrumental score only" in sound_requests[0].prompt
    assert sound_requests[1].prompt == "low dry wind ambience for Elijah waits by a dry brook"
    assert sound_requests[2].metadata["anchor_text"] == "dry brook"
    assert sound_requests[2].metadata["time_hint"] == "ending"
    assert sound_requests[2].metadata["target_lufs"] == -19.0
    assert sound_requests[2].metadata["duck_under_voiceover"] is False
    assert sound_requests[2].metadata["mix_priority"] == "accent"
    assert (
        sound_requests[2].metadata["standout_policy"]
        == "short_editorial_accent_above_music_below_voiceover"
    )
    assert result.assets.metadata["sound_design_source"] == "sound_director_agent"
    assert result.assets.metadata["sound_design"]["agent_trace"]["agent_role"] == "sound_director"
    sound_plan = context.manifests.read_json(context.cache.plan_artifact("sound-director-plan"))
    assert sound_plan["source"] == "sound_director_agent"
    assert sound_plan["design"]["agent_trace"]["agent_role"] == "sound_director"


def test_v2_sound_stage_dedupes_duplicate_full_timeline_music_beds() -> None:
    from obify.pipeline.stages.prepare.sound_stage import _requests_from_sound_design

    state = PipelineState(
        episode=EpisodePlan(episode_id="ep-001", title="The Dry Brook"),
        timing=TimingPlan(duration_sec=12.0),
    )
    design = {
        "source": "sound_director_agent",
        "music_beds": (
            {"prompt": "main full-episode score", "start_sec": 0.0, "end_sec": 12.0},
            {"prompt": "secondary full-episode motif", "start_sec": 0.0, "end_sec": 12.0},
            {"prompt": "third full-episode texture", "start_sec": 0.0, "end_sec": 12.0},
        ),
    }

    requests = _requests_from_sound_design(
        state=state, design=design, include_music=True, include_sfx=False
    )

    assert [request.kind for request in requests] == ["music"]
    assert requests[0].prompt.startswith("main full-episode score")
    assert requests[0].metadata["start_sec"] == 0.0
    assert requests[0].metadata["end_sec"] == 12.0


def test_v2_sound_stage_reuses_sound_director_plan_without_asset_plan(tmp_path: Path) -> None:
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

    SoundStage(agents=AgentRegistry(agents={}).with_agent(_FakeSoundAgent())).run(context, state)

    class _ExplodingSoundAgent(_FakeSoundAgent):
        def run(self, inputs: AgentInput) -> AgentResult:
            raise AssertionError("sound_director should have been reused from sound-director-plan")

    rebuilt = SoundStage(agents=AgentRegistry(agents={}).with_agent(_ExplodingSoundAgent())).run(
        context, state
    )
    sound_requests = [
        request for request in rebuilt.assets.requests if request.metadata.get("stage") == "sound"
    ]  # type: ignore[union-attr]

    assert tuple(request.prompt for request in sound_requests) == (
        "restrained investigative music arc under narration. Instrumental score only. No vocals, no singing, no lyrics, no spoken words, no choir, no humming.",
        "low dry wind ambience for The Dry Brook",
        "soft distant stone shift for The Dry Brook",
    )
    assert rebuilt.assets.metadata["sound_cache_status"] == "sound_director_plan_reused"  # type: ignore[union-attr]
    assert rebuilt.artifacts["sound_director_plan"]["status"] == "reused"
    assert context.cache.plan_artifact("asset-plan").exists() is False


def test_v2_sound_stage_reuses_cached_asset_requests_without_rerunning_agent(
    tmp_path: Path,
) -> None:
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
    sound_requests = [
        request for request in reused.assets.requests if request.metadata.get("stage") == "sound"
    ]  # type: ignore[union-attr]

    assert tuple(request.prompt for request in sound_requests) == (
        "restrained investigative music arc under narration. Instrumental score only. No vocals, no singing, no lyrics, no spoken words, no choir, no humming.",
        "low dry wind ambience for The Dry Brook",
        "soft distant stone shift for The Dry Brook",
    )
    assert sound_requests[0].metadata["stage_cache"]["stage"] == "sound"
    assert reused.artifacts["sound_stage_cache"]["status"] == "reused"
    assert reused.artifacts["sound_stage_cache"]["request_count"] == 3


def test_v2_sound_stage_keeps_existing_requests_when_fingerprint_is_stale(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    request = AssetRequest(
        request_id="sound-001",
        kind="music",
        prompt="Use the existing music request.",
        metadata={"stage": "sound", "stage_cache": {"stage": "sound", "input_fingerprint": "old"}},
    )
    state = PipelineState(
        timing=TimingPlan(duration_sec=8.0), assets=AssetPlan(requests=(request,))
    )

    class _ExplodingSoundAgent(_FakeSoundAgent):
        def run(self, inputs: AgentInput) -> AgentResult:
            raise AssertionError("sound_director should not rerun when a sound request exists")

    result = SoundStage(agents=AgentRegistry(agents={}).with_agent(_ExplodingSoundAgent())).run(
        context, state
    )

    assert result.assets is not None
    assert result.assets.requests == (request,)
    assert "sound_stage_cache" not in result.artifacts


def test_v2_sound_stage_backfills_sound_director_plan_from_existing_asset_metadata(
    tmp_path: Path,
) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    request = AssetRequest(
        request_id="sound-music-001",
        kind="music",
        prompt="Use the existing music request.",
        metadata={"stage": "sound"},
    )
    design = {
        "source": "sound_director_agent",
        "music_beds": (
            {
                "id": "music-001",
                "start_sec": 0.0,
                "end_sec": 8.0,
                "prompt": "Use the existing music request.",
            },
        ),
        "ambience_beds": (),
        "sfx_moments": (),
        "mix_notes": {"voice_priority": "highest"},
    }
    state = PipelineState(
        timing=TimingPlan(duration_sec=8.0),
        assets=AssetPlan(
            requests=(request,),
            metadata={
                "sound_design": design,
                "sound_timing_duration_sec": 8.0,
            },
        ),
    )

    SoundStage().run(context, state)

    sound_plan = context.manifests.read_json(context.cache.plan_artifact("sound-director-plan"))
    assert sound_plan["source"] == "sound_director_agent"
    assert sound_plan["design"]["music_beds"][0]["prompt"] == "Use the existing music request."
    assert sound_plan["metadata"]["include_music"] is True
    assert sound_plan["metadata"]["include_sfx"] is False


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
        [
            EditorialStage(),
            ScriptStage(),
            SceneStage(),
            VoiceoverStage(),
            TimingStage(),
            SoundStage(agents=agents),
        ]
    ).run(context)
    sound_requests = [
        request for request in result.assets.requests if request.metadata.get("stage") == "sound"
    ]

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
                {
                    "kind": "image",
                    "scene_id": "scene-002",
                    "source_path": "media/approved.png",
                    "source": "channel",
                }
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


def test_v2_asset_decision_stage_reuses_cached_output_when_references_are_required(
    tmp_path: Path,
) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="episode-001",
        settings={"estimated_asset_costs": {"image": 0.04}},
    )
    cached = context.cache.asset_artifact("image", "visual-044.png")
    cached.parent.mkdir(parents=True)
    cached.write_bytes(b"prompt-only")
    state = PipelineState(
        assets=AssetPlan(
            requests=(
                AssetRequest(
                    request_id="visual-044",
                    kind="image",
                    scene_id="scene-001",
                    prompt="Viewer at a table.",
                    metadata={
                        "character_ids": ("viewer",),
                        "reference_images": ("characters/viewer.png",),
                    },
                ),
            ),
        ),
    )

    decided = AssetDecisionStage().run(context, state)

    assert decided.asset_decisions is not None
    assert decided.asset_decisions.decisions[0].kind == "cache"
    assert decided.asset_decisions.decisions[0].estimated_cost == 0.0
    assert decided.assets is not None
    assert decided.assets.requests[0].metadata["reference_images"] == ("characters/viewer.png",)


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


def test_v2_asset_decision_stage_generates_when_only_wrong_character_media_matches(
    tmp_path: Path,
) -> None:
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
                {
                    "kind": "image",
                    "source_path": "media/channel-dry-brook.png",
                    "source": "channel",
                },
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


def test_v2_asset_decision_stage_scans_episode_media_library_before_generation(
    tmp_path: Path,
) -> None:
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


def test_v2_asset_decision_stage_scans_channel_media_library_before_generation(
    tmp_path: Path,
) -> None:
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


def test_v2_asset_decision_stage_force_regenerate_overrides_media_library_scan(
    tmp_path: Path,
) -> None:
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
            requests=(
                AssetRequest(
                    request_id="visual-001", kind="image", prompt="Elijah by the dry brook."
                ),
            )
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
                AssetRequest(
                    request_id="visual-001", kind="image", prompt="First generated image."
                ),
                AssetRequest(
                    request_id="visual-002", kind="image", prompt="Second generated image."
                ),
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


def test_v2_asset_decision_stage_warn_only_budget_keeps_generation_with_summary(
    tmp_path: Path,
) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="episode-001",
        settings={
            "estimated_asset_costs": {"image": 0.05},
            "asset_budget": {"max_paid_cost": 0.01, "warn_only": True},
        },
    )
    state = PipelineState(
        assets=AssetPlan(
            requests=(
                AssetRequest(request_id="visual-001", kind="image", prompt="Generated image."),
            )
        )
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


def test_v2_asset_stage_preserves_decision_metadata_and_skips_blocked_requests(
    tmp_path: Path,
) -> None:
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


def test_v2_asset_stage_emits_deep_asset_progress_events(tmp_path: Path) -> None:
    recorder = _ProgressRecorder()
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="episode-001",
        progress=recorder,
    )
    existing_path = context.cache.asset_artifact("image", "visual-existing.png")
    existing_path.parent.mkdir(parents=True)
    existing_path.write_bytes(b"existing")
    import_source = context.project.root / "media" / "selected.png"
    import_source.parent.mkdir(parents=True)
    import_source.write_bytes(b"selected")
    cached_path = context.cache.asset_artifact("image", "visual-cache.png")
    cached_path.write_bytes(b"cached")
    state = PipelineState(
        assets=AssetPlan(
            requests=(
                AssetRequest(request_id="visual-existing", kind="image", scene_id="scene-000"),
                AssetRequest(
                    request_id="visual-import",
                    kind="image",
                    scene_id="scene-001",
                    metadata={
                        "clip_id": "clip-001",
                        "source_path": import_source.as_posix(),
                        "asset_decision_id": "asset-decision-001",
                        "asset_decision_kind": "import",
                    },
                ),
                AssetRequest(
                    request_id="visual-cache",
                    kind="image",
                    scene_id="scene-002",
                    metadata={
                        "asset_decision_id": "asset-decision-002",
                        "asset_decision_kind": "cache",
                    },
                ),
                AssetRequest(
                    request_id="visual-generate",
                    kind="image",
                    scene_id="scene-003",
                    prompt="Elijah waits by a dry brook with a restrained documentary composition.",
                    metadata={
                        "clip_id": "clip-003",
                        "reference_images": (
                            "characters/elijah/front.png",
                            "characters/elijah/profile.png",
                        ),
                        "visible_characters": ("elijah",),
                        "asset_decision_id": "asset-decision-003",
                        "asset_decision_kind": "generate",
                    },
                ),
                AssetRequest(
                    request_id="visual-blocked",
                    kind="image",
                    scene_id="scene-004",
                    metadata={
                        "asset_decision_id": "asset-decision-004",
                        "asset_decision_kind": "blocked",
                        "asset_decision_reason": "Explicit user media is missing.",
                        "blocked": True,
                    },
                ),
            ),
            assets=(
                AssetRef(
                    asset_id="visual-existing",
                    kind="image",
                    path=context.project.relative_path(existing_path),
                    scene_id="scene-000",
                    metadata={"provider": "prior_run"},
                ),
            ),
        ),
        asset_decisions=AssetDecisionPlan(
            decisions=(
                AssetDecision(
                    "asset-decision-001",
                    "visual-import",
                    "import",
                    "image",
                    "Use selected image.",
                    source_path=import_source.as_posix(),
                ),
                AssetDecision(
                    "asset-decision-002", "visual-cache", "cache", "image", "Reuse cached output."
                ),
                AssetDecision(
                    "asset-decision-003",
                    "visual-generate",
                    "generate",
                    "image",
                    "No suitable media exists.",
                    estimated_cost=0.04,
                ),
                AssetDecision(
                    "asset-decision-004",
                    "visual-blocked",
                    "blocked",
                    "image",
                    "Explicit user media is missing.",
                ),
            )
        ),
    )

    result = AssetStage(provider=DeterministicImageProvider()).run(context, state)

    assert result.assets is not None
    assert [event.event_type for event in recorder.events].count("asset_request_started") == 3
    assert [event.event_type for event in recorder.events].count("asset_request_finished") == 3
    assert [event.event_type for event in recorder.events].count("asset_request_skipped") == 2
    finished = {
        event.metadata["request_id"]: event.metadata
        for event in recorder.events
        if event.event_type == "asset_request_finished"
    }
    assert finished["visual-import"]["action"] == "import"
    assert finished["visual-import"]["imported"] is True
    assert finished["visual-cache"]["action"] == "cache"
    assert finished["visual-cache"]["cached"] is True
    assert finished["visual-generate"]["action"] == "generate"
    assert finished["visual-generate"]["placeholder"] is True
    started_generate = [
        event.metadata
        for event in recorder.events
        if event.event_type == "asset_request_started"
        and event.metadata["request_id"] == "visual-generate"
    ][0]
    assert started_generate["clip_id"] == "clip-003"
    assert started_generate["reference_image_count"] == 2
    assert started_generate["decision_estimated_cost"] == 0.04
    assert started_generate["prompt_preview"].startswith("Elijah waits by a dry brook")
    skipped = {
        event.metadata["request_id"]: event.metadata
        for event in recorder.events
        if event.event_type == "asset_request_skipped"
    }
    assert skipped["visual-existing"]["reason"] == "already_resolved"
    assert skipped["visual-blocked"]["action"] == "blocked"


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
                    metadata={"reference_images": ("characters/viewer.png",)},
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


def test_v2_asset_stage_preserves_real_images_before_motion(tmp_path: Path) -> None:
    Image = pytest.importorskip("PIL.Image")

    class _SquareImageProvider:
        name = "square_image_provider"

        def output_suffix(self, request: AssetRequest) -> str:
            return ".png"

        def generate(self, request: AssetRequest, output_path: Path) -> AssetRef:
            output_path.parent.mkdir(parents=True, exist_ok=True)
            Image.new("RGB", (256, 256), (12, 40, 80)).save(output_path)
            return AssetRef(
                asset_id=request.request_id,
                kind=request.kind,
                path=output_path.as_posix(),
                scene_id=request.scene_id,
                beat_id=request.beat_id,
                width=256,
                height=256,
                metadata={"provider": self.name, "placeholder": False},
            )

    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="episode-001",
        settings={"motion": {"depthflow": {"width": 1920, "height": 1080}}},
    )
    state = PipelineState(
        assets=AssetPlan(
            requests=(
                AssetRequest(
                    request_id="visual-001",
                    kind="image",
                    scene_id="scene-001",
                    beat_id="clip-001",
                ),
            )
        )
    )

    result = AssetStage(provider=_SquareImageProvider()).run(context, state)

    assert result.assets is not None
    asset = result.assets.assets[0]
    image_path = context.project.root / asset.path
    with Image.open(image_path) as preserved:
        assert preserved.size == (256, 256)
    assert asset.width == 256
    assert asset.height == 256
    assert asset.metadata["image_inspected"] is True
    assert asset.metadata["image_normalized"] is False
    assert asset.metadata["image_original_width"] == 256
    assert asset.metadata["image_original_height"] == 256
    assert "image_normalization_mode" not in asset.metadata


def test_v2_asset_stage_blocks_visual_image_output_size_mismatch(tmp_path: Path) -> None:
    Image = pytest.importorskip("PIL.Image")
    from obify.pipeline.stages.prepare.asset_stage import AssetDimensionError

    class _SquareImageProvider:
        name = "square_image_provider"

        def output_suffix(self, request: AssetRequest) -> str:
            return ".png"

        def generate(self, request: AssetRequest, output_path: Path) -> AssetRef:
            output_path.parent.mkdir(parents=True, exist_ok=True)
            Image.new("RGB", (256, 256), (20, 40, 80)).save(output_path)
            return AssetRef(
                asset_id=request.request_id,
                kind=request.kind,
                path=output_path.as_posix(),
                scene_id=request.scene_id,
                beat_id=request.beat_id,
                width=256,
                height=256,
                metadata={"provider": self.name},
            )

    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={
            "output_spec": {
                "width": 1920,
                "height": 1080,
                "aspect": "landscape",
                "quality": "2k",
                "fps": 30,
            }
        },
    )
    state = PipelineState(
        assets=AssetPlan(
            requests=(
                AssetRequest(
                    request_id="visual-001",
                    kind="image",
                    prompt="A dry brook",
                    scene_id="scene-001",
                ),
            )
        )
    )

    with pytest.raises(AssetDimensionError, match="expected aspect 1920:1080"):
        AssetStage(provider=_SquareImageProvider()).run(context, state)


def test_v2_asset_stage_reuses_same_aspect_visual_when_quality_changes(tmp_path: Path) -> None:
    Image = pytest.importorskip("PIL.Image")

    class _ExplodingImageProvider:
        name = "exploding_image_provider"

        def output_suffix(self, request: AssetRequest) -> str:
            return ".png"

        def generate(self, request: AssetRequest, output_path: Path) -> AssetRef:
            raise AssertionError("same-aspect visual should be reused, not regenerated")

    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={
            "output_spec": {
                "width": 1920,
                "height": 1080,
                "aspect": "landscape",
                "quality": "2k",
                "fps": 30,
            }
        },
    )
    image_path = context.project.root / "cache" / "assets" / "image" / "visual-001.png"
    image_path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (1280, 720), (20, 40, 80)).save(image_path)
    state = PipelineState(
        assets=AssetPlan(
            requests=(
                AssetRequest(
                    request_id="visual-001",
                    kind="image",
                    prompt="A dry brook",
                    scene_id="scene-001",
                ),
            ),
            assets=(
                AssetRef(
                    asset_id="visual-001",
                    kind="image",
                    path="cache/assets/image/visual-001.png",
                    scene_id="scene-001",
                    width=1280,
                    height=720,
                ),
            ),
        )
    )

    result = AssetStage(provider=_ExplodingImageProvider()).run(context, state)

    assert result.assets is not None
    assert len(result.assets.assets) == 1
    assert result.assets.assets[0].width == 1280
    assert result.assets.assets[0].height == 720
    assert result.assets.metadata["generated_asset_count"] == 0
    assert result.assets.metadata["output_same_aspect_reused_asset_count"] == 1
    assert result.assets.metadata["output_aspect_stale_asset_count"] == 0


def test_v2_asset_stage_regenerates_visual_when_aspect_changes(tmp_path: Path) -> None:
    Image = pytest.importorskip("PIL.Image")
    calls: list[str] = []

    class _LandscapeImageProvider:
        name = "landscape_image_provider"

        def output_suffix(self, request: AssetRequest) -> str:
            return ".png"

        def generate(self, request: AssetRequest, output_path: Path) -> AssetRef:
            calls.append(request.request_id)
            output_path.parent.mkdir(parents=True, exist_ok=True)
            Image.new("RGB", (1920, 1080), (20, 40, 80)).save(output_path)
            return AssetRef(
                asset_id=request.request_id,
                kind=request.kind,
                path=output_path.as_posix(),
                scene_id=request.scene_id,
                beat_id=request.beat_id,
                width=1920,
                height=1080,
                metadata={"provider": self.name},
            )

    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={
            "output_spec": {
                "width": 1920,
                "height": 1080,
                "aspect": "landscape",
                "quality": "2k",
                "fps": 30,
            }
        },
    )
    image_path = context.project.root / "cache" / "assets" / "image" / "visual-001.png"
    image_path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (1024, 1024), (80, 40, 20)).save(image_path)
    state = PipelineState(
        assets=AssetPlan(
            requests=(
                AssetRequest(
                    request_id="visual-001",
                    kind="image",
                    prompt="A dry brook",
                    scene_id="scene-001",
                ),
            ),
            assets=(
                AssetRef(
                    asset_id="visual-001",
                    kind="image",
                    path="cache/assets/image/visual-001.png",
                    scene_id="scene-001",
                    width=1024,
                    height=1024,
                ),
            ),
        )
    )

    result = AssetStage(provider=_LandscapeImageProvider()).run(context, state)

    assert calls == ["visual-001"]
    assert result.assets is not None
    assert result.assets.assets[0].width == 1920
    assert result.assets.assets[0].height == 1080
    assert result.assets.metadata["generated_asset_count"] == 1
    assert result.assets.metadata["output_same_aspect_reused_asset_count"] == 0
    assert result.assets.metadata["output_aspect_stale_asset_count"] == 1


def test_v2_asset_stage_preserves_thumbnail_dimensions(tmp_path: Path) -> None:
    Image = pytest.importorskip("PIL.Image")

    class _ThumbnailProvider:
        name = "thumbnail_provider"

        def output_suffix(self, request: AssetRequest) -> str:
            return ".png"

        def generate(self, request: AssetRequest, output_path: Path) -> AssetRef:
            output_path.parent.mkdir(parents=True, exist_ok=True)
            Image.new("RGB", (1024, 1024), (70, 20, 20)).save(output_path)
            return AssetRef(
                asset_id=request.request_id,
                kind=request.kind,
                path=output_path.as_posix(),
                width=1024,
                height=1024,
                metadata={"provider": self.name, "placeholder": False},
            )

    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="episode-001")
    state = PipelineState(
        assets=AssetPlan(
            requests=(
                AssetRequest(
                    request_id="thumbnail-01",
                    kind="image",
                    metadata={
                        "publish_thumbnail": True,
                        "width": 1280,
                        "height": 720,
                    },
                ),
            )
        )
    )

    result = AssetStage(provider=_ThumbnailProvider()).run(context, state)

    assert result.assets is not None
    asset = result.assets.assets[0]
    with Image.open(context.project.root / asset.path) as preserved:
        assert preserved.size == (1024, 1024)
    assert asset.width == 1024
    assert asset.height == 1024
    assert asset.metadata["image_inspected"] is True
    assert asset.metadata["image_normalized"] is False


def test_v2_asset_stage_reuses_existing_asset_for_reference_bound_request(tmp_path: Path) -> None:
    class _ProviderThatMustNotRun:
        name = "fal"

        def output_suffix(self, request: AssetRequest) -> str:
            return ".png"

        def generate(self, request: AssetRequest, output_path: Path) -> AssetRef:
            raise AssertionError("provider should not run when cache output exists")

    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="episode-001")
    cached = context.cache.asset_artifact("image", "visual-044.png")
    cached.parent.mkdir(parents=True)
    cached.write_bytes(b"prompt-only")
    state = PipelineState(
        assets=AssetPlan(
            requests=(
                AssetRequest(
                    request_id="visual-044",
                    kind="image",
                    scene_id="scene-001",
                    metadata={"reference_images": ("characters/viewer.png",)},
                ),
            ),
            assets=(
                AssetRef(
                    asset_id="visual-044",
                    kind="image",
                    path=context.project.relative_path(cached),
                    scene_id="scene-001",
                    metadata={
                        "provider": "fal",
                        "reference_image_count": 0,
                        "reference_model_used": False,
                    },
                ),
            ),
        )
    )

    result = AssetStage(provider=_ProviderThatMustNotRun()).run(context, state)

    assert result.assets is not None
    assert result.assets.assets[0].metadata["reference_image_count"] == 0
    assert cached.read_bytes() == b"prompt-only"
    assert result.assets.metadata["stale_asset_ref_count"] == 0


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
            segments=(
                ScriptSegment(segment_id="seg-001", scene_id="scene-001", text="Cached narration."),
            ),
        )
    )

    result = VoiceoverStage(provider=_VoiceProviderThatMustNotRun()).run(context, state)

    assert result.timing is not None
    assert result.timing.voiceover is not None
    assert result.timing.voiceover.path == "cache/assets/voiceover/voiceover.fake.txt"
    assert result.timing.voiceover.metadata["cached"] is True
    assert result.timing.voiceover.metadata["cache_policy"] == "reuse_existing_output"
    assert result.artifact_registry.get("voiceover-main") is not None


def test_v2_voiceover_stage_regenerates_when_persisted_voiceover_file_is_missing(
    tmp_path: Path,
) -> None:
    class _RegeneratingVoiceProvider:
        name = "paid_voice"
        voice_id = "voice-123"

        def __init__(self) -> None:
            self.calls = 0

        def output_suffix(self) -> str:
            return ".fake.txt"

        def synthesize(self, script: ScriptPlan, output_path: Path) -> VoiceoverPlan:
            self.calls += 1
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_text("Regenerated narration.\n", encoding="utf-8")
            return VoiceoverPlan(
                asset_id="voiceover-main",
                path=output_path.as_posix(),
                duration_sec=2.0,
                provider=self.name,
                voice_id=self.voice_id,
            )

    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    missing_path = "cache/assets/voiceover/voiceover.fake.txt"
    provider = _RegeneratingVoiceProvider()
    state = PipelineState(
        script=ScriptPlan(
            title="Missing Cached Voiceover",
            segments=(
                ScriptSegment(
                    segment_id="seg-001",
                    scene_id="scene-001",
                    text="Regenerated narration.",
                ),
            ),
        ),
        timing=TimingPlan(
            duration_sec=99.0,
            source="voiceover",
            voiceover=VoiceoverPlan(
                asset_id="voiceover-main",
                path=missing_path,
                duration_sec=99.0,
                provider="paid_voice",
                voice_id="voice-123",
            ),
        ),
    )

    result = VoiceoverStage(provider=provider).run(context, state)

    assert provider.calls == 1
    assert result.require_timing().voiceover is not None
    assert result.require_timing().voiceover.duration_sec == 2.0
    assert (
        context.project.resolve(result.require_timing().voiceover.path).read_text(encoding="utf-8")
        == "Regenerated narration.\n"
    )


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
    output_path = (
        tmp_path
        / "episode-001"
        / "cache"
        / "assets"
        / "image"
        / f"visual-001{provider.output_suffix(request)}"
    )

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
    output_path = (
        tmp_path
        / "episode-001"
        / "cache"
        / "assets"
        / "video"
        / f"visual-001{provider.output_suffix(request)}"
    )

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


def test_v2_imported_image_provider_falls_back_without_valid_source(tmp_path: Path) -> None:
    request = AssetRequest(
        request_id="visual-001",
        kind="image",
        scene_id="scene-001",
        metadata={"source_path": str(tmp_path / "missing.jpg")},
    )
    provider = ImportedImageProvider()
    output_path = (
        tmp_path
        / "episode-001"
        / "cache"
        / "assets"
        / "image"
        / f"visual-001{provider.output_suffix(request)}"
    )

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
    output_path = (
        tmp_path
        / "episode-001"
        / "cache"
        / "assets"
        / "video"
        / f"visual-001{provider.output_suffix(request)}"
    )

    asset = provider.generate(request, output_path)

    assert output_path.name == "visual-001.placeholder.txt"
    assert "asset_request_id: visual-001" in output_path.read_text(encoding="utf-8")
    assert asset.metadata["provider"] == "imported_video"
    assert asset.metadata["fallback_provider"] == "placeholder_video"
    assert asset.metadata["import_fallback_reason"] == "source_unavailable_or_unsupported"
    assert asset.metadata["placeholder"] is True


def test_v2_production_mode_policy_prefers_safe_ffmpeg_defaults() -> None:
    policy = production_policy_for_options(
        ProductionPipelineOptions(production_mode="ffmpeg"), renderers={}
    )

    assert policy.mode == "ffmpeg"
    assert policy.available_renderers == ("ffmpeg",)
    assert policy.unavailable_renderer_policy == "fallback"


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


def test_v2_ffmpeg_renderer_normalizes_timed_clips_before_concat(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project = tmp_path / "episode-001"
    clip_a = project / "cache" / "motion" / "clips" / "clip-a.motion.mp4"
    clip_b = project / "cache" / "motion" / "clips" / "clip-b.motion.mp4"
    clip_a.parent.mkdir(parents=True, exist_ok=True)
    clip_a.write_bytes(b"fake clip a")
    clip_b.write_bytes(b"fake clip b")
    job = RenderJob(
        job_id="render-scene-001",
        renderer="ffmpeg",
        scene_id="scene-001",
        output_path="cache/renders/scene-001.ffmpeg.mp4",
        duration_sec=8.0,
        input_asset_ids=("motion:clip-a", "motion:clip-b"),
        status="ready",
        metadata={
            "output_spec": {
                "width": 1920,
                "height": 1080,
                "aspect": "landscape",
                "quality": "2k",
                "fps": 30,
            },
            "timed_clips": (
                {
                    "asset_id": "motion:clip-a",
                    "clip_id": "clip-a",
                    "start_sec": 0.0,
                    "end_sec": 4.0,
                },
                {
                    "asset_id": "motion:clip-b",
                    "clip_id": "clip-b",
                    "start_sec": 4.0,
                    "end_sec": 8.0,
                },
            ),
        },
    )
    commands: list[list[str]] = []

    class _Completed:
        returncode = 0
        stderr = ""

    def _fake_run(cmd, capture_output, text):
        commands.append(cmd)
        Path(cmd[-1]).parent.mkdir(parents=True, exist_ok=True)
        Path(cmd[-1]).write_bytes(b"fake mp4")
        return _Completed()

    monkeypatch.setattr("obify.renderers.ffmpeg.v2.subprocess.run", _fake_run)
    renderer = FFmpegV2Renderer(ffmpeg_exe="ffmpeg-test")
    request = RenderJobRequest(
        job=job,
        context=RendererContext(
            project_root=project,
            artifacts={"motion:clip-a": clip_a, "motion:clip-b": clip_b},
        ),
    )

    result = renderer.render_job(request)

    assert result.success is True
    filter_complex = commands[0][commands[0].index("-filter_complex") + 1]
    assert filter_complex.count("scale=1920:1080:force_original_aspect_ratio=increase") == 2
    assert filter_complex.count("crop=1920:1080") == 2
    assert "concat=n=2:v=1:a=0" in filter_complex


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


def test_v2_motion_render_stage_executes_requests_and_registers_artifacts(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    image_path = context.project.root / "cache" / "assets" / "image" / "visual-001.png"
    image_path.parent.mkdir(parents=True)
    image_path.write_bytes(b"png")
    calls: list[str] = []

    class _FakeMotionProvider:
        def render(self, request: MotionProviderRequest) -> MotionProviderResult:
            calls.append(request.clip_id)
            output_path = context.project.resolve(request.output_path)
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_bytes(b"motion mp4")
            return MotionProviderResult(
                request_id=request.request_id,
                clip_id=request.clip_id,
                provider=request.provider,
                output_path=request.output_path,
                status="rendered",
                duration_sec=request.duration_sec,
                report_path="cache/motion/provider/clip-001.fal.json",
            )

    motion = MotionPlan(
        provider="fal",
        clips=(
            MotionClip(
                clip_id="clip-001",
                source_asset_id="visual-001",
                provider="fal",
                output_path="cache/motion/clips/clip-001.motion.mp4",
                start_sec=0.0,
                end_sec=4.0,
                duration_sec=4.0,
                motion_intent="slow push",
                params={"model": "fal-model", "prompt": "slow push"},
            ),
        ),
        requests=(
            MotionProviderRequest(
                request_id="motion-request-001",
                clip_id="clip-001",
                provider="fal",
                source_path="cache/assets/image/visual-001.png",
                output_path="cache/motion/clips/clip-001.motion.mp4",
                duration_sec=4.0,
                params={"model": "fal-model", "prompt": "slow push"},
                metadata={"source_asset_id": "visual-001", "scene_id": "scene-001"},
            ),
        ),
    )

    result = MotionRenderStage(providers={"fal": _FakeMotionProvider()}, execute=True).run(
        context,
        PipelineState(motion=motion),
    )

    assert calls == ["clip-001"]
    assert result.motion is not None
    assert result.motion.clips[0].status == "rendered"
    assert result.motion.results[0].status == "rendered"
    artifact = result.artifact_registry.get("motion:clip-001")
    assert artifact is not None
    assert artifact.kind == "motion"
    assert artifact.path.read_bytes() == b"motion mp4"


def test_v2_render_stage_prefers_rendered_motion_clips_for_timed_images(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    image_path = context.project.root / "cache" / "assets" / "image" / "visual-001.png"
    motion_path = context.project.root / "cache" / "motion" / "clips" / "clip-001.motion.mp4"
    image_path.parent.mkdir(parents=True)
    motion_path.parent.mkdir(parents=True)
    image_path.write_bytes(b"png")
    motion_path.write_bytes(b"motion mp4")
    state = (
        PipelineState(
            scenes=(
                ScenePlan(
                    scene_id="scene-001",
                    title="Opening",
                    narration="A quiet opening.",
                    metadata={"start_sec": 0.0},
                ),
            ),
            timing=TimingPlan(duration_sec=4.0),
            clips=ClipPlan(
                clips=(
                    Clip(
                        clip_id="clip-001",
                        scene_id="scene-001",
                        start_sec=0.0,
                        end_sec=4.0,
                        visual_brief="phone on desk",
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
                        metadata={"clip_id": "clip-001"},
                    ),
                )
            ),
            motion=MotionPlan(
                provider="fal",
                clips=(
                    MotionClip(
                        clip_id="clip-001",
                        source_asset_id="visual-001",
                        provider="fal",
                        output_path="cache/motion/clips/clip-001.motion.mp4",
                        start_sec=0.0,
                        end_sec=4.0,
                        duration_sec=4.0,
                        motion_intent="slow push",
                        status="rendered",
                    ),
                ),
                results=(
                    MotionProviderResult(
                        request_id="motion-request-001",
                        clip_id="clip-001",
                        provider="fal",
                        output_path="cache/motion/clips/clip-001.motion.mp4",
                        status="rendered",
                        duration_sec=4.0,
                    ),
                ),
            ),
        )
        .with_registered_artifact(
            ArtifactRef(
                artifact_id="visual-001",
                path=image_path,
                kind="image",
                stage="assets",
            )
        )
        .with_registered_artifact(
            ArtifactRef(
                artifact_id="motion:clip-001",
                path=motion_path,
                kind="motion",
                stage="motion_render",
            )
        )
    )

    result = RenderStage(renderers={"ffmpeg": FakeV2Renderer()}, execute=False).run(context, state)

    assert result.render is not None
    job = result.render.jobs[0]
    timed_clip = job.metadata["timed_clips"][0]
    assert timed_clip["asset_id"] == "motion:clip-001"
    assert timed_clip["source_asset_id"] == "visual-001"
    assert timed_clip["render_source"] == "motion"
    assert "motion:clip-001" in job.input_asset_ids
    assert job.metadata["motion_clip_count"] == 1


def test_v2_motion_quality_stage_persists_passed_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from obify.pipeline.stages.render import motion_quality_stage as motion_quality_module

    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    motion_path = context.project.root / "cache" / "motion" / "clips" / "clip-001.motion.mp4"
    report_path = context.project.root / "cache" / "motion" / "provider" / "clip-001.fal.json"
    motion_path.parent.mkdir(parents=True)
    report_path.parent.mkdir(parents=True)
    motion_path.write_bytes(b"motion mp4")
    report_path.write_text("{}", encoding="utf-8")

    def _fake_inspect(path: Path, **kwargs) -> MotionOutputInspection:
        return MotionOutputInspection(
            status="passed",
            path=path,
            duration_sec=4.0,
            width=1920,
            height=1080,
            has_video=True,
            black_frame_ratio=0.0,
        )

    monkeypatch.setattr(motion_quality_module, "inspect_motion_output", _fake_inspect)
    state = PipelineState(
        motion=MotionPlan(
            provider="fal",
            clips=(
                MotionClip(
                    clip_id="clip-001",
                    source_asset_id="visual-001",
                    provider="fal",
                    output_path="cache/motion/clips/clip-001.motion.mp4",
                    start_sec=0.0,
                    end_sec=4.0,
                    duration_sec=4.0,
                    motion_intent="slow push",
                    status="rendered",
                ),
            ),
            results=(
                MotionProviderResult(
                    request_id="motion-request-001",
                    clip_id="clip-001",
                    provider="fal",
                    output_path="cache/motion/clips/clip-001.motion.mp4",
                    status="rendered",
                    duration_sec=4.0,
                    report_path="cache/motion/provider/clip-001.fal.json",
                ),
            ),
        )
    )

    result = MotionQualityStage(enforce=True).run(context, state)

    assert result.motion is not None
    assert result.motion.quality is not None
    assert result.motion.quality.status == "passed"
    report = json.loads(context.cache.plan_artifact("motion-quality").read_text(encoding="utf-8"))
    assert report["status"] == "passed"
    assert report["metadata"]["checked_count"] == 1


def test_v2_motion_quality_stage_blocks_failed_motion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from obify.pipeline.stages.render import motion_quality_stage as motion_quality_module

    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    motion_path = context.project.root / "cache" / "motion" / "clips" / "clip-001.motion.mp4"
    motion_path.parent.mkdir(parents=True)
    motion_path.write_bytes(b"motion mp4")

    def _fake_inspect(path: Path, **kwargs) -> MotionOutputInspection:
        return MotionOutputInspection(
            status="failed",
            path=path,
            duration_sec=1.0,
            width=1920,
            height=1080,
            has_video=True,
            issues=("duration_mismatch",),
        )

    monkeypatch.setattr(motion_quality_module, "inspect_motion_output", _fake_inspect)
    state = PipelineState(
        motion=MotionPlan(
            provider="fal",
            clips=(
                MotionClip(
                    clip_id="clip-001",
                    source_asset_id="visual-001",
                    provider="fal",
                    output_path="cache/motion/clips/clip-001.motion.mp4",
                    start_sec=0.0,
                    end_sec=4.0,
                    duration_sec=4.0,
                    motion_intent="slow push",
                    status="rendered",
                ),
            ),
            results=(
                MotionProviderResult(
                    request_id="motion-request-001",
                    clip_id="clip-001",
                    provider="fal",
                    output_path="cache/motion/clips/clip-001.motion.mp4",
                    status="rendered",
                    duration_sec=4.0,
                ),
            ),
        )
    )

    with pytest.raises(MotionQualityStageError, match="clip-001"):
        MotionQualityStage(enforce=True).run(context, state)

    report = json.loads(context.cache.plan_artifact("motion-quality").read_text(encoding="utf-8"))
    assert report["status"] == "failed"
    assert report["failed_clip_ids"] == ["clip-001"]


def test_v2_motion_quality_inspects_depthflow_provider_report(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from obify.motion import quality as motion_quality_module

    output_path = tmp_path / "clip-001.motion.mp4"
    report_path = tmp_path / "clip-001.depthflow.json"
    output_path.write_bytes(b"mp4")
    report_path.write_text(
        json.dumps(
            {
                "provider": "depthflow",
                "request_id": "motion-request-001",
                "clip_id": "clip-001",
                "duration_sec": 4.0,
                "returncode": 1,
                "command": ["depthflow", "input", "--image", "source.png"],
                "raw_output_path": (tmp_path / "missing-raw.mp4").as_posix(),
                "duration_fit": {"operation": "fake_fit"},
            }
        ),
        encoding="utf-8",
    )

    monkeypatch.setattr(
        motion_quality_module,
        "_probe_media",
        lambda _path, *, ffprobe_exe: {
            "format": {"duration": "4.0"},
            "streams": [{"codec_type": "video", "width": 1920, "height": 1080}],
        },
    )
    monkeypatch.setattr(motion_quality_module, "_black_frame_ratio", lambda *_args, **_kwargs: 0.0)

    inspection = motion_quality_module.inspect_motion_output(
        output_path,
        expected_duration_sec=4.0,
        provider_report_path=report_path,
    )

    assert inspection.status == "failed"
    assert "provider_command_failed" in inspection.issues
    assert "missing_depthflow_raw_output" not in inspection.issues
    assert inspection.metadata is not None
    assert inspection.metadata["provider_report"]["provider"] == "depthflow"
    assert inspection.metadata["provider_report"]["returncode"] == 1


def test_v2_motion_quality_flags_rendered_but_visually_static_clip(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from obify.motion import quality as motion_quality_module

    output_path = tmp_path / "clip-001.motion.mp4"
    output_path.write_bytes(b"mp4")
    monkeypatch.setattr(
        motion_quality_module,
        "_probe_media",
        lambda _path, *, ffprobe_exe: {
            "format": {"duration": "4.0"},
            "streams": [{"codec_type": "video", "width": 1920, "height": 1080}],
        },
    )
    monkeypatch.setattr(motion_quality_module, "_black_frame_ratio", lambda *_args, **_kwargs: 0.0)
    monkeypatch.setattr(
        motion_quality_module,
        "_motion_change_metrics",
        lambda *_args, **_kwargs: {"mean_abs_diff": 0.01, "changed_pixel_ratio": 0.005},
    )

    inspection = motion_quality_module.inspect_motion_output(output_path, expected_duration_sec=4.0)

    assert inspection.status == "failed"
    assert "low_motion_change" in inspection.issues
    assert inspection.metadata is not None
    assert inspection.metadata["motion_change"]["mean_abs_diff"] == 0.01


def test_v2_motion_render_stage_reuses_matching_cached_motion_result(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    image_path = context.project.root / "cache" / "assets" / "image" / "visual-001.png"
    image_path.parent.mkdir(parents=True)
    image_path.write_bytes(b"png")
    calls: list[str] = []

    class _FakeMotionProvider:
        def render(self, request: MotionProviderRequest) -> MotionProviderResult:
            calls.append(request.clip_id)
            output_path = context.project.resolve(request.output_path)
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_bytes(b"motion mp4")
            return MotionProviderResult(
                request_id=request.request_id,
                clip_id=request.clip_id,
                provider=request.provider,
                output_path=request.output_path,
                status="rendered",
                duration_sec=request.duration_sec,
            )

    request = MotionProviderRequest(
        request_id="motion-request-001",
        clip_id="clip-001",
        provider="fal",
        source_path="cache/assets/image/visual-001.png",
        output_path="cache/motion/clips/clip-001.motion.mp4",
        duration_sec=4.0,
        params={"model": "fal-model", "prompt": "slow push"},
        metadata={"source_asset_id": "visual-001", "scene_id": "scene-001"},
    )
    motion = MotionPlan(
        provider="fal",
        clips=(
            MotionClip(
                clip_id="clip-001",
                source_asset_id="visual-001",
                provider="fal",
                output_path=request.output_path,
                start_sec=0.0,
                end_sec=4.0,
                duration_sec=4.0,
                motion_intent="slow push",
                params=request.params,
            ),
        ),
        requests=(request,),
    )
    stage = MotionRenderStage(providers={"fal": _FakeMotionProvider()}, execute=True)

    first = stage.run(context, PipelineState(motion=motion))
    second = stage.run(context, first)

    assert calls == ["clip-001"]
    assert second.motion is not None
    assert second.motion.results[0].metadata["motion_cache"]["status"] == "reused"
    assert second.motion.metadata["motion_render_reused_count"] == 1
    assert second.motion.metadata["motion_render_new_count"] == 0


def test_v2_motion_render_stage_reuses_cache_when_output_quality_changes(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    image_path = context.project.root / "cache" / "assets" / "image" / "visual-001.png"
    image_path.parent.mkdir(parents=True)
    image_path.write_bytes(b"png")
    calls: list[dict[str, object]] = []

    class _FakeMotionProvider:
        def render(self, request: MotionProviderRequest) -> MotionProviderResult:
            calls.append(dict(request.params))
            output_path = context.project.resolve(request.output_path)
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_bytes(b"motion mp4")
            return MotionProviderResult(
                request_id=request.request_id,
                clip_id=request.clip_id,
                provider=request.provider,
                output_path=request.output_path,
                status="rendered",
                duration_sec=request.duration_sec,
            )

    original_request = MotionProviderRequest(
        request_id="motion-request-001",
        clip_id="clip-001",
        provider="fal",
        source_path="cache/assets/image/visual-001.png",
        output_path="cache/motion/clips/clip-001.motion.mp4",
        duration_sec=4.0,
        params={
            "model": "fal-model",
            "prompt": "slow push",
            "width": 1920,
            "height": 1080,
            "output_aspect": "landscape",
            "output_quality": "2k",
            "output_size_source": "output_spec",
        },
        metadata={"source_asset_id": "visual-001", "scene_id": "scene-001"},
    )
    smaller_request = replace(
        original_request,
        params={
            "model": "fal-model",
            "prompt": "slow push",
            "width": 1280,
            "height": 720,
            "output_aspect": "landscape",
            "output_quality": "1k",
            "output_size_source": "output_spec",
        },
    )
    motion = MotionPlan(
        provider="fal",
        clips=(
            MotionClip(
                clip_id="clip-001",
                source_asset_id="visual-001",
                provider="fal",
                output_path=original_request.output_path,
                start_sec=0.0,
                end_sec=4.0,
                duration_sec=4.0,
                motion_intent="slow push",
                params=original_request.params,
            ),
        ),
        requests=(original_request,),
    )
    stage = MotionRenderStage(providers={"fal": _FakeMotionProvider()}, execute=True)

    first = stage.run(context, PipelineState(motion=motion))
    second = stage.run(
        context, first.with_motion(replace(first.motion, requests=(smaller_request,)))
    )

    assert calls == [original_request.params]
    assert second.motion is not None
    assert second.motion.results[0].metadata["motion_cache"]["status"] == "reused"
    assert second.motion.metadata["motion_render_reused_count"] == 1


def test_v2_motion_render_stage_rerenders_when_output_aspect_changes(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    image_path = context.project.root / "cache" / "assets" / "image" / "visual-001.png"
    image_path.parent.mkdir(parents=True)
    image_path.write_bytes(b"png")
    calls: list[str] = []

    class _FakeMotionProvider:
        def render(self, request: MotionProviderRequest) -> MotionProviderResult:
            calls.append(str(request.params["output_aspect"]))
            output_path = context.project.resolve(request.output_path)
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_bytes(f"motion {len(calls)}".encode("utf-8"))
            return MotionProviderResult(
                request_id=request.request_id,
                clip_id=request.clip_id,
                provider=request.provider,
                output_path=request.output_path,
                status="rendered",
                duration_sec=request.duration_sec,
            )

    original_request = MotionProviderRequest(
        request_id="motion-request-001",
        clip_id="clip-001",
        provider="fal",
        source_path="cache/assets/image/visual-001.png",
        output_path="cache/motion/clips/clip-001.motion.mp4",
        duration_sec=4.0,
        params={
            "model": "fal-model",
            "prompt": "slow push",
            "width": 1920,
            "height": 1080,
            "output_aspect": "landscape",
            "output_quality": "2k",
        },
        metadata={"source_asset_id": "visual-001", "scene_id": "scene-001"},
    )
    portrait_request = replace(
        original_request,
        params={
            "model": "fal-model",
            "prompt": "slow push",
            "width": 1080,
            "height": 1920,
            "output_aspect": "portrait",
            "output_quality": "2k",
        },
    )
    motion = MotionPlan(
        provider="fal",
        clips=(
            MotionClip(
                clip_id="clip-001",
                source_asset_id="visual-001",
                provider="fal",
                output_path=original_request.output_path,
                start_sec=0.0,
                end_sec=4.0,
                duration_sec=4.0,
                motion_intent="slow push",
                params=original_request.params,
            ),
        ),
        requests=(original_request,),
    )
    stage = MotionRenderStage(providers={"fal": _FakeMotionProvider()}, execute=True)

    first = stage.run(context, PipelineState(motion=motion))
    second = stage.run(
        context, first.with_motion(replace(first.motion, requests=(portrait_request,)))
    )

    assert calls == ["landscape", "portrait"]
    assert second.motion is not None
    assert second.motion.results[0].metadata["motion_cache"]["status"] == "rendered"
    assert second.motion.metadata["motion_render_reused_count"] == 0


def test_v2_motion_render_stage_rerenders_when_cached_provider_report_is_missing(
    tmp_path: Path,
) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    image_path = context.project.root / "cache" / "assets" / "image" / "visual-001.png"
    image_path.parent.mkdir(parents=True)
    image_path.write_bytes(b"png")
    calls: list[str] = []

    class _FakeMotionProvider:
        def render(self, request: MotionProviderRequest) -> MotionProviderResult:
            calls.append(request.clip_id)
            output_path = context.project.resolve(request.output_path)
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_bytes(b"motion mp4")
            report_path = context.project.cache_path(
                "motion", "provider", f"{request.clip_id}.depthflow.json"
            )
            report_path.parent.mkdir(parents=True, exist_ok=True)
            report_path.write_text('{"status":"rendered"}', encoding="utf-8")
            return MotionProviderResult(
                request_id=request.request_id,
                clip_id=request.clip_id,
                provider=request.provider,
                output_path=request.output_path,
                status="rendered",
                duration_sec=request.duration_sec,
                report_path=context.project.relative_path(report_path),
            )

    request = MotionProviderRequest(
        request_id="motion-request-001",
        clip_id="clip-001",
        provider="depthflow",
        source_path="cache/assets/image/visual-001.png",
        output_path="cache/motion/clips/clip-001.motion.mp4",
        duration_sec=4.0,
        params={"camera": {"zoom_start": 1.0, "zoom_end": 1.04}},
        metadata={"source_asset_id": "visual-001", "scene_id": "scene-001"},
    )
    motion = MotionPlan(
        provider="depthflow",
        clips=(
            MotionClip(
                clip_id="clip-001",
                source_asset_id="visual-001",
                provider="depthflow",
                output_path=request.output_path,
                start_sec=0.0,
                end_sec=4.0,
                duration_sec=4.0,
                motion_intent="slow push",
                params=request.params,
            ),
        ),
        requests=(request,),
    )
    stage = MotionRenderStage(providers={"depthflow": _FakeMotionProvider()}, execute=True)

    first = stage.run(context, PipelineState(motion=motion))
    report_path = context.project.resolve(first.motion.results[0].report_path or "")
    report_path.unlink()
    second = stage.run(context, first)

    assert calls == ["clip-001", "clip-001"]
    assert second.motion is not None
    assert second.motion.results[0].metadata["motion_cache"]["status"] == "rendered"
    assert second.motion.metadata["motion_render_reused_count"] == 0
    assert second.motion.metadata["motion_render_new_count"] == 1


def test_v2_motion_render_stage_registers_depthflow_provider_from_settings(tmp_path: Path) -> None:
    from obify.motion.providers import DepthFlowMotionProvider
    from obify.pipeline.stages.render.motion_render_stage import _providers_for_context

    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={
            "motion": {
                "enabled": True,
                "provider": "depthflow",
                "depthflow": {
                    "exe": "custom-depthflow",
                    "timeout_sec": 42,
                },
            }
        },
    )

    providers = _providers_for_context(context, providers=None)

    assert "depthflow" in providers
    assert "fal" in providers
    depthflow = providers["depthflow"]
    assert isinstance(depthflow, DepthFlowMotionProvider)
    assert depthflow.executable == "custom-depthflow"
    assert depthflow.timeout_sec == 42


def test_v2_depthflow_preset_registry_exposes_approved_safe_moves() -> None:
    from obify.motion.providers import (
        DEPTHFLOW_RENDER_DEFAULTS,
        depthflow_preset_guidance,
        depthflow_preset_names,
        resolve_depthflow_preset,
        resolve_depthflow_preset_camera,
    )

    names = depthflow_preset_names()
    guidance = depthflow_preset_guidance()
    camera = resolve_depthflow_preset_camera("subject_focus_push")

    assert names == (
        "subject_focus_push",
        "horizontal_parallax",
        "vertical_parallax",
        "slow_reveal_push",
        "ambient_depth_drift",
        "diagonal_parallax",
        "pressure_drift_push",
        "breathing_depth_sway",
        "orbital_parallax",
    )
    assert guidance[0] == {
        "name": "subject_focus_push",
        "description": resolve_depthflow_preset("subject_focus_push").description,
        "render_mode": "depth_scene",
    }
    assert camera == {}
    assert resolve_depthflow_preset("subject_focus_push").render == {}
    assert DEPTHFLOW_RENDER_DEFAULTS == {
        "ssaa": 1.5,
        "quality": 0.65,
        "encoder_preset": "slow",
    }
    assert (
        resolve_depthflow_preset("subject_focus_push").render_settings == DEPTHFLOW_RENDER_DEFAULTS
    )
    subject = resolve_depthflow_preset("subject_focus_push")
    parallax = resolve_depthflow_preset("horizontal_parallax")
    vertical = resolve_depthflow_preset("vertical_parallax")
    reveal = resolve_depthflow_preset("slow_reveal_push")
    drift = resolve_depthflow_preset("ambient_depth_drift")
    diagonal = resolve_depthflow_preset("diagonal_parallax")
    pressure = resolve_depthflow_preset("pressure_drift_push")
    sway = resolve_depthflow_preset("breathing_depth_sway")
    orbital = resolve_depthflow_preset("orbital_parallax")
    assert subject.scene is None
    assert subject.scene_name == "subject_focus_push"
    assert parallax.scene is None
    assert parallax.scene_name == "horizontal_parallax"
    assert vertical.scene is None
    assert vertical.scene_name == "vertical_parallax"
    assert reveal.scene is None
    assert reveal.scene_name == "slow_reveal_push"
    assert drift.scene is None
    assert drift.scene_name == "ambient_depth_drift"
    assert diagonal.scene is None
    assert diagonal.scene_name == "diagonal_parallax"
    assert pressure.scene is None
    assert pressure.scene_name == "pressure_drift_push"
    assert sway.scene is None
    assert sway.scene_name == "breathing_depth_sway"
    assert orbital.scene is None
    assert orbital.scene_name == "orbital_parallax"
    renderer_source = Path("src/obify/motion/providers/depthflow/scene_renderer.py").read_text(
        encoding="utf-8"
    )
    for name in names:
        assert f'"{name}"' not in renderer_source
    assert "def _move_t(" in renderer_source
    assert "_RENDER_DURATION_SEC = max(0.1, float(args.duration))" in renderer_source
    assert not Path("src/obify/motion/providers/depthflow/scene_ids.py").exists()


def test_v2_depthflow_preset_registry_rejects_removed_presets() -> None:
    from obify.motion.providers import (
        DepthFlowPresetError,
        depthflow_preset_names,
        resolve_depthflow_preset,
    )

    assert depthflow_preset_names() == (
        "subject_focus_push",
        "horizontal_parallax",
        "vertical_parallax",
        "slow_reveal_push",
        "ambient_depth_drift",
        "diagonal_parallax",
        "pressure_drift_push",
        "breathing_depth_sway",
        "orbital_parallax",
    )
    for removed in (
        "hold_still",
        "subtle_dolly_in",
        "gentle_dolly_in",
        "slow_pressure_push",
        "subtle_dolly_out",
        "micro_parallax_left",
    ):
        with pytest.raises(DepthFlowPresetError, match="must be one of"):
            resolve_depthflow_preset(removed)


def test_v2_depthflow_preset_camera_resolution_returns_empty_copy_for_depth_scenes() -> None:
    from obify.motion.providers import resolve_depthflow_preset, resolve_depthflow_preset_camera

    camera = resolve_depthflow_preset_camera("subject_focus_push")
    camera["zoom_end"] = 9.0

    assert resolve_depthflow_preset("subject_focus_push").camera == {}


def test_v2_motion_render_stage_supports_legacy_depthflow_executable_setting(
    tmp_path: Path,
) -> None:
    from obify.motion.providers import DepthFlowMotionProvider
    from obify.pipeline.stages.render.motion_render_stage import _providers_for_context

    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={
            "motion": {
                "provider": "depthflow",
                "depthflow": {
                    "executable": "legacy-depthflow",
                },
            }
        },
    )

    provider = _providers_for_context(context, providers=None)["depthflow"]

    assert isinstance(provider, DepthFlowMotionProvider)
    assert provider.executable == "legacy-depthflow"


def test_v2_motion_render_stage_auto_locates_depthflow_local_bin(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import obify.pipeline.stages.render.motion_render_stage as motion_render_stage

    home = tmp_path / "home"
    local_bin = home / ".local" / "bin"
    local_bin.mkdir(parents=True)
    exe = local_bin / "depthflow.exe"
    exe.write_text("fake", encoding="utf-8")
    monkeypatch.setattr(motion_render_stage.shutil, "which", lambda _name: None)
    monkeypatch.setattr(motion_render_stage.Path, "home", lambda: home)

    assert motion_render_stage._depthflow_executable({}) == exe.as_posix()


def test_v2_motion_render_stage_rerenders_stale_motion_result(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    image_path = context.project.root / "cache" / "assets" / "image" / "visual-001.png"
    image_path.parent.mkdir(parents=True)
    image_path.write_bytes(b"png")
    calls: list[str] = []

    class _FakeMotionProvider:
        def render(self, request: MotionProviderRequest) -> MotionProviderResult:
            calls.append(str(request.params["prompt"]))
            output_path = context.project.resolve(request.output_path)
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_bytes(f"motion {len(calls)}".encode("utf-8"))
            return MotionProviderResult(
                request_id=request.request_id,
                clip_id=request.clip_id,
                provider=request.provider,
                output_path=request.output_path,
                status="rendered",
                duration_sec=request.duration_sec,
            )

    original_request = MotionProviderRequest(
        request_id="motion-request-001",
        clip_id="clip-001",
        provider="fal",
        source_path="cache/assets/image/visual-001.png",
        output_path="cache/motion/clips/clip-001.motion.mp4",
        duration_sec=4.0,
        params={"model": "fal-model", "prompt": "slow push"},
        metadata={"source_asset_id": "visual-001", "scene_id": "scene-001"},
    )
    changed_request = replace(
        original_request,
        params={"model": "fal-model", "prompt": "slow pull-back"},
    )
    motion = MotionPlan(
        provider="fal",
        clips=(
            MotionClip(
                clip_id="clip-001",
                source_asset_id="visual-001",
                provider="fal",
                output_path=original_request.output_path,
                start_sec=0.0,
                end_sec=4.0,
                duration_sec=4.0,
                motion_intent="slow push",
                params=original_request.params,
            ),
        ),
        requests=(original_request,),
    )
    stage = MotionRenderStage(providers={"fal": _FakeMotionProvider()}, execute=True)

    first = stage.run(context, PipelineState(motion=motion))
    stale_state = first.with_motion(replace(first.motion, requests=(changed_request,)))
    second = stage.run(context, stale_state)

    assert calls == ["slow push", "slow pull-back"]
    assert second.motion is not None
    assert second.motion.results[0].metadata["motion_cache"]["status"] == "rendered"
    assert second.motion.metadata["motion_render_reused_count"] == 0
    assert second.motion.metadata["motion_render_new_count"] == 1


def test_v2_progress_uses_clean_motion_stage_labels() -> None:
    from obify.pipeline import progress as progress_module

    assert progress_module.stage_display("motion_render").title == "Motion Render"
    assert progress_module.stage_display("motion_quality").title == "Motion Quality"
    assert progress_module.stage_display("motion_render").group == "Rendering"


def test_v2_cli_motion_summaries_show_provider_engine(capsys: pytest.CaptureFixture[str]) -> None:
    from obify.app.cli import commands as commands_module

    state = PipelineState(
        motion=MotionPlan(
            provider="depthflow",
            clips=(),
            requests=(
                MotionProviderRequest(
                    request_id="motion-request-001",
                    clip_id="clip-001",
                    provider="depthflow",
                    source_path="cache/assets/image/visual-001.png",
                    output_path="cache/motion/clips/clip-001.motion.mp4",
                    duration_sec=4.0,
                ),
            ),
            metadata={
                "skipped_clip_count": 0,
                "motion_render_reused_count": 2,
                "motion_render_new_count": 1,
                "motion_render_failed_count": 0,
                "output_spec": {"aspect": "landscape"},
            },
            quality=MotionQualityReport(status="passed"),
        )
    )

    commands_module._print_motion_prepare_command_summary(state)
    commands_module._print_motion_render_command_summary(state)

    output = capsys.readouterr().out
    assert "motion: provider=depthflow engine=local planned=1 skipped=0" in output
    assert (
        "motion render: provider=depthflow engine=local clips=1 reused=2 rendered=1 failed=0 quality=passed"
        in output
    )
    assert (
        "motion cache: quality changes reuse same-aspect clips; aspect changes rerender" in output
    )


def test_v2_cli_output_summaries_show_visual_reuse_and_final_normalization(
    capsys: pytest.CaptureFixture[str],
) -> None:
    from obify.app.cli import commands as commands_module

    state = PipelineState(
        assets=AssetPlan(
            metadata={
                "output_same_aspect_reused_asset_count": 3,
                "output_aspect_stale_asset_count": 2,
            }
        ),
        assembly=AssemblyPlan(
            output_path="dist/final.mp4",
            metadata={
                "final_output_target": {
                    "width": 1920,
                    "height": 1080,
                    "fps": 30,
                    "source": "output_spec",
                },
                "final_output_normalization": {
                    "status": "normalized",
                    "mode": "cover",
                    "reason": "output_spec_mismatch",
                },
            },
        ),
    )

    commands_module._print_visual_output_command_summary(state)
    commands_module._print_final_video_command_summary(state)

    output = capsys.readouterr().out
    assert (
        "visual output: reusing same-aspect assets=3; aspect changed, regenerating visuals=2"
        in output
    )
    assert (
        "final video: target=1920x1080@30 source=output_spec normalization=cover reason=output_spec_mismatch"
        in output
    )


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


def test_v2_audio_mix_stage_maps_sound_design_metadata_to_mix_inputs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from obify.pipeline.stages.render import audio_mix_stage as audio_mix_module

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
                        "audio_role": "music_bed",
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
                        "audio_role": "ambience_bed",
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
                        "audio_role": "sfx_moment",
                        "start_sec": 12.0,
                        "end_sec": 13.2,
                        "target_lufs": -19,
                        "duck_under_voiceover": False,
                    },
                ),
            ),
            assets=(
                AssetRef(
                    asset_id="sound-music-001",
                    kind="music",
                    path="cache/assets/music/sound-music-001.mp3",
                ),
                AssetRef(
                    asset_id="sound-ambience-001",
                    kind="sfx",
                    path="cache/assets/sfx/sound-ambience-001.mp3",
                ),
                AssetRef(
                    asset_id="sound-sfx-001", kind="sfx", path="cache/assets/sfx/sound-sfx-001.mp3"
                ),
            ),
        ),
    )

    inputs = audio_mix_module._audio_inputs(context, state)

    assert tuple(item.audio_role for item in inputs) == (
        "voiceover",
        "music_bed",
        "ambience_bed",
        "sfx_moment",
    )
    assert inputs[1].duration_sec == 30.0
    assert inputs[2].start_sec == 5.0
    assert inputs[2].duration_sec == 10.0
    assert inputs[0].volume == 1.0
    assert inputs[1].volume == 0.126
    assert inputs[2].volume == 0.056
    assert inputs[3].volume == 0.40
    assert inputs[2].volume < inputs[1].volume
    assert inputs[3].duck_under_voiceover is False
    assert inputs[3].volume > inputs[2].volume


def test_v2_audio_mix_policy_reads_channel_levels_and_ducking() -> None:
    from obify.pipeline.stages.render import audio_mix_stage as audio_mix_module

    policy = audio_mix_module._AudioMixPolicy.from_settings(
        {
            "audio_mix": {
                "target_lufs": -17,
                "target_true_peak_db": -2,
                "target_lra": 8,
                "voiceover_volume": 0.95,
                "music_volume": 0.22,
                "ambience_volume": 0.09,
                "sfx_volume": 0.17,
                "sfx_moment_volume": 0.35,
                "ducking": {"enabled": True, "factor": 0.5},
            }
        }
    )

    assert policy.target_lufs == -17
    assert policy.target_true_peak_db == -2
    assert policy.target_lra == 8
    assert policy.voiceover_volume == 0.95
    assert policy.volume_for("music", "music_bed", duck=True) == 0.11
    assert policy.volume_for("sfx", "ambience_bed", duck=True) == 0.045
    assert policy.volume_for("sfx", "sfx", duck=False) == 0.17
    assert policy.volume_for("sfx", "sfx_moment", duck=True) == 0.35


def test_v2_subtitle_stage_burns_captioned_video_and_writes_report(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from obify.pipeline.stages.render import subtitle_stage as subtitle_module

    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    final_path = context.project.dist_dir / "final.audio.mp4"
    final_path.parent.mkdir(parents=True)
    final_path.write_bytes(b"video")
    burn_calls: list[tuple[Path, Path, Path]] = []

    def _fake_burn(ffmpeg_exe: str, *, source_path: Path, subtitle_path: Path, output_path: Path):
        del ffmpeg_exe
        burn_calls.append((source_path, subtitle_path, output_path))
        output_path.write_bytes(b"captioned-video")
        return subprocess.CompletedProcess(["ffmpeg"], 0, stdout="", stderr="")

    monkeypatch.setattr(subtitle_module, "_burn_in_subtitles", _fake_burn)
    alignment = VoiceoverAlignment(
        voiceover_asset_id="voiceover-main",
        duration_sec=2.5,
        source="elevenlabs_forced_alignment",
        segments=(
            VoiceoverAlignmentSegment(
                segment_id="alignment-001",
                scene_id="scene-001",
                script_segment_id="seg-001",
                start_sec=0.0,
                end_sec=2.5,
                text="First caption lands cleanly.",
                metadata={
                    "word_timings": (
                        {"text": "First", "start_sec": 0.0, "end_sec": 0.3},
                        {"text": "caption", "start_sec": 0.35, "end_sec": 0.8},
                        {"text": "lands", "start_sec": 0.85, "end_sec": 1.2},
                        {"text": "cleanly.", "start_sec": 1.25, "end_sec": 2.5},
                    )
                },
            ),
        ),
    )
    state = PipelineState(
        script=ScriptPlan(
            title="Captioned",
            segments=(
                ScriptSegment(
                    segment_id="seg-001", scene_id="scene-001", text="First caption lands cleanly."
                ),
            ),
        ),
        voiceover_alignment=alignment,
        assembly=AssemblyPlan(
            output_path="dist/final.audio.mp4",
            metadata={"audio_mix_status": "mixed"},
        ),
    )

    result = SubtitleStage().run(context, state)

    assert result.assembly is not None
    assert result.assembly.subtitle_path == "dist/final.srt"
    assert result.assembly.output_path == "dist/final.audio.captioned.mp4"
    assert result.assembly.metadata["subtitle_status"] == "burned_in"
    assert result.assembly.metadata["subtitle_cue_count"] == 1
    assert result.assembly.metadata["subtitle_source"] == "word_alignment"
    assert result.assembly.metadata["subtitle_ass_path"] == "dist/final.ass"
    assert result.assembly.metadata["subtitle_captioned_path"] == "dist/final.audio.captioned.mp4"
    assert result.assembly.metadata["subtitle_burn_status"] == "burned_in"
    assert result.artifacts["subtitles"]["status"] == "burned_in"
    assert result.artifacts["subtitles"]["burn_status"] == "burned_in"
    assert result.artifacts["subtitles"]["captioned_video_path"] == "dist/final.audio.captioned.mp4"
    assert result.artifact_registry.get("subtitles-srt") is not None
    assert result.artifact_registry.get("subtitles-ass") is not None
    assert result.artifact_registry.get("assembly-final-captioned") is not None
    assert burn_calls == [
        (
            context.project.root / "dist" / "final.audio.mp4",
            context.project.root / "dist" / "final.ass",
            context.project.root / "dist" / "final.audio.captioned.mp4",
        )
    ]
    assert (
        context.project.root / "dist" / "final.audio.captioned.mp4"
    ).read_bytes() == b"captioned-video"
    assert (
        (context.project.root / "dist" / "final.srt")
        .read_text(encoding="utf-8")
        .startswith("1\n00:00:00,000 --> 00:00:02,500")
    )
    assert "First caption lands cleanly." in (
        context.project.root / "dist" / "final.ass"
    ).read_text(encoding="utf-8")
    report = json.loads(
        (context.project.root / "cache" / "reviews" / "subtitles.json").read_text(encoding="utf-8")
    )
    assert report["status"] == "burned_in"
    assert report["source"] == "word_alignment"
    assert report["cue_count"] == 1
    assert report["srt_path"] == "dist/final.srt"
    assert report["burn_status"] == "burned_in"
    assert report["captioned_video_path"] == "dist/final.audio.captioned.mp4"


def test_v2_subtitle_stage_keeps_sidecars_when_video_source_is_missing(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    state = PipelineState(
        script=ScriptPlan(
            title="Captioned",
            segments=(
                ScriptSegment(
                    segment_id="seg-001",
                    scene_id="scene-001",
                    text="Missing source still gets sidecars.",
                    estimated_duration_sec=2.0,
                ),
            ),
        ),
        assembly=AssemblyPlan(
            output_path="dist/final.audio.mp4", metadata={"audio_mix_status": "mixed"}
        ),
    )

    result = SubtitleStage().run(context, state)

    assert result.assembly is not None
    assert result.assembly.output_path == "dist/final.audio.mp4"
    assert result.assembly.subtitle_path == "dist/final.srt"
    assert result.assembly.metadata["subtitle_status"] == "written"
    assert result.assembly.metadata["subtitle_burn_status"] == "skipped"
    assert result.assembly.metadata["subtitle_burn_skip_reason"] == "missing_video_source"
    assert (context.project.root / "dist" / "final.srt").exists()
    assert (context.project.root / "dist" / "final.ass").exists()
    report = json.loads(
        (context.project.root / "cache" / "reviews" / "subtitles.json").read_text(encoding="utf-8")
    )
    assert report["status"] == "written"
    assert report["burn_status"] == "skipped"
    assert report["burn_skip_reason"] == "missing_video_source"


def test_v2_subtitle_stage_records_burn_failure_without_losing_sidecars(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from obify.pipeline.stages.render import subtitle_stage as subtitle_module

    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    final_path = context.project.dist_dir / "final.audio.mp4"
    final_path.parent.mkdir(parents=True)
    final_path.write_bytes(b"video")

    def _fake_burn(ffmpeg_exe: str, *, source_path: Path, subtitle_path: Path, output_path: Path):
        del ffmpeg_exe, source_path, subtitle_path, output_path
        return subprocess.CompletedProcess(
            ["ffmpeg"], 1, stdout="", stderr="subtitle filter failed"
        )

    monkeypatch.setattr(subtitle_module, "_burn_in_subtitles", _fake_burn)
    state = PipelineState(
        script=ScriptPlan(
            title="Captioned",
            segments=(
                ScriptSegment(
                    segment_id="seg-001",
                    scene_id="scene-001",
                    text="Failure still leaves sidecars.",
                    estimated_duration_sec=2.0,
                ),
            ),
        ),
        assembly=AssemblyPlan(
            output_path="dist/final.audio.mp4", metadata={"audio_mix_status": "mixed"}
        ),
    )

    result = SubtitleStage().run(context, state)

    assert result.assembly is not None
    assert result.assembly.output_path == "dist/final.audio.mp4"
    assert result.assembly.metadata["subtitle_status"] == "written"
    assert result.assembly.metadata["subtitle_burn_status"] == "failed"
    assert result.assembly.metadata["subtitle_burn_error"] == "subtitle filter failed"
    assert result.artifact_registry.get("assembly-final-captioned") is None
    assert (context.project.root / "dist" / "final.srt").exists()
    assert (context.project.root / "dist" / "final.ass").exists()
    report = json.loads(
        (context.project.root / "cache" / "reviews" / "subtitles.json").read_text(encoding="utf-8")
    )
    assert report["status"] == "written"
    assert report["burn_status"] == "failed"
    assert report["burn_error"] == "subtitle filter failed"


def test_v2_subtitle_stage_skips_when_no_cues_are_available(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    state = PipelineState(assembly=AssemblyPlan(output_path="dist/final.mp4"))

    result = SubtitleStage().run(context, state)

    assert result.assembly is not None
    assert result.assembly.subtitle_path is None
    assert result.assembly.metadata["subtitle_status"] == "skipped"
    assert result.assembly.metadata["subtitle_cue_count"] == 0
    assert result.artifacts["subtitles"]["reason"] == "no_subtitle_cues"
    report = json.loads(
        (context.project.root / "cache" / "reviews" / "subtitles.json").read_text(encoding="utf-8")
    )
    assert report["status"] == "skipped"
    assert report["skip_reason"] == "no_subtitle_cues"


def test_v2_human_approval_records_publishable_final(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    final_path = context.project.final_output_path
    final_path.parent.mkdir(parents=True)
    final_path.write_bytes(b"placeholder")
    state = PipelineState(
        assembly=AssemblyPlan(output_path="dist/final.mp4"),
        review=ReviewReport(passed=True, summary="Review passed."),
    )

    path = write_human_approval(
        context, state, decision="approve_with_notes", note="Ready for scheduling."
    )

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


def test_v2_human_approval_requires_passed_automated_review_for_publish_decisions(
    tmp_path: Path,
) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    final_path = context.project.final_output_path
    final_path.parent.mkdir(parents=True)
    final_path.write_bytes(b"placeholder")
    state = PipelineState(
        assembly=AssemblyPlan(output_path="dist/final.mp4"),
        review=ReviewReport(passed=False, summary="Review failed."),
    )

    with pytest.raises(ValueError, match="Automated review must pass"):
        write_human_approval(
            context, state, decision="approve_with_notes", note="Looks okay anyway."
        )


def test_v2_revision_request_records_non_publishable_gate(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    final_path = context.project.final_output_path
    final_path.parent.mkdir(parents=True)
    final_path.write_bytes(b"placeholder")
    state = PipelineState(
        assembly=AssemblyPlan(output_path="dist/final.mp4"),
        review=ReviewReport(passed=True, summary="Review passed."),
    )

    path = write_human_approval(
        context, state, decision="revision_requested", note="Needs a stronger thumbnail."
    )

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


def test_v2_acceptance_release_bar_fails_known_failing_fixture(tmp_path: Path) -> None:
    fixtures = create_publish_profile_fixtures(tmp_path / "fixtures")
    failing = next(fixture for fixture in fixtures if fixture.name == "publish-failing")
    context = PipelineContext(project_root=failing.path, episode_id=failing.path.name)
    state = load_state_from_plans(context)

    matrix = build_production_acceptance_matrix(context, state)
    release_bar = matrix["release_bars"]["publish"]

    assert release_bar["status"] == "failed"
    assert "publish/ffmpeg" in {case["case_id"] for case in release_bar["failed_required_cases"]}
    assert (
        release_bar["next_action"]
        == "Fix the failed required acceptance case(s), then rerun obify acceptance matrix."
    )


def test_v2_acceptance_matrix_includes_character_continuity_check(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="episode-001")
    state = _review_ready_state(context.project.root)

    matrix = build_production_acceptance_matrix(context, state)

    draft_case = next(case for case in matrix["cases"] if case["profile"] == "draft")
    continuity_check = next(
        check for check in draft_case["checks"] if check["id"] == "character_continuity"
    )
    assert continuity_check["status"] == "passed"
    assert continuity_check["proof_status"] == "ready"
    assert continuity_check["character_request_count"] == 0


def test_v2_acceptance_matrix_fails_blocked_character_continuity(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="episode-001")
    base = _review_ready_state(context.project.root)
    assert base.assets is not None
    request = replace(
        base.assets.requests[0],
        metadata={
            **base.assets.requests[0].metadata,
            "character_ids": ("elijah",),
        },
    )
    state = base.with_assets(replace(base.assets, requests=(request,))).with_continuity(
        ContinuityPlan()
    )

    matrix = build_production_acceptance_matrix(context, state)

    draft_case = next(case for case in matrix["cases"] if case["profile"] == "draft")
    continuity_check = next(
        check for check in draft_case["checks"] if check["id"] == "character_continuity"
    )
    assert continuity_check["status"] == "failed"
    assert continuity_check["proof_status"] == "blocked"
    assert continuity_check["character_request_count"] == 1
    assert "character_continuity" in {check["id"] for check in draft_case["failed_checks"]}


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
    assert "settings: mode=ffmpeg target=pilot" in result.output
    assert "recommended readiness: profile=pilot" in result.output
    assert "obify pilot run" in result.output
    assert "obify acceptance matrix" in result.output
    assert "success:" in result.output


def test_v2_project_settings_inherit_channel_research_without_episode_config(
    tmp_path: Path,
) -> None:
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
        "  query: channel-level research query\n"
        "audio_mix:\n"
        "  music_volume: 0.18\n"
        "  ducking: {enabled: true, factor: 0.70}\n",
        encoding="utf-8",
    )

    settings = commands_module._v2_project_settings(episode)

    assert settings["title"] == "History Lab"
    assert settings["prompt"] == "Channel default documentary prompt."
    assert settings["research"]["provider"] == "gpt_researcher"
    assert settings["research"]["query"] == "channel-level research query"
    assert settings["audio_mix"] == {
        "music_volume": 0.18,
        "ducking": {"enabled": True, "factor": 0.70},
    }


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
        "title: Missing Source\nsource_file: input.md\n",
        encoding="utf-8",
    )

    with pytest.raises(click.ClickException, match="source_file is missing"):
        commands_module._v2_project_settings(episode)


def test_v2_project_settings_cli_prompt_overrides_missing_source_file(tmp_path: Path) -> None:
    from obify.app.cli import commands as commands_module

    episode = tmp_path / "channels" / "studio" / "videos" / "prompt-override"
    episode.mkdir(parents=True)
    (episode / "obify.yaml").write_text(
        "title: Prompt Override\nsource_file: input.md\n",
        encoding="utf-8",
    )

    settings = commands_module._v2_project_settings(episode, prompt="Use this direct prompt.")

    assert settings["prompt"] == "Use this direct prompt."


def test_v2_project_settings_falls_back_to_legacy_yaml_prompt_when_no_source_file(
    tmp_path: Path,
) -> None:
    from obify.app.cli import commands as commands_module

    episode = tmp_path / "channels" / "studio" / "videos" / "legacy-prompt"
    episode.mkdir(parents=True)
    (episode / "obify.yaml").write_text(
        "title: Legacy Prompt\nprompt: Use this old YAML prompt as a fallback.\n",
        encoding="utf-8",
    )

    settings = commands_module._v2_project_settings(episode)

    assert settings["prompt"] == "Use this old YAML prompt as a fallback."


def test_v2_project_settings_rejects_scaffold_input_guide_text(tmp_path: Path) -> None:
    from obify.app.cli import commands as commands_module

    episode = tmp_path / "channels" / "studio" / "videos" / "starter-guide"
    episode.mkdir(parents=True)
    (episode / "obify.yaml").write_text(
        "title: Starter Guide\nsource_file: input.md\n",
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
        "title: Episode 001\nresearch:\n  depth: deep\n  query: episode-specific research query\n",
        encoding="utf-8",
    )

    settings = commands_module._v2_project_settings(episode)

    assert settings["research"]["provider"] == "gpt_researcher"
    assert settings["research"]["depth"] == "deep"
    assert settings["research"]["query"] == "episode-specific research query"


def test_v2_project_config_merges_channel_and_episode_prompt_overrides(tmp_path: Path) -> None:
    channel = tmp_path / "channels" / "studio"
    episode = channel / "videos" / "episode-001"
    episode.mkdir(parents=True)
    (channel / "channel.yaml").write_text(
        "agents:\n"
        "  prompt_overrides:\n"
        "    plan_director: Channel plan direction.\n"
        "    scene_writer: Channel writing direction.\n",
        encoding="utf-8",
    )
    (episode / "obify.yaml").write_text(
        "agents:\n  prompt_overrides:\n    plan_director: Episode plan direction.\n",
        encoding="utf-8",
    )

    project = load_project_config(episode)

    assert project.effective_config["agents"]["prompt_overrides"] == {
        "plan_director": "Episode plan direction.",
        "scene_writer": "Channel writing direction.",
    }


def test_v2_project_config_rejects_unknown_prompt_override_role(tmp_path: Path) -> None:
    episode = tmp_path / "channels" / "studio" / "videos" / "episode-001"
    episode.mkdir(parents=True)
    config_path = episode / "obify.yaml"
    config_path.write_text(
        "agents:\n  prompt_overrides:\n    imaginary_director: Be mysterious.\n",
        encoding="utf-8",
    )

    with pytest.raises(
        ValueError, match=r"obify\.yaml: agents\.prompt_overrides\.imaginary_director"
    ):
        load_project_config(episode)


def test_v2_project_config_rejects_non_string_prompt_override(tmp_path: Path) -> None:
    episode = tmp_path / "channels" / "studio" / "videos" / "episode-001"
    episode.mkdir(parents=True)
    config_path = episode / "obify.yaml"
    config_path.write_text(
        "agents:\n  prompt_overrides:\n    scene_writer:\n      humor: dry\n",
        encoding="utf-8",
    )

    with pytest.raises(
        ValueError,
        match=r"obify\.yaml: agents\.prompt_overrides\.scene_writer must be a string or null",
    ):
        load_project_config(episode)


def test_v2_real_channel_candidate_selection_blocks_wrong_profile(tmp_path: Path) -> None:
    episode = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-001"
    episode.mkdir(parents=True)
    (episode / "obify.yaml").write_text(
        "title: Episode 001\nprompt: A real release candidate.\nreadiness:\n  profile: draft\n",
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
        "title: Episode 001\nprompt: A real release candidate.\nreadiness:\n  profile: publish\n",
        encoding="utf-8",
    )

    result = CliRunner().invoke(public_cli, ["pilot", "select-candidate", str(episode)])

    assert result.exit_code == 0, result.output
    assert "candidate selection: status=selected target=publish mode=ffmpeg" in result.output
    assert "readiness: profile=publish" in result.output
    assert "planned run: obify pilot run" in result.output
    assert "planned release bar: obify acceptance matrix" in result.output


def test_public_cli_pilot_select_candidate_strict_fails_blocked_candidate(tmp_path: Path) -> None:
    episode = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-001"
    episode.mkdir(parents=True)
    (episode / "obify.yaml").write_text(
        "title: Episode 001\nprompt: A real release candidate.\nreadiness:\n  profile: draft\n",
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
        "title: Episode 001\nprompt: A selected release candidate.\nreadiness:\n  profile: draft\n",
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
    assert "publish/ffmpeg" in {
        case["case_id"] for case in report["release_bar"]["failed_required_cases"]
    }
    assert "Fix the dry-run fixture" in report["next_action"]


def test_public_cli_acceptance_release_candidate_dry_run_prints_verdict(tmp_path: Path) -> None:
    result = CliRunner().invoke(
        public_cli,
        ["acceptance", "release-candidate-dry-run", str(tmp_path / "dry-run")],
    )

    assert result.exit_code == 0, result.output
    assert (
        "release candidate dry-run: status=passed fixture=publish-ready target=publish"
        in result.output
    )
    assert "release bar: status=passed" in result.output
    assert (
        "next: Use this same release-candidate command path on a real channel episode."
        in result.output
    )


def test_public_cli_acceptance_fixtures_creates_profile_projects(tmp_path: Path) -> None:
    output_dir = tmp_path / "profile-fixtures"

    result = CliRunner().invoke(public_cli, ["acceptance", "fixtures", str(output_dir)])

    assert result.exit_code == 0, result.output
    assert "acceptance fixtures: 4 project(s)" in result.output
    assert "publish-ready: profile=publish expected=publish_ready" in result.output
    assert output_dir.joinpath("publish-ready", "cache", "plans", "approval-record.json").exists()
    assert output_dir.joinpath("publish-failing", "cache", "plans", "review-report.json").exists()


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


def test_v2_plan_upload_package_uses_publisher_agent(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="episode-001",
        settings={"publish": {"thumbnail": {"candidate_count": 1, "width": 1280, "height": 720}}},
    )
    state = _review_ready_state(context.project.root)

    class _FakePublisher:
        name = "fake_publisher"
        role = "publisher"

        def run(self, inputs: AgentInput) -> AgentResult:
            assert inputs.role == "publisher"
            brief = inputs.context["public_packaging_brief"]
            assert brief["role"].startswith("YouTube packaging psychologist")
            assert "contradiction" in brief["psychology_angles"]
            assert "Chapters, Sources, Links" in brief["metadata_boundary"]
            assert inputs.context["best_hook_candidates"]
            assert inputs.context["strongest_visual_moments"]
            assert brief["best_hook_candidates"]
            assert brief["strongest_visual_moments"]
            assert any("psychology angle" in constraint for constraint in inputs.constraints)
            return AgentResult(confidence=0.92).with_intent(
                title="Why The Brook Went Dry",
                description="A dry brook becomes the test Elijah did not expect.",
                thumbnail_concepts=(
                    {
                        "overlay_text": "BROOK WENT DRY",
                        "visual_direction": "Elijah beside cracked earth with a bright line of light.",
                        "rationale": "A single visual question for mobile viewers.",
                    },
                ),
            )

    result = UploadPackageStage(agents=AgentRegistry(agents={}).with_agent(_FakePublisher())).run(
        context, state
    )

    assert result.publish_package is not None
    assert result.publish_package.title == "Why The Brook Went Dry"
    assert result.publish_package.metadata["publisher_status"] == "applied"
    assert "publisher_quality_score" in result.publish_package.metadata
    assert result.artifacts["upload_package"]["thumbnail_concept_count"] == 1
    intent_trace = context.manifests.read_json(context.cache.plan_artifact("publisher-intent"))
    assert intent_trace["kind"] == "obify.v2.publisher_intent_trace"
    assert intent_trace["passes"][0]["pass"] == "initial"
    assert intent_trace["passes"][0]["intent"]["title"] == "Why The Brook Went Dry"
    assert "overall" in intent_trace["passes"][0]["quality_score"]


def test_v2_publisher_agent_description_does_not_duplicate_template_sections(
    tmp_path: Path,
) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="episode-001",
        settings={
            "publish": {
                "description_template": {
                    "include_chapters": True,
                    "include_sources": True,
                    "closing": "Subscribe for more cross-border money stories.",
                },
                "recurring_cta": "Subscribe for more cross-border money stories.",
            }
        },
    )
    state = _review_ready_state(context.project.root).with_research(
        ResearchDossier(
            topic="The Dry Brook",
            sources=(
                ResearchSource(
                    source_id="src-001", title="1 Kings 17", url="https://example.test/source"
                ),
            ),
        )
    )

    class _FakePublisher:
        name = "fake_publisher"
        role = "publisher"

        def run(self, inputs: AgentInput) -> AgentResult:
            assert inputs.role == "publisher"
            return AgentResult(confidence=0.92).with_intent(
                title="Why The Brook Went Dry",
                description=(
                    "A dry brook becomes the test Elijah did not expect.\n\n"
                    "Chapters:\n"
                    "0:00 The Dry Brook\n\n"
                    "Sources:\n"
                    "- 1 Kings 17 - https://example.test/source\n\n"
                    "Subscribe for more cross-border money stories."
                ),
                thumbnail_concepts=(
                    {
                        "overlay_text": "BROOK WENT DRY",
                        "visual_direction": "Elijah beside cracked earth with a bright line of light.",
                        "rationale": "A clear unanswered question for mobile viewers.",
                    },
                ),
            )

    result = UploadPackageStage(agents=AgentRegistry(agents={}).with_agent(_FakePublisher())).run(
        context, state
    )

    assert result.publish_package is not None
    description = result.publish_package.description
    assert description.count("Chapters:") == 1
    assert description.count("Sources:") == 1
    assert description.count("Subscribe for more cross-border money stories.") == 1
    assert description.startswith("A dry brook becomes the test Elijah did not expect.")
    assert result.publish_package.metadata["publisher_public_description"] == (
        "A dry brook becomes the test Elijah did not expect."
    )
    assert result.publish_package.chapters
    assert result.publish_package.metadata["publisher_upload_description_includes_metadata"] is True
    assert (
        result.publish_package.metadata["publisher_quality_score"][
            "no_duplicate_or_embedded_metadata"
        ]
        == 1.0
    )


def test_v2_publisher_upload_description_uses_single_subscribe_cta(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="episode-001",
        settings={
            "publish": {
                "description_template": {
                    "include_chapters": True,
                    "include_sources": False,
                    "closing": "Subscribe for clear stories about what money costs when life crosses borders.",
                },
                "recurring_cta": "Subscribe for more cross-border money stories.",
            }
        },
    )
    state = _review_ready_state(context.project.root)

    class _FakePublisher:
        name = "fake_publisher"
        role = "publisher"

        def run(self, inputs: AgentInput) -> AgentResult:
            return AgentResult(confidence=0.92).with_intent(
                title="Why More Money Still Feels Tight Abroad",
                description="You got the bigger salary. So why does payday still feel tight?\nThis shows what your salary has to survive.",
                thumbnail_concepts=(
                    {
                        "overlay_text": "STILL TIGHT?",
                        "visual_direction": "Person looking at payday and rent on a phone.",
                        "rationale": "The question names the viewer pressure.",
                    },
                ),
            )

    result = UploadPackageStage(agents=AgentRegistry(agents={}).with_agent(_FakePublisher())).run(
        context, state
    )

    assert result.publish_package is not None
    assert result.publish_package.description.count("Subscribe for") == 1
    assert "Subscribe for more cross-border money stories." in result.publish_package.description


def test_v2_publisher_replaces_generic_tags_with_flexible_discovery_tags(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="episode-001")
    state = (
        _review_ready_state(context.project.root)
        .with_retention(
            RetentionPlan(
                core_question="Why does a bigger salary abroad still feel smaller after rent, tax, and exchange rates?",
                opening_hook="You moved for a better number, but payday still feels tight.",
                viewer_implication="The viewer needs a better comparison than salary alone.",
            )
        )
        .with_research(
            ResearchDossier(
                topic="Cost of living abroad and expat salary pressure",
                sources=(
                    ResearchSource(
                        source_id="src-001",
                        title="Cost of Living Index",
                        publisher="Numbeo",
                        url="https://example.test",
                    ),
                    ResearchSource(
                        source_id="src-002",
                        title="Cost of Living Calculator",
                        publisher="RentCafe",
                        url="https://example.test",
                    ),
                ),
            )
        )
    )

    class _FakePublisher:
        name = "fake_publisher"
        role = "publisher"

        def run(self, inputs: AgentInput) -> AgentResult:
            return AgentResult(confidence=0.92).with_intent(
                title="Why Your Bigger Salary Abroad Still Feels Tight Every Month",
                description=(
                    "You moved for a better number. So why does payday still feel tight?\n"
                    "Rent, tax, exchange rates, and timing quietly change what that salary buys."
                ),
                tags=("clear", "personal", "cinematic", "why", "your", "salary"),
                hashtags=("#clear", "#personal", "#cinematic"),
                thumbnail_concepts=(
                    {
                        "overlay_text": "STILL TIGHT?",
                        "visual_direction": "Person looking at payday and rent on a phone.",
                        "rationale": "The question names the viewer pressure.",
                    },
                ),
            )

    result = UploadPackageStage(agents=AgentRegistry(agents={}).with_agent(_FakePublisher())).run(
        context, state
    )

    assert result.publish_package is not None
    tags = result.publish_package.tags
    hashtags = result.publish_package.hashtags
    assert "clear" not in tags
    assert "cinematic" not in tags
    assert "salary abroad" in tags
    assert "cost of living abroad" in tags
    assert "exchange rates" in tags
    assert "#clear" not in hashtags
    assert "#SalaryAbroad" in hashtags
    assert "#CostOfLiving" in hashtags


def test_v2_publish_markdown_skips_duplicate_chapters_section_when_description_has_chapters() -> (
    None
):
    package = PublishPackage(
        episode_id="episode-001",
        title="Why More Money Still Feels Tight Abroad",
        description=(
            "You got the bigger salary. So why does payday still feel tight?\n\n"
            "Chapters:\n"
            "0:00 You got the bigger salary\n"
        ),
        chapters=(PublishChapter(start_sec=0.0, label="You got the bigger salary"),),
    )

    markdown = publish_markdown(package)

    assert "Chapters:" in markdown
    assert "\n## Chapters\n" not in markdown
    assert "\n## Thumbnail Concepts\n" in markdown


def test_v2_publisher_agent_repairs_internal_description_with_quality_feedback(
    tmp_path: Path,
) -> None:
    recorder = _ProgressRecorder()
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="episode-001",
        progress=recorder,
        settings={
            "publish": {
                "description_template": {"include_chapters": False, "include_sources": False}
            }
        },
    )
    state = _review_ready_state(context.project.root).with_retention(
        RetentionPlan(
            core_question="Why does a bigger salary abroad still feel smaller in your real month?",
            opening_hook="You moved for a better number, but payday still feels tight.",
            viewer_implication="The viewer should stop blaming themselves for a salary comparison that missed rent, timing, currency, and obligations.",
        )
    )

    calls: list[AgentInput] = []

    class _FakePublisher:
        name = "fake_publisher"
        role = "publisher"

        def run(self, inputs: AgentInput) -> AgentResult:
            calls.append(inputs)
            assert inputs.role == "publisher"
            if inputs.context.get("copy_quality_findings"):
                assert inputs.context["public_packaging_brief"]["viewer_problem"]
                return AgentResult(confidence=0.96).with_intent(
                    title="Why More Money Still Feels Tight Abroad",
                    description=(
                        "You got the bigger salary. So why does the month still feel tight?\n\n"
                        "Rent, tax timing, exchange rates, and cross-border responsibilities can change what that number actually gives you."
                    ),
                    thumbnail_concepts=(
                        {
                            "overlay_text": "STILL TIGHT?",
                            "visual_direction": "Person looking at payday and rent on a phone.",
                        },
                    ),
                )
            return AgentResult(confidence=0.92).with_intent(
                title="A direct, viewer-centered explainer",
                description="A viewer-centered documentary explainer about why the salary number changes.",
                thumbnail_concepts=(
                    {
                        "overlay_text": "WHY SO TIGHT?",
                        "visual_direction": "Person looking at payday and rent on a phone.",
                    },
                ),
            )

    result = UploadPackageStage(agents=AgentRegistry(agents={}).with_agent(_FakePublisher())).run(
        context, state
    )

    assert result.publish_package is not None
    assert len(calls) == 2
    actions = [
        event.metadata.get("action")
        for event in recorder.events
        if event.event_type == "stage_message"
    ]
    assert actions == [
        "asking publisher",
        "reviewing publisher response",
        "asking publisher for repair",
        "accepted publisher repair",
    ]
    repair_event = recorder.events[2]
    assert repair_event.stage == "upload_package"
    assert repair_event.metadata["progress"] == "pass 2/2"
    assert repair_event.metadata["subject"].endswith("quality finding(s)")
    assert result.publish_package.title == "Why More Money Still Feels Tight Abroad"
    assert result.publish_package.metadata["publisher_repair_status"] == "applied"
    assert "viewer-centered" not in result.publish_package.description
    assert "documentary explainer" not in result.publish_package.description
    assert "You got the bigger salary" in result.publish_package.description


def test_v2_publisher_agent_repairs_weak_thumbnail_pair_and_description_opening(
    tmp_path: Path,
) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="episode-001",
        settings={
            "publish": {
                "description_template": {"include_chapters": False, "include_sources": False}
            }
        },
    )
    state = _review_ready_state(context.project.root).with_retention(
        RetentionPlan(
            core_question="Why does a bigger salary abroad still feel smaller in your real month?",
            opening_hook="You moved for a better number, but payday still feels tight.",
            viewer_implication="The viewer is comparing the wrong number.",
        )
    )
    calls: list[AgentInput] = []

    class _FakePublisher:
        name = "fake_publisher"
        role = "publisher"

        def run(self, inputs: AgentInput) -> AgentResult:
            calls.append(inputs)
            if inputs.context.get("copy_quality_findings"):
                codes = {finding["code"] for finding in inputs.context["copy_quality_findings"]}
                assert {"title_prefix_overlay", "bland_opening", "weak_second_line"} <= codes
                return AgentResult(confidence=0.97).with_intent(
                    title="You Earn More Abroad. So Why Do You Feel Broke?",
                    description=(
                        "You got the bigger salary. So why does payday still feel tight?\n\n"
                        "Because your money has to pass through rent, tax timing, exchange rates, setup costs, and obligations across borders."
                    ),
                    thumbnail_concepts=(
                        {
                            "overlay_text": "STILL BROKE?",
                            "visual_direction": "Phone glow on a tired viewer beside rent pressure in a small apartment.",
                            "rationale": "The word broke names the contradiction the target viewer already feels.",
                        },
                    ),
                )
            return AgentResult(confidence=0.9).with_intent(
                title="Why Your Salary Feels Smaller After You Move Abroad",
                description="This video explains why salary feels smaller abroad.",
                thumbnail_concepts=(
                    {
                        "overlay_text": "WHY YOUR SALARY FEELS",
                        "visual_direction": "Generic salary image.",
                        "rationale": "It matches the title.",
                    },
                ),
            )

    result = UploadPackageStage(agents=AgentRegistry(agents={}).with_agent(_FakePublisher())).run(
        context, state
    )

    assert result.publish_package is not None
    assert len(calls) == 2
    assert result.publish_package.title == "You Earn More Abroad. So Why Do You Feel Broke?"
    assert result.publish_package.thumbnail_concepts[0].overlay_text == "STILL BROKE?"
    assert result.publish_package.metadata["publisher_repair_status"] == "applied"
    assert result.publish_package.metadata["publisher_quality_score"]["overall"] >= 0.8
    assert result.publish_package.description.startswith("You got the bigger salary")
    intent_trace = context.manifests.read_json(context.cache.plan_artifact("publisher-intent"))
    assert [item["pass"] for item in intent_trace["passes"]] == ["initial", "repair"]
    assert (
        intent_trace["passes"][0]["quality_score"]["overall"]
        < intent_trace["passes"][1]["quality_score"]["overall"]
    )


def test_v2_publisher_agent_repairs_and_fills_thumbnail_concept_count(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="episode-001",
        settings={
            "publish": {
                "thumbnail": {"candidate_count": 3, "width": 1280, "height": 720},
                "description_template": {"include_chapters": False, "include_sources": False},
            }
        },
    )
    state = _review_ready_state(context.project.root).with_retention(
        RetentionPlan(
            core_question="Why does a bigger salary abroad still feel smaller after rent and exchange rates?",
            opening_hook="You moved for a better number, but payday still feels tight.",
            viewer_implication="The viewer is comparing salary instead of the month that salary has to survive.",
        )
    )
    calls: list[AgentInput] = []

    class _FakePublisher:
        name = "fake_publisher"
        role = "publisher"

        def run(self, inputs: AgentInput) -> AgentResult:
            calls.append(inputs)
            if inputs.context.get("copy_quality_findings"):
                codes = {finding["code"] for finding in inputs.context["copy_quality_findings"]}
                assert "too_few_thumbnail_concepts" in codes
            return AgentResult(confidence=0.94).with_intent(
                title="Why Your Bigger Salary Abroad Still Feels Tight",
                description=(
                    "You got the bigger salary. So why does payday still feel tight?\n"
                    "This shows the hidden costs that change what your salary can actually buy."
                ),
                thumbnail_concepts=(
                    {
                        "overlay_text": "STILL TIGHT?",
                        "visual_direction": "A tired viewer checking payday beside rent and transit pressure.",
                        "rationale": "The question names the viewer pressure directly.",
                    },
                ),
            )

    result = UploadPackageStage(agents=AgentRegistry(agents={}).with_agent(_FakePublisher())).run(
        context, state
    )

    assert result.publish_package is not None
    assert len(calls) == 2
    assert calls[0].context["thumbnail_concept_target"] == 3
    assert len(result.publish_package.thumbnail_concepts) == 3
    overlays = [concept.overlay_text for concept in result.publish_package.thumbnail_concepts]
    assert overlays[0] == "STILL TIGHT?"
    assert len(overlays) == 3
    assert not {"WHAT CHANGED?", "WHY NOW?", "STILL STUCK?"} & set(overlays)
    intent_trace = context.manifests.read_json(context.cache.plan_artifact("publisher-intent"))
    assert intent_trace["passes"][0]["quality_findings"][-1]["code"] == "too_few_thumbnail_concepts"


def test_v2_publisher_agent_keeps_repair_with_nonblocking_thumbnail_rationale_warning(
    tmp_path: Path,
) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="episode-001",
        settings={
            "publish": {
                "description_template": {"include_chapters": False, "include_sources": False}
            }
        },
    )
    state = _review_ready_state(context.project.root).with_retention(
        RetentionPlan(
            core_question="Why does a bigger salary abroad still feel smaller in your real month?",
            opening_hook="You moved for a better number, but payday still feels tight.",
            viewer_implication="The viewer is comparing the wrong number.",
        )
    )

    class _FakePublisher:
        name = "fake_publisher"
        role = "publisher"

        def __init__(self) -> None:
            self.calls = 0

        def run(self, inputs: AgentInput) -> AgentResult:
            self.calls += 1
            if inputs.context.get("copy_quality_findings"):
                return AgentResult(confidence=0.97).with_intent(
                    title="Why Your Bigger Salary Abroad Still Feels Like Less",
                    description=(
                        "You moved for a better number, but payday still feels tight.\n"
                        "This reveals the hidden filters behind what your bigger salary can actually buy."
                    ),
                    thumbnail_concepts=(
                        {
                            "overlay_text": "WHERE DID IT GO?",
                            "visual_direction": "Split-screen of payday shrinking into rent, tax, and exchange-rate pressure.",
                            "rationale": "Clean production fit.",
                        },
                    ),
                )
            return AgentResult(confidence=0.9).with_intent(
                title="Why Your Salary Feels Smaller After You Move Abroad",
                description="This video explains why salary feels smaller abroad.",
                thumbnail_concepts=(
                    {
                        "overlay_text": "WHY YOUR SALARY FEELS",
                        "visual_direction": "Generic salary image.",
                        "rationale": "It matches the title.",
                    },
                ),
            )

    fake = _FakePublisher()
    result = UploadPackageStage(agents=AgentRegistry(agents={}).with_agent(fake)).run(
        context, state
    )

    assert result.publish_package is not None
    assert fake.calls == 2
    assert result.publish_package.title == "Why Your Bigger Salary Abroad Still Feels Like Less"
    assert result.publish_package.thumbnail_concepts[0].overlay_text == "WHERE DID IT GO?"
    assert result.publish_package.metadata["publisher_repair_status"] == "applied"
    assert (
        result.publish_package.metadata["publisher_repair_remaining_findings"][0]["code"]
        == "weak_thumbnail_rationale"
    )


def test_v2_prepare_asset_decisions_add_planned_thumbnail_requests(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="episode-001",
        settings={"publish": {"thumbnail": {"candidate_count": 1, "width": 1280, "height": 720}}},
    )
    state = UploadPackageStage().run(context, _review_ready_state(context.project.root))

    result = AssetDecisionStage().run(context, state)

    thumbnail_requests = tuple(
        request
        for request in result.assets.requests
        if request.metadata.get("stage") == "thumbnail"
        and request.metadata.get("publish_thumbnail") is True
    )
    assert len(thumbnail_requests) == 1
    assert thumbnail_requests[0].request_id == "thumbnail-01"
    thumbnail_request = thumbnail_requests[0]
    assert "Create a high-retention YouTube thumbnail image" in (thumbnail_request.prompt or "")
    assert "exact established episode visual style" in (thumbnail_request.prompt or "")
    assert "Generate image artwork only" in (thumbnail_request.prompt or "")
    assert "Do not render words" in (thumbnail_request.prompt or "")
    assert "Obify adds exact overlay text afterward" in (thumbnail_request.prompt or "")
    assert thumbnail_request.metadata["overlay_text"] not in (thumbnail_request.prompt or "")
    assert "currency-green" not in (thumbnail_request.prompt or "")
    assert "money prop" not in (thumbnail_request.prompt or "")
    assert "Callout device" in (thumbnail_request.prompt or "")
    assert "Do not include extra readable text" in (thumbnail_request.prompt or "")
    assert (
        thumbnail_request.metadata["thumbnail_style_lock"] == "match_episode_visual_director_style"
    )
    assert thumbnail_request.metadata["generation_arguments"] == {
        "image_size": {"width": 1280, "height": 720},
    }
    assert thumbnail_request.metadata["reference_images"] == (
        (context.project.root / "cache" / "assets" / "image" / "visual-001.png").as_posix(),
    )
    thumbnail_decision = next(
        decision
        for decision in result.asset_decisions.decisions
        if decision.request_id == "thumbnail-01"
    )
    assert thumbnail_decision.kind == "generate"
    assert thumbnail_decision.metadata["publish_thumbnail"] is True


def test_v2_thumbnail_requests_accept_disabled_callout_device_override(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="episode-001",
        settings={
            "publish": {
                "thumbnail": {"candidate_count": 1, "width": 1280, "height": 720},
                "thumbnail_style": {"callout_device": "none"},
            }
        },
    )
    state = UploadPackageStage().run(context, _review_ready_state(context.project.root))

    result = AssetDecisionStage().run(context, state)

    thumbnail_request = next(
        request
        for request in result.assets.requests
        if request.metadata.get("stage") == "thumbnail"
        and request.metadata.get("publish_thumbnail") is True
    )
    assert "Callout device: do not add arrows" in (thumbnail_request.prompt or "")
    assert "curved arrow, circle, or underline only" not in (thumbnail_request.prompt or "")


def test_v2_thumbnail_requests_accept_custom_callout_instruction(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="episode-001",
        settings={
            "publish": {
                "thumbnail": {"candidate_count": 1, "width": 1280, "height": 720},
                "thumbnail_style": {
                    "callout_device": "custom",
                    "callout_instruction": "Use one subtle bracket line, never an arrow.",
                },
            }
        },
    )
    state = UploadPackageStage().run(context, _review_ready_state(context.project.root))

    result = AssetDecisionStage().run(context, state)

    thumbnail_request = next(
        request
        for request in result.assets.requests
        if request.metadata.get("stage") == "thumbnail"
        and request.metadata.get("publish_thumbnail") is True
    )
    assert "Callout device: Use one subtle bracket line, never an arrow." in (
        thumbnail_request.prompt or ""
    )
    assert "curved arrow, circle, or underline only" not in (thumbnail_request.prompt or "")


def test_v2_thumbnail_requests_accept_generation_quality_override(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="episode-001",
        settings={
            "publish": {
                "thumbnail": {
                    "candidate_count": 1,
                    "width": 1280,
                    "height": 720,
                    "quality": "high",
                }
            }
        },
    )
    state = UploadPackageStage().run(context, _review_ready_state(context.project.root))

    result = AssetDecisionStage().run(context, state)

    thumbnail_request = next(
        request
        for request in result.assets.requests
        if request.metadata.get("stage") == "thumbnail"
    )
    assert thumbnail_request.metadata["generation_arguments"] == {
        "image_size": {"width": 1280, "height": 720},
        "quality": "high",
    }


def test_v2_thumbnail_quality_report_recommends_stronger_candidate(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="episode-001",
        settings={
            "publish": {
                "thumbnail": {
                    "candidate_count": 2,
                    "selected_candidate": 1,
                    "width": 1280,
                    "height": 720,
                }
            }
        },
    )
    package = PublishPackage(
        episode_id="episode-001",
        title="Why Your Paycheck Feels $200 Smaller",
        thumbnail_concepts=(
            ThumbnailConcept(
                concept_id="thumb-01",
                overlay_text="WHAT HAPPENED?",
                visual_direction="Generic image.",
                source_hint="Generated from episode visuals.",
                rationale="Generic curiosity.",
            ),
            ThumbnailConcept(
                concept_id="thumb-02",
                overlay_text="$200 GONE",
                visual_direction="One clear shocked face beside a receipt total and phone banking balance.",
                source_hint="Generated from episode visuals.",
                rationale="Shows the missing money before the viewer reads the title.",
            ),
        ),
    )
    assets = (
        AssetRef(
            asset_id="thumbnail-01",
            kind="image",
            path="cache/assets/image/thumbnail-01.png",
            width=1280,
            height=720,
            metadata={"stage": "thumbnail", "publish_thumbnail": True, "concept_id": "thumb-01"},
        ),
        AssetRef(
            asset_id="thumbnail-02",
            kind="image",
            path="cache/assets/image/thumbnail-02.png",
            width=1280,
            height=720,
            metadata={"stage": "thumbnail", "publish_thumbnail": True, "concept_id": "thumb-02"},
        ),
    )

    result = publish_package_with_thumbnail_assets(context, package, assets)

    report = result.metadata["thumbnail_quality_report"]
    assert report["kind"] == "obify.v2.thumbnail_quality_report"
    assert report["selected_candidate_id"] == "thumbnail-01"
    assert report["recommended_candidate_id"] == "thumbnail-02"
    assert report["selection_status"] == "review_recommended_candidate"
    assert result.metadata["thumbnail_recommended_candidate"] == "thumbnail-02"
    assert report["candidates"][1]["mobile_readability"] == "pass"
    assert report["candidates"][1]["ctr_risk"] == "low"


def test_v2_prepare_assets_attach_generated_thumbnail_to_publish_package(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="episode-001",
        settings={
            "publish": {
                "thumbnail": {
                    "candidate_count": 1,
                    "selected_candidate": 1,
                    "width": 1280,
                    "height": 720,
                }
            }
        },
    )
    state = AssetDecisionStage().run(
        context, UploadPackageStage().run(context, _review_ready_state(context.project.root))
    )

    class _FakeImageProvider:
        name = "fake_imagegen"

        def output_suffix(self, request: AssetRequest) -> str:
            return ".png"

        def generate(self, request: AssetRequest, output_path: Path) -> AssetRef:
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_bytes(b"fake-thumbnail")
            return AssetRef(
                asset_id=request.request_id,
                kind=request.kind,
                path=output_path.as_posix(),
                width=1280,
                height=720,
                metadata={"provider": self.name},
            )

    result = AssetStage(provider=_FakeImageProvider()).run(context, state)

    assert result.publish_package is not None
    assert result.publish_package.thumbnail_candidates[0].candidate_id == "thumbnail-01"
    assert (
        result.publish_package.thumbnail_candidates[0].path
        == "cache/assets/image/thumbnail-01-final.png"
    )
    assert (
        result.publish_package.selected_thumbnail_path
        == "cache/assets/image/thumbnail-01-final.png"
    )
    assert result.publish_package.metadata["thumbnail_generation_provider"] == "fake_imagegen"
    assert (context.project.root / "cache" / "assets" / "image" / "thumbnail-01.png").exists()


def test_v2_publish_handoff_exports_upload_bundle_from_cached_thumbnail(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="episode-001",
        settings={
            "publish": {
                "thumbnail": {
                    "candidate_count": 1,
                    "selected_candidate": 1,
                    "width": 1280,
                    "height": 720,
                }
            }
        },
    )
    state = AssetDecisionStage().run(
        context, UploadPackageStage().run(context, _review_ready_state(context.project.root))
    )

    class _FakeImageProvider:
        name = "fake_imagegen"

        def output_suffix(self, request: AssetRequest) -> str:
            return ".png"

        def generate(self, request: AssetRequest, output_path: Path) -> AssetRef:
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_bytes(b"fake-thumbnail")
            return AssetRef(
                asset_id=request.request_id,
                kind=request.kind,
                path=output_path.as_posix(),
                width=1280,
                height=720,
                metadata={"provider": self.name},
            )

    result = AssetStage(provider=_FakeImageProvider()).run(context, state)

    PipelineStatePersistence().persist(context, result, stage_name="assets")

    publish_package = context.project.root / "cache" / "plans" / "publish-package.json"
    cached_thumbnail = context.project.root / "cache" / "assets" / "image" / "thumbnail-01.png"
    upload_thumbnail = context.project.root / "dist" / "upload" / "thumbnail.png"
    upload_markdown = context.project.root / "dist" / "upload" / "publish.md"
    upload_handoff = context.project.root / "dist" / "upload" / "upload-handoff.json"
    assert publish_package.exists()
    assert cached_thumbnail.exists()
    assert upload_thumbnail.read_bytes() == b"fake-thumbnail"
    assert "Selected: dist/upload/thumbnail.png" in upload_markdown.read_text(encoding="utf-8")
    assert "cache/assets/image/thumbnail-01-final.png" in upload_markdown.read_text(
        encoding="utf-8"
    )
    handoff = json.loads(upload_handoff.read_text(encoding="utf-8"))
    assert handoff["assets"]["thumbnail_path"] == "dist/upload/thumbnail.png"
    assert handoff["metadata"]["source_manifest"] == "cache/plans/publish-package.json"


def _review_ready_state(project_root: Path) -> PipelineState:
    (project_root / "cache" / "assets" / "image").mkdir(parents=True)
    (project_root / "cache" / "rendered").mkdir(parents=True)
    (project_root / "dist").mkdir(parents=True)
    (project_root / "cache" / "assets" / "image" / "visual-001.png").write_bytes(b"fake-image")
    (project_root / "cache" / "rendered" / "scene-001.mp4").write_bytes(b"fake-segment")
    (project_root / "dist" / "final.mp4").write_bytes(b"fake-final")
    return PipelineState(
        episode=EpisodePlan(
            episode_id="episode-001", title="The Dry Brook", tone="cinematic documentary"
        ),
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
        render=RenderPlan(
            jobs=(
                RenderJob(
                    job_id="render-001",
                    renderer="ffmpeg",
                    scene_id="scene-001",
                    output_path="cache/rendered/scene-001.mp4",
                    duration_sec=6.0,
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
    assert any(
        "without valid source_ids or claim_ids" in finding.message
        for finding in result.review.findings
    )
    report = json.loads(
        context.cache.review_artifact("source-grounding").read_text(encoding="utf-8")
    )
    assert report["required"] is True
    assert report["issue_count"] > 0


def test_v2_review_stage_reports_aligned_promise_without_warning(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="episode-001")
    creative_brief = {
        "viewer_promise": "The viewer sees why $200 disappeared from their monthly budget.",
        "click_trigger": "$200 gone before payday.",
        "title_angle": "Why your paycheck feels smaller",
        "thumbnail_angle": "$200 gone",
        "visual_click_object": "a highlighted receipt beside a worried face",
        "retention_promise": "The ending shows the hidden leak and how to spot it.",
    }
    promise_alignment = {key: str(value) for key, value in creative_brief.items()}
    state = _review_ready_state(context.project.root).with_production_brief(
        ProductionBrief(
            title="The Missing $200",
            premise="A personal finance explainer.",
            metadata={"creative_brief": creative_brief},
        )
    )
    state = (
        state.with_script(
            ScriptPlan(
                title="The Missing $200",
                segments=state.require_script().segments,
                metadata={"promise_alignment": promise_alignment},
            )
        )
        .with_assets(
            AssetPlan(
                requests=(
                    AssetRequest(
                        request_id="visual-001",
                        kind="image",
                        prompt="A highlighted receipt beside a worried face and phone bank balance.",
                        metadata={"promise_alignment": promise_alignment},
                    ),
                ),
                assets=state.assets.assets if state.assets else (),
                metadata={"promise_alignment": promise_alignment},
            )
        )
        .with_publish_package(
            PublishPackage(
                episode_id="episode-001",
                title="Why Your Paycheck Feels $200 Smaller",
                description="The receipt shows where the money disappeared.",
                thumbnail_concepts=(
                    ThumbnailConcept(
                        concept_id="thumb-001",
                        overlay_text="$200 GONE",
                        visual_direction="A highlighted receipt beside a worried face.",
                        rationale="Matches the click promise.",
                    ),
                ),
                metadata={
                    "publisher_strategy": {"viewer_promise": creative_brief["viewer_promise"]}
                },
            )
        )
    )

    result = ReviewStage().run(context, state)

    assert result.review is not None
    assert result.review.passed is True
    assert result.review.metadata["promise_review_status"] == "aligned"
    assert not any(
        "production viewer promise" in finding.message for finding in result.review.findings
    )


def test_v2_review_stage_promise_review_is_advisory(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="episode-001")
    creative_brief = {
        "viewer_promise": "The viewer sees why $200 disappeared from their monthly budget.",
        "click_trigger": "$200 gone before payday.",
        "title_angle": "Why your paycheck feels smaller",
        "thumbnail_angle": "$200 gone",
        "visual_click_object": "a highlighted receipt beside a worried face",
        "retention_promise": "The ending shows the hidden leak and how to spot it.",
    }
    state = (
        _review_ready_state(context.project.root)
        .with_production_brief(
            ProductionBrief(
                title="The Missing $200",
                premise="A personal finance explainer.",
                metadata={"creative_brief": creative_brief},
            )
        )
        .with_assets(AssetPlan(requests=(), assets=(), metadata={}))
        .with_publish_package(
            PublishPackage(
                episode_id="episode-001",
                title="A Generic Finance Story",
                description="A general money explainer.",
                thumbnail_concepts=(),
            )
        )
    )

    result = ReviewStage().run(context, state)

    assert result.review is not None
    assert result.review.passed is True
    assert result.review.metadata["promise_review_status"] == "advisory"
    assert any(
        finding.severity == "warning" and "Visual requests" in finding.message
        for finding in result.review.findings
    )
    assert not any(
        finding.severity == "error" and "promise" in finding.message.lower()
        for finding in result.review.findings
    )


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
            return AgentResult(
                intent={"status": "approved", "reason": "Ready to publish."}, confidence=0.9
            )

    result = ReviewStage(agents=AgentRegistry(agents={}).with_agent(_FakeQualityReviewer())).run(
        context, state
    )

    assert result.review is not None
    assert result.review.passed is True
    assert result.review.metadata["quality_reviewer_media_input_count"] == "3"


def test_v2_review_stage_only_blocks_revise_when_quality_reviewer_is_enforced(
    tmp_path: Path,
) -> None:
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


def test_v2_review_stage_falls_back_when_quality_reviewer_contract_is_invalid(
    tmp_path: Path,
) -> None:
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
    assert any(
        finding.artifact_id == "voiceover-main" and "placeholder" in finding.message
        for finding in result.review.findings
    )


def test_v2_review_stage_fails_incomplete_pipeline(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")

    result = ReviewStage().run(context, PipelineState())

    assert result.review is not None
    assert result.review.passed is False
    assert any(
        finding.message == "Missing required episode plan." for finding in result.review.findings
    )
    assert any(finding.message == "No scenes were planned." for finding in result.review.findings)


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


def test_v2_assembly_stage_rebuilds_stale_final_when_segments_are_newer(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from obify.pipeline.stages.render import assembly_stage as assembly_module

    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    segment = context.project.root / "cache" / "renders" / "scene-001.ffmpeg.mp4"
    segment.parent.mkdir(parents=True, exist_ok=True)
    segment.write_bytes(b"fresh-scene")
    final = context.project.root / "dist" / "final.mp4"
    final.parent.mkdir(parents=True, exist_ok=True)
    final.write_bytes(b"stale-final")
    old_time = time.time() - 100
    new_time = time.time()
    os.utime(final, (old_time, old_time))
    os.utime(segment, (new_time, new_time))
    calls: list[tuple[str, ...]] = []

    def _fake_assemble_final_output(
        fake_context: PipelineContext,
        *,
        jobs: tuple[RenderJob, ...],
        output_path: Path,
        ffmpeg_exe: str,
    ) -> tuple[str, str | None]:
        calls.append(tuple(job.output_path for job in jobs))
        output_path.write_bytes(b"rebuilt-final")
        return "assembled", None

    monkeypatch.setattr(assembly_module, "_assemble_final_output", _fake_assemble_final_output)
    state = PipelineState(
        render=RenderPlan(
            jobs=(
                RenderJob(
                    job_id="render-scene-001",
                    renderer="ffmpeg",
                    scene_id="scene-001",
                    output_path="cache/renders/scene-001.ffmpeg.mp4",
                    duration_sec=3.0,
                    status="rendered",
                ),
            )
        ),
        assembly=AssemblyPlan(
            segment_paths=("cache/renders/scene-001.ffmpeg.mp4",),
            output_path="dist/final.mp4",
            metadata={"final_output_status": "assembled"},
        ),
    )

    result = AssemblyStage(require_rendered=True).run(context, state)

    assert calls == [("cache/renders/scene-001.ffmpeg.mp4",)]
    assert final.read_bytes() == b"rebuilt-final"
    assert result.assembly is not None
    assert result.assembly.metadata["final_output_status"] == "assembled"


def test_v2_assembly_stage_blocks_empty_rendered_segments_before_ffmpeg(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from obify.pipeline.stages.render import assembly_stage as assembly_module

    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="ep-001")
    segment = context.project.root / "cache" / "renders" / "tax-is-a-filter.ffmpeg.mp4"
    segment.parent.mkdir(parents=True, exist_ok=True)
    segment.write_bytes(b"")

    def _fail_if_ffmpeg_runs(*_args, **_kwargs):
        raise AssertionError("assembly should reject empty segments before invoking ffmpeg")

    monkeypatch.setattr(assembly_module.subprocess, "run", _fail_if_ffmpeg_runs)
    state = PipelineState(
        render=RenderPlan(
            jobs=(
                RenderJob(
                    job_id="render-tax-is-a-filter",
                    renderer="ffmpeg",
                    scene_id="tax-is-a-filter",
                    output_path="cache/renders/tax-is-a-filter.ffmpeg.mp4",
                    duration_sec=31.3,
                    status="rendered",
                ),
            )
        )
    )

    result = AssemblyStage(require_rendered=True).run(context, state)

    assert result.assembly is not None
    assert result.assembly.metadata["final_output_status"] == "planned"
    assert (
        result.assembly.metadata["final_output_error"]
        == "empty segment file(s): cache/renders/tax-is-a-filter.ffmpeg.mp4"
    )


def test_v2_assembly_stage_normalizes_segments_to_output_spec(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from obify.pipeline.stages.render import assembly_stage as assembly_module

    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={
            "output_spec": {
                "aspect": "landscape",
                "quality": "2k",
                "width": 1920,
                "height": 1080,
                "fps": 30,
            }
        },
    )
    segment = context.project.root / "cache" / "renders" / "scene-001.ffmpeg.mp4"
    segment.parent.mkdir(parents=True, exist_ok=True)
    segment.write_bytes(b"stale-size-segment")
    commands: list[list[str]] = []

    def _fake_probe(path: Path, *, ffmpeg_exe: str) -> dict:
        del path, ffmpeg_exe
        return {
            "streams": [
                {
                    "codec_type": "video",
                    "codec_name": "h264",
                    "width": 1536,
                    "height": 1024,
                    "r_frame_rate": "30/1",
                }
            ]
        }

    def _fake_run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        del kwargs
        commands.append(command)
        Path(command[-1]).write_bytes(b"normalized-final")
        return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

    monkeypatch.setattr(assembly_module, "_probe_media", _fake_probe)
    monkeypatch.setattr(assembly_module.subprocess, "run", _fake_run)
    state = PipelineState(
        render=RenderPlan(
            jobs=(
                RenderJob(
                    job_id="render-scene-001",
                    renderer="ffmpeg",
                    scene_id="scene-001",
                    output_path="cache/renders/scene-001.ffmpeg.mp4",
                    duration_sec=3.0,
                    status="rendered",
                ),
            )
        )
    )

    result = AssemblyStage(require_rendered=True).run(context, state)

    assert commands
    filter_complex = commands[0][commands[0].index("-filter_complex") + 1]
    assert "scale=1920:1080:force_original_aspect_ratio=increase" in filter_complex
    assert "crop=1920:1080" in filter_complex
    assert "fps=30" in filter_complex
    assert result.assembly is not None
    assert result.assembly.metadata["final_output_status"] == "assembled"
    assert result.assembly.metadata["final_output_target"] == {
        "width": 1920,
        "height": 1080,
        "fps": 30,
        "source": "output_spec",
        "aspect": "landscape",
        "quality": "2k",
    }
    assert result.assembly.metadata["final_output_normalization"] == {
        "status": "normalized",
        "reason": "output_spec_mismatch",
        "mode": "cover",
    }
    assert (context.project.root / "dist" / "final.mp4").read_bytes() == b"normalized-final"
    manifest = json.loads(
        (context.project.root / "dist" / "final.obify.json").read_text(encoding="utf-8")
    )
    assert manifest["final_output_normalization"]["reason"] == "output_spec_mismatch"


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
        constraints=("match narration",),
    )

    result = registry.run(inputs)

    assert result.intent["prompt"] == "The Dry Brook cinematic establishing image"
    assert result.confidence == 0.9
    assert result.messages[0].code == "visual.intent"
    assert result.has_errors is False


def test_public_cli_discover_web_ideas_can_create_episode_from_selected_topic(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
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
            assert "Format:" not in str(search_query)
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
                metadata={
                    "provider": "fake",
                    "max_results": max_results,
                    "search_query": search_query,
                },
            )

    monkeypatch.setattr(commands_module, "TavilyTopicDiscoveryProvider", _FakeDiscoveryProvider)
    runner = CliRunner()

    result = runner.invoke(
        public_cli, ["--content-root", str(tmp_path), "init", "channel", "the-footnoted"]
    )
    assert result.exit_code == 0, result.output

    result = runner.invoke(
        public_cli,
        [
            "--content-root",
            str(tmp_path),
            "discover",
            "web-ideas",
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
    from obify.discovery.topics.tavily import TavilyTopicDiscoveryProvider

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


def test_init_episode_requires_an_existing_channel(tmp_path: Path) -> None:
    result = CliRunner().invoke(
        public_cli,
        ["--content-root", str(tmp_path), "init", "episode", "missing-channel", "episode-001"],
    )

    assert result.exit_code != 0
    assert "Run: obify init channel missing-channel" in result.output


def test_init_channel_scaffold_defaults_and_episode_minimal_overrides(tmp_path: Path) -> None:
    runner = CliRunner()

    channel_result = runner.invoke(
        public_cli, ["--content-root", str(tmp_path), "init", "channel", "hidden-cost"]
    )
    assert channel_result.exit_code == 0, channel_result.output

    episode_result = runner.invoke(
        public_cli,
        ["--content-root", str(tmp_path), "init", "episode", "hidden-cost", "why-we-scroll"],
    )
    assert episode_result.exit_code == 0, episode_result.output

    channel = tmp_path / "channels" / "hidden-cost"
    episode = channel / "videos" / "why-we-scroll"
    channel_yaml = (channel / "channel.yaml").read_text(encoding="utf-8")
    channel_config = yaml.safe_load(channel_yaml)
    episode_config = yaml.safe_load((episode / "obify.yaml").read_text(encoding="utf-8"))
    channel_readme = (channel / "README.md").read_text(encoding="utf-8")
    strategy_readme = (channel / "strategy" / "README.md").read_text(encoding="utf-8")
    episode_readme = (episode / "README.md").read_text(encoding="utf-8")

    assert "docs/43-agent-preset-snippets.md" in channel_yaml
    assert "docs/42-agent-role-model-recommendations.md" in channel_yaml
    assert "quality-first and balanced-cost examples" in channel_yaml
    assert "Keep true for default model-backed roles" in channel_yaml
    assert "stick_figure_lecture" in channel_yaml
    assert "custom_later" in channel_yaml
    assert "Volume values are gain multipliers" in channel_yaml
    assert "Multiplier while ducked" in channel_yaml
    assert "storytelling:" not in channel_yaml
    assert channel_config["agents"]["prompt_overrides"] == {
        "plan_director": None,
        "scene_writer": None,
        "publisher": None,
        "packaging_reviewer": None,
    }
    assert channel_config["visual_identity"]["preset"] == "stick_figure_lecture"
    assert channel_config["visual_identity"]["strength"] == "balanced"
    assert (
        channel_config["visual_identity"]["art_direction"]["medium"]
        == "minimal stick-figure animation frames and simple whiteboard diagrams"
    )
    preproduction = channel_config["quality"]["preproduction"]
    assert preproduction["required"] == "auto"
    assert preproduction["cost_forecast"] == {
        "enabled": True,
        "contingency_percent": 20,
        "warning_limit_usd": None,
        "hard_limit_usd": None,
        "require_complete_pricing_for_hard_limit": True,
        "pricing": {
            "voice": {"provider": "elevenlabs", "per_1000_characters_usd": None},
            "image": {"provider": "fal", "per_generation_usd": None},
            "motion": {"provider": "depthflow", "per_second_usd": 0.0},
            "music": {"provider": "elevenlabs", "per_minute_usd": None},
            "sfx": {"provider": "elevenlabs", "per_generation_usd": None},
            "review": {"provider": "openai", "per_asset_usd": None},
        },
    }
    assert channel_config["motion"]["enabled"] is True
    assert channel_config["motion"]["provider"] == "depthflow"
    assert "keep_provider_raw" not in channel_config["motion"]
    assert channel_config["motion"]["depthflow"]["exe"] is None
    assert "preset" not in channel_config["motion"]["depthflow"]
    assert channel_config["motion"]["depthflow"]["estimator"] == "depth_anything_v3"
    assert channel_config["motion"]["depthflow"]["model"] == "depth-anything/DA3MONO-LARGE"
    assert channel_config["motion"]["depthflow"]["fps"] == 30
    assert "width" not in channel_config["motion"]["depthflow"]
    assert "height" not in channel_config["motion"]["depthflow"]
    assert channel_config["motion"]["depthflow"]["ssaa"] == 1.5
    assert "depth_anything_v3" not in channel_config["motion"]["depthflow"]
    assert "scene_executable" not in channel_config["motion"]["depthflow"]
    assert "scene_python" not in channel_config["motion"]["depthflow"]
    assert (
        channel_config["motion"]["fal"]["model"] == "fal-ai/kling-video/v2.1/master/image-to-video"
    )
    assert (
        channel_config["motion"]["fal"]["negative_prompt"]
        == "distorted hands, extra fingers, text, watermark"
    )
    assert channel_config["captions"]["enabled"] is True
    assert channel_config["captions"]["highlight"] == {
        "enabled": True,
        "color": "#FFBF5A",
        "min_duration_sec": 0.24,
        "fade_ms": 60,
        "mode": "smart",
    }
    assert channel_config["audio_mix"] == {
        "target_lufs": -16.0,
        "target_true_peak_db": -1.5,
        "target_lra": 11.0,
        "voiceover_volume": 1.0,
        "music_volume": 0.18,
        "ambience_volume": 0.08,
        "sfx_volume": 0.15,
        "sfx_moment_volume": 0.40,
        "ducking": {"enabled": True, "factor": 0.70},
    }
    assert channel_config["publish"]["thumbnail"] == {
        "candidate_count": 3,
        "selected_candidate": "auto",
        "width": 1280,
        "height": 720,
    }
    assert channel_config["publish"]["platform"] == "youtube"
    assert channel_config["publish"]["packaging"] == {"mode": "automatic"}
    assert channel_config["publish"]["title_style"]["max_length"] == 72
    assert channel_config["publish"]["title_style"]["pattern"] == "curiosity_with_clear_subject"
    assert "you won't believe" in channel_config["publish"]["title_style"]["avoid"]
    assert channel_config["publish"]["thumbnail_style"]["overlay_words"] == "2-5"
    assert channel_config["publish"]["thumbnail_style"]["text_position"] == "left side"
    assert channel_config["publish"]["thumbnail_style"]["text_color"] == "warm off-white"
    assert channel_config["publish"]["thumbnail_style"]["stroke_color"] == "dark charcoal"
    assert channel_config["publish"]["thumbnail_style"]["font"] == "bold condensed sans-serif"
    assert channel_config["publish"]["thumbnail_style"]["callout_device"] == "auto"
    assert channel_config["publish"]["thumbnail_style"]["callout_instruction"] is None
    assert channel_config["publish"]["description_template"]["include_chapters"] is True
    assert channel_config["publish"]["description_template"]["include_sources"] is True
    assert channel_config["publish"]["default_links"] == []
    assert channel_config["publish"]["default_hashtags"] == []
    assert (
        channel_config["publish"]["pinned_comment_style"]["template"]
        == "What part of this story stayed with you most?"
    )
    assert (
        channel_config["publish"]["recurring_cta"]
        == "Subscribe for more cinematic documentary stories."
    )

    assert episode_config["channel_id"] == "hidden-cost"
    assert episode_config["episode_id"] == "why-we-scroll"
    assert episode_config["source_file"] == "input.md"
    assert episode_config["agents"]["prompt_overrides"] == {
        "plan_director": None,
        "scene_writer": None,
        "publisher": None,
        "packaging_reviewer": None,
    }
    assert episode_config["layout_strategy"] == "inherit"
    assert "motion" not in episode_config
    assert "captions" not in episode_config
    assert "generation" not in episode_config
    assert "quality" not in episode_config
    assert "stage_cache" not in episode_config
    assert "clip_planning" not in episode_config
    assert "media_library" not in episode_config
    assert "inputs" not in episode_config
    assert "publish" not in episode_config

    assert channel_config["agents"]["roles"]["motion_director"] is True
    assert channel_config["agents"]["roles"]["publisher"] is True
    assert channel_config["agents"]["roles"]["opportunity_strategist"] is True
    assert channel_config["agents"]["timeout_sec"] == 1800.0
    assert channel_config["agents"]["prompt_cache"] is True
    assert channel_config["agents"]["motion_director"]["max_parallel_batches"] == 2
    role_models = channel_config["models"]["creative"]["roles"]
    assert role_models["plan_director"]["model"] == "gpt-4.1"
    assert role_models["plan_director"]["max_output_tokens"] == 12_288
    assert role_models["scene_writer"]["max_output_tokens"] == 12_288
    assert role_models["visual_director"]["max_output_tokens"] == 8_192
    assert role_models["publisher"]["max_output_tokens"] == 4_096
    assert "Let Intelligence Help Choose The Next Video" in channel_readme
    assert "obify next-video hidden-cost" in channel_readme
    assert "searches, videos, and channels were checked or reused" in channel_readme
    assert "retry resumes unfinished work" in channel_readme
    assert "Start Another Channel From A Niche" in channel_readme
    assert "obify new-channel" in channel_readme
    assert "strategy/README.md" in channel_readme
    assert "obify youtube connect hidden-cost" in channel_readme
    assert "obify youtube connect hidden-cost" in strategy_readme
    assert "obify youtube status hidden-cost" in strategy_readme
    assert "obify youtube disconnect hidden-cost" in strategy_readme
    assert "obify youtube sync hidden-cost" in strategy_readme
    assert "rolling 90-day window" in strategy_readme
    assert "upload copy, and thumbnail prompts" in channel_readme
    assert "Make The Video In Four Clear Steps" in channel_readme
    assert "obify publish videos/the-hidden-cost" not in channel_readme
    assert "upload-handoff.json" not in channel_readme
    assert "New channels use DepthFlow by default" in channel_readme
    assert "Make The Video In Four Clear Steps" in episode_readme
    assert "obify publish ." not in episode_readme
    assert "upload-handoff.json" not in episode_readme
    assert "Motion clip duration follows the voiceover timing" in episode_readme
    assert "New channels use DepthFlow by default" in episode_readme


def test_v2_project_settings_expose_motion_config(tmp_path: Path) -> None:
    from obify.app.cli import commands as commands_module

    channel = tmp_path / "channels" / "hidden-cost"
    episode = channel / "videos" / "episode-001"
    episode.mkdir(parents=True)
    (channel / "channel.yaml").write_text(
        "\n".join(
            (
                "motion:",
                "  enabled: true",
                "  provider: fal",
                "  fal:",
                "    model: fal-ai/kling-video/v2.1/master/image-to-video",
                "    negative_prompt: distorted hands, extra fingers, text, watermark",
            )
        )
        + "\n",
        encoding="utf-8",
    )
    (episode / "obify.yaml").write_text("title: Proof\n", encoding="utf-8")

    settings = commands_module._v2_project_settings(episode)

    assert settings["motion"]["enabled"] is True
    assert settings["motion"]["provider"] == "fal"
    assert settings["motion"]["fal"]["model"] == "fal-ai/kling-video/v2.1/master/image-to-video"
    assert "captions" not in settings
    assert settings["motion_capabilities"].provider_id == "fal"
    assert settings["motion_capabilities"].supports_prompts is True


def test_v2_project_settings_expose_caption_config(tmp_path: Path) -> None:
    from obify.app.cli import commands as commands_module

    channel = tmp_path / "channels" / "hidden-cost"
    episode = channel / "videos" / "episode-001"
    episode.mkdir(parents=True)
    (channel / "channel.yaml").write_text(
        "\n".join(
            (
                "captions:",
                "  enabled: true",
                "  highlight:",
                "    enabled: true",
                "    color: '#11AAEE'",
                "    min_duration_sec: 0.35",
                "    fade_ms: 90",
                "    mode: all",
            )
        )
        + "\n",
        encoding="utf-8",
    )
    (episode / "obify.yaml").write_text("title: Proof\n", encoding="utf-8")

    settings = commands_module._v2_project_settings(episode)

    assert settings["captions"]["highlight"]["color"] == "#11AAEE"
    assert settings["captions"]["highlight"]["min_duration_sec"] == 0.35
    assert settings["captions"]["highlight"]["fade_ms"] == 90
    assert settings["captions"]["highlight"]["mode"] == "all"


def test_public_cli_render_runs_through_subtitles(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from obify.app.cli import commands as commands_module

    episode = tmp_path / "episode-001"
    episode.mkdir()
    captured: dict[str, object] = {}

    def _fake_context_and_options(
        ctx: click.Context, project: Path, **kwargs
    ) -> tuple[PipelineContext, ProductionPipelineOptions]:
        del ctx
        captured["context_stop_after"] = kwargs.get("stop_after")
        context = PipelineContext(
            project_root=project,
            episode_id=project.name,
            settings={"production_mode": "ffmpeg"},
        )
        return context, ProductionPipelineOptions()

    def _fake_load_required_state(
        context: PipelineContext, *, command: str, episode: Path
    ) -> PipelineState:
        del context, episode
        captured["load_command"] = command
        return PipelineState()

    def _fake_run_guided_until(
        context: PipelineContext,
        *,
        options: ProductionPipelineOptions,
        stop_after: str,
        label: str,
        initial_state: PipelineState | None = None,
        start_after: str | None = None,
    ) -> PipelineState:
        del context, options, initial_state
        captured["run_stop_after"] = stop_after
        captured["run_label"] = label
        captured["run_start_after"] = start_after
        return PipelineState(
            assembly=AssemblyPlan(
                segment_paths=("cache/renders/scene-001.ffmpeg.mp4",),
                output_path="dist/final.audio.captioned.mp4",
                metadata={
                    "final_output_status": "assembled",
                    "audio_mix_status": "mixed",
                    "subtitle_status": "burned_in",
                    "subtitle_burn_status": "burned_in",
                    "subtitle_captioned_path": "dist/final.audio.captioned.mp4",
                },
            )
        )

    monkeypatch.setattr(
        commands_module, "_guided_pipeline_context_and_options", _fake_context_and_options
    )
    monkeypatch.setattr(commands_module, "_load_required_pipeline_state", _fake_load_required_state)
    monkeypatch.setattr(commands_module, "_run_guided_until", _fake_run_guided_until)

    result = CliRunner().invoke(public_cli, ["render", str(episode)])

    assert result.exit_code == 0, result.output
    assert captured["context_stop_after"] == "subtitles"
    assert captured["run_stop_after"] == "subtitles"
    assert captured["run_start_after"] == "visual_repair"
    assert "final: dist/final.audio.captioned.mp4" in result.output
    assert "audio mix: mixed" in result.output
    assert "captions: burned_in" in result.output
    assert "next: obify review" in result.output


def test_v2_project_settings_expose_publish_thumbnail_config(tmp_path: Path) -> None:
    from obify.app.cli import commands as commands_module

    channel = tmp_path / "channels" / "hidden-cost"
    episode = channel / "videos" / "episode-001"
    episode.mkdir(parents=True)
    (channel / "channel.yaml").write_text(
        "\n".join(
            (
                "publish:",
                "  thumbnail:",
                "    candidate_count: 4",
                "    selected_candidate: 2",
                "    width: 1280",
                "    height: 720",
                "  title_style:",
                "    max_length: 70",
                "  default_hashtags:",
                "    - '#BibleHistory'",
                "  recurring_cta: Subscribe for more.",
            )
        )
        + "\n",
        encoding="utf-8",
    )
    (episode / "obify.yaml").write_text("title: Proof\n", encoding="utf-8")

    settings = commands_module._v2_project_settings(episode)

    assert settings["publish"]["thumbnail"]["candidate_count"] == 4
    assert settings["publish"]["thumbnail"]["selected_candidate"] == 2
    assert settings["publish"]["thumbnail"]["width"] == 1280
    assert settings["publish"]["thumbnail"]["height"] == 720
    assert settings["publish"]["title_style"]["max_length"] == 70
    assert settings["publish"]["default_hashtags"] == ["#BibleHistory"]
    assert settings["publish"]["recurring_cta"] == "Subscribe for more."


def test_v2_project_settings_defaults_motion_block_to_depthflow(tmp_path: Path) -> None:
    from obify.app.cli import commands as commands_module

    channel = tmp_path / "channels" / "hidden-cost"
    episode = channel / "videos" / "episode-001"
    episode.mkdir(parents=True)
    (channel / "channel.yaml").write_text("motion:\n  enabled: true\n", encoding="utf-8")
    (episode / "obify.yaml").write_text("title: Proof\n", encoding="utf-8")

    settings = commands_module._v2_project_settings(episode)

    assert settings["motion_capabilities"].provider_id == "depthflow"


def test_v2_project_settings_accepts_depthflow_motion_provider(tmp_path: Path) -> None:
    from obify.app.cli import commands as commands_module

    channel = tmp_path / "channels" / "hidden-cost"
    episode = channel / "videos" / "episode-001"
    episode.mkdir(parents=True)
    (channel / "channel.yaml").write_text(
        "\n".join(
            (
                "motion:",
                "  enabled: true",
                "  provider: depthflow",
            )
        )
        + "\n",
        encoding="utf-8",
    )
    (episode / "obify.yaml").write_text("title: Proof\n", encoding="utf-8")

    settings = commands_module._v2_project_settings(episode)

    assert settings["motion"]["provider"] == "depthflow"
    assert settings["motion_capabilities"].provider_id == "depthflow"
    assert settings["motion_capabilities"].runs_locally is True


def test_public_cli_runs_the_pipeline_without_a_v2_namespace(tmp_path: Path) -> None:
    result = CliRunner().invoke(
        public_cli,
        [
            "run",
            str(tmp_path / "episode-001"),
            "--prompt",
            "A documentary opening.",
            "--stop-after",
            "script",
        ],
    )

    assert result.exit_code == 0, result.output
    assert "stopped after: script" in result.output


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
                "review": {
                    "status": "passed",
                    "summary": "Review passed.",
                    "warning_count": 1,
                    "error_count": 0,
                },
                "auto_repair": {"visual_attempt_count": 0, "audio_mix_status": "mixed"},
                "unresolved_issue_count": 1,
                "unresolved_issues": [
                    {
                        "severity": "warning",
                        "category": "audio",
                        "message": "Listen before publishing.",
                    }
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
                "review": {
                    "status": "passed",
                    "summary": "Review passed.",
                    "warning_count": 0,
                    "error_count": 0,
                },
                "auto_repair": {"visual_attempt_count": 1, "audio_mix_status": "mixed"},
                "unresolved_issue_count": 0,
                "unresolved_issues": [],
            }
        )
        + "\n",
        encoding="utf-8",
    )
    package_dir = episode / "cache" / "plans"
    package_dir.mkdir(parents=True, exist_ok=True)
    (package_dir / "publish-package.json").write_text(
        json.dumps(
            {
                "episode_id": "episode-001",
                "title": "Why The Brook Went Dry",
                "description": "A copy-ready upload description.",
                "tags": ["elijah", "dry brook"],
                "chapters": [{"start_sec": 0.0, "label": "The dry brook"}],
                "thumbnail_candidates": [
                    {
                        "candidate_id": "thumbnail-01",
                        "path": "cache/assets/image/thumbnail-01.png",
                        "width": 1280,
                        "height": 720,
                        "selected": True,
                    }
                ],
                "selected_thumbnail_path": "cache/assets/image/thumbnail-01.png",
                "metadata": {"publisher_status": "applied"},
            }
        )
        + "\n",
        encoding="utf-8",
    )

    result = CliRunner().invoke(public_cli, ["review", "actions", str(episode)])

    assert result.exit_code == 0, result.output
    assert "creator review: episode-001" in result.output
    assert "upload package: ready - cache/plans/publish-package.json" in result.output
    assert "upload title: Why The Brook Went Dry" in result.output
    assert "thumbnail: cache/assets/image/thumbnail-01.png (1 candidate(s))" in result.output
    assert "approve: ready" in result.output
    assert "request_revision: ready" in result.output
    assert "repair_visuals: not now" in result.output
    assert "Watch the final video, then approve it or request revisions." in result.output


def test_v2_command_ux_helpers_print_consistent_minimal_guidance(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from obify.app.cli import commands as commands_module

    episode = tmp_path / "channels" / "hidden-cost" / "videos" / "episode-001"

    commands_module._print_command_start("plan", episode, production_mode="ffmpeg")
    commands_module._print_command_result_header("planned")
    commands_module._print_command_next("prepare", episode)

    output = capsys.readouterr().out
    assert "Planning: episode-001" in output
    assert "mode: ffmpeg" in output
    assert "done: planned" in output
    assert f"next: obify prepare {episode}" in output


def test_public_cli_plan_omits_redundant_live_progress_banner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace
    from obify.app.cli import commands as commands_module

    episode = tmp_path / "channels" / "hidden-cost" / "videos" / "episode-001"
    context = PipelineContext(
        project_root=episode,
        episode_id=episode.name,
        settings={"production_mode": "ffmpeg"},
    )

    def fake_guided_context(*args, **kwargs):
        return context, SimpleNamespace()

    def fake_run_guided_until(*args, **kwargs):
        return SimpleNamespace(
            script=SimpleNamespace(segments=(object(),)),
            scenes=(object(), object()),
            publish_package=None,
            artifacts={"plan_quality": {"status": "approved"}, "plan_cost": {}},
        )

    monkeypatch.setattr(
        commands_module, "_guided_pipeline_context_and_options", fake_guided_context
    )
    monkeypatch.setattr(commands_module, "_run_guided_until", fake_run_guided_until)

    result = CliRunner().invoke(public_cli, ["plan", str(episode)])

    assert result.exit_code == 0, result.output
    assert "Planning: episode-001" not in result.output
    assert "mode: ffmpeg" not in result.output
    assert "done: planned" in result.output
    assert "script: 1 segment(s)" in result.output


def test_public_cli_review_actions_enable_visual_repair_for_unresolved_visual_issue(
    tmp_path: Path,
) -> None:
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
                "review": {
                    "status": "failed",
                    "summary": "Review failed.",
                    "warning_count": 0,
                    "error_count": 1,
                },
                "auto_repair": {"visual_attempt_count": 1, "audio_mix_status": "mixed"},
                "unresolved_issue_count": 1,
                "unresolved_issues": [
                    {
                        "severity": "error",
                        "category": "visual",
                        "message": "Visual does not match narration.",
                    }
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

    def _fake_write(
        context: PipelineContext, state: PipelineState, *, decision: str, note: str, policy
    ) -> Path:
        calls["decision"] = decision
        calls["note"] = note
        path = context.cache.review_artifact("human-approval")
        path.parent.mkdir(parents=True)
        path.write_text("{}\n", encoding="utf-8")
        return path

    monkeypatch.setattr(commands_module, "_v2_project_settings", lambda project: {})
    monkeypatch.setattr(commands_module, "load_state_from_plans", lambda context: PipelineState())
    monkeypatch.setattr(commands_module, "write_human_approval", _fake_write)
    monkeypatch.setattr(
        commands_module,
        "_print_publish_gate_summary",
        lambda context: commands_module.click.echo("publish gate: ok"),
    )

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

    def _fake_write(
        context: PipelineContext, state: PipelineState, *, decision: str, note: str, policy
    ) -> Path:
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
    persisted = json.loads(
        (episode / "cache" / "plans" / "research-dossier.json").read_text(encoding="utf-8")
    )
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
        "topic: The Dry Brook\nsummary: Notes without source trail.\n",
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
            claims=(
                ResearchClaim(
                    claim_id="claim-001", text="The brook dried up.", source_ids=("src-001",)
                ),
            ),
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

    dossier = TavilyResearchProvider(api_key="tvly-test", search_client=_fake_search).research(
        context, PipelineState()
    )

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
            sources=(
                ResearchSource(
                    source_id="src-001", title="Prior", url="https://example.test/prior"
                ),
            ),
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


def test_v2_gpt_researcher_provider_emits_curated_progress(tmp_path: Path) -> None:
    class _FakeResearcher:
        def __init__(self, query: str, report_type: str):
            self.query = query
            self.report_type = report_type

        async def conduct_research(self) -> None:
            print("internal source discovery log")

        async def write_report(self, custom_prompt: str = "") -> str:
            return "Claim: A cited detail.\nSource: [Source](https://example.test/source)\nConfidence: high"

        def get_research_sources(self):
            return [{"title": "Source", "url": "https://example.test/source"}]

    recorder = _ProgressRecorder()
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="episode-001",
        settings={"title": "Curated Research", "prompt": "Research curated progress."},
        progress=recorder,
    )

    dossier = GPTResearcherProvider(
        query="Curated research progress",
        profile="standard",
        researcher_factory=_FakeResearcher,
    ).research(context, PipelineState())

    stage_events = [event for event in recorder.events if event.event_type == "stage_message"]
    subjects = [event.metadata.get("subject") for event in stage_events]
    messages = [event.message for event in stage_events]

    assert dossier is not None
    assert all(event.stage == "brief_research" for event in stage_events)
    actions = [event.metadata.get("action") for event in stage_events]
    assert "preparing query and provider config" in actions
    assert "initializing research session" in actions
    assert "discovering and reading sources" in actions
    assert "writing evidence dossier" in actions
    assert "collecting source list, images, and costs" in actions
    assert "research artifact collected" in actions
    assert "searching, scraping, and summarizing" in subjects
    assert "synthesizing source-backed findings" in subjects
    assert any("profile=standard" in message for message in messages)
    assert any("captured=" in message for message in messages)
    assert not any("internal source discovery log" in message for message in messages)


def test_v2_gpt_researcher_profile_defaults_do_not_apply_timeout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class _FakeResearcher:
        def __init__(self, query: str, report_type: str):
            self.query = query
            self.report_type = report_type

        async def conduct_research(self) -> None:
            pass

        async def write_report(self, custom_prompt: str = "") -> str:
            return "Claim: A cited detail.\nSource: [Source](https://example.test/source)\nConfidence: high"

        def get_research_sources(self):
            return [{"title": "Source", "url": "https://example.test/source"}]

    async def _fail_wait_for(*args, **kwargs):
        raise AssertionError("default GPT Researcher profiles should not use asyncio.wait_for")

    monkeypatch.setattr("obify.research.gpt_researcher.asyncio.wait_for", _fail_wait_for)
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="episode-001",
        settings={"title": "Curated Research", "prompt": "Research curated progress."},
    )

    dossier = GPTResearcherProvider(
        query="Curated research progress",
        profile="standard",
        researcher_factory=_FakeResearcher,
    ).research(context, PipelineState())

    assert dossier is not None


def test_v2_gpt_researcher_provider_captures_noisy_provider_output(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    class _NoisyResearcher:
        def __init__(self, query: str, report_type: str):
            self.query = query
            self.report_type = report_type

        async def conduct_research(self) -> None:
            print("gpt researcher stdout progress")
            print("gpt researcher stderr progress", file=sys.stderr)
            logging.getLogger("research").warning("gpt researcher research logger")
            logging.getLogger("scraper").warning("gpt researcher scraper logger")
            os.write(1, b"gpt researcher native stdout progress\n")
            os.write(
                2,
                b"encoding error : input conversion failed due to input error, bytes \x8f\x7b\xa6\xd7\n",
            )

        async def write_report(self, custom_prompt: str = "") -> str:
            print("gpt researcher report progress")
            return "Noisy deep report."

        def get_research_sources(self):
            return [{"title": "Noisy Source", "url": "https://example.test/noisy"}]

    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="episode-001",
        settings={"title": "Noisy Research", "prompt": "Research noisy provider output."},
    )

    dossier = GPTResearcherProvider(
        query="Noisy provider output",
        researcher_factory=_NoisyResearcher,
    ).research(context, PipelineState())

    captured = capsys.readouterr()
    assert dossier is not None
    assert "gpt researcher" not in captured.out
    assert "gpt researcher" not in captured.err
    provider_log_path = context.project.logs_dir / "gpt-researcher-output.log"
    assert provider_log_path.exists()
    provider_log = provider_log_path.read_text(encoding="utf-8")
    assert "gpt researcher stdout progress" in provider_log
    assert "gpt researcher stderr progress" in provider_log
    assert "gpt researcher research logger" in provider_log
    assert "gpt researcher scraper logger" in provider_log
    assert "gpt researcher native stdout progress" in provider_log
    assert "encoding error : input conversion failed" in provider_log
    assert not (context.project.logs_dir / "gpt-researcher-native-stdout.tmp").exists()
    assert not (context.project.logs_dir / "gpt-researcher-native-stderr.tmp").exists()

    artifact_path = context.project.cache_path("research", "gpt-researcher-output.json")
    artifact = json.loads(artifact_path.read_text(encoding="utf-8"))
    assert artifact["captured_log_path"] == "cache/logs/gpt-researcher-output.log"


def test_v2_gpt_researcher_provider_shapes_producer_brief_into_evidence_query(
    tmp_path: Path,
) -> None:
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
    assert calls[0]["query"].startswith(
        "Research source-backed factual evidence for the episode concept: The Vanishing Village"
    )
    assert (
        "Do not assume the episode title is the name of a real person, place, or event"
        in calls[0]["query"]
    )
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
    assert (
        normalized.claims[0].text == "Elijah is told to hide by the brook Cherith during a drought."
    )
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


def test_v2_research_normalizer_rejects_working_title_entity_claims_without_source_support() -> (
    None
):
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
        lambda ctx: Settings(
            providers=ProviderSettings(tavily=TavilySettings(api_key="tvly-test"))
        ),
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
    persisted = json.loads(
        (episode / "cache" / "plans" / "research-dossier.json").read_text(encoding="utf-8")
    )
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
    persisted = json.loads(
        (episode / "cache" / "plans" / "research-dossier.json").read_text(encoding="utf-8")
    )
    assert persisted["metadata"]["status"] == "ready"
    assert persisted["claims"][0]["source_ids"] == ["src-001"]


def test_public_cli_research_inspect_recommends_normalize_for_intermediate_dossier(
    tmp_path: Path,
) -> None:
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
    assert (
        "next: normalize this deep research into a publish-ready ResearchDossier" in result.output
    )
    persisted = json.loads(
        (episode / "cache" / "plans" / "research-dossier.json").read_text(encoding="utf-8")
    )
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
                },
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
    context.ensure_structure()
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
                {
                    "asset_id": "visual-001",
                    "kind": "image",
                    "metadata": {"provider": "fal", "placeholder": False},
                },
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
            "decisions": [
                {"asset_id": "visual-001", "status": "approved", "reason": "Looks good."}
            ],
            "metadata": {
                "reviewer": "openai_vision",
                "repair_attempt_count": 0,
                "selected_asset_ids": {},
            },
        },
    )
    context.manifests.write_json(
        context.cache.plan_artifact("motion-plan"),
        {
            "provider": "fal",
            "clips": [
                {
                    "clip_id": "clip-001",
                    "source_asset_id": "visual-001",
                    "provider": "fal",
                    "output_path": "cache/motion/clips/clip-001.motion.mp4",
                    "start_sec": 0.0,
                    "end_sec": 4.0,
                    "duration_sec": 4.0,
                    "motion_intent": "slow push",
                    "status": "rendered",
                }
            ],
            "requests": [],
            "results": [
                {
                    "clip_id": "clip-001",
                    "request_id": "motion-request-001",
                    "provider": "fal",
                    "output_path": "cache/motion/clips/clip-001.motion.mp4",
                    "status": "rendered",
                }
            ],
            "metadata": {
                "motion_render_reused_count": 2,
                "motion_render_new_count": 1,
                "motion_render_failed_count": 0,
            },
        },
    )
    context.manifests.write_json(
        context.cache.plan_artifact("motion-quality"),
        {
            "kind": "obify.v2.motion_quality",
            "status": "passed",
            "checked_clip_ids": ["clip-001"],
            "failed_clip_ids": [],
            "findings": [],
            "metadata": {"checked_count": 1, "failed_count": 0},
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
        context.cache.plan_artifact("publish-package"),
        {
            "episode_id": "episode-004",
            "title": "Provider Acceptance Upload",
            "description": "Ready-to-copy description.",
            "tags": ["provider", "acceptance"],
            "chapters": [{"start_sec": 0.0, "label": "Open"}],
            "thumbnail_candidates": [
                {
                    "candidate_id": "thumbnail-01",
                    "path": "cache/assets/image/thumbnail-01.png",
                    "width": 1280,
                    "height": 720,
                    "selected": True,
                }
            ],
            "selected_thumbnail_path": "cache/assets/image/thumbnail-01.png",
            "metadata": {"publisher_status": "applied"},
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
    assert (
        "visual quality: decisions=1 statuses=approved=1 reviewer=openai_vision repairs=0 selected_repairs=0"
        in result.output
    )
    assert (
        "motion: provider=fal engine=cloud clips=1 ready=1 failed=0 outputs=rendered=1 reused=2 new=1 render_failed=0"
        in result.output
    )
    assert "motion quality: status=passed checked=1 failed=0 issues=-" in result.output
    assert "audio mix: status=mixed inputs=3 kinds=music=1, sfx=1, voiceover=1" in result.output
    assert "review: passed - Review passed with 0 warning(s)." in result.output
    assert "upload package: ready - cache/plans/publish-package.json" in result.output
    assert "upload title: Provider Acceptance Upload" in result.output
    assert (
        "publish gate: status=publish_approved final=publish_ready technical=true creative=true publishable=true"
        in result.output
    )


def test_public_cli_acceptance_clean_requires_zero_warning_review(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from obify.app.cli import commands as commands_module

    channel = tmp_path / "provider-acceptance"
    episode = channel / "videos" / "episode-004"
    episode.mkdir(parents=True)
    (episode / "obify.yaml").write_text(
        "title: Acceptance\nprompt: Clean fixture.\n", encoding="utf-8"
    )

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
    (episode / "obify.yaml").write_text(
        "title: Acceptance\nprompt: Clean fixture.\n", encoding="utf-8"
    )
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
            {
                "segment_paths": ("cache/renders/scene-001.ffmpeg.mp4",),
                "output_path": "dist/final.mp4",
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
        return state

    monkeypatch.setattr(commands_module, "_v2_project_settings", _fake_settings)
    monkeypatch.setattr(commands_module, "run_production_pipeline", _fake_run)

    result = CliRunner().invoke(
        public_cli, ["acceptance", "clean", str(channel), "--approve", "--note", "Approved."]
    )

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

    monkeypatch.setattr(
        commands_module.FalSdkImageClient, "check_reference_upload", _fake_check_reference_upload
    )

    result = CliRunner().invoke(
        public_cli, ["--settings", str(settings), "acceptance", "fal-upload", str(reference)]
    )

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
        "providers:\n  tavily:\n    api_key: tvly-test-secret\n",
        encoding="utf-8",
    )

    settings = load_settings(settings_path)

    assert settings.providers.tavily.api_key == "tvly-test-secret"


def test_public_cli_pilot_run_requires_zero_warning_review_by_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from obify.app.cli import commands as commands_module

    episode = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-pilot"
    episode.mkdir(parents=True)
    (episode / "obify.yaml").write_text(
        "title: Pilot\nprompt: Real channel pilot.\n", encoding="utf-8"
    )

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
        "title: Pilot\nprompt: Research-backed pilot.\ngeneration:\n  voice:\n    enabled: false\n",
        encoding="utf-8",
    )

    result = CliRunner().invoke(public_cli, ["pilot", "run", str(episode), "--research-backed"])

    assert result.exit_code == 1
    assert "research-backed pilot: blocked" in result.output
    assert "pilot failed: normalized source-grounded research is required" in result.output
    report = json.loads(
        (episode / "cache" / "reviews" / "research-backed-pilot.json").read_text(encoding="utf-8")
    )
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
        "title: Pilot\nprompt: Research-backed pilot.\ngeneration:\n  voice:\n    enabled: false\n",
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
                claims=(
                    ResearchClaim(
                        claim_id="claim-001", text="Supported claim.", source_ids=("src-001",)
                    ),
                ),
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
    (episode / "obify.yaml").write_text(
        "title: Pilot\nprompt: Real channel pilot.\n", encoding="utf-8"
    )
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
            {
                "segment_paths": ("cache/renders/scene-001.ffmpeg.mp4",),
                "output_path": "dist/final.mp4",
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
        return state

    monkeypatch.setattr(commands_module, "_v2_project_settings", _fake_settings)
    monkeypatch.setattr(commands_module, "run_production_pipeline", _fake_run)

    result = CliRunner().invoke(
        public_cli, ["pilot", "run", str(episode), "--approve", "--note", "Pilot approved."]
    )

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
    write_human_approval(
        context, state, decision="approve_with_notes", note="Watched and approved."
    )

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
    write_human_approval(
        context, state, decision="approve_with_notes", note="Technical pilot approved."
    )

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
    write_human_approval(
        context, state, decision="approve_with_notes", note="Watched and approved."
    )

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
    write_human_approval(
        context, state, decision="approve_with_notes", note="Technical pilot approved."
    )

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
    write_human_approval(
        context, state, decision="approve_with_notes", note="Watched and approved."
    )

    result = CliRunner().invoke(public_cli, ["proof", "video", str(episode)])

    assert result.exit_code == 0, result.output
    assert "voiceover: voiceover" in result.output
    assert "visual media: real=1 placeholder=0" in result.output
    assert "visual quality: present" in result.output
    assert "audio mix: mixed" in result.output
    assert "proof report: cache/reviews/proof-video.json" in result.output
    report = json.loads(
        (episode / "cache" / "reviews" / "proof-video.json").read_text(encoding="utf-8")
    )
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
    report = json.loads(
        (episode / "cache" / "reviews" / "proof-assembly-dry-run.json").read_text(encoding="utf-8")
    )
    assert report["status"] == "ready_for_provider_render"
    assert report["media"]["imported_visual_asset_count"] == 1
    assert report["source_paths"] == [source.as_posix()]
    assert report["blocking_issues"] == []
    assert report["expected_full_proof_blockers"]


def test_public_cli_proof_assembly_dry_run_blocks_without_external_visual(tmp_path: Path) -> None:
    episode = tmp_path / "channels" / "history" / "videos" / "episode-proof"
    episode.mkdir(parents=True)
    (episode / "obify.yaml").write_text(
        "title: Elijah And The Dry Brook\nprompt: Elijah waits beside a dry brook.\n",
        encoding="utf-8",
    )

    result = CliRunner().invoke(public_cli, ["proof", "assembly-dry-run", str(episode), "--strict"])

    assert result.exit_code == 1
    assert "proof assembly dry-run: blocked" in result.output
    assert "No external or existing visual media was selected before generation." in result.output
    report = json.loads(
        (episode / "cache" / "reviews" / "proof-assembly-dry-run.json").read_text(encoding="utf-8")
    )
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


class _RecordingFalImageClient:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    def generate_image(
        self,
        *,
        model: str,
        prompt: str,
        output_path: Path,
        reference_images: tuple[str, ...],
        generation_arguments: dict | None = None,
    ) -> dict:
        self.calls.append(
            {
                "model": model,
                "prompt": prompt,
                "reference_images": reference_images,
                "generation_arguments": generation_arguments,
            }
        )
        output_path.write_bytes(b"generated-image")
        return {"request_id": "fal-test-001"}


def test_v2_continuity_stage_blocks_high_lock_without_ready_references(tmp_path: Path) -> None:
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

    with pytest.raises(ContinuityError, match="require ready reference_images"):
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


def test_v2_character_registry_accepts_phase_one_contract_fields(tmp_path: Path) -> None:
    from obify.characters.registry import load_character_registry

    reference = tmp_path / "viewer-front.png"
    reference.write_bytes(b"reference")

    registry = load_character_registry(
        tmp_path,
        {
            "characters": {
                "viewer": {
                    "scope": "channel",
                    "lock": "high",
                    "status": "approved",
                    "aliases": ["you", "the viewer", "audience avatar"],
                    "reference_images": ["viewer-front.png"],
                    "reference_set_id": "viewer-v1",
                    "description": "Recurring audience avatar.",
                    "traits": ["cross-border freelancer"],
                    "source": "manual",
                    "version": 2,
                    "reference_count": 3,
                    "reference_styles": ["front portrait", "three-quarter portrait"],
                }
            }
        },
    )

    profile = registry.characters[0]
    assert profile.character_id == "viewer"
    assert profile.scope == "channel"
    assert profile.status == "ready"
    assert profile.aliases == ("you", "the viewer", "audience avatar")
    assert profile.approved is True
    assert profile.source == "manual"
    assert profile.version == 2
    assert profile.reference_images == (reference.resolve().as_posix(),)


def test_v2_character_registry_infers_needs_reference_status_for_unapproved_locked_character(
    tmp_path: Path,
) -> None:
    from obify.characters.registry import load_character_registry

    registry = load_character_registry(tmp_path, {"characters": {"viewer": {"lock": "high"}}})

    assert registry.characters[0].status == "needs_reference"
    assert registry.characters[0].approved is False


@pytest.mark.parametrize(
    ("field", "value", "message"),
    (
        ("scope", "global", "scope must be channel, episode, generated, or generic"),
        ("status", "complete", "status must be draft, needs_reference, ready, or rejected"),
        ("aliases", [""], "aliases must be a list of strings"),
        ("version", 0, "version must be an integer >= 1"),
    ),
)
def test_v2_character_registry_rejects_invalid_phase_one_contract_fields(
    tmp_path: Path,
    field: str,
    value: object,
    message: str,
) -> None:
    from obify.characters.registry import CharacterRegistryError, load_character_registry

    with pytest.raises(CharacterRegistryError, match=message):
        load_character_registry(tmp_path, {"characters": {"viewer": {field: value}}})


def test_v2_character_registry_loads_scoped_channel_and_episode_characters(tmp_path: Path) -> None:
    from obify.characters.registry import load_character_registry

    channel = tmp_path / "channels" / "money-without-borders"
    episode = channel / "videos" / "episode-001"
    channel_reference = channel / "assets" / "characters" / "viewer" / "v1" / "front.png"
    episode_reference = episode / "assets" / "characters" / "bank-clerk.png"
    channel_reference.parent.mkdir(parents=True)
    episode_reference.parent.mkdir(parents=True)
    channel_reference.write_bytes(b"viewer")
    episode_reference.write_bytes(b"bank")

    registry = load_character_registry(
        episode,
        {
            "characters": {
                "channel": {
                    "viewer": {
                        "lock": "high",
                        "reference_images": ["assets/characters/viewer/v1/front.png"],
                        "aliases": ["you"],
                    }
                },
                "episode": {
                    "bank_clerk": {
                        "lock": "soft",
                        "reference_images": ["assets/characters/bank-clerk.png"],
                    }
                },
            }
        },
    )

    viewer = registry.get("viewer")
    bank_clerk = registry.get("bank_clerk")
    assert viewer is not None
    assert viewer.scope == "channel"
    assert viewer.reference_images == (channel_reference.resolve().as_posix(),)
    assert viewer.aliases == ("you",)
    assert bank_clerk is not None
    assert bank_clerk.scope == "episode"
    assert bank_clerk.reference_images == (episode_reference.resolve().as_posix(),)


def test_v2_character_registry_serializes_stage_settings_as_scoped_config(tmp_path: Path) -> None:
    from obify.characters.registry import character_registry_to_config, load_character_registry

    channel = tmp_path / "channels" / "the-currency-gap"
    episode = channel / "videos" / "episode-001"
    reference = channel / "assets" / "characters" / "viewer" / "character.png"
    reference.parent.mkdir(parents=True)
    reference.write_bytes(b"viewer")
    registry = load_character_registry(
        episode,
        {
            "characters": {
                "channel": {
                    "viewer": {
                        "lock": "high",
                        "reference_images": ["assets/characters/viewer/character.png"],
                        "aliases": ["you"],
                    }
                }
            }
        },
    )

    config = character_registry_to_config(registry)
    reloaded = load_character_registry(episode, config)

    assert set(config["characters"]) == {"channel"}
    assert set(config["characters"]["channel"]) == {"viewer"}
    assert reloaded.get("viewer") is not None
    assert reloaded.get("viewer").scope == "channel"


def test_v2_character_registry_allows_reserved_character_id_inside_scope(tmp_path: Path) -> None:
    from obify.characters.registry import load_character_registry

    registry = load_character_registry(
        tmp_path,
        {
            "characters": {
                "generated": {
                    "channel": {
                        "lock": "soft",
                        "description": "A detected character whose id collides with a scope word.",
                    }
                }
            }
        },
    )

    assert registry.get("channel") is not None
    assert registry.get("channel").scope == "generated"


def test_v2_character_registry_rejects_scoped_character_id_collision(tmp_path: Path) -> None:
    from obify.characters.registry import CharacterRegistryError, load_character_registry

    with pytest.raises(CharacterRegistryError, match="defined in multiple scopes"):
        load_character_registry(
            tmp_path / "channels" / "money-without-borders" / "videos" / "episode-001",
            {
                "characters": {
                    "channel": {"viewer": {"lock": "high"}},
                    "episode": {"viewer": {"lock": "soft"}},
                }
            },
        )


def test_v2_character_registry_rejects_mixed_scoped_and_legacy_entries(tmp_path: Path) -> None:
    from obify.characters.registry import CharacterRegistryError, load_character_registry

    with pytest.raises(CharacterRegistryError, match="cannot mix scope groups with character ids"):
        load_character_registry(
            tmp_path,
            {
                "characters": {
                    "channel": {"viewer": {"lock": "high"}},
                    "bank_clerk": {"lock": "soft"},
                }
            },
        )


def test_v2_character_registry_rejects_missing_manual_reference_images(tmp_path: Path) -> None:
    from obify.characters.registry import CharacterRegistryError, load_character_registry

    with pytest.raises(CharacterRegistryError, match="missing reference image"):
        load_character_registry(
            tmp_path,
            {
                "characters": {
                    "viewer": {
                        "lock": "high",
                        "source": "manual",
                        "reference_images": ["missing-viewer.png"],
                    }
                }
            },
        )


def test_v2_character_reference_stage_regenerates_deleted_generated_references(
    tmp_path: Path,
) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="episode-001",
        settings={
            "characters": {
                "elijah": {
                    "lock": "high",
                    "scope": "generated",
                    "status": "ready",
                    "source": "generated_reference",
                    "approved": True,
                    "reference_count": 2,
                    "reference_set_id": "elijah-generated-reference",
                    "reference_images": (
                        "cache/assets/characters/elijah/v1/reference-01.png",
                        "cache/assets/characters/elijah/v1/reference-02.png",
                    ),
                }
            }
        },
    )
    existing = (
        context.project.root
        / "cache"
        / "assets"
        / "characters"
        / "elijah"
        / "v1"
        / "reference-02.png"
    )
    existing.parent.mkdir(parents=True)
    existing.write_bytes(b"reference-02")
    state = PipelineState(
        assets=AssetPlan(
            requests=(
                AssetRequest(
                    request_id="visual-001",
                    kind="image",
                    prompt="Elijah by a dry brook.",
                    metadata={"character_ids": ("elijah",)},
                ),
            )
        )
    )

    referenced = CharacterReferenceStage(provider=DeterministicImageProvider()).run(context, state)

    profile = next(
        item
        for item in referenced.artifacts["character_reference"]["character_ids"]
        if item == "elijah"
    )
    assert profile == "elijah"
    generated_dir = context.project.root / "cache" / "assets" / "characters" / "elijah"
    regenerated = tuple(generated_dir.glob("reference-*.png"))
    assert len(regenerated) == 1
    assert existing.exists()
    assert referenced.artifacts["character_reference"]["generated_character_ids"] == ("elijah",)
    stored = context.settings["characters"]["generated"]["elijah"]
    assert stored["status"] == "needs_review"
    assert stored["approved"] is False
    assert regenerated[0].as_posix() in stored["reference_images"]
    assert existing.as_posix() not in stored["reference_images"]


def test_v2_character_reference_stage_does_not_regenerate_rejected_character(
    tmp_path: Path,
) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="episode-001",
        settings={
            "characters": {
                "elijah": {
                    "lock": "high",
                    "scope": "generated",
                    "status": "rejected",
                    "source": "generated_reference",
                    "reference_count": 1,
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
                    prompt="Elijah by a dry brook.",
                    metadata={"character_ids": ("elijah",)},
                ),
            )
        )
    )

    referenced = CharacterReferenceStage(provider=DeterministicImageProvider()).run(context, state)

    assert referenced.artifacts["character_reference"]["generated_count"] == 0
    assert not (
        context.project.root
        / "cache"
        / "assets"
        / "characters"
        / "elijah"
        / "v1"
        / "reference-01.png"
    ).exists()


def test_v2_continuity_stage_prunes_deleted_references_from_cached_reference_plan(
    tmp_path: Path,
) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="episode-001")
    context.ensure_structure()
    context.manifests.write_json(
        context.cache.plan_artifact("character-reference-plan"),
        {
            "characters": (
                {
                    "character_id": "elijah",
                    "scope": "generated",
                    "lock": "high",
                    "status": "ready",
                    "source": "generated_reference",
                    "approved": True,
                    "reference_images": (
                        (
                            context.project.root
                            / "cache"
                            / "assets"
                            / "characters"
                            / "elijah"
                            / "v1"
                            / "reference-01.png"
                        ).as_posix(),
                    ),
                    "reference_set_id": "elijah-generated-reference",
                },
            )
        },
    )
    state = PipelineState(
        assets=AssetPlan(
            requests=(
                AssetRequest(
                    request_id="visual-001",
                    kind="image",
                    prompt="Elijah by a dry brook.",
                    metadata={"character_ids": ("elijah",)},
                ),
            )
        )
    )

    with pytest.raises(ContinuityError, match="require ready reference_images"):
        ContinuityStage().run(context, state)


def test_v2_character_planning_promotes_recurring_cast_before_reference_generation(
    tmp_path: Path,
) -> None:
    channel = tmp_path / "channels" / "money-without-borders"
    episode = channel / "videos" / "episode-001"
    viewer_reference = channel / "assets" / "characters" / "viewer" / "v1" / "front.png"
    viewer_reference.parent.mkdir(parents=True)
    viewer_reference.write_bytes(b"viewer")
    context = PipelineContext(
        project_root=episode,
        episode_id="episode-001",
        settings={
            "characters": {
                "channel": {
                    "viewer": {
                        "lock": "high",
                        "reference_images": ["assets/characters/viewer/v1/front.png"],
                        "reference_set_id": "viewer-v1",
                    }
                }
            }
        },
    )
    state = PipelineState(
        script=ScriptPlan(
            title="The Bank Visit",
            segments=(
                ScriptSegment(
                    segment_id="seg-001",
                    scene_id="scene-001",
                    text="You meet the bank clerk.",
                    metadata={
                        "character_ids": ("viewer", "bank_clerk"),
                        "visual_anchor": "Viewer at a bank counter with a clerk",
                        "character_traits": ["procedural", "professional"],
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
                    visual_brief="Viewer speaks to the bank clerk.",
                    character_ids=("viewer", "bank_clerk"),
                ),
            )
        ),
        assets=AssetPlan(
            requests=(
                AssetRequest(
                    request_id="visual-001",
                    kind="image",
                    scene_id="scene-001",
                    prompt="Viewer and bank clerk at a bank counter.",
                    metadata={
                        "clip_id": "scene-001-clip-01",
                        "character_ids": ("viewer", "bank_clerk"),
                    },
                ),
            )
        ),
    )

    planned = CharacterPlanningStage().run(context, state)
    referenced = CharacterReferenceStage(provider=DeterministicImageProvider()).run(
        context, planned
    )
    reviewed = _approve_character_references(context, referenced)
    guarded = ContinuityStage().run(context, reviewed)

    registry_payload = planned.artifacts["character_registry"]
    characters = {item.character_id: item for item in registry_payload["characters"]}
    assert characters["viewer"].scope == "channel"
    assert characters["viewer"].reference_images == (viewer_reference.resolve().as_posix(),)
    assert characters["bank_clerk"].scope == "generated"
    assert characters["bank_clerk"].lock == "soft"
    assert characters["bank_clerk"].status == "needs_reference"
    assert registry_payload["metadata"]["detected_character_ids"] == ("bank_clerk",)
    appearances = planned.artifacts["character_appearances"]["appearances"]
    assert any(
        item.character_id == "bank_clerk" and item.request_id == "visual-001"
        for item in appearances
    )
    assert (episode / "cache" / "plans" / "character-registry.json").exists()
    assert (episode / "cache" / "plans" / "character-appearances.json").exists()
    assert referenced.artifacts["character_reference"]["generated_character_ids"] == ("bank_clerk",)
    request = guarded.assets.requests[0]  # type: ignore[union-attr]
    assert request.metadata["reference_set_ids"] == ("viewer-v1", "bank_clerk-generated-reference")
    assert len(request.metadata["reference_images"]) == 2


def test_v2_character_reference_stage_ignores_one_off_unconfigured_characters(
    tmp_path: Path,
) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="episode-001")
    state = PipelineState(
        assets=AssetPlan(
            requests=(
                AssetRequest(
                    request_id="visual-001",
                    kind="image",
                    scene_id="scene-001",
                    prompt="A passerby crosses the frame.",
                    metadata={"character_ids": ("passerby",)},
                ),
            )
        )
    )

    planned = CharacterPlanningStage().run(context, state)
    referenced = CharacterReferenceStage(provider=DeterministicImageProvider()).run(
        context, planned
    )

    registry_payload = planned.artifacts["character_registry"]
    characters = {item.character_id: item for item in registry_payload["characters"]}
    assert "passerby" not in characters
    assert referenced.artifacts["character_reference"]["generated_count"] == 0


def test_v2_character_planning_ignores_reserved_scope_words_as_character_ids(
    tmp_path: Path,
) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="episode-001",
        settings={"characters": {"channel": {"viewer": {"lock": "high"}}}},
    )
    state = PipelineState(
        assets=AssetPlan(
            requests=(
                AssetRequest(
                    request_id="visual-001",
                    kind="image",
                    prompt="A viewer checking a phone.",
                    metadata={"visible_characters": ("viewer", "channel")},
                ),
            )
        )
    )

    planned = CharacterPlanningStage().run(context, state)

    registry_payload = planned.artifacts["character_registry"]
    character_ids = tuple(item.character_id for item in registry_payload["characters"])
    appearances = planned.artifacts["character_appearances"]["appearances"]
    assert character_ids == ("viewer",)
    assert tuple(item.character_id for item in appearances) == ("viewer",)


def test_v2_character_planning_stage_projects_clip_appearances_to_visual_requests(
    tmp_path: Path,
) -> None:
    channel = tmp_path / "channels" / "money-without-borders"
    episode = channel / "videos" / "episode-001"
    viewer_reference = channel / "assets" / "characters" / "viewer" / "v1" / "front.png"
    viewer_reference.parent.mkdir(parents=True)
    viewer_reference.write_bytes(b"viewer")
    context = PipelineContext(
        project_root=episode,
        episode_id="episode-001",
        settings={
            "characters": {
                "channel": {
                    "viewer": {
                        "lock": "high",
                        "reference_images": ["assets/characters/viewer/v1/front.png"],
                        "reference_set_id": "viewer-v1",
                    }
                }
            }
        },
    )
    state = PipelineState(
        script=ScriptPlan(
            title="The Bank Visit",
            segments=(
                ScriptSegment(
                    segment_id="seg-001",
                    scene_id="scene-001",
                    text="You meet the bank clerk.",
                    metadata={
                        "character_ids": ("viewer", "bank_clerk"),
                        "visual_anchor": "Viewer at a bank counter with a clerk",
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
                    visual_brief="Viewer speaks to the bank clerk.",
                    character_ids=("viewer", "bank_clerk"),
                    metadata={"face_visibility": "clear"},
                ),
            )
        ),
        assets=AssetPlan(
            requests=(
                AssetRequest(
                    request_id="visual-001",
                    kind="image",
                    scene_id="scene-001",
                    prompt="Viewer and bank clerk at a bank counter.",
                    metadata={"clip_id": "scene-001-clip-01"},
                ),
            )
        ),
    )

    planned = CharacterPlanningStage().run(context, state)
    referenced = CharacterReferenceStage(provider=DeterministicImageProvider()).run(
        context, planned
    )
    reviewed = _approve_character_references(context, referenced)
    guarded = ContinuityStage().run(context, reviewed)

    planned_request = planned.assets.requests[0]  # type: ignore[union-attr]
    assert planned_request.metadata["character_ids"] == ("viewer", "bank_clerk")
    assert planned_request.metadata["visible_characters"] == ("viewer", "bank_clerk")
    assert planned_request.metadata["character_prominence"] == {
        "viewer": "primary",
        "bank_clerk": "primary",
    }
    assert planned_request.metadata["character_face_visibility"] == {
        "viewer": "clear",
        "bank_clerk": "clear",
    }
    assert planned_request.metadata["character_appearance_sources"] == ("clip",)
    assert referenced.artifacts["character_reference"]["generated_character_ids"] == ("bank_clerk",)
    guarded_request = guarded.assets.requests[0]  # type: ignore[union-attr]
    assert guarded_request.metadata["reference_set_ids"] == (
        "viewer-v1",
        "bank_clerk-generated-reference",
    )
    assert guarded_request.metadata["continuity_character_prominence"] == {
        "viewer": "primary",
        "bank_clerk": "primary",
    }
    assert guarded_request.metadata["continuity_face_visibility"] == {
        "viewer": "clear",
        "bank_clerk": "clear",
    }


def test_v2_continuity_stage_reapplies_existing_bindings_to_asset_requests(tmp_path: Path) -> None:
    from obify.domain import CharacterProfile, ContinuityBinding

    reference = tmp_path / "episode-001" / "assets" / "characters" / "viewer.png"
    reference.parent.mkdir(parents=True)
    reference.write_bytes(b"viewer")
    state = PipelineState(
        assets=AssetPlan(
            requests=(
                AssetRequest(
                    request_id="visual-044",
                    kind="image",
                    scene_id="scene-001",
                    prompt="Viewer at a kitchen table.",
                    metadata={
                        "character_ids": ("viewer",),
                        "character_reference_mode": "identity_only",
                    },
                ),
            )
        ),
        continuity=ContinuityPlan(
            characters=(
                CharacterProfile(
                    character_id="viewer",
                    lock="high",
                    reference_images=(reference.as_posix(),),
                    reference_set_id="viewer-v5",
                    status="ready",
                    source="channel",
                ),
            ),
            bindings=(
                ContinuityBinding(
                    request_id="visual-044",
                    character_ids=("viewer",),
                    lock="high",
                    reference_images=(reference.as_posix(),),
                    reference_set_ids=("viewer-v5",),
                ),
            ),
        ),
    )

    guarded = ContinuityStage().run(
        PipelineContext(project_root=tmp_path / "episode-001", episode_id="episode-001"),
        state,
    )

    request = guarded.assets.requests[0]  # type: ignore[union-attr]
    assert request.metadata["reference_images"] == (reference.as_posix(),)
    assert request.metadata["continuity_lock"] == "high"
    assert request.metadata["character_reference_images"] == {"viewer": (reference.as_posix(),)}
    assert "Character reference rule:" in (request.prompt or "")


def test_v2_continuity_keeps_primary_recurring_character_anchored_when_face_is_hidden(
    tmp_path: Path,
) -> None:
    reference = tmp_path / "episode-001" / "refs" / "taster.png"
    reference.parent.mkdir(parents=True)
    reference.write_bytes(b"taster")
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="episode-001",
        settings={
            "characters": {
                "taster": {
                    "lock": "high",
                    "status": "ready",
                    "source": "generated_reference",
                    "entity_type": "recurring_role",
                    "reference_images": (reference.as_posix(),),
                    "reference_set_id": "taster-v1",
                    "approved": True,
                }
            }
        },
    )
    primary_insert = AssetRequest(
        request_id="visual-002",
        kind="image",
        prompt="The taster's hands brush soil from the root.",
        metadata={
            "character_ids": ("taster",),
            "cast": (
                {
                    "entity_id": "taster",
                    "entity_type": "recurring_role",
                    "continuity_mode": "off",
                    "face_visibility": "none",
                    "prominence": "primary",
                },
            ),
        },
    )
    background_silhouette = AssetRequest(
        request_id="visual-003",
        kind="image",
        prompt="A distant watcher is only a silhouette.",
        metadata={
            "character_ids": ("taster",),
            "cast": (
                {
                    "entity_id": "taster",
                    "entity_type": "recurring_role",
                    "continuity_mode": "off",
                    "face_visibility": "hidden",
                    "prominence": "background",
                },
            ),
        },
    )

    guarded = ContinuityStage().run(
        context,
        PipelineState(assets=AssetPlan(requests=(primary_insert, background_silhouette))),
    )

    first, second = guarded.assets.requests  # type: ignore[union-attr]
    assert first.metadata["reference_images"] == (reference.as_posix(),)
    assert first.metadata["reference_set_ids"] == ("taster-v1",)
    assert "same face, hairline, hair texture" in (first.prompt or "")
    assert "identity_anchor=preserve same face, hair, build" in (first.prompt or "")
    assert second.metadata["reference_images"] == ()
    assert second.metadata["continuity_lock"] == "none"


def test_v2_character_pipeline_develops_clip_identity_before_binding(
    tmp_path: Path,
) -> None:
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

    planned = CharacterPlanningStage().run(context, state)
    profile = planned.character_plan.characters[0]
    assert profile.character_id == "elijah"
    assert profile.lock == "soft"
    assert profile.source == "detected"
    assert profile.wardrobe == "rough prophet mantle"
    assert profile.identity_spec is not None
    referenced = CharacterReferenceStage(provider=DeterministicImageProvider()).run(
        context, planned
    )
    reviewed = _approve_character_references(context, referenced)
    guarded = ContinuityStage().run(context, reviewed)

    assert guarded.continuity is not None
    request = guarded.assets.requests[0]  # type: ignore[union-attr]
    assert request.metadata["continuity_lock"] == "soft"
    assert request.metadata["continuity_profile_sources"] == ("generated_reference",)
    assert request.metadata["required_reference_images"]
    proof = guarded.artifacts["continuity_proof"]
    assert proof["status"] == "pending"
    assert proof["ready"] is False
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


def test_v2_visual_stage_configured_character_ids_reads_scoped_config_without_scope_names() -> None:
    from obify.pipeline.stages.prepare.visual_stage import _configured_character_ids

    assert _configured_character_ids(
        {
            "characters": {
                "channel": {"viewer": {"lock": "high"}},
                "episode": {"bank_clerk": {"lock": "soft"}},
            }
        }
    ) == ("viewer", "bank_clerk")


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


def test_v2_visual_stage_carries_promise_alignment_to_requests(tmp_path: Path) -> None:
    creative_brief = {
        "viewer_promise": "The viewer sees why $200 disappeared from their monthly budget.",
        "click_trigger": "$200 gone before payday.",
        "title_angle": "Why your paycheck feels smaller",
        "thumbnail_angle": "$200 gone",
        "visual_click_object": "a highlighted receipt beside a worried face",
        "retention_promise": "The ending shows the hidden leak and how to spot it.",
    }
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="episode-001")
    state = PipelineState(
        episode=EpisodePlan(episode_id="episode-001", title="The Missing $200"),
        production_brief=ProductionBrief(
            title="The Missing $200",
            premise="A personal finance explainer.",
            metadata={"creative_brief": creative_brief},
        ),
        timing=TimingPlan(duration_sec=8.0),
        scenes=(
            ScenePlan(
                scene_id="scene-001",
                title="The receipt",
                narration="The receipt shows the missing money.",
                beats=(
                    SceneBeat(
                        beat_id="beat-001",
                        purpose="hook",
                        description="Receipt beside phone bank balance",
                    ),
                ),
            ),
        ),
    )

    result = VisualStage().run(context, state)

    assert result.assets is not None
    assert (
        result.assets.metadata["promise_alignment"]["visual_click_object"]
        == creative_brief["visual_click_object"]
    )
    assert (
        result.assets.requests[0].metadata["promise_alignment"]["viewer_promise"]
        == creative_brief["viewer_promise"]
    )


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
    reviewed = _approve_character_references(context, referenced)
    guarded = ContinuityStage().run(context, reviewed)

    reference_dir = context.project.root / "cache" / "assets" / "characters" / "elijah"
    assert len(tuple(reference_dir.glob("reference-*.png"))) == 1
    assert (context.project.root / "cache" / "plans" / "character-reference-plan.json").exists()
    assert guarded.continuity is not None
    assert guarded.continuity.bindings[0].character_ids == ("elijah",)
    assert guarded.continuity.bindings[0].lock == "high"
    assert len(guarded.continuity.bindings[0].reference_images) == 1
    assert guarded.assets.requests[0].metadata["reference_images"]
    proof = guarded.artifacts["continuity_proof"]
    assert proof["status"] == "blocked"
    assert proof["required"] is True
    assert proof["ready_reference_character_ids"] == ("elijah",)
    assert proof["requests"][0]["reference_count"] == 1


def test_v2_character_reference_default_prompt_uses_single_face_identity_portrait() -> None:
    from obify.domain import CharacterProfile
    from obify.pipeline.stages.prepare.character_reference_stage import (
        _reference_prompt,
        _reference_style,
    )

    profile = CharacterProfile(
        character_id="viewer",
        lock="high",
        description="Ordinary young adult finance viewer.",
        traits=("thoughtful", "grounded"),
        wardrobe="dark hoodie and practical jacket",
        reference_styles=(),
    )

    prompt = _reference_prompt(profile, reference_index=1)

    assert _reference_style(profile, 1) == "single clean face identity reference portrait"
    assert "single clean face identity reference portrait" in prompt
    assert "head-and-shoulders identity portrait" in prompt
    assert "Neutral expression" in prompt
    assert "no props" in prompt
    assert "no labels" in prompt
    assert "no scene action" in prompt
    assert "acting poses" not in prompt


def test_v2_character_reference_prompt_applies_channel_visual_identity() -> None:
    from obify.domain import CharacterProfile
    from obify.pipeline.stages.prepare.character_reference_stage import _reference_prompt

    profile = CharacterProfile(
        character_id="taster",
        lock="high",
        description="Unnamed ancient food taster with a distinct broad square face.",
    )
    visual_identity = {
        "variant": "premium_editorial_historical_2d",
        "art_direction": {
            "medium": "Premium cinematic editorial 2D historical reconstruction.",
            "character_style": "Distinct historically grounded individuals with clean shapes.",
            "linework": "Clean confident outer contours with selective rough ink accents.",
            "lighting": "Strong local contrast for mobile viewing.",
            "palette": "Deep teal, charcoal, bone white, restrained amber, and clay red.",
        },
        "channel_rules": {
            "avoid": ["photorealism", "glossy 3D animation", "cloned faces"],
        },
    }

    prompt = _reference_prompt(profile, reference_index=1, visual_identity=visual_identity)

    assert "premium_editorial_historical_2d" in prompt
    assert "Premium cinematic editorial 2D historical reconstruction" in prompt
    assert "Clean confident outer contours" in prompt
    assert "not a photographic" in prompt
    assert "photorealistic" in prompt
    assert "glossy 3D" in prompt
    assert "photorealism" in prompt


def test_v2_character_reference_stage_regenerates_when_visual_identity_changes(
    tmp_path: Path,
) -> None:
    stale = (
        tmp_path
        / "episode-001"
        / "cache"
        / "assets"
        / "characters"
        / "taster"
        / "reference-old.png"
    )
    stale.parent.mkdir(parents=True)
    stale.write_bytes(b"old realistic portrait")
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="episode-001",
        settings={
            "visual_identity": {
                "variant": "premium_editorial_historical_2d",
                "art_direction": {
                    "medium": "Premium cinematic editorial 2D historical reconstruction.",
                },
                "channel_rules": {"avoid": ["photorealism"]},
            },
            "characters": {
                "generated": {
                    "taster": {
                        "lock": "high",
                        "scope": "generated",
                        "status": "needs_review",
                        "source": "generated_reference",
                        "reference_count": 1,
                        "reference_images": (stale.as_posix(),),
                        "references": (
                            {
                                "reference_id": "taster-identity-01",
                                "character_id": "taster",
                                "path": stale.as_posix(),
                                "reference_type": "identity",
                                "fingerprint": "old-fingerprint",
                                "status": "needs_review",
                            },
                        ),
                    }
                }
            },
        },
    )
    state = PipelineState(
        assets=AssetPlan(
            requests=(
                AssetRequest(
                    request_id="visual-001",
                    kind="image",
                    prompt="The taster studies the root.",
                    metadata={"character_ids": ("taster",)},
                ),
            )
        )
    )

    referenced = CharacterReferenceStage(provider=DeterministicImageProvider()).run(context, state)

    stored = context.settings["characters"]["generated"]["taster"]
    assert referenced.artifacts["character_reference"]["generated_character_ids"] == ("taster",)
    assert stale.as_posix() not in stored["reference_images"]
    assert stored["reference_images"][0].endswith(".png")
    assert stored["references"][0]["fingerprint"] != "old-fingerprint"
    assert stale.exists()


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
    assert binding.reference_images == (elijah_refs[0], widow_refs[0])
    assert guarded.assets.requests[0].metadata["reference_images"] == (
        elijah_refs[0],
        widow_refs[0],
    )
    assert guarded.assets.requests[0].metadata["character_reference_images"] == {
        "elijah": (elijah_refs[0],),
        "widow": tuple(widow_refs),
    }
    assert guarded.assets.requests[0].metadata["character_reference_set_ids"] == {
        "elijah": "elijah-v1",
        "widow": "widow-v1",
    }
    assert guarded.artifacts["continuity_proof"]["status"] == "blocked"


def test_v2_continuity_stage_binds_ready_references_and_fal_uses_reference_model(
    tmp_path: Path,
) -> None:
    reference = tmp_path / "references" / "elijah-v1.png"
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
                    "approved": False,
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
    assert guarded.continuity.characters[0].status == "ready"
    assert guarded.continuity.bindings[0].lock == "high"
    assert guarded.continuity.metadata["ready_reference_character_ids"] == ("elijah",)
    assert guarded.artifacts["continuity_proof"]["high_lock_character_ids"] == ("elijah",)
    assert guarded.artifacts["continuity_proof"]["ready_reference_character_ids"] == ("elijah",)
    assert guarded.artifacts["continuity_proof"]["status"] == "blocked"
    bound_request = guarded.assets.requests[0]  # type: ignore[union-attr]
    assert (bound_request.prompt or "").startswith("## Scene Prompt\nElijah by a dry brook")
    assert "\n\n## Character Reference Rules\n" in (bound_request.prompt or "")
    assert "Character reference rule:" in (bound_request.prompt or "")
    assert "use attached character image(s) only to preserve identity" in (
        bound_request.prompt or ""
    )
    assert "appearance contract controls wardrobe" in (bound_request.prompt or "")
    assert "Never show, redraw, collage, panel, grid, or pin the reference image itself" in (
        bound_request.prompt or ""
    )
    assert bound_request.metadata["character_reference_mode"] == "identity_only"
    assert "preserve identity" in bound_request.metadata["character_reference_rule"]
    assert (
        "appearance contract controls wardrobe"
        in bound_request.metadata["character_reference_rule"]
    )
    client = _RecordingFalImageClient()
    asset = FalImageProvider(
        client=client,
        model="fal-ai/flux/dev",
        reference_model="openai/gpt-image-2/edit",
    ).generate(bound_request, tmp_path / "generated.png")

    assert client.calls[0]["model"] == "openai/gpt-image-2/edit"
    assert client.calls[0]["prompt"].startswith("## Scene Prompt\nElijah by a dry brook")
    assert "Character reference rule:" in client.calls[0]["prompt"]
    assert client.calls[0]["prompt"].count("Character reference rule:") == 1
    assert client.calls[0]["reference_images"] == (reference.as_posix(),)
    assert asset.metadata["reference_model_used"] is True
    assert asset.metadata["reference_set_ids"] == ("elijah-v1",)
    assert asset.metadata["continuity_lock"] == "high"
    assert asset.metadata["character_reference_mode"] == "identity_only"
    assert asset.metadata["character_reference_rule_applied"] is True


def test_v2_fal_image_provider_normalizes_duplicate_character_reference_rules(
    tmp_path: Path,
) -> None:
    client = _RecordingFalImageClient()
    request = AssetRequest(
        request_id="visual-001",
        kind="image",
        prompt=(
            "Viewer compares sender tokens and recipient basket.\n\n"
            "Character reference rule: old identity continuity wording with wardrobe palette.\n\n"
            "Character reference rule: newer identity continuity wording with clothing color."
        ),
        metadata={"reference_images": ("viewer-reference-sheet.png",)},
    )

    FalImageProvider(
        client=client,
        model="fal-ai/flux/dev",
        reference_model="openai/gpt-image-2/edit",
    ).generate(request, tmp_path / "generated.png")

    prompt = client.calls[0]["prompt"]
    assert prompt.startswith("## Scene Prompt\nViewer compares sender tokens and recipient basket.")
    assert "\n\n## Character Reference Rules\n" in prompt
    assert prompt.count("Character reference rule:") == 1
    assert "wardrobe palette" not in prompt
    assert "appearance contract controls wardrobe" in prompt
    assert "Never show, redraw, collage, panel, grid, or pin the reference image itself" in prompt


def test_v2_fal_image_provider_list_mode_routes_all_references_without_cap(
    tmp_path: Path,
) -> None:
    client = _RecordingFalImageClient()
    request = AssetRequest(
        request_id="visual-001",
        kind="image",
        prompt="Elijah meets the widow.",
        metadata={
            "character_ids": ("elijah", "widow"),
            "reference_images": (
                "elijah-front.png",
                "elijah-profile.png",
                "widow-front.png",
                "widow-profile.png",
            ),
            "character_reference_images": {
                "elijah": ("elijah-front.png", "elijah-profile.png"),
                "widow": ("widow-front.png", "widow-profile.png"),
            },
            "reference_set_ids": ("elijah-v1", "widow-v1"),
            "continuity_lock": "high",
        },
    )

    asset = FalImageProvider(
        client=client,
        model="fal-ai/flux/dev",
        reference_model="openai/gpt-image-2/edit",
        max_reference_images=2,
    ).generate(request, tmp_path / "generated.png")

    assert client.calls[0]["model"] == "openai/gpt-image-2/edit"
    assert client.calls[0]["reference_images"] == (
        "elijah-front.png",
        "widow-front.png",
        "elijah-profile.png",
        "widow-profile.png",
    )
    assert asset.metadata["reference_image_count"] == 4
    assert asset.metadata["reference_images_available_count"] == 4
    assert asset.metadata["reference_images_dropped_count"] == 0
    assert asset.metadata["reference_routing"]["selected_by_character"] == {
        "elijah": ("elijah-front.png",),
        "widow": ("widow-front.png",),
    }
    assert asset.metadata["reference_routing"]["effective_max_reference_images"] is None
    assert asset.metadata["reference_routing"]["dropped_reference_images"] == ()


def test_v2_fal_image_provider_single_reference_mode_routes_one_reference(tmp_path: Path) -> None:
    client = _RecordingFalImageClient()
    request = AssetRequest(
        request_id="visual-001",
        kind="image",
        prompt="Elijah meets the widow.",
        metadata={
            "character_ids": ("elijah", "widow"),
            "character_reference_images": {
                "elijah": ("elijah-front.png", "elijah-profile.png"),
                "widow": ("widow-front.png",),
            },
        },
    )

    asset = FalImageProvider(
        client=client,
        model="fal-ai/flux/dev",
        reference_model="openai/gpt-image-2/edit",
        max_reference_images=4,
        reference_mode="single",
    ).generate(request, tmp_path / "generated.png")

    assert client.calls[0]["reference_images"] == ("elijah-front.png",)
    assert asset.metadata["reference_routing"]["effective_max_reference_images"] == 1
    assert asset.metadata["reference_images_dropped_count"] == 2


def test_v2_fal_image_provider_passes_generation_arguments_for_referenced_images(
    tmp_path: Path,
) -> None:
    client = _RecordingFalImageClient()
    request = AssetRequest(
        request_id="visual-001",
        kind="image",
        prompt="A consistent character in a new room.",
        metadata={"reference_images": ("character.png",)},
    )
    arguments = {
        "image_size": "1536x1024",
        "output_format": "png",
        "quality": "high",
        "num_images": 1,
    }

    asset = FalImageProvider(
        client=client,
        model="fal-ai/gpt-image-1.5",
        reference_model="fal-ai/gpt-image-1.5/edit",
        generation_arguments=arguments,
    ).generate(request, tmp_path / "generated.png")

    assert client.calls[0]["model"] == "fal-ai/gpt-image-1.5/edit"
    assert client.calls[0]["generation_arguments"] == arguments
    assert asset.metadata["generation_arguments"] == arguments


def test_v2_fal_image_provider_uses_request_generation_arguments_for_thumbnails(
    tmp_path: Path,
) -> None:
    client = _RecordingFalImageClient()
    request = AssetRequest(
        request_id="thumbnail-01",
        kind="image",
        prompt="Create a YouTube thumbnail.",
        metadata={
            "stage": "thumbnail",
            "publish_thumbnail": True,
            "width": 1280,
            "height": 720,
            "generation_arguments": {
                "image_size": {"width": 1280, "height": 720},
                "quality": "high",
            },
        },
    )

    asset = FalImageProvider(
        client=client,
        model="openai/gpt-image-2",
        generation_arguments={
            "image_size": {"width": 1920, "height": 1080},
            "quality": "medium",
            "output_format": "png",
            "num_images": 1,
        },
    ).generate(request, tmp_path / "thumbnail.png")

    assert client.calls[0]["generation_arguments"] == {
        "image_size": {"width": 1280, "height": 720},
        "quality": "high",
        "output_format": "png",
        "num_images": 1,
    }
    assert asset.metadata["generation_arguments"] == client.calls[0]["generation_arguments"]


def test_v2_fal_sdk_client_sets_key_for_reference_uploads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from obify.generation.providers.fal import client as fal_client_module

    reference = tmp_path / "reference.png"
    reference.write_bytes(b"reference")
    output = tmp_path / "generated.png"
    calls: list[dict] = []

    class _FakeResponse:
        def __init__(self, body: bytes) -> None:
            self._body = body

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb) -> None:
            return None

        def read(self) -> bytes:
            return self._body

    class _FakeFalSdk:
        def upload_file(self, path: str) -> str:
            calls.append({"stage": "upload", "path": path})
            return "https://fal.example/reference.png"

        def subscribe(self, application: str, arguments: dict, **kwargs) -> dict:
            calls.append(
                {
                    "stage": "subscribe",
                    "application": application,
                    "arguments": arguments,
                    "kwargs": kwargs,
                }
            )
            return {"images": [{"url": "https://fal.example/generated.png"}]}

    def _fake_download_urlopen(url, timeout):
        assert url == "https://fal.example/generated.png"
        return _FakeResponse(b"generated")

    monkeypatch.setattr(fal_client_module, "urlopen", _fake_download_urlopen)
    monkeypatch.delenv("FAL_KEY", raising=False)

    client = FalSdkImageClient(api_key="fal-test-key", sdk_client=_FakeFalSdk())
    client.generate_image(
        model="openai/gpt-image-2/edit",
        prompt="Elijah reference-bound visual",
        output_path=output,
        reference_images=(reference.as_posix(),),
        generation_arguments={
            "image_size": "1536x1024",
            "output_format": "png",
            "quality": "high",
            "num_images": 1,
        },
    )
    second_output = tmp_path / "generated-2.png"
    client.generate_image(
        model="openai/gpt-image-2/edit",
        prompt="Second Elijah reference-bound visual",
        output_path=second_output,
        reference_images=(reference.as_posix(),),
    )

    assert calls[0] == {"stage": "upload", "path": reference.as_posix()}
    assert calls[1]["stage"] == "subscribe"
    assert calls[1]["application"] == "openai/gpt-image-2/edit"
    assert calls[1]["arguments"]["image_size"] == "1536x1024"
    assert calls[1]["arguments"]["output_format"] == "png"
    assert calls[1]["arguments"]["quality"] == "high"
    assert calls[1]["arguments"]["num_images"] == 1
    assert calls[1]["arguments"]["image_urls"] == ["https://fal.example/reference.png"]
    assert calls[1]["kwargs"]["client_timeout"] == 900.0
    assert [call["stage"] for call in calls].count("upload") == 1
    assert [call["stage"] for call in calls].count("subscribe") == 2
    assert os.environ.get("FAL_KEY") is None
    assert output.read_bytes() == b"generated"
    assert second_output.read_bytes() == b"generated"
    assert "REFERENCE IMAGES::" not in capsys.readouterr().out


def test_v2_fal_sdk_client_uses_official_sdk_upload_by_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from obify.generation.providers.fal import client as fal_client_module

    reference = tmp_path / "reference.png"
    output = tmp_path / "generated.png"
    reference.write_bytes(b"reference")
    calls: list[dict] = []

    class _FakeResponse:
        def __init__(self, body: bytes) -> None:
            self._body = body

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self) -> bytes:
            return self._body

    class _FakeFalSdk:
        def upload_file(self, path: str) -> str:
            calls.append({"stage": "upload", "path": path})
            return "https://fal.example/reference.png"

        def subscribe(self, application: str, arguments: dict, **kwargs) -> dict:
            calls.append(
                {
                    "stage": "subscribe",
                    "application": application,
                    "arguments": arguments,
                    "kwargs": kwargs,
                }
            )
            return {"images": [{"url": "https://fal.example/generated.png"}]}

    monkeypatch.setattr(
        fal_client_module, "urlopen", lambda url, timeout: _FakeResponse(b"generated")
    )

    FalSdkImageClient(api_key="fal-test-key", sdk_client=_FakeFalSdk()).generate_image(
        model="openai/gpt-image-2/edit",
        prompt="Reference-bound visual",
        output_path=output,
        reference_images=(reference.as_posix(),),
    )

    assert [call["stage"] for call in calls] == ["upload", "subscribe"]
    assert calls[1]["arguments"]["image_urls"] == ["https://fal.example/reference.png"]
    assert output.read_bytes() == b"generated"


def test_v2_fal_sdk_client_records_remote_output_when_download_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from obify.generation.providers.fal import client as fal_client_module

    output = tmp_path / "generated.png"
    calls: list[dict] = []

    class _FakeFalSdk:
        def upload_file(self, path: str) -> str:
            raise AssertionError("not used")

        def subscribe(self, application: str, arguments: dict, **kwargs) -> dict:
            calls.append({"application": application, "arguments": arguments, "kwargs": kwargs})
            return {
                "images": [{"url": "https://fal.example/generated.png"}],
                "request_id": "fal-request-1",
            }

    def _failing_download_urlopen(url, timeout):
        assert url == "https://fal.example/generated.png"
        raise OSError("download timed out")

    monkeypatch.setattr(fal_client_module, "urlopen", _failing_download_urlopen)

    with pytest.raises(FalImageProviderError, match="generation completed"):
        FalSdkImageClient(api_key="fal-test-key", sdk_client=_FakeFalSdk()).generate_image(
            model="openai/gpt-image-2/edit",
            prompt="Reference-bound visual",
            output_path=output,
            reference_images=(),
            generation_arguments={"quality": "high"},
        )

    sidecar = output.with_name(f"{output.name}.fal-image.json")
    assert not output.exists()
    assert len(calls) == 1
    assert sidecar.exists()
    recorded = json.loads(sidecar.read_text(encoding="utf-8"))
    assert recorded["status"] == "remote_output_ready"
    assert recorded["model"] == "openai/gpt-image-2/edit"
    assert recorded["prompt"] == "Reference-bound visual"
    assert recorded["generation_arguments"] == {"quality": "high"}
    assert recorded["output_url"] == "https://fal.example/generated.png"
    assert recorded["response"]["request_id"] == "fal-request-1"


def test_v2_fal_sdk_image_client_retries_transient_generation_timeout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from obify.generation.providers.fal import client as fal_client_module

    output = tmp_path / "generated.png"
    calls: list[str] = []

    class _FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self) -> bytes:
            return b"generated"

    class _FakeFalSdk:
        def upload_file(self, path: str) -> str:
            raise AssertionError("not used")

        def subscribe(self, application: str, arguments: dict, **kwargs) -> dict:
            calls.append(application)
            if len(calls) == 1:
                raise OSError("[WinError 10060] connection attempt failed")
            return {"images": [{"url": "https://fal.example/generated.png"}]}

    monkeypatch.setattr(fal_client_module, "urlopen", lambda url, timeout: _FakeResponse())

    FalSdkImageClient(
        api_key="fal-test-key",
        sdk_client=_FakeFalSdk(),
        retry_attempts=2,
        retry_backoff_sec=0.0,
    ).generate_image(
        model="openai/gpt-image-2",
        prompt="Styled character reference",
        output_path=output,
        reference_images=(),
    )

    assert calls == ["openai/gpt-image-2", "openai/gpt-image-2"]
    assert output.read_bytes() == b"generated"


def test_v2_fal_sdk_image_client_does_not_retry_malformed_generation_response(
    tmp_path: Path,
) -> None:
    output = tmp_path / "generated.png"
    calls: list[str] = []

    class _FakeFalSdk:
        def upload_file(self, path: str) -> str:
            raise AssertionError("not used")

        def subscribe(self, application: str, arguments: dict, **kwargs) -> dict:
            calls.append(application)
            return {"unexpected": []}

    with pytest.raises(FalImageProviderError, match="did not contain an image URL"):
        FalSdkImageClient(
            api_key="fal-test-key",
            sdk_client=_FakeFalSdk(),
            retry_attempts=3,
            retry_backoff_sec=0.0,
        ).generate_image(
            model="openai/gpt-image-2",
            prompt="Styled character reference",
            output_path=output,
            reference_images=(),
        )

    assert calls == ["openai/gpt-image-2"]


def test_v2_fal_sdk_client_recovers_recorded_remote_output_without_regenerating(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from obify.generation.providers.fal import client as fal_client_module

    output = tmp_path / "generated.png"
    sidecar = output.with_name(f"{output.name}.fal-image.json")
    sidecar.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "provider": "fal",
                "kind": "image",
                "status": "remote_output_ready",
                "model": "openai/gpt-image-2/edit",
                "prompt": "Reference-bound visual",
                "reference_images": ["character.png"],
                "generation_arguments": {"quality": "high"},
                "output_url": "https://fal.example/generated.png",
                "response": {"images": [{"url": "https://fal.example/generated.png"}]},
            }
        ),
        encoding="utf-8",
    )
    downloads: list[str] = []

    class _FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self) -> bytes:
            return b"recovered"

    class _FakeFalSdk:
        def upload_file(self, path: str) -> str:
            raise AssertionError("recovery should not upload references")

        def subscribe(self, application: str, arguments: dict, **kwargs) -> dict:
            raise AssertionError("recovery should not start a new Fal generation")

    def _recovering_download_urlopen(url, timeout):
        downloads.append(url)
        return _FakeResponse()

    monkeypatch.setattr(fal_client_module, "urlopen", _recovering_download_urlopen)

    metadata = FalSdkImageClient(api_key="fal-test-key", sdk_client=_FakeFalSdk()).generate_image(
        model="openai/gpt-image-2/edit",
        prompt="Reference-bound visual",
        output_path=output,
        reference_images=("character.png",),
        generation_arguments={"quality": "high"},
    )

    assert downloads == ["https://fal.example/generated.png"]
    assert output.read_bytes() == b"recovered"
    assert metadata["recovered_from_remote_output"] is True
    assert metadata["output_url"] == "https://fal.example/generated.png"


def test_v2_fal_client_passes_sdk_queue_options() -> None:
    from obify.generation.providers.fal import FalClient, FalClientConfig

    calls: list[dict] = []

    class _FakeFalSdk:
        def upload_file(self, path: str) -> str:
            raise AssertionError("not used")

        def subscribe(self, application: str, arguments: dict, **kwargs) -> dict:
            calls.append({"application": application, "arguments": arguments, "kwargs": kwargs})
            return {"images": [{"url": "https://fal.example/generated.png"}]}

    result = FalClient(
        FalClientConfig(
            api_key="fal-test-key",
            client_timeout_sec=30.0,
            start_timeout_sec=10.0,
            with_logs=True,
            headers={"X-Fal-Object-Lifecycle-Preference": "temporary"},
        ),
        sdk_client=_FakeFalSdk(),
    ).subscribe(model="openai/gpt-image-2/edit", arguments={"prompt": "Reference-bound visual"})

    assert result["images"] == [{"url": "https://fal.example/generated.png"}]
    assert calls == [
        {
            "application": "openai/gpt-image-2/edit",
            "arguments": {"prompt": "Reference-bound visual"},
            "kwargs": {
                "with_logs": True,
                "headers": {"X-Fal-Object-Lifecycle-Preference": "temporary"},
                "start_timeout": 10.0,
                "client_timeout": 30.0,
            },
        }
    ]


def test_v2_fal_response_helpers_accept_common_media_shapes() -> None:
    from obify.generation.providers.fal import image_url, video_url

    assert (
        image_url({"images": [{"url": "https://fal.example/image.png"}]})
        == "https://fal.example/image.png"
    )
    assert (
        image_url({"image": {"url": "https://fal.example/image.png"}})
        == "https://fal.example/image.png"
    )
    assert (
        video_url({"video": {"url": "https://fal.example/video.mp4"}})
        == "https://fal.example/video.mp4"
    )
    assert (
        video_url({"videos": [{"url": "https://fal.example/video.mp4"}]})
        == "https://fal.example/video.mp4"
    )


def test_v2_fal_response_helpers_raise_on_missing_urls() -> None:
    from obify.generation.providers.fal import FalModelResponseError, image_url, video_url

    with pytest.raises(FalModelResponseError, match="image URL"):
        image_url({"images": []})
    with pytest.raises(FalModelResponseError, match="video URL"):
        video_url({"video": {"content_type": "video/mp4"}})


def test_v2_fal_model_argument_helpers_map_references_and_video_inputs() -> None:
    from obify.generation.providers.fal import image_arguments, image_to_video_arguments

    assert image_arguments(
        prompt="Scene prompt",
        reference_urls=("https://fal.example/a.png", "https://fal.example/b.png"),
        reference_argument="image_urls",
        reference_mode="list",
        generation_arguments={"image_size": "1536x1024", "output_format": "png"},
    ) == {
        "image_size": "1536x1024",
        "output_format": "png",
        "prompt": "Scene prompt",
        "image_urls": ["https://fal.example/a.png", "https://fal.example/b.png"],
    }
    assert image_arguments(
        prompt="Scene prompt",
        reference_urls=("https://fal.example/a.png",),
        reference_argument="image_url",
        reference_mode="single",
    ) == {"prompt": "Scene prompt", "image_url": "https://fal.example/a.png"}
    assert image_to_video_arguments(
        image_url="https://fal.example/source.png",
        prompt="Slow push.",
        negative_prompt="watermark",
    ) == {
        "image_url": "https://fal.example/source.png",
        "prompt": "Slow push.",
        "negative_prompt": "watermark",
    }


def test_v2_fal_safe_metadata_redacts_nested_sensitive_values() -> None:
    from obify.generation.providers.fal import safe_response_metadata

    assert safe_response_metadata(
        {
            "request_id": "req-1",
            "token": "secret",
            "nested": {"api_key": "secret", "url": "https://fal.example/image.png"},
            "items": [{"authorization": "secret", "kind": "image"}],
        }
    ) == {
        "request_id": "req-1",
        "nested": {"url": "https://fal.example/image.png"},
        "items": [{"kind": "image"}],
    }


def test_v2_fal_cached_upload_retries_transient_storage_token_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from obify.generation.providers.fal import storage as fal_storage
    from obify.generation.providers.fal.errors import FalClientError

    source = tmp_path / "reference.png"
    source.write_bytes(b"png")
    sleeps: list[float] = []

    class _FlakyUploadClient:
        def __init__(self) -> None:
            self.calls = 0

        def upload_file(self, path: Path) -> str:
            self.calls += 1
            if self.calls == 1:
                raise FalClientError(
                    "could not upload Fal file reference.png: "
                    "Client error '403 Forbidden' for url "
                    "'https://rest.fal.ai/storage/auth/token?storage_type=fal-cdn-v3'"
                )
            return "https://fal.example/reference.png"

    client = _FlakyUploadClient()
    monkeypatch.setattr(fal_storage.time, "sleep", lambda delay: sleeps.append(delay))

    uploaded = fal_storage.cached_upload(
        client=client,  # type: ignore[arg-type]
        cache={},
        path=source,
        label="reference image",
    )

    assert uploaded == "https://fal.example/reference.png"
    assert client.calls == 2
    assert sleeps == [1.0]


def test_v2_fal_cached_upload_does_not_retry_missing_source(tmp_path: Path) -> None:
    from obify.generation.providers.fal import storage as fal_storage
    from obify.generation.providers.fal.errors import FalClientError, FalUploadError

    source = tmp_path / "missing.png"

    class _MissingSourceClient:
        def __init__(self) -> None:
            self.calls = 0

        def upload_file(self, path: Path) -> str:
            self.calls += 1
            raise FalUploadError(f"Fal upload source does not exist: {path}")

    client = _MissingSourceClient()

    with pytest.raises(FalClientError, match="source does not exist"):
        fal_storage.cached_upload(
            client=client,  # type: ignore[arg-type]
            cache={},
            path=source,
            label="reference image",
        )

    assert client.calls == 1


def test_v2_fal_cached_upload_persists_and_reuses_uploaded_url(tmp_path: Path) -> None:
    from obify.generation.providers.fal import storage as fal_storage

    source = tmp_path / "reference.png"
    source.write_bytes(b"png")
    cache_path = tmp_path / "cache" / "providers" / "fal" / "uploads.json"

    class _UploadClient:
        def __init__(self) -> None:
            self.calls = 0

        def upload_file(self, path: Path) -> str:
            self.calls += 1
            return "https://fal.example/reference.png"

    first_client = _UploadClient()
    first_cache = fal_storage.load_upload_cache(cache_path)
    uploaded = fal_storage.cached_upload(
        client=first_client,  # type: ignore[arg-type]
        cache=first_cache,
        path=source,
        label="reference image",
        cache_path=cache_path,
    )

    second_client = _UploadClient()
    second_cache = fal_storage.load_upload_cache(cache_path)
    reused = fal_storage.cached_upload(
        client=second_client,  # type: ignore[arg-type]
        cache=second_cache,
        path=source,
        label="reference image",
        cache_path=cache_path,
    )

    assert uploaded == "https://fal.example/reference.png"
    assert reused == "https://fal.example/reference.png"
    assert first_client.calls == 1
    assert second_client.calls == 0


def test_v2_fal_sdk_client_check_reference_upload_sets_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    reference = tmp_path / "reference.png"
    reference.write_bytes(b"reference")
    calls: list[dict] = []

    class _FakeFalSdk:
        def upload_file(self, path: str) -> str:
            calls.append({"path": path})
            return "https://fal.example/reference.png"

        def subscribe(self, application: str, arguments: dict, **kwargs) -> dict:
            raise AssertionError("not used")

    monkeypatch.delenv("FAL_KEY", raising=False)

    uploaded = FalSdkImageClient(
        api_key="fal-test-key", sdk_client=_FakeFalSdk()
    ).check_reference_upload(reference.as_posix())

    assert uploaded == "https://fal.example/reference.png"
    assert calls == [{"path": reference.as_posix()}]
    assert os.environ.get("FAL_KEY") is None


def test_v2_depthflow_command_builder_uses_chained_cli(tmp_path: Path) -> None:
    from obify.motion.providers import build_depthflow_command

    source = tmp_path / "source.png"
    depth = tmp_path / "source.depth.png"
    output = tmp_path / "motion.mp4"
    request = MotionProviderRequest(
        request_id="motion-request-001",
        clip_id="clip-001",
        provider="depthflow",
        source_path=source.as_posix(),
        output_path=output.as_posix(),
        duration_sec=4.25,
        params={
            "estimator": "depth_anything_v2",
            "fps": 30,
            "width": 1920,
            "height": 1080,
            "ssaa": 1.5,
            "camera": {
                "zoom_start": 1.0,
                "zoom_end": 1.14,
                "offset_x": 0.04,
                "offset_y": -0.02,
                "steady": 0.8,
                "focus": 0.42,
                "height": 0.24,
                "isometric": 0.45,
            },
        },
    )

    command = build_depthflow_command(
        request,
        source_path=source,
        output_path=output,
        executable="depthflow",
        duration_sec=4.25,
        depth_path=depth,
    )

    assert command[:4] == ["depthflow", "input", "--image", source.as_posix()]
    assert command[command.index("--depth") + 1] == depth.as_posix()
    height_index = command.index("height")
    focus_index = command.index("focus")
    isometric_index = command.index("isometric")
    assert command[height_index - 2 : height_index + 3] == [
        "set",
        "--target",
        "height",
        "--value",
        "0.24",
    ]
    assert command[focus_index - 2 : focus_index + 3] == [
        "set",
        "--target",
        "focus",
        "--value",
        "0.42",
    ]
    assert command[isometric_index - 2 : isometric_index + 3] == [
        "set",
        "--target",
        "isometric",
        "--value",
        "0.45",
    ]
    assert "dolly" in command
    assert "horizontal" in command
    assert "vertical" in command
    horizontal_segment = command[command.index("horizontal") : command.index("vertical")]
    assert "--steady" in horizontal_segment
    assert horizontal_segment[horizontal_segment.index("--steady") + 1] == "0.8"
    assert "--isometric" in horizontal_segment
    assert horizontal_segment[horizontal_segment.index("--isometric") + 1] == "0.45"
    dolly_segment = command[command.index("dolly") : command.index("horizontal")]
    assert "--focus" not in dolly_segment
    assert "--isometric" in command
    assert "h264" in command
    assert "main" in command
    assert command[command.index("--time") + 1] == "4.250"
    assert command[command.index("--output") + 1] == output.as_posix()
    assert command[command.index("--width") + 1] == "1920"
    assert command[command.index("--height") + 1] == "1080"
    assert command[command.index("--fps") + 1] == "30"
    assert command[command.index("--ssaa") + 1] == "1.5"


def test_v2_depthflow_command_builder_uses_production_safe_default_camera_motion(
    tmp_path: Path,
) -> None:
    from obify.motion.providers import build_depthflow_command

    source = tmp_path / "source.png"
    output = tmp_path / "motion.mp4"
    request = MotionProviderRequest(
        request_id="motion-request-001",
        clip_id="clip-001",
        provider="depthflow",
        source_path=source.as_posix(),
        output_path=output.as_posix(),
        duration_sec=4.25,
        params={},
    )

    command = build_depthflow_command(
        request,
        source_path=source,
        output_path=output,
        executable="depthflow",
        duration_sec=4.25,
    )

    dolly_index = command.index("dolly")
    assert 0.18 <= float(command[dolly_index + 2]) <= 1.05
    assert "horizontal" not in command
    assert "vertical" not in command


def test_v2_depthflow_command_builder_supports_raw_parallax_camera_values(tmp_path: Path) -> None:
    from obify.motion.providers import build_depthflow_command

    source = tmp_path / "source.png"
    output = tmp_path / "motion.mp4"
    request = MotionProviderRequest(
        request_id="motion-request-001",
        clip_id="clip-001",
        provider="depthflow",
        source_path=source.as_posix(),
        output_path=output.as_posix(),
        duration_sec=5.0,
        params={
            "camera": {
                "zoom_start": 1.0,
                "zoom_end": 1.1,
                "offset_x": 0.02,
                "offset_y": -0.02,
                "steady": 0.6,
                "focus": 0.44,
                "height": 0.2,
                "isometric": 0.5,
            },
        },
    )

    command = build_depthflow_command(
        request,
        source_path=source,
        output_path=output,
        executable="depthflow",
        duration_sec=5.0,
    )

    assert "dolly" in command
    assert "horizontal" in command
    assert "vertical" in command
    assert command[command.index("height") - 2 : command.index("height") + 3] == [
        "set",
        "--target",
        "height",
        "--value",
        "0.2",
    ]
    assert command[command.index("focus") - 2 : command.index("focus") + 3] == [
        "set",
        "--target",
        "focus",
        "--value",
        "0.44",
    ]
    assert command[command.index("isometric") - 2 : command.index("isometric") + 3] == [
        "set",
        "--target",
        "isometric",
        "--value",
        "0.5",
    ]
    horizontal_segment = command[command.index("horizontal") : command.index("vertical")]
    assert "--isometric" in horizontal_segment
    assert horizontal_segment[horizontal_segment.index("--isometric") + 1] == "0.5"
    assert command[command.index("dolly") + 1] == "--intensity"
    assert "--focus" not in command


def test_v2_depthflow_scene_command_builder_uses_custom_depth_scene(tmp_path: Path) -> None:
    from obify.motion.providers import build_depthflow_scene_command

    source = tmp_path / "source.png"
    depth = tmp_path / "source.depth.png"
    output = tmp_path / "motion.mp4"
    request = MotionProviderRequest(
        request_id="motion-request-001",
        clip_id="clip-001",
        provider="depthflow",
        source_path=source.as_posix(),
        output_path=output.as_posix(),
        duration_sec=5.0,
        params={
            "render": {"width": 1280, "height": 720, "fps": 30, "ssaa": 1.5, "quality": 0.65},
            "depthflow_scene": "subject_focus_push",
        },
    )

    command = build_depthflow_scene_command(
        request,
        source_path=source,
        output_path=output,
        executable="python",
        scene_name="subject_focus_push",
        duration_sec=5.0,
        depth_path=depth,
    )

    assert command[0] == "python"
    assert command[1].endswith("scene_renderer.py")
    assert command[command.index("--image") + 1] == source.as_posix()
    assert command[command.index("--depth") + 1] == depth.as_posix()
    assert command[command.index("--output") + 1] == output.as_posix()
    assert command[command.index("--scene") + 1] == "subject_focus_push"
    assert command[command.index("--duration") + 1] == "5.000"
    assert command[command.index("--width") + 1] == "1280"
    assert command[command.index("--height") + 1] == "720"
    assert command[command.index("--fps") + 1] == "30"
    assert command[command.index("--ssaa") + 1] == "1.5"
    assert command[command.index("--quality") + 1] == "0.65"


def test_v2_depthflow_command_builder_uses_raw_offset_camera_values(tmp_path: Path) -> None:
    from obify.motion.providers import build_depthflow_command

    source = tmp_path / "source.png"
    output = tmp_path / "motion.mp4"
    request = MotionProviderRequest(
        request_id="motion-request-001",
        clip_id="clip-001",
        provider="depthflow",
        source_path=source.as_posix(),
        output_path=output.as_posix(),
        duration_sec=5.0,
        params={
            "camera": {
                "zoom_start": 1.0,
                "zoom_end": 1.0,
                "offset_x": 0.02,
                "steady": 0.85,
                "focus": 0.5,
                "isometric": 0.55,
            }
        },
    )

    command = build_depthflow_command(
        request,
        source_path=source,
        output_path=output,
        executable="depthflow",
        duration_sec=5.0,
    )

    assert "horizontal" in command
    assert "set" in command
    assert command[command.index("focus") - 2 : command.index("focus") + 3] == [
        "set",
        "--target",
        "focus",
        "--value",
        "0.5",
    ]
    assert command[command.index("isometric") - 2 : command.index("isometric") + 3] == [
        "set",
        "--target",
        "isometric",
        "--value",
        "0.55",
    ]
    assert "dolly" not in command


def test_v2_depthflow_command_builder_honors_raw_still_hold_camera_values(tmp_path: Path) -> None:
    from obify.motion.providers import build_depthflow_command

    source = tmp_path / "source.png"
    output = tmp_path / "motion.mp4"
    request = MotionProviderRequest(
        request_id="motion-request-001",
        clip_id="clip-001",
        provider="depthflow",
        source_path=source.as_posix(),
        output_path=output.as_posix(),
        duration_sec=5.0,
        params={
            "camera": {
                "zoom_start": 1.0,
                "zoom_end": 1.0,
                "offset_x": 0.0,
                "offset_y": 0.0,
                "steady": 1.0,
                "focus": 0.5,
                "height": 0.0,
                "isometric": 0.6,
            }
        },
    )

    command = build_depthflow_command(
        request,
        source_path=source,
        output_path=output,
        executable="depthflow",
        duration_sec=5.0,
    )

    assert "dolly" not in command
    assert "zoom" not in command
    assert "horizontal" not in command
    assert "vertical" not in command
    assert command[command.index("height") - 2 : command.index("height") + 3] == [
        "set",
        "--target",
        "height",
        "--value",
        "0",
    ]
    assert command[command.index("focus") - 2 : command.index("focus") + 3] == [
        "set",
        "--target",
        "focus",
        "--value",
        "0.5",
    ]
    assert command[command.index("isometric") - 2 : command.index("isometric") + 3] == [
        "set",
        "--target",
        "isometric",
        "--value",
        "0.6",
    ]


def test_v2_depthflow_motion_provider_writes_output_and_report(tmp_path: Path) -> None:
    from obify.motion.providers import DepthFlowCommandResult, DepthFlowMotionProvider

    source = tmp_path / "cache" / "assets" / "image" / "visual-001.png"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"png")
    executable = tmp_path / "depthflow.exe"
    executable.write_text("fake", encoding="utf-8")
    calls: list[list[str]] = []

    class _FakeDepthFlowRunner:
        def run(self, command: list[str], *, timeout_sec: float) -> DepthFlowCommandResult:
            calls.append(command)
            output_path = Path(command[command.index("--output") + 1])
            output_path.write_bytes(b"mp4")
            return DepthFlowCommandResult(returncode=0, stdout="ok", stderr="", elapsed_sec=1.25)

    class _FakeDurationAdapter:
        def fit_to_duration(
            self, source_path: Path, output_path: Path, *, target_duration_sec: float
        ) -> MotionDurationFitResult:
            output_path.write_bytes(source_path.read_bytes() + b"-fit")
            return MotionDurationFitResult(
                output_path=output_path,
                target_duration_sec=target_duration_sec,
                source_duration_sec=3.25,
                operation="fake_fit",
                metadata={"fitted_duration_sec": target_duration_sec, "operation": "fake_fit"},
            )

        def concat_segments(
            self,
            segment_paths: tuple[Path, ...],
            output_path: Path,
            *,
            target_duration_sec: float,
        ) -> MotionDurationFitResult:
            raise AssertionError("DepthFlow provider should not split local renders in Phase 6")

    request = MotionProviderRequest(
        request_id="motion-request-001",
        clip_id="clip-001",
        provider="depthflow",
        source_path="cache/assets/image/visual-001.png",
        output_path="cache/motion/clips/clip-001.motion.mp4",
        duration_sec=3.5,
        params={
            "fps": 24,
            "width": 1280,
            "height": 720,
            "camera": {"zoom_start": 1.0, "zoom_end": 1.12},
        },
    )

    result = DepthFlowMotionProvider(
        root=tmp_path,
        executable=executable.as_posix(),
        runner=_FakeDepthFlowRunner(),
        duration_adapter=_FakeDurationAdapter(),
    ).render(request)

    assert result.status == "rendered"
    assert result.provider == "depthflow"
    assert Path(result.output_path).read_bytes() == b"mp4-fit"
    assert calls and calls[0][0] == executable.as_posix()
    report = json.loads(Path(result.report_path or "").read_text(encoding="utf-8"))
    assert report["provider"] == "depthflow"
    assert report["clip_id"] == "clip-001"
    assert report["duration_sec"] == 3.5
    assert report["command"] == calls[0]
    assert report["elapsed_sec"] == 1.25
    assert report["provider_output_path"].endswith("clip-001.motion.mp4")
    assert report["provider_output_exists"] is True
    assert report["duration_fit"]["operation"] == "fake_fit"
    assert result.metadata["duration_adapter"] == "_FakeDurationAdapter"


def test_v2_depthflow_motion_provider_routes_depth_scene_requests(tmp_path: Path) -> None:
    from obify.motion.providers import DepthFlowCommandResult, DepthFlowMotionProvider

    source = tmp_path / "cache" / "assets" / "image" / "visual-001.png"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"png")
    scene_python = tmp_path / "python.exe"
    scene_python.write_text("fake", encoding="utf-8")
    calls: list[list[str]] = []

    class _FakeDepthFlowRunner:
        def run(self, command: list[str], *, timeout_sec: float) -> DepthFlowCommandResult:
            calls.append(command)
            output_path = Path(command[command.index("--output") + 1])
            output_path.write_bytes(b"scene-mp4")
            return DepthFlowCommandResult(returncode=0, stdout="ok", stderr="", elapsed_sec=1.25)

    request = MotionProviderRequest(
        request_id="motion-request-001",
        clip_id="clip-001",
        provider="depthflow",
        source_path="cache/assets/image/visual-001.png",
        output_path="cache/motion/clips/clip-001.motion.mp4",
        duration_sec=3.5,
        params={
            "depthflow_scene": "subject_focus_push",
            "render": {"width": 1280, "height": 720},
        },
    )

    result = DepthFlowMotionProvider(
        root=tmp_path,
        executable="missing-depthflow",
        scene_executable=scene_python.as_posix(),
        runner=_FakeDepthFlowRunner(),
        duration_adapter=None,
    ).render(request)

    assert result.status == "rendered"
    assert calls and calls[0][0] == scene_python.as_posix()
    assert calls[0][1].endswith("scene_renderer.py")
    assert calls[0][calls[0].index("--scene") + 1] == "subject_focus_push"
    assert Path(result.output_path).read_bytes() == b"scene-mp4"
    assert result.metadata["render_mode"] == "depth_scene"
    report = json.loads(Path(result.report_path or "").read_text(encoding="utf-8"))
    assert report["command"] == calls[0]


def test_v2_depthflow_motion_provider_ignores_legacy_safe_crop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from obify.motion.providers import DepthFlowCommandResult, DepthFlowMotionProvider

    source = tmp_path / "cache" / "assets" / "image" / "visual-001.png"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"png")
    executable = tmp_path / "depthflow.exe"
    executable.write_text("fake", encoding="utf-8")
    duration_sources: list[Path] = []

    class _FakeDepthFlowRunner:
        def run(self, command: list[str], *, timeout_sec: float) -> DepthFlowCommandResult:
            output_path = Path(command[command.index("--output") + 1])
            output_path.write_bytes(b"raw-mp4")
            return DepthFlowCommandResult(returncode=0, stdout="ok", stderr="", elapsed_sec=1.0)

    def _fake_ffmpeg_run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        raise AssertionError("DepthFlow safe_crop post-processing should not run")

    class _FakeDurationAdapter:
        def fit_to_duration(
            self, source_path: Path, output_path: Path, *, target_duration_sec: float
        ) -> MotionDurationFitResult:
            duration_sources.append(source_path)
            output_path.write_bytes(source_path.read_bytes() + b"-fit")
            return MotionDurationFitResult(
                output_path=output_path,
                target_duration_sec=target_duration_sec,
                source_duration_sec=3.0,
                operation="fake_fit",
                metadata={"operation": "fake_fit"},
            )

        def concat_segments(
            self,
            segment_paths: tuple[Path, ...],
            output_path: Path,
            *,
            target_duration_sec: float,
        ) -> MotionDurationFitResult:
            raise AssertionError("DepthFlow provider should not split local renders in Phase 6")

    monkeypatch.setattr(
        "obify.motion.providers.depthflow.provider.subprocess.run", _fake_ffmpeg_run
    )
    request = MotionProviderRequest(
        request_id="motion-request-001",
        clip_id="clip-001",
        provider="depthflow",
        source_path="cache/assets/image/visual-001.png",
        output_path="cache/motion/clips/clip-001.motion.mp4",
        duration_sec=3.5,
        params={
            "safe_crop": 1.16,
            "render": {"width": 1280, "height": 720},
            "camera": {"zoom_start": 1.0, "zoom_end": 1.06},
        },
    )

    result = DepthFlowMotionProvider(
        root=tmp_path,
        executable=executable.as_posix(),
        runner=_FakeDepthFlowRunner(),
        duration_adapter=_FakeDurationAdapter(),
    ).render(request)

    assert Path(result.output_path).read_bytes() == b"raw-mp4-fit"
    assert duration_sources[0] == Path(result.output_path)
    report = json.loads(Path(result.report_path or "").read_text(encoding="utf-8"))
    assert report["safe_crop_ignored"] is True
    assert report["provider_output_path"] == result.output_path
    assert report["duration_fit"]["operation"] == "fake_fit"


def test_v2_depthflow_motion_provider_reports_missing_executable(tmp_path: Path) -> None:
    from obify.motion.providers import DepthFlowMotionProvider, DepthFlowMotionProviderError

    source = tmp_path / "source.png"
    source.write_bytes(b"png")
    request = MotionProviderRequest(
        request_id="motion-request-001",
        clip_id="clip-001",
        provider="depthflow",
        source_path=source.as_posix(),
        output_path=(tmp_path / "motion.mp4").as_posix(),
        duration_sec=1.0,
    )

    with pytest.raises(DepthFlowMotionProviderError, match="DepthFlow executable was not found"):
        DepthFlowMotionProvider(executable=(tmp_path / "missing-depthflow.exe").as_posix()).render(
            request
        )


def test_v2_depth_map_stage_attaches_cached_depth_anything_3_maps(tmp_path: Path) -> None:
    from obify.pipeline.stages.render.depth_map_stage import DepthMapStage

    episode = tmp_path / "episode-001"
    source = episode / "cache" / "assets" / "image" / "visual-001.png"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"png")
    context = PipelineContext(
        project_root=episode,
        episode_id="episode-001",
        settings={
            "motion": {
                "enabled": True,
                "provider": "depthflow",
                "depthflow": {
                    "estimator": "depth_anything_v3",
                    "depth_anything_v3": {
                        "python": "python",
                        "model": "depth-anything/DA3MONO-LARGE",
                        "device": "auto",
                    },
                },
            }
        },
    )
    request = MotionProviderRequest(
        request_id="motion-request-001",
        clip_id="clip-001",
        provider="depthflow",
        source_path="cache/assets/image/visual-001.png",
        output_path="cache/motion/clips/clip-001.motion.mp4",
        duration_sec=2.0,
        params={"estimator": "depth_anything_v3"},
    )
    state = PipelineState(motion=MotionPlan(provider="depthflow", requests=(request,)))

    import obify.pipeline.stages.render.depth_map_stage as depth_map_stage

    class _FakeEstimator:
        model = "depth-anything/DA3MONO-LARGE"

        def __init__(self, **_kwargs) -> None:
            pass

        def render(self, *, source_path: Path, output_path: Path, report_path: Path):
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_bytes(b"depth")
            report_path.write_text(json.dumps({"status": "rendered"}) + "\n", encoding="utf-8")

    original = depth_map_stage.DepthAnything3Estimator
    depth_map_stage.DepthAnything3Estimator = _FakeEstimator
    try:
        result = DepthMapStage(execute=True).run(context, state)
        second = DepthMapStage(execute=True).run(context, result)
    finally:
        depth_map_stage.DepthAnything3Estimator = original

    updated = result.motion.requests[0]
    assert updated.params["depth_estimator"] == "depth_anything_v3"
    assert updated.params["depth_path"].startswith("cache/motion/depth/")
    assert episode.joinpath(updated.params["depth_path"]).exists()
    assert result.motion.metadata["depth_maps"]["rendered_count"] == 1
    assert second.motion.metadata["depth_maps"]["reused_count"] == 1


def test_v2_depth_map_stage_defaults_to_local_depth_runtime(tmp_path: Path) -> None:
    from obify.pipeline.stages.render.depth_map_stage import _default_depth_anything_3_python

    depth_python = tmp_path / ".da3-venv" / "Scripts" / "python.exe"
    depth_python.parent.mkdir(parents=True)
    depth_python.write_text("", encoding="utf-8")

    assert _default_depth_anything_3_python(roots=(tmp_path,)) == depth_python.as_posix()


def test_v2_depth_map_stage_accepts_clean_depth_anything_3_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from obify.pipeline.stages.render.depth_map_stage import DepthMapStage

    episode = tmp_path / "episode-001"
    source = episode / "cache" / "assets" / "image" / "visual-001.png"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"png")
    context = PipelineContext(
        project_root=episode,
        episode_id="episode-001",
        settings={
            "motion": {
                "enabled": True,
                "provider": "depthflow",
                "depthflow": {
                    "estimator": "depth_anything_v3",
                    "model": "depth-anything/DA3MONO-LARGE",
                },
            }
        },
    )
    request = MotionProviderRequest(
        request_id="motion-request-001",
        clip_id="clip-001",
        provider="depthflow",
        source_path="cache/assets/image/visual-001.png",
        output_path="cache/motion/clips/clip-001.motion.mp4",
        duration_sec=2.0,
        params={},
    )
    state = PipelineState(motion=MotionPlan(provider="depthflow", requests=(request,)))

    import obify.pipeline.stages.render.depth_map_stage as depth_map_stage

    captured: dict[str, object] = {}

    class _FakeEstimator:
        model = "depth-anything/DA3MONO-LARGE"

        def __init__(self, **kwargs) -> None:
            captured.update(kwargs)

        def render(self, *, source_path: Path, output_path: Path, report_path: Path):
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_bytes(b"depth")
            report_path.write_text(json.dumps({"status": "rendered"}) + "\n", encoding="utf-8")

    monkeypatch.setattr(
        depth_map_stage, "_default_depth_anything_3_python", lambda: ".da3-venv/Scripts/python.exe"
    )
    monkeypatch.setattr(depth_map_stage, "DepthAnything3Estimator", _FakeEstimator)

    result = DepthMapStage(execute=True).run(context, state)

    assert captured["python"] == ".da3-venv/Scripts/python.exe"
    assert captured["model"] == "depth-anything/DA3MONO-LARGE"
    assert captured["device"] == "auto"
    assert result.motion.requests[0].params["depth_estimator"] == "depth_anything_v3"


def test_v2_depth_map_stage_prefers_nested_depth_anything_3_overrides() -> None:
    from obify.pipeline.stages.render.depth_map_stage import _depth_anything_3_settings

    settings = {
        "motion": {
            "depthflow": {
                "model": "depth-anything/DA3MONO-LARGE",
                "device": "auto",
                "depth_anything_v3": {
                    "model": "depth-anything/DA3MONO-SMALL",
                    "python": "custom-python",
                },
            }
        }
    }

    assert _depth_anything_3_settings(settings) == {
        "model": "depth-anything/DA3MONO-SMALL",
        "device": "auto",
        "python": "custom-python",
    }


def test_v2_depth_map_stage_global_v3_overrides_stale_request_estimator(tmp_path: Path) -> None:
    from obify.pipeline.stages.render.depth_map_stage import DepthMapStage

    episode = tmp_path / "episode-001"
    source = episode / "cache" / "assets" / "image" / "visual-001.png"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"png")
    context = PipelineContext(
        project_root=episode,
        episode_id="episode-001",
        settings={
            "motion": {
                "enabled": True,
                "provider": "depthflow",
                "depthflow": {
                    "estimator": "depth_anything_v3",
                    "depth_anything_v3": {
                        "python": "python",
                        "model": "depth-anything/DA3MONO-LARGE",
                        "device": "auto",
                    },
                },
            }
        },
    )
    request = MotionProviderRequest(
        request_id="motion-request-001",
        clip_id="clip-001",
        provider="depthflow",
        source_path="cache/assets/image/visual-001.png",
        output_path="cache/motion/clips/clip-001.motion.mp4",
        duration_sec=2.0,
        params={"estimator": "depth_anything_v2"},
    )
    state = PipelineState(motion=MotionPlan(provider="depthflow", requests=(request,)))

    import obify.pipeline.stages.render.depth_map_stage as depth_map_stage

    class _FakeEstimator:
        model = "depth-anything/DA3MONO-LARGE"

        def __init__(self, **_kwargs) -> None:
            pass

        def render(self, *, source_path: Path, output_path: Path, report_path: Path):
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_bytes(b"depth")
            report_path.write_text(json.dumps({"status": "rendered"}) + "\n", encoding="utf-8")

    original = depth_map_stage.DepthAnything3Estimator
    depth_map_stage.DepthAnything3Estimator = _FakeEstimator
    try:
        result = DepthMapStage(execute=True).run(context, state)
    finally:
        depth_map_stage.DepthAnything3Estimator = original

    updated = result.motion.requests[0]
    assert updated.params["estimator"] == "depth_anything_v3"
    assert updated.params["depth_estimator"] == "depth_anything_v3"
    assert updated.params["depth_path"].startswith("cache/motion/depth/")
    assert episode.joinpath(updated.params["depth_path"]).exists()
    assert result.motion.metadata["depth_maps"]["rendered_count"] == 1
    assert result.motion.metadata["depth_maps"]["skipped_count"] == 0


def test_v2_depth_map_stage_shortens_long_depth_cache_names(tmp_path: Path) -> None:
    from obify.pipeline.stages.render.depth_map_stage import _depth_cache_paths

    request = MotionProviderRequest(
        request_id="motion-request-001",
        clip_id="clip-001-this-is-a-very-long-descriptive-scene-name-that-should-not-become-a-file-name",
        provider="depthflow",
        source_path="cache/assets/image/visual-001.png",
        output_path="cache/motion/clips/clip-001.motion.mp4",
        duration_sec=2.0,
    )

    output_path, report_path = _depth_cache_paths(tmp_path, request, "abcdef1234567890")

    assert output_path.name.endswith(".abcdef123456.depth.png")
    assert report_path.name.endswith(".abcdef123456.depth.json")
    assert len(output_path.name) <= 55
    assert len(report_path.name) <= 56
    assert "should-not-become-a-file-name" not in output_path.name


def test_v2_fal_motion_provider_writes_video_and_report(tmp_path: Path) -> None:
    source = tmp_path / "cache" / "assets" / "image" / "visual-001.png"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"png")
    calls: list[dict[str, object]] = []

    class _FakeFalMotionClient:
        def render_image_to_video(
            self,
            *,
            model: str,
            prompt: str,
            image_path: Path,
            output_path: Path,
            negative_prompt: str | None = None,
            duration_sec: float | None = None,
        ) -> dict[str, object]:
            calls.append(
                {
                    "model": model,
                    "prompt": prompt,
                    "image_path": image_path,
                    "negative_prompt": negative_prompt,
                    "duration_sec": duration_sec,
                }
            )
            output_path.write_bytes(b"mp4")
            return {"provider": "fake-fal", "video": {"url": "https://fal.example/video.mp4"}}

    class _FakeDurationAdapter:
        def fit_to_duration(
            self, source_path: Path, output_path: Path, *, target_duration_sec: float
        ) -> MotionDurationFitResult:
            output_path.write_bytes(source_path.read_bytes() + b"-fit")
            return MotionDurationFitResult(
                output_path=output_path,
                target_duration_sec=target_duration_sec,
                source_duration_sec=5.0,
                operation="fake_fit",
                metadata={"fitted_duration_sec": target_duration_sec, "operation": "fake_fit"},
            )

        def concat_segments(
            self,
            segment_paths: tuple[Path, ...],
            output_path: Path,
            *,
            target_duration_sec: float,
        ) -> MotionDurationFitResult:
            output_path.write_bytes(b"".join(path.read_bytes() for path in segment_paths))
            return MotionDurationFitResult(
                output_path=output_path,
                target_duration_sec=target_duration_sec,
                source_duration_sec=None,
                operation="fake_concat",
                metadata={"fitted_duration_sec": target_duration_sec, "operation": "fake_concat"},
            )

    request = MotionProviderRequest(
        request_id="motion-request-001",
        clip_id="clip-001",
        provider="fal",
        source_path="cache/assets/image/visual-001.png",
        output_path="cache/motion/clips/clip-001.motion.mp4",
        duration_sec=4.25,
        params={
            "model": "fal-ai/kling-video/v2.1/master/image-to-video",
            "prompt": "Slow push-in on a phone.",
            "negative_prompt": "distorted hands, watermark",
        },
    )

    result = FalMotionProvider(
        client=_FakeFalMotionClient(),
        root=tmp_path,
        duration_adapter=_FakeDurationAdapter(),
    ).render(request)

    assert result.status == "rendered"
    assert Path(result.output_path).read_bytes() == b"mp4-fit"
    assert Path(result.report_path or "").exists()
    report = json.loads(Path(result.report_path or "").read_text(encoding="utf-8"))
    assert report["provider"] == "fal"
    assert report["clip_id"] == "clip-001"
    assert report["segment_durations"] == [4.25]
    assert report["segments"][0]["duration_fit"]["fitted_duration_sec"] == 4.25
    assert calls[0]["model"] == "fal-ai/kling-video/v2.1/master/image-to-video"
    assert calls[0]["duration_sec"] == 4.25


def test_v2_fal_motion_provider_requires_model_and_prompt(tmp_path: Path) -> None:
    source = tmp_path / "source.png"
    source.write_bytes(b"png")
    request = MotionProviderRequest(
        request_id="motion-request-001",
        clip_id="clip-001",
        provider="fal",
        source_path=source.as_posix(),
        output_path=(tmp_path / "motion.mp4").as_posix(),
        duration_sec=1.0,
        params={"prompt": "Slow push."},
    )

    with pytest.raises(FalMotionProviderError, match="params.model is required"):
        FalMotionProvider(client=object()).render(request)  # type: ignore[arg-type]


def test_v2_motion_duration_split_uses_provider_capabilities() -> None:
    from obify.motion import resolve_motion_provider_capabilities

    capabilities = resolve_motion_provider_capabilities("fal")

    assert split_target_duration(4.25, capabilities) == (4.25,)
    assert split_target_duration(24.5, capabilities) == (10.0, 10.0, 4.5)


def test_v2_fal_motion_provider_splits_long_clips_and_concats(tmp_path: Path) -> None:
    source = tmp_path / "cache" / "assets" / "image" / "visual-001.png"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"png")
    calls: list[float] = []

    class _FakeFalMotionClient:
        def render_image_to_video(
            self,
            *,
            model: str,
            prompt: str,
            image_path: Path,
            output_path: Path,
            negative_prompt: str | None = None,
            duration_sec: float | None = None,
        ) -> dict[str, object]:
            calls.append(float(duration_sec or 0))
            output_path.write_bytes(f"seg-{len(calls)}".encode("utf-8"))
            return {"provider": "fake-fal"}

    class _FakeDurationAdapter:
        def fit_to_duration(
            self, source_path: Path, output_path: Path, *, target_duration_sec: float
        ) -> MotionDurationFitResult:
            output_path.write_bytes(source_path.read_bytes() + b"-fit")
            return MotionDurationFitResult(
                output_path=output_path,
                target_duration_sec=target_duration_sec,
                source_duration_sec=5.0,
                operation="fake_fit",
                metadata={"fitted_duration_sec": target_duration_sec},
            )

        def concat_segments(
            self,
            segment_paths: tuple[Path, ...],
            output_path: Path,
            *,
            target_duration_sec: float,
        ) -> MotionDurationFitResult:
            output_path.write_bytes(b"|".join(path.read_bytes() for path in segment_paths))
            return MotionDurationFitResult(
                output_path=output_path,
                target_duration_sec=target_duration_sec,
                source_duration_sec=sum(calls),
                operation="fake_concat",
                metadata={
                    "fitted_duration_sec": target_duration_sec,
                    "segment_count": len(segment_paths),
                },
            )

    request = MotionProviderRequest(
        request_id="motion-request-001",
        clip_id="clip-001",
        provider="fal",
        source_path="cache/assets/image/visual-001.png",
        output_path="cache/motion/clips/clip-001.motion.mp4",
        duration_sec=24.5,
        params={"model": "fal-model", "prompt": "Slow motion."},
    )

    result = FalMotionProvider(
        client=_FakeFalMotionClient(),
        root=tmp_path,
        duration_adapter=_FakeDurationAdapter(),
    ).render(request)

    assert calls == [10.0, 10.0, 4.5]
    assert result.duration_sec == 24.5
    assert result.metadata["segment_count"] == 3
    assert Path(result.output_path).read_bytes() == b"seg-1-fit|seg-2-fit|seg-3-fit"
    report = json.loads(Path(result.report_path or "").read_text(encoding="utf-8"))
    assert report["segment_durations"] == [10.0, 10.0, 4.5]
    assert report["segments"][-1]["duration_fit"]["segment_count"] == 3


def test_v2_fal_sdk_motion_client_uploads_and_downloads_video(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from obify.generation.providers.fal import client as fal_client_module

    source = tmp_path / "source.png"
    output = tmp_path / "motion.mp4"
    source.write_bytes(b"png")
    calls: list[dict[str, object]] = []

    class _FakeResponse:
        def __init__(self, body: bytes) -> None:
            self._body = body

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self) -> bytes:
            return self._body

    class _FakeFalSdk:
        def upload_file(self, path: str) -> str:
            calls.append({"stage": "upload", "path": path})
            return "https://fal.example/source.png"

        def subscribe(self, application: str, arguments: dict, **kwargs) -> dict:
            calls.append(
                {
                    "stage": "subscribe",
                    "model": application,
                    "arguments": arguments,
                    "kwargs": kwargs,
                }
            )
            return {"video": {"url": "https://fal.example/video.mp4"}}

    monkeypatch.setattr(fal_client_module, "urlopen", lambda url, timeout: _FakeResponse(b"video"))
    monkeypatch.delenv("FAL_KEY", raising=False)

    metadata = FalSdkMotionClient(
        api_key="fal-test-key",
        sdk_client=_FakeFalSdk(),
    ).render_image_to_video(
        model="fal-motion-model",
        prompt="Slow push.",
        image_path=source,
        output_path=output,
        negative_prompt="watermark",
        duration_sec=3.0,
    )

    assert output.read_bytes() == b"video"
    assert metadata["model"] == "fal-motion-model"
    assert calls[0] == {"stage": "upload", "path": source.as_posix()}
    assert calls[1]["stage"] == "subscribe"
    assert calls[1]["model"] == "fal-motion-model"
    assert calls[1]["arguments"] == {
        "image_url": "https://fal.example/source.png",
        "prompt": "Slow push.",
        "negative_prompt": "watermark",
    }
    assert calls[1]["kwargs"]["client_timeout"] == 900.0
    assert os.environ.get("FAL_KEY") is None


def test_v2_fal_sdk_motion_client_records_remote_output_when_download_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from obify.generation.providers.fal import client as fal_client_module

    source = tmp_path / "source.png"
    output = tmp_path / "motion.mp4"
    source.write_bytes(b"png")
    calls: list[dict[str, object]] = []

    class _FakeFalSdk:
        def upload_file(self, path: str) -> str:
            calls.append({"stage": "upload", "path": path})
            return "https://fal.example/source.png"

        def subscribe(self, application: str, arguments: dict, **kwargs) -> dict:
            calls.append({"stage": "subscribe", "model": application, "arguments": arguments})
            return {"video": {"url": "https://fal.example/video.mp4"}, "request_id": "fal-video-1"}

    def _failing_download_urlopen(url, timeout):
        assert url == "https://fal.example/video.mp4"
        raise OSError("download timed out")

    monkeypatch.setattr(fal_client_module, "urlopen", _failing_download_urlopen)

    with pytest.raises(FalProviderError, match="generation completed"):
        FalSdkMotionClient(
            api_key="fal-test-key",
            sdk_client=_FakeFalSdk(),
        ).render_image_to_video(
            model="fal-motion-model",
            prompt="Slow push.",
            image_path=source,
            output_path=output,
            negative_prompt="watermark",
            duration_sec=3.0,
        )

    sidecar = output.with_name(f"{output.name}.fal-video.json")
    recorded = json.loads(sidecar.read_text(encoding="utf-8"))
    assert not output.exists()
    assert [call["stage"] for call in calls] == ["upload", "subscribe"]
    assert recorded["kind"] == "video"
    assert recorded["status"] == "remote_output_ready"
    assert recorded["model"] == "fal-motion-model"
    assert recorded["output_url"] == "https://fal.example/video.mp4"
    assert recorded["response"]["request_id"] == "fal-video-1"
    assert recorded["inputs"]["prompt"] == "Slow push."
    assert recorded["inputs"]["negative_prompt"] == "watermark"
    assert recorded["inputs"]["duration_sec"] == 3.0
    assert recorded["inputs"]["image_size_bytes"] == source.stat().st_size


def test_v2_fal_sdk_motion_client_retries_transient_generation_timeout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from obify.generation.providers.fal import client as fal_client_module

    source = tmp_path / "source.png"
    output = tmp_path / "motion.mp4"
    source.write_bytes(b"png")
    calls: list[str] = []

    class _FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self) -> bytes:
            return b"video"

    class _FakeFalSdk:
        def upload_file(self, path: str) -> str:
            return "https://fal.example/source.png"

        def subscribe(self, application: str, arguments: dict, **kwargs) -> dict:
            calls.append(application)
            if len(calls) == 1:
                raise OSError("[WinError 10060] connection attempt failed")
            return {"video": {"url": "https://fal.example/video.mp4"}}

    monkeypatch.setattr(fal_client_module, "urlopen", lambda url, timeout: _FakeResponse())

    FalSdkMotionClient(
        api_key="fal-test-key",
        sdk_client=_FakeFalSdk(),
        retry_attempts=2,
        retry_backoff_sec=0.0,
    ).render_image_to_video(
        model="fal-motion-model",
        prompt="Slow push.",
        image_path=source,
        output_path=output,
    )

    assert calls == ["fal-motion-model", "fal-motion-model"]
    assert output.read_bytes() == b"video"


def test_v2_fal_sdk_motion_client_recovers_recorded_remote_output_without_regenerating(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from obify.generation.providers.fal import client as fal_client_module

    source = tmp_path / "source.png"
    output = tmp_path / "motion.mp4"
    source.write_bytes(b"png")
    stat = source.stat()
    sidecar = output.with_name(f"{output.name}.fal-video.json")
    sidecar.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "provider": "fal",
                "kind": "video",
                "status": "remote_output_ready",
                "model": "fal-motion-model",
                "inputs": {
                    "image_path": source.as_posix(),
                    "image_size_bytes": stat.st_size,
                    "image_mtime_ns": stat.st_mtime_ns,
                    "prompt": "Slow push.",
                    "negative_prompt": "watermark",
                    "duration_sec": 3.0,
                },
                "output_url": "https://fal.example/video.mp4",
                "response": {"video": {"url": "https://fal.example/video.mp4"}},
            }
        ),
        encoding="utf-8",
    )
    downloads: list[str] = []

    class _FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self) -> bytes:
            return b"recovered-video"

    class _FakeFalSdk:
        def upload_file(self, path: str) -> str:
            raise AssertionError("recovery should not upload the source image")

        def subscribe(self, application: str, arguments: dict, **kwargs) -> dict:
            raise AssertionError("recovery should not start a new Fal video generation")

    def _recovering_download_urlopen(url, timeout):
        downloads.append(url)
        return _FakeResponse()

    monkeypatch.setattr(fal_client_module, "urlopen", _recovering_download_urlopen)

    metadata = FalSdkMotionClient(
        api_key="fal-test-key",
        sdk_client=_FakeFalSdk(),
    ).render_image_to_video(
        model="fal-motion-model",
        prompt="Slow push.",
        image_path=source,
        output_path=output,
        negative_prompt="watermark",
        duration_sec=3.0,
    )

    assert downloads == ["https://fal.example/video.mp4"]
    assert output.read_bytes() == b"recovered-video"
    assert metadata["recovered_from_remote_output"] is True
    assert metadata["output_url"] == "https://fal.example/video.mp4"


def test_v2_output_spec_resolves_supported_quality_presets() -> None:
    spec = load_output_spec({"output": {"aspect": "portrait", "quality": "2k", "fps": 60}})

    assert spec.aspect == "portrait"
    assert spec.quality == "2k"
    assert spec.width == 1080
    assert spec.height == 1920
    assert spec.fps == 60
    assert spec.image_size == {"width": 1080, "height": 1920}

    default_policy = load_generation_policy({})
    assert default_policy.output.aspect == "landscape"
    assert default_policy.output.quality == "2k"
    assert default_policy.image.arguments["image_size"] == {"width": 1920, "height": 1080}

    square_policy = load_generation_policy({"output": {"aspect": "square", "quality": "1k"}})
    assert square_policy.image.arguments["image_size"] == {"width": 1080, "height": 1080}

    with pytest.raises(GenerationPolicyError, match="output.aspect"):
        load_output_spec({"output": {"aspect": "wide", "quality": "2k"}})
    with pytest.raises(GenerationPolicyError, match="custom output size"):
        load_generation_policy(
            {"generation": {"image": {"arguments": {"image_size": "1536x1024"}}}}
        )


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
                    "max_reference_images": 6,
                    "arguments": {
                        "image_size": {"width": 1280, "height": 720},
                        "output_format": "png",
                        "num_images": 1,
                        "num_inference_steps": 4,
                    },
                },
                "voice": {
                    "enabled": True,
                    "voice_id": "voice-123",
                    "model": "eleven_multilingual_v2",
                },
                "music": {"enabled": True},
                "sfx": {"enabled": True},
            }
        }
    )

    assert policy.image.enabled is True
    assert policy.image.reference_argument == "image_urls"
    assert policy.image.reference_mode == "list"
    assert policy.image.max_reference_images == 6
    assert policy.image.arguments == {
        "image_size": {"width": 1280, "height": 720},
        "output_format": "png",
        "num_images": 1,
        "num_inference_steps": 4,
    }
    assert policy.voice.enabled is True
    assert policy.voice.voice_id == "voice-123"
    assert policy.voice.model == "eleven_multilingual_v2"
    assert policy.music.enabled is True
    assert policy.sfx.enabled is True


def test_v2_generation_policy_normalizes_legacy_image_size_string() -> None:
    policy = load_generation_policy(
        {
            "generation": {
                "image": {
                    "arguments": {
                        "image_size": "1280x720",
                        "output_format": "png",
                        "num_images": 1,
                    },
                },
            }
        }
    )

    assert policy.image.arguments["image_size"] == {"width": 1280, "height": 720}
    assert policy.image.arguments["output_format"] == "png"
    assert policy.image.arguments["num_images"] == 1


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
    assert policy.image.reference_argument == "image_urls"
    assert policy.image.reference_mode == "list"
    assert policy.image.max_reference_images is None
    assert policy.image.arguments == {
        "image_size": {"width": 1920, "height": 1080},
        "quality": "medium",
        "output_format": "png",
        "num_images": 1,
        "num_inference_steps": 4,
    }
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
    voice_provider = commands_module._v2_voiceover_provider_for_settings(
        disabled_settings, Settings()
    )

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

    implicit_enabled = load_generation_policy(
        {"quality": {"visual": {"provider": "openai", "model": "gpt-4.1"}}}
    )

    assert implicit_enabled.visual_quality.enabled is True

    with pytest.raises(GenerationPolicyError, match="quality.visual.enabled"):
        load_generation_policy({"quality": {"visual": {"enabled": "yes"}}})


def test_v2_generation_policy_rejects_enforced_disabled_continuity_quality() -> None:
    with pytest.raises(GenerationPolicyError, match="quality.continuity.enforce"):
        load_generation_policy(
            {
                "quality": {
                    "continuity": {
                        "enabled": False,
                        "provider": "openai",
                        "model": "gpt-4.1",
                        "enforce": True,
                    }
                }
            }
        )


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


def test_v2_agent_preset_snippets_are_copy_pasteable_yaml() -> None:
    guide = Path("docs/43-agent-preset-snippets.md").read_text(encoding="utf-8")
    snippets = re.findall(r"```yaml\n(.*?)\n```", guide, flags=re.S)

    assert len(snippets) == 3
    parsed = [yaml.safe_load(snippet) for snippet in snippets]
    quality_first, balanced_cost, publisher_only = parsed

    assert quality_first["agents"]["roles"]["producer"]["model"] == "anthropic:claude-sonnet-4-5"
    assert quality_first["agents"]["roles"]["publisher"]["model"] == "anthropic:claude-sonnet-4-5"
    assert quality_first["agents"]["roles"]["quality_reviewer"] is True
    assert (
        balanced_cost["agents"]["roles"]["scene_writer"]["model"] == "anthropic:claude-sonnet-4-5"
    )
    assert balanced_cost["agents"]["roles"]["retention_director"] is True
    assert publisher_only["agents"]["roles"] == {
        "publisher": {"model": "anthropic:claude-sonnet-4-5", "temperature": 0.25}
    }
    assert "do not change Obify defaults" in guide
    assert "provider:model" in guide


def test_v2_agent_role_model_recommendations_document_creative_overrides() -> None:
    guide = Path("docs/42-agent-role-model-recommendations.md").read_text(encoding="utf-8")

    assert "anthropic:claude-sonnet-4-5" in guide
    assert "provider:model" in guide
    assert "does not pull analytics" in guide
    for role in (
        "producer",
        "story_editor",
        "retention_director",
        "scene_writer",
        "visual_director",
        "publisher",
    ):
        assert f"`{role}`" in guide or f"{role}:" in guide
    assert "quality_reviewer" in guide
    assert "motion_director" in guide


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
            "request_timeout_sec": 45,
            "max_output_tokens": 4096,
            "max_retries": 0,
            "roles": {
                "producer": {"model": "gpt-producer", "temperature": 0.1},
                "visual_director": True,
                "motion_director": True,
                "timing_director": True,
                "publisher": True,
                "unknown_role": True,
            },
        }
    }
    system_settings = Settings(providers=ProviderSettings(openai=OpenAISettings(api_key="sk-test")))

    registry = commands_module._v2_agent_registry_for_settings(settings, system_settings)

    assert registry is not None
    producer = registry.get("producer")
    visual = registry.get("visual_director")
    motion = registry.get("motion_director")
    publisher = registry.get("publisher")
    assert isinstance(producer, CompliantAgent)
    assert isinstance(producer.primary, ModelRoleAgent)
    assert isinstance(producer.client, OpenAIResponsesClient)
    assert producer.client.request_timeout_sec == 45
    assert producer.client.max_output_tokens == 4096
    assert producer.client.max_retries == 0
    assert producer.client.durable_requests is True
    assert producer.client.poll_interval_sec == 1.0
    assert isinstance(visual, CompliantAgent)
    assert isinstance(visual.primary, ModelRoleAgent)
    assert isinstance(motion, CompliantAgent)
    assert isinstance(motion.primary, ModelRoleAgent)
    assert isinstance(publisher, CompliantAgent)
    assert isinstance(publisher.primary, ModelRoleAgent)
    assert producer.model == "gpt-producer"
    assert producer.temperature == 0.1
    assert visual.model == "gpt-default"
    assert visual.temperature == 0.25
    assert motion.model == "gpt-default"
    assert publisher.model == "gpt-default"
    assert registry.get("story_editor") is None
    assert registry.get("timing_director") is None


def test_v2_agent_registry_builds_anthropic_provider_roles() -> None:
    from obify.app.cli import commands as commands_module

    settings = {
        "agents": {
            "provider": "anthropic",
            "model": "claude-sonnet-test",
            "prompt_cache": False,
            "request_timeout_sec": 45,
            "max_output_tokens": 4096,
            "max_retries": 0,
            "poll_interval_sec": 2.5,
            "roles": ["producer"],
        }
    }
    system_settings = Settings(
        providers=ProviderSettings(anthropic=AnthropicSettings(api_key="sk-ant-test"))
    )

    registry = commands_module._v2_agent_registry_for_settings(settings, system_settings)

    assert registry is not None
    producer = registry.get("producer")
    assert isinstance(producer, CompliantAgent)
    assert isinstance(producer.primary, ModelRoleAgent)
    assert producer.model == "claude-sonnet-test"
    assert isinstance(producer.client, AnthropicMessagesClient)
    assert producer.client.request_timeout_sec == 45
    assert producer.client.max_output_tokens == 4096
    assert producer.client.max_retries == 0
    assert producer.client.cache_system_prompt is False
    assert producer.client.durable_requests is False
    assert producer.client.poll_interval_sec == 2.5


def test_v2_agent_registry_can_explicitly_enable_anthropic_durable_batches() -> None:
    from obify.app.cli import commands as commands_module

    settings = {
        "agents": {
            "provider": "anthropic",
            "model": "claude-sonnet-test",
            "durable_requests": True,
            "roles": ["producer"],
        }
    }
    system_settings = Settings(
        providers=ProviderSettings(anthropic=AnthropicSettings(api_key="sk-ant-test"))
    )

    registry = commands_module._v2_agent_registry_for_settings(settings, system_settings)

    assert registry is not None
    producer = registry.get("producer")
    assert isinstance(producer, CompliantAgent)
    assert isinstance(producer.primary, ModelRoleAgent)
    assert isinstance(producer.client, AnthropicMessagesClient)
    assert producer.client.durable_requests is True


def test_v2_agent_registry_rejects_removed_agent_sdk_provider() -> None:
    from obify.app.cli import commands as commands_module

    settings = {
        "agents": {
            "provider": "anthropic_agent_sdk",
            "model": "claude-sonnet-test",
            "roles": ["producer"],
        }
    }

    with pytest.raises(click.ClickException, match="must be openai, anthropic, or claude"):
        commands_module._v2_agent_registry_for_settings(settings, Settings())


def test_v2_motion_provider_uses_system_fal_key(tmp_path: Path) -> None:
    from obify.app.cli import commands as commands_module

    system_settings = Settings(providers=ProviderSettings(fal=FalSettings(api_key="fal-test-key")))

    providers = commands_module._v2_motion_providers_for_settings(system_settings, tmp_path)

    provider = providers["fal"]
    assert isinstance(provider, FalMotionProvider)
    assert isinstance(provider.client, FalSdkMotionClient)
    assert provider.client.api_key == "fal-test-key"
    assert provider.root == tmp_path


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
        (tmp_path / "agent-acceptance" / "cache" / "reviews" / "agent-acceptance.json").read_text(
            encoding="utf-8"
        )
    )
    source_grounding = json.loads(
        (tmp_path / "agent-acceptance" / "cache" / "reviews" / "source-grounding.json").read_text(
            encoding="utf-8"
        )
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

    with pytest.raises(
        click.ClickException,
        match="scene writer segments did not normalize to research evidence IDs",
    ):
        commands_module._run_agent_acceptance_probe(
            registry=registry,
            topic="A historical documentary opening about Elijah.",
            project_root=tmp_path / "agent-acceptance",
            with_research=True,
        )


def test_v2_visual_director_acceptance_probe_accepts_structured_visual_agent(
    tmp_path: Path,
) -> None:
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
        [
            "acceptance",
            "agents",
            "--provider",
            "openai",
            "--model",
            "gpt-test",
            "--with-research",
            "--dry-run",
        ],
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
        [
            "acceptance",
            "agents",
            "--provider",
            "openai",
            "--model",
            "gpt-test",
            "--scope",
            "visual",
            "--dry-run",
        ],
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


def test_v2_elevenlabs_http_client_sends_consistent_voice_settings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from obify.generation.providers.elevenlabs import voice as elevenlabs_voice_module

    captured: dict[str, object] = {}

    class _Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def read(self) -> bytes:
            return json.dumps(
                {
                    "audio_base64": "ZmFrZS1tcDM=",
                    "alignment": {
                        "characters": [],
                        "character_start_times_seconds": [],
                        "character_end_times_seconds": [],
                    },
                }
            ).encode("utf-8")

    def _fake_urlopen(request, timeout):
        captured["timeout"] = timeout
        captured["payload"] = json.loads(request.data.decode("utf-8"))
        return _Response()

    monkeypatch.setattr(elevenlabs_voice_module, "urlopen", _fake_urlopen)

    ElevenLabsHttpVoiceClient(api_key="key").synthesize(
        text="You check your bank app before rent is due.",
        voice_id="voice-123",
        model="eleven_v3",
        output_path=tmp_path / "voiceover.mp3",
    )

    assert captured["payload"]["voice_settings"] == DEFAULT_VOICE_SETTINGS
    assert captured["payload"]["model_id"] == "eleven_v3"
    assert (tmp_path / "voiceover.mp3").read_bytes() == b"fake-mp3"


def test_v2_elevenlabs_voice_provider_measures_generated_audio(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from obify.generation.providers.elevenlabs import voice as elevenlabs_voice_module
    from obify.pipeline.stages.prepare import voiceover_stage as voiceover_stage_module

    class _Completed:
        stdout = "7.125\n"

    monkeypatch.setattr(
        elevenlabs_voice_module.subprocess, "run", lambda *args, **kwargs: _Completed()
    )
    monkeypatch.setattr(
        voiceover_stage_module.subprocess, "run", lambda *args, **kwargs: _Completed()
    )
    plan = ElevenLabsVoiceoverProvider(
        client=_FakeElevenLabsVoiceClient(),
        voice_id="voice-123",
        model="eleven_multilingual_v2",
    ).synthesize(
        ScriptPlan(
            title="The Dry Brook",
            segments=(
                ScriptSegment(
                    segment_id="seg-001", scene_id="scene-001", text="Dry brook narration."
                ),
            ),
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
    from obify.generation.providers.elevenlabs import voice as elevenlabs_voice_module
    from obify.pipeline.stages.prepare import voiceover_stage as voiceover_stage_module

    class _Completed:
        stdout = "1.100\n"

    monkeypatch.setattr(
        elevenlabs_voice_module.subprocess, "run", lambda *args, **kwargs: _Completed()
    )
    monkeypatch.setattr(
        voiceover_stage_module.subprocess, "run", lambda *args, **kwargs: _Completed()
    )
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
            segments=(
                ScriptSegment(
                    segment_id="seg-001", scene_id="scene-001", text="Dry brook narration."
                ),
            ),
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
    from obify.generation.providers.elevenlabs import voice as elevenlabs_voice_module

    class _Completed:
        stdout = "7.125\n"

    monkeypatch.setattr(
        elevenlabs_voice_module.subprocess, "run", lambda *args, **kwargs: _Completed()
    )
    with pytest.raises(ElevenLabsProviderError, match="HTTP 401"):
        ElevenLabsVoiceoverProvider(
            client=_FailingAlignmentElevenLabsVoiceClient(),
            voice_id="voice-123",
            model="eleven_v3",
        ).synthesize(
            ScriptPlan(
                title="The Dry Brook",
                segments=(
                    ScriptSegment(
                        segment_id="seg-001", scene_id="scene-001", text="Dry brook narration."
                    ),
                ),
            ),
            tmp_path / "voiceover.mp3",
        )


class _FakeElevenLabsAudioClient:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    def generate(
        self, *, kind: str, prompt: str, duration_sec: float | None, output_path: Path
    ) -> None:
        self.calls.append({"kind": kind, "prompt": prompt, "duration_sec": duration_sec})
        output_path.write_bytes(b"fake-audio")


def test_v2_audio_provider_routes_music_and_sfx_without_changing_asset_stage(
    tmp_path: Path,
) -> None:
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
                AssetRequest(
                    request_id="music-001", kind="music", prompt="Subtle score", duration_sec=12.0
                ),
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
    from obify.generation.providers.elevenlabs.audio import _request_for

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
            assets=(
                AssetRef(
                    asset_id="visual-001", kind="image", path="cache/assets/image/visual-001.png"
                ),
            ),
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
            assets=(
                AssetRef(
                    asset_id="visual-001", kind="image", path="cache/assets/image/visual-001.png"
                ),
            ),
        )
    )

    reviewed = VisualQualityStage(reviewer=_RetryVisualReviewer(), enabled=False, enforce=True).run(
        context, state
    )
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
        return VisualQualityDecision(
            asset_id=asset.asset_id, status="approved", reason="Matches brief."
        )


def test_v2_visual_quality_cache_reuses_existing_review_when_reviewer_changes(
    tmp_path: Path,
) -> None:
    context = PipelineContext(project_root=tmp_path / "episode-001", episode_id="episode-001")
    state = PipelineState(
        assets=AssetPlan(
            requests=(AssetRequest(request_id="visual-001", kind="image", prompt="A dry brook"),),
            assets=(
                AssetRef(
                    asset_id="visual-001", kind="image", path="cache/assets/image/visual-001.png"
                ),
            ),
        )
    )

    PipelineOrchestrator([VisualQualityStage(reviewer=_RetryVisualReviewer())]).run(context, state)
    reviewed = PipelineOrchestrator([VisualQualityStage(reviewer=_ApproveVisualReviewer())]).run(
        context, state
    )

    assert reviewed.visual_quality is not None
    assert reviewed.visual_quality.decisions[0].status == "retry"
    assert reviewed.visual_quality.metadata["reviewer"] == "test_visual_reviewer"
    assert reviewed.artifacts["visual_quality_stage_cache"]["status"] == "reused"
    assert reviewed.artifacts["visual_quality_stage_cache"]["fingerprint_match"] is False


class _RepairThenApproveReviewer:
    name = "repair_then_approve"

    def review(self, request, asset) -> VisualQualityDecision:
        if "--repair-" in asset.asset_id:
            return VisualQualityDecision(
                asset_id=asset.asset_id, status="approved", reason="Repair matches brief."
            )
        return VisualQualityDecision(
            asset_id=asset.asset_id,
            status="retry",
            reason="Too much flowing water.",
            repair_prompt="Nearly dry streambed, only shallow puddles, no flowing water.",
            hard_constraint_misses=("dry_brook",),
        )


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
    reviewer = AgentVisualQualityReviewer(
        AgentRegistry(agents={}).with_agent(_FakeQualityReviewerAgent())
    )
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

    reviewer = AgentVisualQualityReviewer(
        AgentRegistry(agents={}).with_agent(_InvalidQualityReviewerAgent())
    )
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


def test_timing_stage_applies_duplicate_scene_ids_by_script_segment() -> None:
    scenes = (
        ScenePlan(
            scene_id="scene-001", title="First", narration="First", script_segment_ids=("seg-001",)
        ),
        ScenePlan(
            scene_id="scene-001",
            title="Second",
            narration="Second",
            script_segment_ids=("seg-002",),
        ),
    )
    timing = TimingPlan(
        duration_sec=20.0,
        cues=(
            TimingCue("cue-001", "scene-001", 0.0, 8.0, script_segment_id="seg-001"),
            TimingCue("cue-002", "scene-001", 8.0, 20.0, script_segment_id="seg-002"),
        ),
    )
    script = ScriptPlan(
        "Duplicate scenes",
        segments=(
            ScriptSegment("seg-001", "scene-001", "First"),
            ScriptSegment("seg-002", "scene-001", "Second"),
        ),
    )
    state = PipelineState(script=script, scenes=scenes, timing=timing)

    result = TimingStage().run(PipelineContext(project_root=Path("."), episode_id="ep-001"), state)

    assert [scene.metadata["start_sec"] for scene in result.scenes] == [0.0, 8.0]
    assert [scene.metadata["end_sec"] for scene in result.scenes] == [8.0, 20.0]


def test_render_stage_keeps_duplicate_scene_id_segments_separate(tmp_path: Path) -> None:
    context = PipelineContext(project_root=tmp_path, episode_id="ep-001")
    scenes = (
        ScenePlan(
            scene_id="scene-001",
            title="First",
            narration="First",
            script_segment_ids=("seg-001",),
            metadata={"start_sec": 8.0, "end_sec": 20.0},
        ),
        ScenePlan(
            scene_id="scene-001",
            title="Second",
            narration="Second",
            script_segment_ids=("seg-002",),
            metadata={"start_sec": 8.0, "end_sec": 20.0},
        ),
    )
    clips = ClipPlan(
        clips=(
            Clip(
                "scene-001-clip-01-01",
                "scene-001",
                0.0,
                4.0,
                metadata={"script_segment_id": "seg-001"},
            ),
            Clip(
                "scene-001-clip-01-02",
                "scene-001",
                4.0,
                8.0,
                metadata={"script_segment_id": "seg-001"},
            ),
            Clip(
                "scene-001-clip-02-01",
                "scene-001",
                8.0,
                14.0,
                metadata={"script_segment_id": "seg-002"},
            ),
            Clip(
                "scene-001-clip-02-02",
                "scene-001",
                14.0,
                20.0,
                metadata={"script_segment_id": "seg-002"},
            ),
        )
    )
    assets = AssetPlan(
        assets=tuple(
            AssetRef(
                asset_id=f"asset-{clip.clip_id}",
                kind="image",
                path=f"cache/assets/{clip.clip_id}.png",
                scene_id=clip.scene_id,
                metadata={"clip_id": clip.clip_id},
            )
            for clip in clips.clips
        )
    )
    stale_render = RenderPlan(
        jobs=(
            RenderJob(
                "render-scene-001",
                "ffmpeg",
                "scene-001",
                "cache/renders/scene-001.ffmpeg.mp4",
                20.0,
                status="failed",
                metadata={"timed_clips": ({"clip_id": "stale", "start_sec": 0.0, "end_sec": 0.0},)},
            ),
        ),
        metadata={"available_renderers": ("ffmpeg",), "unavailable_renderer_policy": "block"},
    )
    state = PipelineState(
        scenes=scenes,
        timing=TimingPlan(
            duration_sec=20.0,
            cues=(
                TimingCue("cue-001", "scene-001", 0.0, 8.0, script_segment_id="seg-001"),
                TimingCue("cue-002", "scene-001", 8.0, 20.0, script_segment_id="seg-002"),
            ),
        ),
        clips=clips,
        assets=assets,
        render=stale_render,
    )

    result = RenderStage().run(context, state)
    jobs = result.render.jobs

    assert [job.job_id for job in jobs] == ["render-scene-001-seg-001", "render-scene-001-seg-002"]
    assert [job.output_path for job in jobs] == [
        "cache/renders/scene-001-seg-001.ffmpeg.mp4",
        "cache/renders/scene-001-seg-002.ffmpeg.mp4",
    ]
    assert [job.duration_sec for job in jobs] == [8.0, 12.0]
    assert [job.metadata["timeline_start_sec"] for job in jobs] == [0.0, 8.0]
    assert [job.metadata["timeline_end_sec"] for job in jobs] == [8.0, 20.0]
    assert [[clip["clip_id"] for clip in job.metadata["timed_clips"]] for job in jobs] == [
        ["scene-001-clip-01-01", "scene-001-clip-01-02"],
        ["scene-001-clip-02-01", "scene-001-clip-02-02"],
    ]
    assert all(
        clip["end_sec"] > clip["start_sec"] for job in jobs for clip in job.metadata["timed_clips"]
    )


def test_render_stage_rebases_clips_when_alignment_clock_drifts_from_scene_timeline(
    tmp_path: Path,
) -> None:
    context = PipelineContext(project_root=tmp_path, episode_id="ep-001")
    scene = ScenePlan(
        scene_id="scene-012",
        title="Drifted scene",
        narration="Narration",
        script_segment_ids=("seg-012",),
        metadata={"start_sec": 229.0, "end_sec": 245.0},
    )
    clips = ClipPlan(
        clips=(
            Clip(
                "scene-012-clip-01",
                "scene-012",
                218.0,
                222.0,
                metadata={"script_segment_id": "seg-012"},
            ),
            Clip(
                "scene-012-clip-02",
                "scene-012",
                222.0,
                228.0,
                metadata={"script_segment_id": "seg-012"},
            ),
            Clip(
                "scene-012-clip-03",
                "scene-012",
                228.0,
                232.0,
                metadata={"script_segment_id": "seg-012"},
            ),
        )
    )
    assets = AssetPlan(
        assets=tuple(
            AssetRef(
                asset_id=f"asset-{clip.clip_id}",
                kind="image",
                path=f"cache/assets/{clip.clip_id}.png",
                scene_id=clip.scene_id,
                metadata={"clip_id": clip.clip_id},
            )
            for clip in clips.clips
        )
    )
    state = PipelineState(
        scenes=(scene,),
        timing=TimingPlan(
            duration_sec=245.0,
            cues=(
                TimingCue(
                    "cue-012",
                    "scene-012",
                    229.0,
                    245.0,
                    script_segment_id="seg-012",
                ),
            ),
        ),
        clips=clips,
        assets=assets,
    )

    result = RenderStage().run(context, state)

    assert result.render is not None
    timed_clips = result.render.jobs[0].metadata["timed_clips"]
    assert [(clip["start_sec"], clip["end_sec"]) for clip in timed_clips] == [
        (0.0, 4.0),
        (4.0, 10.0),
        (10.0, 16.0),
    ]
