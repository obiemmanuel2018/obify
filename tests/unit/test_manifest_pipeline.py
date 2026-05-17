from pathlib import Path

import json
import pytest
import yaml
from pydantic import ValidationError

from obify.core.manifest.audit import ManifestAuditIssue, ManifestAuditReport
from obify.core.manifest.agent import ManifestAgentError, TokenUsage
from obify.core.manifest import builder as manifest_builder
from obify.core.manifest.builder import (
    ManifestBuilderError,
    canonicalize_episode_analysis_voiceovers,
    generate_manifest,
    repair_music_plan_from_cache,
    repair_shot_plan_from_cache,
    recompile_manifest_from_cache,
    validate_shot_plan_asset_coverage,
)
from obify.core.manifest.compiler import ManifestCompileError, compile_manifest
from obify.core.manifest.context import (
    AssetRecord,
    ManifestContext,
    ManifestPromptPaths,
    build_manifest_context,
)
from obify.core.manifest.builder import build_readiness_report
from obify.core.manifest.prompts import (
    build_episode_analysis_system_prompt,
    build_music_plan_user_message,
    build_music_plan_system_prompt,
    build_shot_plan_system_prompt,
)
from obify.core.manifest.repair import classify_audit_issues, classify_compile_error
from obify.core.manifest.schemas import (
    EpisodeAnalysis,
    MusicPlan,
    PlannedShot,
    SceneAnalysis,
    SceneShotPlan,
    ShotPlan,
)
from obify.core.settings import (
    AgentApiKeyEnvSettings,
    AgentSettings,
    ManifestModelSettings,
    ManifestSettings,
    Settings,
    agent_api_key_from_env,
)


def test_manifest_context_collects_prompts_assets_and_whisper(tmp_path: Path, monkeypatch):
    video = tmp_path
    (video / "assets" / "voiceover").mkdir(parents=True)
    (video / "assets" / "stills").mkdir(parents=True)
    (video / "assets" / "music").mkdir(parents=True)
    (video / "cache" / "whisper").mkdir(parents=True)
    (video / "assets" / "voiceover" / "prompt.md").write_text("Voice prompt", encoding="utf-8")
    (video / "assets" / "music" / "prompt.md").write_text("Music prompt", encoding="utf-8")
    (video / "assets" / "stills" / "prompt.md").write_text(
        "### Shot 1 - Damascus dawn",
        encoding="utf-8",
    )
    (video / "assets" / "voiceover" / "scene-01.mp3").write_bytes(b"x")
    (video / "assets" / "stills" / "shot-01.png").write_bytes(b"x")
    (video / "assets" / "music" / "cue.mp3").write_bytes(b"x")
    (video / "cache" / "whisper" / "scene-01.mp3.transcription.json").write_text(
        '{"words":[{"start":0.0,"end":0.5,"text":"Hello."}]}',
        encoding="utf-8",
    )

    monkeypatch.setattr("obify.core.manifest.context.probe_duration_sec", lambda path: 1.25)

    context = build_manifest_context(video)

    assert context.voiceover_prompt == "Voice prompt"
    assert context.music_prompt == "Music prompt"
    assert any(asset.path == "assets/stills/shot-01.png" for asset in context.assets)
    assert "Damascus dawn" in context.asset_inventory_text()
    assert "## assets/voiceover/scene-01.mp3" in context.whisper_summary_text()
    assert "0.00-0.50: Hello." in context.whisper_summary_text()
    assert context.voiceovers[0].duration_sec == 1.25


def test_manifest_context_uses_prompt_path_overrides(tmp_path: Path, monkeypatch):
    video = tmp_path
    (video / "assets" / "voiceover").mkdir(parents=True)
    (video / "assets" / "stills").mkdir(parents=True)
    (video / "assets" / "motion").mkdir(parents=True)
    (video / "assets" / "music").mkdir(parents=True)
    (video / "cache" / "whisper").mkdir(parents=True)
    (video / "assets" / "voiceover" / "prompt.md").write_text("Voice prompt", encoding="utf-8")
    (video / "assets" / "music" / "prompt.md").write_text("Default music", encoding="utf-8")
    (video / "assets" / "stills" / "prompt.md").write_text("### Shot 1 - Default still", encoding="utf-8")
    (video / "assets" / "motion" / "prompt.md").write_text("### Shot 1 - Default motion", encoding="utf-8")
    (video / "assets" / "stills" / "shot-01.png").write_bytes(b"x")
    (video / "assets" / "motion" / "shot-01.mp4").write_bytes(b"x")
    custom_music = video / "custom-music.md"
    custom_stills = video / "custom-stills.md"
    custom_motion = video / "custom-motion.md"
    custom_music.write_text("Custom music prompt", encoding="utf-8")
    custom_stills.write_text("### Shot 1 - Custom still", encoding="utf-8")
    custom_motion.write_text("### Shot 1 - Custom motion", encoding="utf-8")

    monkeypatch.setattr("obify.core.manifest.context.probe_duration_sec", lambda path: 1.25)

    context = build_manifest_context(
        video,
        prompt_paths=ManifestPromptPaths(
            music=custom_music,
            stills=custom_stills,
            motion=custom_motion,
        ),
    )

    inventory = context.asset_inventory_text()
    assert context.music_prompt == "Custom music prompt"
    assert "Custom still" in inventory
    assert "Custom motion" in inventory
    assert "Default still" not in inventory
    assert "Default motion" not in inventory


def test_manifest_context_describes_shared_channel_assets_from_prompts(tmp_path: Path, monkeypatch):
    channel = tmp_path / "channels" / "the-footnoted"
    video = channel / "videos" / "episode-02"
    (video / "assets" / "voiceover").mkdir(parents=True)
    (video / "assets" / "music").mkdir(parents=True)
    (video / "assets" / "stills").mkdir(parents=True)
    (channel / "assets" / "brand").mkdir(parents=True)
    (channel / "assets" / "voiceover").mkdir(parents=True)
    (channel / "assets" / "stills").mkdir(parents=True)
    (channel / "assets" / "music").mkdir(parents=True)
    (video / "cache" / "whisper").mkdir(parents=True)
    (video / "assets" / "music" / "02-cold-play.mp3").write_bytes(b"x")
    (channel / "assets" / "brand" / "logo.png").write_bytes(b"x")
    (channel / "assets" / "voiceover" / "02-ident.mp3").write_bytes(b"x")
    (channel / "assets" / "stills" / "ident-card.png").write_bytes(b"x")
    (channel / "assets" / "music" / "cue-1-cold-open.mp3").write_bytes(b"x")
    (video / "cache" / "whisper" / "02-ident.mp3.transcription.json").write_text(
        '{"words":[{"start":0.0,"end":0.5,"text":"Previously."}]}',
        encoding="utf-8",
    )
    (video / "assets" / "music" / "prompt.md").write_text(
        "02-cold-play.mp3 - cold open underscore",
        encoding="utf-8",
    )
    (channel / "assets" / "stills" / "prompt.md").write_text(
        "ident-card.png - channel ident card for recurring title beats",
        encoding="utf-8",
    )
    (channel / "assets" / "music" / "prompt.md").write_text(
        "cue-1-cold-open.mp3 - recurring channel cold open cue",
        encoding="utf-8",
    )

    monkeypatch.setattr("obify.core.manifest.context.probe_duration_sec", lambda path: 1.25)

    context = build_manifest_context(video)
    inventory = context.asset_inventory_text()

    assert "assets/music/02-cold-play.mp3 - cold open underscore" in inventory
    assert "../../assets/stills/ident-card.png - channel ident card" in inventory
    assert "../../assets/music/cue-1-cold-open.mp3 - recurring channel cold open cue" in inventory
    assert "../../assets/voiceover/02-ident.mp3" in inventory
    assert "## ../../assets/voiceover/02-ident.mp3" in context.whisper_summary_text()
    assert "0.00-0.50: Previously." in context.whisper_summary_text()
    assert "../../assets/brand/logo.png" not in inventory


def test_manifest_context_only_collects_supported_asset_extensions(tmp_path: Path, monkeypatch):
    video = tmp_path
    (video / "assets" / "voiceover").mkdir(parents=True)
    (video / "assets" / "stills").mkdir(parents=True)
    (video / "assets" / "motion").mkdir(parents=True)
    (video / "assets" / "music").mkdir(parents=True)
    (video / "assets" / "voiceover" / "scene-01.mp3").write_bytes(b"x")
    (video / "assets" / "voiceover" / "scene-02.wav").write_bytes(b"x")
    (video / "assets" / "stills" / "shot-01.png").write_bytes(b"x")
    (video / "assets" / "stills" / "shot-02.jpg").write_bytes(b"x")
    (video / "assets" / "stills" / "shot-03.jpeg").write_bytes(b"x")
    (video / "assets" / "stills" / "shot-04.webp").write_bytes(b"x")
    (video / "assets" / "motion" / "shot-05.mp4").write_bytes(b"x")
    (video / "assets" / "motion" / "shot-06.mov").write_bytes(b"x")
    (video / "assets" / "music" / "cue.mp3").write_bytes(b"x")
    (video / "assets" / "music" / "notes.txt").write_text("ignore", encoding="utf-8")
    (video / "assets" / "music" / "prompt.md").write_text("cue.mp3 - music cue", encoding="utf-8")

    monkeypatch.setattr("obify.core.manifest.context.probe_duration_sec", lambda path: 1.25)

    context = build_manifest_context(video)
    paths = {asset.path for asset in context.assets}

    assert "assets/voiceover/scene-01.mp3" in paths
    assert "assets/stills/shot-01.png" in paths
    assert "assets/stills/shot-02.jpg" in paths
    assert "assets/stills/shot-03.jpeg" in paths
    assert "assets/motion/shot-05.mp4" in paths
    assert "assets/music/cue.mp3" in paths
    assert "assets/voiceover/scene-02.wav" not in paths
    assert "assets/stills/shot-04.webp" not in paths
    assert "assets/motion/shot-06.mov" not in paths
    assert "assets/music/notes.txt" not in paths
    assert "assets/music/prompt.md" not in paths


def test_planned_shot_rejects_invalid_window():
    with pytest.raises(ValidationError):
        PlannedShot(
            asset_path="assets/stills/shot-01.png",
            start_sec=2.0,
            end_sec=1.0,
        )


def test_planned_shot_normalises_close_ken_burns_typo():
    shot = PlannedShot(
        asset_path="assets/stills/shot-01.png",
        start_sec=0.0,
        end_sec=1.0,
        ken_burns_hint="darmatic_pan_left",
    )

    assert shot.ken_burns_hint == "dramatic_pan_left"


def test_planned_shot_normalises_cross_field_fit_values():
    shot = PlannedShot(
        asset_path="assets/stills/shot-01.png",
        start_sec=0.0,
        end_sec=1.0,
        still_fit="loop",
        motion_fit="cover",
    )

    assert shot.still_fit == "cover"
    assert shot.motion_fit == "loop"


def test_compile_manifest_normalises_visual_durations_to_scene_total(tmp_path: Path):
    (tmp_path / "assets" / "voiceover").mkdir(parents=True)
    (tmp_path / "assets" / "stills").mkdir(parents=True)
    (tmp_path / "assets" / "music").mkdir(parents=True)
    (tmp_path / "assets" / "voiceover" / "scene-01.mp3").write_bytes(b"x")
    (tmp_path / "assets" / "stills" / "shot-01.png").write_bytes(b"x")
    (tmp_path / "assets" / "stills" / "shot-02.png").write_bytes(b"x")
    (tmp_path / "assets" / "music" / "cue.mp3").write_bytes(b"x")
    context = ManifestContext(
        video_dir=tmp_path,
        channel_briefing=None,
        voiceover_prompt=None,
        music_prompt=None,
        assets=[],
        voiceovers=[],
        channel_defaults={},
    )
    analysis = EpisodeAnalysis(
        title="Test",
        slug="test",
        scenes=[
            SceneAnalysis(
                id="scene-01",
                voiceover="assets/voiceover/scene-01.mp3",
                duration_sec=5.43,
            ),
        ],
    )
    shot_plan = ShotPlan(scenes=[
        SceneShotPlan(
            scene_id="scene-01",
            shots=[
                PlannedShot(
                    asset_path="assets/stills/shot-01.png",
                    start_sec=0.0,
                    end_sec=2.0,
                ),
                PlannedShot(
                    asset_path="assets/stills/shot-02.png",
                    start_sec=2.0,
                    end_sec=5.0,
                ),
            ],
        ),
    ])
    music_plan = MusicPlan(cues=[])

    manifest = compile_manifest(context, analysis, shot_plan, music_plan)

    durations = [visual.duration_sec for visual in manifest.scenes[0].visuals]
    assert round(sum(duration or 0.0 for duration in durations), 2) == 5.43
    assert manifest.scenes[0].visuals[0].type == "still"
    assert manifest.output.resolution == "1920x1080"


def test_compile_manifest_canonicalizes_bare_voiceover_filename(tmp_path: Path):
    video = _make_pipeline_video(tmp_path)
    analysis = EpisodeAnalysis(
        title="Test",
        slug="test",
        scenes=[
            SceneAnalysis(
                id="scene-01",
                voiceover="scene-01.mp3",
                duration_sec=5.43,
            ),
        ],
    )

    manifest = compile_manifest(
        _empty_context(video),
        analysis,
        _shot_plan(),
        MusicPlan(),
    )

    assert manifest.scenes[0].voiceover == "assets/voiceover/scene-01.mp3"


def test_builder_canonicalizes_episode_analysis_voiceover_before_cache(tmp_path: Path):
    video = _make_pipeline_video(tmp_path)
    context = build_manifest_context(video)
    analysis = EpisodeAnalysis(
        title="Test",
        slug="test",
        scenes=[
            SceneAnalysis(
                id="scene-01",
                voiceover="scene-01.mp3",
                duration_sec=5.43,
            ),
        ],
    )

    canonical = canonicalize_episode_analysis_voiceovers(context, analysis)

    assert canonical.scenes[0].voiceover == "assets/voiceover/scene-01.mp3"


def test_compile_manifest_canonicalizes_bare_visual_asset_from_inventory(tmp_path: Path):
    video = _make_pipeline_video(tmp_path)
    context = _empty_context(video)
    context.assets.append(AssetRecord("stills", "assets/stills/shot-01.png"))

    manifest = compile_manifest(
        context,
        _episode_analysis(),
        ShotPlan(scenes=[
            SceneShotPlan(
                scene_id="scene-01",
                shots=[
                    PlannedShot(
                        asset_path="shot-01.png",
                        start_sec=0.0,
                        end_sec=5.43,
                    ),
                ],
            ),
        ]),
        MusicPlan(),
    )

    assert manifest.scenes[0].visuals[0].path == "assets/stills/shot-01.png"


def test_compile_manifest_canonicalizes_bare_music_asset_from_inventory(tmp_path: Path):
    video = _make_pipeline_video(tmp_path)
    (video / "assets" / "music" / "cue.mp3").write_bytes(b"x")
    context = _empty_context(video)
    context.assets.append(AssetRecord("music", "assets/music/cue.mp3"))

    manifest = compile_manifest(
        context,
        _episode_analysis(),
        _shot_plan(),
        MusicPlan.model_validate({
            "cues": [{"path": "cue.mp3", "duration_sec": 1.0}],
        }),
    )

    assert manifest.audio.music[0].path == "assets/music/cue.mp3"


def test_music_plan_prompt_includes_shared_channel_music(tmp_path: Path):
    video = _make_pipeline_video(tmp_path)
    context = _empty_context(video)
    context.assets.extend([
        AssetRecord("music", "assets/music/local-cue.mp3", "local cue"),
        AssetRecord("shared_music", "../../assets/music/shared-cue.mp3", "shared cue"),
        AssetRecord("stills", "assets/stills/shot-01.png", "visual only"),
    ])

    message = build_music_plan_user_message(context, _episode_analysis())

    assert "assets/music/local-cue.mp3 - local cue" in message
    assert "../../assets/music/shared-cue.mp3 - shared cue" in message
    assert "assets/stills/shot-01.png" not in message


def test_compile_manifest_ends_last_music_cue_before_final_shot(tmp_path: Path):
    video = _make_pipeline_video(tmp_path)
    (video / "assets" / "music" / "final-cue.mp3").write_bytes(b"x")
    context = _empty_context(video)
    context.assets.append(AssetRecord("music", "assets/music/final-cue.mp3"))

    manifest = compile_manifest(
        context,
        _episode_analysis(),
        _shot_plan(),
        MusicPlan.model_validate({
            "cues": [{
                "path": "assets/music/final-cue.mp3",
                "start_sec": 1.0,
                "duration_sec": 4.0,
                "loop": True,
            }],
        }),
    )

    cue = manifest.audio.music[0]
    assert cue.start_sec == 1.0
    assert cue.duration_sec == 1.0
    assert cue.loop is True


def test_compile_manifest_normalizes_latest_music_cue_only(tmp_path: Path):
    video = _make_pipeline_video(tmp_path)
    (video / "assets" / "music" / "early.mp3").write_bytes(b"x")
    (video / "assets" / "music" / "late.mp3").write_bytes(b"x")
    context = _empty_context(video)
    context.assets.extend([
        AssetRecord("music", "assets/music/early.mp3"),
        AssetRecord("music", "assets/music/late.mp3"),
    ])

    manifest = compile_manifest(
        context,
        _episode_analysis(),
        _shot_plan(),
        MusicPlan.model_validate({
            "cues": [
                {"path": "assets/music/late.mp3", "start_sec": 1.0, "duration_sec": 4.0},
                {"path": "assets/music/early.mp3", "start_sec": 0.0, "duration_sec": 0.5},
            ],
        }),
    )

    assert manifest.audio.music[0].path == "assets/music/late.mp3"
    assert manifest.audio.music[0].duration_sec == 1.0
    assert manifest.audio.music[0].loop is True
    assert manifest.audio.music[1].path == "assets/music/early.mp3"
    assert manifest.audio.music[1].duration_sec == 0.5
    assert manifest.audio.music[1].loop is False


def test_dump_manifest_yaml_compacts_music_fields(tmp_path: Path):
    video = _make_pipeline_video(tmp_path)
    (video / "assets" / "music" / "cue.mp3").write_bytes(b"x")
    context = _empty_context(video)
    context.assets.append(AssetRecord("music", "assets/music/cue.mp3"))

    manifest = compile_manifest(
        context,
        _episode_analysis(),
        _shot_plan(),
        MusicPlan.model_validate({
            "cues": [{
                "path": "assets/music/cue.mp3",
                "volume_db": -12.0,
                "start_sec": 1.0,
                "duration_sec": 4.0,
            }],
        }),
    )

    text = manifest_builder._dump_manifest_yaml(manifest)
    cue = yaml.safe_load(text)["audio"]["music"][0]

    assert list(cue) == ["path", "volume_db", "start_sec", "duration_sec", "loop"]
    assert cue == {
        "path": "assets/music/cue.mp3",
        "volume_db": -12.0,
        "start_sec": 1.0,
        "duration_sec": 1.0,
        "loop": True,
    }
    assert "fade_in_sec" not in text
    assert "fade_out_sec" not in text
    assert "align" not in text
    assert "extend_to" not in text
    assert "end_offset_sec" not in text


def test_validate_shot_plan_asset_coverage_reports_omitted_episode_visual_assets(tmp_path: Path):
    video = _make_pipeline_video(tmp_path)
    context = _empty_context(video)
    context.assets.extend([
        AssetRecord("stills", "assets/stills/shot-01.png"),
        AssetRecord("stills", "assets/stills/shot-02.png"),
        AssetRecord("shared_stills", "../../assets/stills/ident-card.png"),
    ])

    report = validate_shot_plan_asset_coverage(
        context,
        ShotPlan(scenes=[
            SceneShotPlan(
                scene_id="scene-01",
                shots=[
                    PlannedShot(
                        asset_path="assets/stills/shot-01.png",
                        start_sec=0.0,
                        end_sec=5.43,
                    ),
                ],
            ),
        ]),
        settings=Settings(manifest=ManifestSettings(asset_coverage="require_all")),
    )

    assert report.required_count == 2
    assert report.used_count == 1
    assert report.omitted_assets == ["assets/stills/shot-02.png"]


def test_validate_shot_plan_asset_coverage_reports_in_flexible_mode(tmp_path: Path):
    video = _make_pipeline_video(tmp_path)
    context = _empty_context(video)
    context.assets.extend([
        AssetRecord("stills", "assets/stills/shot-01.png"),
        AssetRecord("stills", "assets/stills/shot-02.png"),
    ])

    report = validate_shot_plan_asset_coverage(
        context,
        ShotPlan(scenes=[
            SceneShotPlan(
                scene_id="scene-01",
                shots=[
                    PlannedShot(
                        asset_path="assets/stills/shot-01.png",
                        start_sec=0.0,
                        end_sec=5.43,
                    ),
                ],
            ),
        ]),
        settings=Settings(manifest=ManifestSettings(asset_coverage="flexible")),
    )

    assert report.required_count == 2
    assert report.used_count == 1
    assert report.omitted_assets == ["assets/stills/shot-02.png"]


def test_compile_manifest_sorts_shots_by_start_time(tmp_path: Path):
    video = _make_pipeline_video(tmp_path)
    manifest = compile_manifest(
        _empty_context(video),
        _episode_analysis(),
        ShotPlan(scenes=[
            SceneShotPlan(
                scene_id="scene-01",
                shots=[
                    PlannedShot(
                        asset_path="assets/stills/shot-02.png",
                        start_sec=2.0,
                        end_sec=5.0,
                    ),
                    PlannedShot(
                        asset_path="assets/stills/shot-01.png",
                        start_sec=0.0,
                        end_sec=2.0,
                    ),
                ],
            ),
        ]),
        MusicPlan(),
    )

    assert manifest.scenes[0].visuals[0].path == "assets/stills/shot-01.png"
    assert manifest.scenes[0].visuals[1].path == "assets/stills/shot-02.png"


def test_compile_manifest_clamps_small_window_overshoot(tmp_path: Path):
    video = _make_pipeline_video(tmp_path)
    manifest = compile_manifest(
        _empty_context(video),
        _episode_analysis(),
        ShotPlan(scenes=[
            SceneShotPlan(
                scene_id="scene-01",
                shots=[
                    PlannedShot(
                        asset_path="assets/stills/shot-01.png",
                        start_sec=0.0,
                        end_sec=2.0,
                    ),
                    PlannedShot(
                        asset_path="assets/stills/shot-02.png",
                        start_sec=2.0,
                        end_sec=6.0,
                    ),
                ],
            ),
        ]),
        MusicPlan(),
    )

    total = sum(visual.duration_sec or 0.0 for visual in manifest.scenes[0].visuals)
    assert round(total, 2) == 5.43


def test_compile_manifest_absorbs_trailing_gap_into_last_visual(tmp_path: Path):
    video = _make_pipeline_video(tmp_path)
    manifest = compile_manifest(
        _empty_context(video),
        _episode_analysis(),
        ShotPlan(scenes=[
            SceneShotPlan(
                scene_id="scene-01",
                shots=[
                    PlannedShot(
                        asset_path="assets/stills/shot-01.png",
                        start_sec=0.0,
                        end_sec=1.96,
                    ),
                ],
            ),
        ]),
        MusicPlan(),
    )

    assert manifest.scenes[0].visuals[0].duration_sec == 5.43


def test_compile_manifest_absorbs_internal_gap_into_previous_visual(tmp_path: Path):
    video = _make_pipeline_video(tmp_path)

    manifest = compile_manifest(
        _empty_context(video),
        _episode_analysis(),
        ShotPlan(scenes=[
            SceneShotPlan(
                scene_id="scene-01",
                shots=[
                    PlannedShot(
                        asset_path="assets/stills/shot-01.png",
                        start_sec=0.0,
                        end_sec=1.0,
                    ),
                    PlannedShot(
                        asset_path="assets/stills/shot-02.png",
                        start_sec=4.0,
                        end_sec=5.43,
                    ),
                ],
            ),
        ]),
        MusicPlan(),
    )

    durations = [visual.duration_sec for visual in manifest.scenes[0].visuals]
    assert durations == [4.0, 1.43]


def test_compile_manifest_trims_overlap_at_next_shot_start(tmp_path: Path):
    video = _make_pipeline_video(tmp_path)

    manifest = compile_manifest(
        _empty_context(video),
        _episode_analysis(),
        ShotPlan(scenes=[
            SceneShotPlan(
                scene_id="scene-01",
                shots=[
                    PlannedShot(
                        asset_path="assets/stills/shot-01.png",
                        start_sec=0.0,
                        end_sec=4.0,
                    ),
                    PlannedShot(
                        asset_path="assets/stills/shot-02.png",
                        start_sec=2.5,
                        end_sec=5.43,
                    ),
                ],
            ),
        ]),
        MusicPlan(),
    )

    durations = [visual.duration_sec for visual in manifest.scenes[0].visuals]
    assert durations == [2.5, 2.93]


def test_compile_manifest_rejects_duplicate_shot_start_times(tmp_path: Path):
    video = _make_pipeline_video(tmp_path)

    with pytest.raises(ManifestCompileError, match="ambiguous shot ordering"):
        compile_manifest(
            _empty_context(video),
            _episode_analysis(),
            ShotPlan(scenes=[
                SceneShotPlan(
                    scene_id="scene-01",
                    shots=[
                        PlannedShot(
                            asset_path="assets/stills/shot-01.png",
                            start_sec=0.0,
                            end_sec=2.0,
                        ),
                        PlannedShot(
                            asset_path="assets/stills/shot-02.png",
                            start_sec=0.0,
                            end_sec=5.43,
                        ),
                    ],
                ),
            ]),
            MusicPlan(),
        )


def test_compile_manifest_enforces_minimum_visual_duration(tmp_path: Path):
    video = _make_pipeline_video(tmp_path)
    manifest = compile_manifest(
        _empty_context(video),
        _episode_analysis(),
        ShotPlan(scenes=[
            SceneShotPlan(
                scene_id="scene-01",
                shots=[
                    PlannedShot(
                        asset_path="assets/stills/shot-01.png",
                        start_sec=0.0,
                        end_sec=0.2,
                    ),
                    PlannedShot(
                        asset_path="assets/stills/shot-02.png",
                        start_sec=0.2,
                        end_sec=5.43,
                    ),
                ],
            ),
        ]),
        MusicPlan(),
    )

    assert manifest.scenes[0].visuals[0].duration_sec >= 1.0
    total = sum(visual.duration_sec or 0.0 for visual in manifest.scenes[0].visuals)
    assert round(total, 2) == 5.43


def test_compile_manifest_absorbs_rounding_delta_into_longest_visual(tmp_path: Path):
    video = _make_pipeline_video(tmp_path)
    (video / "assets" / "stills" / "shot-03.png").write_bytes(b"x")
    analysis = EpisodeAnalysis(
        title="Test",
        slug="test",
        scenes=[
            SceneAnalysis(
                id="scene-01",
                voiceover="assets/voiceover/scene-01.mp3",
                duration_sec=10.0,
            ),
        ],
    )
    manifest = compile_manifest(
        _empty_context(video),
        analysis,
        ShotPlan(scenes=[
            SceneShotPlan(
                scene_id="scene-01",
                shots=[
                    PlannedShot(
                        asset_path="assets/stills/shot-01.png",
                        start_sec=0.0,
                        end_sec=3.333,
                    ),
                    PlannedShot(
                        asset_path="assets/stills/shot-02.png",
                        start_sec=3.333,
                        end_sec=9.001,
                    ),
                    PlannedShot(
                        asset_path="assets/stills/shot-03.png",
                        start_sec=9.001,
                        end_sec=10.0,
                    ),
                ],
            ),
        ]),
        MusicPlan(),
    )

    durations = [visual.duration_sec for visual in manifest.scenes[0].visuals]
    assert durations == [3.33, 5.67, 1.0]
    assert round(sum(duration or 0.0 for duration in durations), 2) == 10.0


def test_compile_manifest_rejects_missing_visual_asset(tmp_path: Path):
    context = ManifestContext(
        video_dir=tmp_path,
        channel_briefing=None,
        voiceover_prompt=None,
        music_prompt=None,
        assets=[],
        voiceovers=[],
        channel_defaults={},
    )
    analysis = EpisodeAnalysis(
        title="Test",
        slug="test",
        scenes=[
            SceneAnalysis(
                id="scene-01",
                voiceover="assets/voiceover/scene-01.mp3",
                duration_sec=1.0,
            ),
        ],
    )
    shot_plan = ShotPlan(scenes=[
        SceneShotPlan(
            scene_id="scene-01",
            shots=[
                PlannedShot(
                    asset_path="assets/stills/missing.png",
                    start_sec=0.0,
                    end_sec=1.0,
                ),
            ],
        ),
    ])

    with pytest.raises(ManifestCompileError):
        compile_manifest(context, analysis, shot_plan, MusicPlan())


def test_readiness_report_summarizes_context(tmp_path: Path):
    context = ManifestContext(
        video_dir=tmp_path,
        channel_briefing="briefing",
        voiceover_prompt="voice",
        music_prompt=None,
        assets=[],
        voiceovers=[],
        channel_defaults={},
    )

    report = build_readiness_report(context)

    assert report.voiceover_files == 0
    assert report.channel_briefing_found is True
    assert report.music_prompt_found is False
    assert not report.ready
    assert "no voiceover mp3 files found" in report.issues


def test_stage_prompts_include_contract_rules():
    episode_prompt = build_episode_analysis_system_prompt()
    shot_prompt = build_shot_plan_system_prompt()
    music_prompt = build_music_plan_system_prompt()

    assert "Preserve every voiceover file" in episode_prompt
    assert "duration_sec" in episode_prompt
    assert "Copy the full voiceover path exactly" in episode_prompt
    assert "Do not paraphrase sentence text" in episode_prompt
    assert "Every scene from EpisodeAnalysis" in shot_prompt
    assert "Never choose voiceover or music paths" in shot_prompt
    assert "Copy `asset_path` exactly" in shot_prompt
    assert "assets/stills/<filename>.png" in shot_prompt
    assert "../../assets/stills/<filename>.png" in shot_prompt
    assert "Prefer using strong episode-local visual assets" in shot_prompt
    assert "Target `fit_score >= 0.80`" in shot_prompt
    assert "Allowed ken_burns_hint values" in shot_prompt
    assert "Music is optional" in music_prompt
    assert "Typical volume_db" in music_prompt
    assert "Copy `path` exactly" in music_prompt
    assert "explicit `start_sec` and `duration_sec`" in music_prompt


def test_shot_plan_prompt_accepts_configured_min_fit_score():
    shot_prompt = build_shot_plan_system_prompt(min_fit_score=0.72)

    assert "Target `fit_score >= 0.72`" in shot_prompt


def test_generate_manifest_orchestrates_staged_plans(tmp_path: Path, monkeypatch):
    video = _make_pipeline_video(tmp_path)
    calls: list[str] = []
    statuses: list[str] = []

    monkeypatch.setattr(manifest_builder, "_ensure_transcripts", lambda video_dir, status_cb=None: None)

    def fake_episode(context, settings, status_cb=None, usage_cb=None):
        calls.append("episode")
        if usage_cb is not None:
            usage_cb(TokenUsage(input_tokens=10, output_tokens=5, total_tokens=15))
        return _episode_analysis()

    def fake_shots(context, analysis, settings, status_cb=None, usage_cb=None):
        calls.append("shots")
        if usage_cb is not None:
            usage_cb(TokenUsage(input_tokens=20, output_tokens=7, total_tokens=27))
        return _shot_plan()

    def fake_music(context, analysis, settings, status_cb=None, usage_cb=None):
        calls.append("music")
        if usage_cb is not None:
            usage_cb(TokenUsage(input_tokens=3, output_tokens=2, total_tokens=5))
        return MusicPlan(cues=[])

    monkeypatch.setattr(
        manifest_builder,
        "generate_episode_analysis",
        fake_episode,
    )
    monkeypatch.setattr(
        manifest_builder,
        "generate_shot_plan",
        fake_shots,
    )
    monkeypatch.setattr(
        manifest_builder,
        "generate_music_plan",
        fake_music,
    )
    monkeypatch.setattr(
        manifest_builder,
        "audit_manifest",
        lambda output_path: ManifestAuditReport(
            video_dir=Path(output_path).parent,
            manifest_path=Path(output_path),
            total_duration_sec=5.43,
        ),
    )

    result = generate_manifest(
        video,
        Settings(agent=AgentSettings(model="test-model")),
        status_cb=statuses.append,
    )

    assert calls == ["episode", "shots", "music"]
    assert result.output_path == video / "manifest.yaml"
    assert result.output_path.exists()
    artifact_dir = video / "cache" / "manifest"
    assert (artifact_dir / "episode-analysis.json").exists()
    assert (artifact_dir / "shot-plan.json").exists()
    assert (artifact_dir / "music-plan.json").exists()
    metadata = json.loads((artifact_dir / "metadata.json").read_text(encoding="utf-8"))
    assert metadata["models"] == {
        "episode_analysis": "test-model",
        "shot_plan": "test-model",
        "music_plan": "test-model",
    }
    assert metadata["usage"] == {
        "episode_analysis": {
            "input_tokens": 10,
            "output_tokens": 5,
            "total_tokens": 15,
        },
        "shot_plan": {
            "input_tokens": 20,
            "output_tokens": 7,
            "total_tokens": 27,
        },
        "music_plan": {
            "input_tokens": 3,
            "output_tokens": 2,
            "total_tokens": 5,
        },
    }
    assert json.loads((artifact_dir / "episode-analysis.json").read_text())["title"] == "Test"
    text = result.output_path.read_text(encoding="utf-8")
    assert "# - episode_analysis: test-model" in text
    assert "# - shot_plan: test-model" in text
    assert "# - music_plan: test-model" in text
    assert "# usage_total:" not in text
    assert "#     input_tokens: 10" not in text
    assert "#     output_tokens: 5" not in text
    assert "# total_tokens: 47" in text
    data = yaml.safe_load(text)
    assert data["title"] == "Test"
    assert data["scenes"][0]["visuals"][0]["path"] == "assets/stills/shot-01.png"
    total = sum(visual["duration_sec"] for visual in data["scenes"][0]["visuals"])
    assert round(total, 2) == 5.43
    assert "planning episode" in statuses
    assert "compiling manifest" in statuses


def test_generate_manifest_uses_manifest_stage_model_overrides(tmp_path: Path, monkeypatch):
    video = _make_pipeline_video(tmp_path)
    stage_models: dict[str, str] = {}

    monkeypatch.setattr(manifest_builder, "_ensure_transcripts", lambda video_dir, status_cb=None: None)

    def fake_episode(context, settings, status_cb=None):
        stage_models["episode_analysis"] = settings.agent.model
        return _episode_analysis()

    def fake_shots(context, analysis, settings, status_cb=None):
        stage_models["shot_plan"] = settings.agent.model
        return _shot_plan()

    def fake_music(context, analysis, settings, status_cb=None):
        stage_models["music_plan"] = settings.agent.model
        return MusicPlan(cues=[])

    monkeypatch.setattr(
        manifest_builder,
        "generate_episode_analysis",
        fake_episode,
    )
    monkeypatch.setattr(
        manifest_builder,
        "generate_shot_plan",
        fake_shots,
    )
    monkeypatch.setattr(
        manifest_builder,
        "generate_music_plan",
        fake_music,
    )
    monkeypatch.setattr(
        manifest_builder,
        "audit_manifest",
        lambda output_path: ManifestAuditReport(
            video_dir=Path(output_path).parent,
            manifest_path=Path(output_path),
            total_duration_sec=5.43,
        ),
    )

    generate_manifest(
        video,
        Settings(
            agent=AgentSettings(model="default-model"),
            manifest=ManifestSettings(
                models=ManifestModelSettings(
                    shot_plan="shot-model",
                    music_plan="music-model",
                ),
            ),
        ),
    )

    assert stage_models == {
        "episode_analysis": "default-model",
        "shot_plan": "shot-model",
        "music_plan": "music-model",
    }
    metadata = json.loads((video / "cache" / "manifest" / "metadata.json").read_text())
    assert metadata["models"] == stage_models


def test_generate_manifest_stage_models_use_configured_provider_env_names(
    tmp_path: Path,
    monkeypatch,
):
    video = _make_pipeline_video(tmp_path)
    stage_keys: dict[str, str | None] = {}

    monkeypatch.setenv("OBIFY_OPENAI_KEY", "openai-stage-key")
    monkeypatch.setenv("OBIFY_ANTHROPIC_KEY", "anthropic-stage-key")
    monkeypatch.setattr(manifest_builder, "_ensure_transcripts", lambda video_dir, status_cb=None: None)

    def fake_episode(context, settings, status_cb=None):
        stage_keys["episode_analysis"] = agent_api_key_from_env(
            settings.agent.model,
            settings.agent.api_key_env,
        )
        return _episode_analysis()

    def fake_shots(context, analysis, settings, status_cb=None):
        stage_keys["shot_plan"] = agent_api_key_from_env(
            settings.agent.model,
            settings.agent.api_key_env,
        )
        return _shot_plan()

    def fake_music(context, analysis, settings, status_cb=None):
        stage_keys["music_plan"] = agent_api_key_from_env(
            settings.agent.model,
            settings.agent.api_key_env,
        )
        return MusicPlan(cues=[])

    monkeypatch.setattr(manifest_builder, "generate_episode_analysis", fake_episode)
    monkeypatch.setattr(manifest_builder, "generate_shot_plan", fake_shots)
    monkeypatch.setattr(manifest_builder, "generate_music_plan", fake_music)
    monkeypatch.setattr(
        manifest_builder,
        "audit_manifest",
        lambda output_path: ManifestAuditReport(
            video_dir=Path(output_path).parent,
            manifest_path=Path(output_path),
            total_duration_sec=5.43,
        ),
    )

    generate_manifest(
        video,
        Settings(
            agent=AgentSettings(
                model="openai:gpt-5.4",
                api_key_env=AgentApiKeyEnvSettings(
                    openai="OBIFY_OPENAI_KEY",
                    anthropic="OBIFY_ANTHROPIC_KEY",
                ),
            ),
            manifest=ManifestSettings(
                models=ManifestModelSettings(
                    shot_plan="anthropic:claude-sonnet-4-6",
                    music_plan="openai:gpt-5.4-mini",
                ),
            ),
        ),
    )

    assert stage_keys == {
        "episode_analysis": "openai-stage-key",
        "shot_plan": "anthropic-stage-key",
        "music_plan": "openai-stage-key",
    }


def test_generate_manifest_writes_omitted_asset_coverage_header(tmp_path: Path, monkeypatch):
    video = _make_pipeline_video(tmp_path)

    monkeypatch.setattr(manifest_builder, "_ensure_transcripts", lambda video_dir, status_cb=None: None)
    monkeypatch.setattr(
        manifest_builder,
        "generate_episode_analysis",
        lambda context, settings, status_cb=None: _episode_analysis(),
    )
    monkeypatch.setattr(
        manifest_builder,
        "generate_shot_plan",
        lambda context, analysis, settings, status_cb=None: ShotPlan(scenes=[
            SceneShotPlan(
                scene_id="scene-01",
                shots=[
                    PlannedShot(
                        asset_path="assets/stills/shot-01.png",
                        start_sec=0.0,
                        end_sec=5.43,
                    ),
                ],
            ),
        ]),
    )
    monkeypatch.setattr(
        manifest_builder,
        "generate_music_plan",
        lambda context, analysis, settings, status_cb=None: MusicPlan(cues=[]),
    )
    monkeypatch.setattr(
        manifest_builder,
        "audit_manifest",
        lambda output_path: ManifestAuditReport(
            video_dir=Path(output_path).parent,
            manifest_path=Path(output_path),
            total_duration_sec=5.43,
        ),
    )

    result = generate_manifest(
        video,
        Settings(agent=AgentSettings(model="test-model")),
    )

    text = result.output_path.read_text(encoding="utf-8")
    assert "# obify-generated: true" in text
    assert "# generator: obify manifest staged-builder" in text
    assert "# visual_asset_coverage: 1/2" in text
    assert "# - assets/stills/shot-02.png" in text
    assert "omitted visual assets: assets/stills/shot-02.png" in result.notes


def test_generate_manifest_keeps_file_and_raises_on_audit_error(tmp_path: Path, monkeypatch):
    video = _make_pipeline_video(tmp_path)

    monkeypatch.setattr(manifest_builder, "_ensure_transcripts", lambda video_dir, status_cb=None: None)
    monkeypatch.setattr(
        manifest_builder,
        "generate_episode_analysis",
        lambda context, settings, status_cb=None: _episode_analysis(),
    )
    monkeypatch.setattr(
        manifest_builder,
        "generate_shot_plan",
        lambda context, analysis, settings, status_cb=None: _shot_plan(),
    )
    monkeypatch.setattr(
        manifest_builder,
        "generate_music_plan",
        lambda context, analysis, settings, status_cb=None: MusicPlan(cues=[]),
    )
    monkeypatch.setattr(
        manifest_builder,
        "audit_manifest",
        lambda output_path: ManifestAuditReport(
            video_dir=Path(output_path).parent,
            manifest_path=Path(output_path),
            total_duration_sec=5.43,
            issues=[ManifestAuditIssue("error", "scene scene-01 visual durations total 4.00s")],
        ),
    )

    with pytest.raises(ManifestBuilderError, match="recommended repair: compiler"):
        generate_manifest(video, Settings(agent=AgentSettings(model="test-model")))

    assert (video / "manifest.yaml").exists()
    assert (video / "cache" / "manifest" / "episode-analysis.json").exists()
    assert (video / "cache" / "manifest" / "shot-plan.json").exists()
    assert (video / "cache" / "manifest" / "music-plan.json").exists()


def test_generate_manifest_classifies_episode_stage_failure(tmp_path: Path, monkeypatch):
    video = _make_pipeline_video(tmp_path)
    monkeypatch.setattr(manifest_builder, "_ensure_transcripts", lambda video_dir, status_cb=None: None)
    monkeypatch.setattr(
        manifest_builder,
        "generate_episode_analysis",
        lambda context, settings, status_cb=None: (_ for _ in ()).throw(
            ManifestAgentError("agent unavailable")
        ),
    )

    with pytest.raises(ManifestBuilderError, match="episode_analysis_failed"):
        generate_manifest(video, Settings(agent=AgentSettings(model="test-model")))


def test_generate_manifest_classifies_shot_stage_failure(tmp_path: Path, monkeypatch):
    video = _make_pipeline_video(tmp_path)
    monkeypatch.setattr(manifest_builder, "_ensure_transcripts", lambda video_dir, status_cb=None: None)
    monkeypatch.setattr(
        manifest_builder,
        "generate_episode_analysis",
        lambda context, settings, status_cb=None: _episode_analysis(),
    )
    monkeypatch.setattr(
        manifest_builder,
        "generate_shot_plan",
        lambda context, analysis, settings, status_cb=None: (_ for _ in ()).throw(
            ManifestAgentError("bad shot plan")
        ),
    )

    with pytest.raises(ManifestBuilderError, match="shot_plan_failed"):
        generate_manifest(video, Settings(agent=AgentSettings(model="test-model")))

    assert (video / "cache" / "manifest" / "episode-analysis.json").exists()
    assert not (video / "cache" / "manifest" / "shot-plan.json").exists()


def test_generate_manifest_classifies_music_stage_failure(tmp_path: Path, monkeypatch):
    video = _make_pipeline_video(tmp_path)
    monkeypatch.setattr(manifest_builder, "_ensure_transcripts", lambda video_dir, status_cb=None: None)
    monkeypatch.setattr(
        manifest_builder,
        "generate_episode_analysis",
        lambda context, settings, status_cb=None: _episode_analysis(),
    )
    monkeypatch.setattr(
        manifest_builder,
        "generate_shot_plan",
        lambda context, analysis, settings, status_cb=None: _shot_plan(),
    )
    monkeypatch.setattr(
        manifest_builder,
        "generate_music_plan",
        lambda context, analysis, settings, status_cb=None: (_ for _ in ()).throw(
            ManifestAgentError("bad music plan")
        ),
    )

    with pytest.raises(ManifestBuilderError, match="music_plan_failed"):
        generate_manifest(video, Settings(agent=AgentSettings(model="test-model")))

    assert (video / "cache" / "manifest" / "episode-analysis.json").exists()
    assert (video / "cache" / "manifest" / "shot-plan.json").exists()
    assert not (video / "cache" / "manifest" / "music-plan.json").exists()


def test_generate_manifest_classifies_compile_failure(tmp_path: Path, monkeypatch):
    video = _make_pipeline_video(tmp_path)
    monkeypatch.setattr(manifest_builder, "_ensure_transcripts", lambda video_dir, status_cb=None: None)
    monkeypatch.setattr(
        manifest_builder,
        "generate_episode_analysis",
        lambda context, settings, status_cb=None: _episode_analysis(),
    )
    monkeypatch.setattr(
        manifest_builder,
        "generate_shot_plan",
        lambda context, analysis, settings, status_cb=None: _shot_plan(),
    )
    monkeypatch.setattr(
        manifest_builder,
        "generate_music_plan",
        lambda context, analysis, settings, status_cb=None: MusicPlan(cues=[]),
    )
    monkeypatch.setattr(
        manifest_builder,
        "compile_manifest",
        lambda context, analysis, shot_plan, music_plan: (_ for _ in ()).throw(
            ManifestCompileError("scene scene-01 has a severe shot gap")
        ),
    )

    with pytest.raises(ManifestBuilderError, match="recommended repair: shot_plan"):
        generate_manifest(video, Settings(agent=AgentSettings(model="test-model")))


def test_repair_classifier_maps_compile_errors():
    assert classify_compile_error("visual asset 'missing.png'").stage == "shot_plan"
    assert classify_compile_error("music asset 'missing.mp3'").stage == "music_plan"
    assert classify_compile_error("voiceover asset 'missing.mp3'").stage == "manual"
    assert classify_compile_error("model validation failed").stage == "compiler"


def test_repair_classifier_maps_audit_issues():
    assert classify_audit_issues([
        ManifestAuditIssue("error", "scene s1 visual durations total 4.00s")
    ]).stage == "compiler"
    assert classify_audit_issues([
        ManifestAuditIssue("error", "scene s1 visual missing.png not found")
    ]).stage == "shot_plan"
    assert classify_audit_issues([
        ManifestAuditIssue("error", "music cue bed.mp3 not found")
    ]).stage == "music_plan"
    assert classify_audit_issues([
        ManifestAuditIssue("error", "voiceover duration unavailable")
    ]).stage == "manual"


def test_generate_manifest_requires_agent_key_before_stage_calls(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    video = _make_pipeline_video(tmp_path)
    called = False

    def fake_stage(*args, **kwargs):
        nonlocal called
        called = True
        return _episode_analysis()

    monkeypatch.setattr(manifest_builder, "generate_episode_analysis", fake_stage)

    with pytest.raises(ManifestBuilderError, match="api_key_env"):
        generate_manifest(video, Settings())

    assert called is False


def test_recompile_manifest_from_cache_uses_persisted_artifacts(tmp_path: Path, monkeypatch):
    video = _make_pipeline_video(tmp_path)
    artifact_dir = video / "cache" / "manifest"
    artifact_dir.mkdir(parents=True)
    (artifact_dir / "episode-analysis.json").write_text(
        _episode_analysis().model_dump_json(),
        encoding="utf-8",
    )
    (artifact_dir / "shot-plan.json").write_text(
        _shot_plan().model_dump_json(),
        encoding="utf-8",
    )
    (artifact_dir / "music-plan.json").write_text(
        MusicPlan(cues=[]).model_dump_json(),
        encoding="utf-8",
    )
    (artifact_dir / "metadata.json").write_text(
        json.dumps({
            "models": {
                "episode_analysis": "openai:gpt-4o-mini",
                "shot_plan": "anthropic:claude-sonnet-4-6",
                "music_plan": "openai:gpt-4o-mini",
            },
            "usage": {
                "episode_analysis": {"input_tokens": 1, "output_tokens": 2, "total_tokens": 3},
                "shot_plan": {"input_tokens": 4, "output_tokens": 5, "total_tokens": 9},
            },
        }),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        manifest_builder,
        "audit_manifest",
        lambda output_path: ManifestAuditReport(
            video_dir=Path(output_path).parent,
            manifest_path=Path(output_path),
            total_duration_sec=5.43,
        ),
    )

    result = recompile_manifest_from_cache(video)

    assert result.output_path == video / "manifest.yaml"
    text = result.output_path.read_text(encoding="utf-8")
    assert "# models:" in text
    assert "# - episode_analysis: openai:gpt-4o-mini" in text
    assert "# - shot_plan: anthropic:claude-sonnet-4-6" in text
    assert "# - music_plan: openai:gpt-4o-mini" in text
    assert "# usage_total:" not in text
    assert "# total_tokens: 12" in text
    data = yaml.safe_load(text)
    assert data["scenes"][0]["visuals"][0]["path"] == "assets/stills/shot-01.png"


def test_recompile_manifest_from_cache_reports_missing_artifact(tmp_path: Path):
    video = _make_pipeline_video(tmp_path)

    with pytest.raises(ManifestBuilderError, match="cache_missing"):
        recompile_manifest_from_cache(video)


def test_repair_shot_plan_from_cache_reruns_only_shot_stage(tmp_path: Path, monkeypatch):
    video = _make_pipeline_video(tmp_path)
    _write_cached_plan_artifacts(video)
    calls: list[str] = []
    monkeypatch.setattr(
        manifest_builder,
        "generate_shot_plan",
        lambda context, analysis, settings, status_cb=None: calls.append("shots") or _shot_plan(),
    )
    monkeypatch.setattr(
        manifest_builder,
        "generate_music_plan",
        lambda context, analysis, settings, status_cb=None: calls.append("music") or MusicPlan(cues=[]),
    )
    monkeypatch.setattr(
        manifest_builder,
        "audit_manifest",
        lambda output_path: ManifestAuditReport(
            video_dir=Path(output_path).parent,
            manifest_path=Path(output_path),
            total_duration_sec=5.43,
        ),
    )

    result = repair_shot_plan_from_cache(
        video,
        Settings(agent=AgentSettings(model="test-model")),
    )

    assert result.output_path == video / "manifest.yaml"
    assert calls == ["shots"]
    assert (video / "cache" / "manifest" / "shot-plan.json").exists()


def test_repair_music_plan_from_cache_reruns_only_music_stage(tmp_path: Path, monkeypatch):
    video = _make_pipeline_video(tmp_path)
    _write_cached_plan_artifacts(video)
    calls: list[str] = []
    monkeypatch.setattr(
        manifest_builder,
        "generate_shot_plan",
        lambda context, analysis, settings, status_cb=None: calls.append("shots") or _shot_plan(),
    )
    monkeypatch.setattr(
        manifest_builder,
        "generate_music_plan",
        lambda context, analysis, settings, status_cb=None: calls.append("music") or MusicPlan(cues=[]),
    )
    monkeypatch.setattr(
        manifest_builder,
        "audit_manifest",
        lambda output_path: ManifestAuditReport(
            video_dir=Path(output_path).parent,
            manifest_path=Path(output_path),
            total_duration_sec=5.43,
        ),
    )

    result = repair_music_plan_from_cache(
        video,
        Settings(agent=AgentSettings(model="test-model")),
    )

    assert result.output_path == video / "manifest.yaml"
    assert calls == ["music"]
    assert (video / "cache" / "manifest" / "music-plan.json").exists()


def _make_pipeline_video(base: Path) -> Path:
    (base / "assets" / "voiceover").mkdir(parents=True)
    (base / "assets" / "stills").mkdir(parents=True)
    (base / "assets" / "music").mkdir(parents=True)
    (base / "assets" / "voiceover" / "prompt.md").write_text("Voice prompt", encoding="utf-8")
    (base / "assets" / "voiceover" / "scene-01.mp3").write_bytes(b"x")
    (base / "assets" / "stills" / "shot-01.png").write_bytes(b"x")
    (base / "assets" / "stills" / "shot-02.png").write_bytes(b"x")
    return base


def _write_cached_plan_artifacts(video: Path) -> None:
    artifact_dir = video / "cache" / "manifest"
    artifact_dir.mkdir(parents=True)
    (artifact_dir / "episode-analysis.json").write_text(
        _episode_analysis().model_dump_json(),
        encoding="utf-8",
    )
    (artifact_dir / "shot-plan.json").write_text(
        _shot_plan().model_dump_json(),
        encoding="utf-8",
    )
    (artifact_dir / "music-plan.json").write_text(
        MusicPlan(cues=[]).model_dump_json(),
        encoding="utf-8",
    )


def _empty_context(video: Path) -> ManifestContext:
    return ManifestContext(
        video_dir=video,
        channel_briefing=None,
        voiceover_prompt=None,
        music_prompt=None,
        assets=[],
        voiceovers=[],
        channel_defaults={},
    )


def _episode_analysis() -> EpisodeAnalysis:
    return EpisodeAnalysis(
        title="Test",
        slug="test",
        scenes=[
            SceneAnalysis(
                id="scene-01",
                voiceover="assets/voiceover/scene-01.mp3",
                duration_sec=5.43,
            ),
        ],
    )


def _shot_plan() -> ShotPlan:
    return ShotPlan(scenes=[
        SceneShotPlan(
            scene_id="scene-01",
            shots=[
                PlannedShot(
                    asset_path="assets/stills/shot-01.png",
                    start_sec=0.0,
                    end_sec=2.0,
                ),
                PlannedShot(
                    asset_path="assets/stills/shot-02.png",
                    start_sec=2.0,
                    end_sec=5.0,
                ),
            ],
        ),
    ])
