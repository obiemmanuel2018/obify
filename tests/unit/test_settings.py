from pathlib import Path
import os

import pytest

from obify.core.settings import (
    AfterEffectsSettings,
    AudioMixFloorSettings,
    AudioMixLoudnessFloorSettings,
    DevelopmentAudioCueStrategySettings,
    DevelopmentAudioStrategySettings,
    DevelopmentBudgetSettings,
    DevelopmentBudgetsSettings,
    DevelopmentMediaStrategySettings,
    DevelopmentMusicStrategySettings,
    DevelopmentSettings,
    DevelopmentStillStrategySettings,
    DevelopmentVisualStrategySettings,
    DepthFlowProviderSettings,
    ElevenLabsProviderSettings,
    FalProviderSettings,
    FFmpegSettings,
    GenerationRetrySettings,
    ResearchDiscoverySettings,
    ResearchSelectedTopicSettings,
    PlanningSettings,
    ResearchSettings,
    RendererSettings,
    Settings,
    SettingsError,
    default_settings_path,
    load_settings,
    planning_settings_with_development_overrides,
)


def test_missing_file_returns_defaults(tmp_path: Path):
    s = load_settings(tmp_path / "nope.yaml")
    assert s == Settings()
    assert s.renderer.default == "ffmpeg"
    assert s.ffmpeg.exe is None
    assert s.after_effects == AfterEffectsSettings()
    assert s.content_root == Path.home() / "obify" / "content"
    assert s.planning.planner == "script"
    assert s.planning.fallback == "fail"


def test_full_yaml_parsed(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    p.write_text(
        "content_root: C:/content\n"
        "renderer:\n"
        "  default: fake\n"
        "ffmpeg:\n"
        "  exe: 'C:\\bin\\ffmpeg.exe'\n",
        encoding="utf-8",
    )
    s = load_settings(p)
    assert s.content_root == Path("C:/content")
    assert s.renderer == RendererSettings(default="fake")
    assert s.ffmpeg == FFmpegSettings(exe=r"C:\bin\ffmpeg.exe")


def test_ffmpeg_temp_dir_parsed(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    render_tmp = tmp_path / "render-tmp"
    p.write_text(
        "ffmpeg:\n"
        f"  temp_dir: {render_tmp.as_posix()}\n",
        encoding="utf-8",
    )

    s = load_settings(p)

    assert s.ffmpeg == FFmpegSettings(temp_dir=render_tmp)


def test_after_effects_settings_parsed(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    templates_dir = tmp_path / "ae-templates"
    p.write_text(
        "after_effects:\n"
        "  app_exe: C:/Adobe/AfterFX.exe\n"
        "  aerender_exe: C:/Adobe/aerender.exe\n"
        "  template: cinematic-doc\n"
        "  render_mode: hybrid\n"
        "  allow_title_fallback: false\n"
        "  optional_overlay_passes: true\n"
        "  require_smoke_render: true\n"
        f"  templates_dir: {templates_dir.as_posix()}\n",
        encoding="utf-8",
    )

    s = load_settings(p)

    assert s.after_effects == AfterEffectsSettings(
        app_exe="C:/Adobe/AfterFX.exe",
        aerender_exe="C:/Adobe/aerender.exe",
        templates_dir=templates_dir,
        template="cinematic-doc",
        render_mode="hybrid",
        allow_title_fallback=False,
        optional_overlay_passes=True,
        require_smoke_render=True,
    )


def test_after_effects_settings_reject_unknown_key(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    p.write_text("after_effects:\n  unknown: cinematic\n", encoding="utf-8")

    with pytest.raises(SettingsError, match="after_effects"):
        load_settings(p)


def test_research_settings_parsed(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    p.write_text(
        "research:\n"
        "  provider: gpt_researcher\n"
        "  depth: deep\n"
        "  report_type: custom_report\n"
        "  report_format: markdown\n"
        "  tone: analytical\n"
        "  retriever: tavily\n"
        "  fast_llm: openai:gpt-4o-mini\n"
        "  smart_llm: openai:gpt-4o\n"
        "  strategic_llm: Anthropic/claude-sonnet-4-5\n"
        "  embedding: openai:text-embedding-3-small\n"
        "  openai_api_key_env: OBIFY_OPENAI_KEY\n"
        "  anthropic_api_key_env: OBIFY_ANTHROPIC_KEY\n"
        "  tavily_api_key_env: OBIFY_TAVILY_KEY\n"
        "  max_subtopics: 3\n"
        "  timeout_sec: 90\n"
        "  time_window: weekly\n"
        "  source_urls:\n"
        "    - https://example.com/source\n"
        "  document_urls: https://example.com/doc.pdf\n"
        "  query_domains:\n"
        "    - commerce.gov\n"
        "    - ustr.gov\n"
        "  complement_source_urls: false\n"
        "  max_iterations: 2\n"
        "  max_search_results_per_query: 4\n"
        "  curate_sources: true\n"
        "  scraper: tavily_extract\n"
        "  language: english\n"
        "  fast_token_limit: 1000\n"
        "  smart_token_limit: 3000\n"
        "  strategic_token_limit: 2000\n"
        "  browse_chunk_max_length: 4096\n"
        "  summary_token_limit: 500\n"
        "  similarity_threshold: 0.5\n"
        "  user_agent: Obify Research Bot\n"
        "  discovery:\n"
        "    depth: standard\n"
        "    max_topics: 7\n"
        "  selected_topic:\n"
        "    depth: deep\n",
        encoding="utf-8",
    )

    s = load_settings(p)

    assert s.research == ResearchSettings(
        provider="gpt_researcher",
        depth="deep",
        report_type="custom_report",
        report_format="markdown",
        tone="analytical",
        retriever="tavily",
        fast_llm="openai:gpt-4o-mini",
        smart_llm="openai:gpt-4o",
        strategic_llm="Anthropic/claude-sonnet-4-5",
        embedding="openai:text-embedding-3-small",
        openai_api_key_env="OBIFY_OPENAI_KEY",
        anthropic_api_key_env="OBIFY_ANTHROPIC_KEY",
        tavily_api_key_env="OBIFY_TAVILY_KEY",
        max_subtopics=3,
        timeout_sec=90.0,
        time_window="weekly",
        source_urls=("https://example.com/source",),
        document_urls=("https://example.com/doc.pdf",),
        query_domains=("commerce.gov", "ustr.gov"),
        complement_source_urls=False,
        max_iterations=2,
        max_search_results_per_query=4,
        curate_sources=True,
        scraper="tavily_extract",
        language="english",
        fast_token_limit=1000,
        smart_token_limit=3000,
        strategic_token_limit=2000,
        browse_chunk_max_length=4096,
        summary_token_limit=500,
        similarity_threshold=0.5,
        user_agent="Obify Research Bot",
        discovery=ResearchDiscoverySettings(depth="standard", max_topics=7),
        selected_topic=ResearchSelectedTopicSettings(depth="deep"),
    )


def test_research_settings_reject_invalid_time_window(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    p.write_text("research:\n  time_window: rolling_week\n", encoding="utf-8")

    with pytest.raises(SettingsError, match="research.time_window"):
        load_settings(p)


def test_research_settings_reject_unknown_provider(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    p.write_text("research:\n  provider: unknown\n", encoding="utf-8")

    with pytest.raises(SettingsError, match="research.provider"):
        load_settings(p)


def test_research_settings_reject_non_openai_embedding(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    p.write_text(
        "research:\n"
        "  embedding: Anthropic/claude-sonnet-4-5\n",
        encoding="utf-8",
    )

    with pytest.raises(SettingsError, match="research.embedding must use an OpenAI"):
        load_settings(p)


def test_research_settings_reject_unknown_llm_provider(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    p.write_text(
        "research:\n"
        "  smart_llm: mistral:large\n",
        encoding="utf-8",
    )

    with pytest.raises(SettingsError, match="research.smart_llm has unsupported provider"):
        load_settings(p)


def test_generation_provider_settings_parsed(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    p.write_text(
        "generation:\n"
        "  providers:\n"
        "    elevenlabs:\n"
        "      api_key_env: OBIFY_ELEVENLABS_API_KEY\n"
        "      base_url: https://example.test\n"
        "      voice_id: voice-123\n"
        "      model_id: eleven_turbo_v2_5\n",
        encoding="utf-8",
    )

    s = load_settings(p)

    assert s.generation.providers.elevenlabs == ElevenLabsProviderSettings(
        api_key_env="OBIFY_ELEVENLABS_API_KEY",
        base_url="https://example.test",
        voice_id="voice-123",
        model_id="eleven_turbo_v2_5",
    )


def test_fal_generation_provider_settings_parsed(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    p.write_text(
        "generation:\n"
        "  providers:\n"
        "    fal:\n"
        "      api_key_env: OBIFY_FAL_KEY\n"
        "      image_model: fal-ai/flux/dev\n"
        "      image_reference_model: openai/gpt-image-2/edit\n"
        "      image_size: square_hd\n",
        encoding="utf-8",
    )

    s = load_settings(p)

    assert s.generation.providers.fal == FalProviderSettings(
        api_key_env="OBIFY_FAL_KEY",
        image_model="fal-ai/flux/dev",
        image_reference_model="openai/gpt-image-2/edit",
        image_size="square_hd",
    )


def test_fal_reference_generation_provider_settings_parsed(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    p.write_text(
        "generation:\n"
        "  providers:\n"
        "    fal:\n"
        "      image_reference_model: openai/gpt-image-2/edit\n"
        "      image_reference_argument: reference_image_urls\n"
        "      image_reference_mode: single\n",
        encoding="utf-8",
    )

    s = load_settings(p)

    assert s.generation.providers.fal.image_reference_model == "openai/gpt-image-2/edit"
    assert s.generation.providers.fal.image_reference_argument == "reference_image_urls"
    assert s.generation.providers.fal.image_reference_mode == "single"


def test_fal_motion_generation_provider_settings_parsed(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    p.write_text(
        "generation:\n"
        "  providers:\n"
        "    fal:\n"
        "      motion_model: fal-ai/kling-video/v2.1/master/image-to-video\n"
        "      motion_aspect_ratio: '9:16'\n"
        "      motion_cfg_scale: 0.6\n",
        encoding="utf-8",
    )

    s = load_settings(p)

    assert (
        s.generation.providers.fal.motion_model
        == "fal-ai/kling-video/v2.1/master/image-to-video"
    )
    assert s.generation.providers.fal.motion_aspect_ratio == "9:16"
    assert s.generation.providers.fal.motion_cfg_scale == 0.6


def test_depthflow_generation_provider_settings_parsed(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    p.write_text(
        "generation:\n"
        "  providers:\n"
        "    depthflow:\n"
        "      exe: C:/tools/depthflow/depthflow.exe\n"
        "      default_model: story-parallax\n"
        "      depth_estimator: anything2\n"
        "      depth_model: base\n"
        "      depth_dtype: uint8\n",
        encoding="utf-8",
    )

    s = load_settings(p)

    assert s.generation.providers.depthflow == DepthFlowProviderSettings(
        exe="C:/tools/depthflow/depthflow.exe",
        default_model="story-parallax",
        depth_estimator="anything2",
        depth_model="base",
        depth_dtype="uint8",
    )


def test_depthflow_generation_provider_rejects_removed_fallback_setting(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    p.write_text(
        "generation:\n"
        "  providers:\n"
        "    depthflow:\n"
        "      fallback: fail\n",
        encoding="utf-8",
    )

    with pytest.raises(SettingsError, match="fallback"):
        load_settings(p)


def test_depthflow_generation_provider_command_template_parsed(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    p.write_text(
        "generation:\n"
        "  providers:\n"
        "    depthflow:\n"
        "      command_template:\n"
        "        - '{exe}'\n"
        "        - input\n"
        "        - -i\n"
        "        - '{input}'\n"
        "        - '{animation_args}'\n"
        "        - main\n"
        "        - -o\n"
        "        - '{output}'\n",
        encoding="utf-8",
    )

    s = load_settings(p)

    assert s.generation.providers.depthflow.command_template == (
        "{exe}",
        "input",
        "-i",
        "{input}",
        "{animation_args}",
        "main",
        "-o",
        "{output}",
    )


def test_generation_retry_settings_parsed(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    p.write_text(
        "generation:\n"
        "  retry:\n"
        "    max_attempts: 5\n"
        "    initial_delay_sec: 0.25\n"
        "    backoff_factor: 1.5\n",
        encoding="utf-8",
    )

    s = load_settings(p)

    assert s.generation.retry == GenerationRetrySettings(
        max_attempts=5,
        initial_delay_sec=0.25,
        backoff_factor=1.5,
    )


def test_generation_audio_mix_floors_parsed(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    p.write_text(
        "generation:\n"
        "  audio_mix_floors:\n"
        "    music:\n"
        "      base_gain_db: -15\n"
        "      ducked_gain_db: -21\n"
        "    ambience:\n"
        "      base_gain_db: -13\n"
        "      ducked_gain_db: -19\n"
        "    sfx_background:\n"
        "      base_gain_db: -19\n"
        "      ducked_gain_db: -25\n"
        "    sfx_foreground:\n"
        "      base_gain_db: -14\n"
        "      ducked_gain_db: -20\n",
        encoding="utf-8",
    )

    s = load_settings(p)

    assert s.generation.audio_mix_floors == AudioMixLoudnessFloorSettings(
        music=AudioMixFloorSettings(base_gain_db=-15.0, ducked_gain_db=-21.0),
        ambience=AudioMixFloorSettings(base_gain_db=-13.0, ducked_gain_db=-19.0),
        sfx_background=AudioMixFloorSettings(base_gain_db=-19.0, ducked_gain_db=-25.0),
        sfx_foreground=AudioMixFloorSettings(base_gain_db=-14.0, ducked_gain_db=-20.0),
    )


def test_planning_settings_parsed(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    p.write_text(
        "planning:\n"
        "  planner: intelligent\n"
        "  fallback: fail\n"
        "  model: anthropic:claude-test\n"
        "  temperature: 0.4\n"
        "  max_tokens: 3000\n"
        "  max_repair_attempts: 2\n",
        encoding="utf-8",
    )

    s = load_settings(p)

    assert s.planning == PlanningSettings(
        planner="intelligent",
        fallback="fail",
        model="anthropic:claude-test",
        temperature=0.4,
        max_tokens=3000,
        max_repair_attempts=2,
        development=DevelopmentSettings(),
    )


def test_openai_planning_settings_parsed(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    p.write_text(
        "planning:\n"
        "  model: openai:gpt-5.5\n",
        encoding="utf-8",
    )

    s = load_settings(p)

    assert s.planning.provider == "openai"
    assert s.planning.model == "openai:gpt-5.5"
    assert s.planning.model_for_stage("producer") == "gpt-5.5"
    assert s.planning.api_key_env == "OPENAI_API_KEY"


def test_planning_development_quality_controls_parsed(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    p.write_text(
        "planning:\n"
        "  development:\n"
        "    visual_strategy:\n"
        "      stills:\n"
        "        max_per_scene:\n"
        "      motion:\n"
        "        mode: selective\n"
        "        target_per_episode: 4\n"
        "      video:\n"
        "        mode: selective\n"
        "        target_per_episode: 3\n"
        "    audio_strategy:\n"
        "      music:\n"
        "        target_tracks: 2\n"
        "      sfx:\n"
        "        target_cues: 6\n",
        encoding="utf-8",
    )

    s = load_settings(p)

    assert s.planning.development.visual_strategy == DevelopmentVisualStrategySettings(
        stills=DevelopmentStillStrategySettings(
            max_per_scene=None,
        ),
        motion=DevelopmentMediaStrategySettings(
            mode="selective",
            target_per_episode=4,
        ),
        video=DevelopmentMediaStrategySettings(
            mode="selective",
            target_per_episode=3,
        ),
    )
    assert s.planning.development.audio_strategy == DevelopmentAudioStrategySettings(
        music=DevelopmentMusicStrategySettings(
            target_tracks=2,
        ),
        sfx=DevelopmentAudioCueStrategySettings(
            target_cues=6,
        ),
    )
    assert s.planning.development.budgets == DevelopmentBudgetsSettings(
        motion_scenes=DevelopmentBudgetSettings(
            mode="max",
            count=4,
            strategy="highest_impact",
        ),
        still_clips_per_scene=DevelopmentBudgetSettings(
            mode="max",
            count=-1,
            strategy="narration_led",
        ),
        music_tracks=DevelopmentBudgetSettings(
            mode="max",
            count=2,
            strategy="reusable_beds",
        ),
        sfx_cues=DevelopmentBudgetSettings(
            mode="max",
            count=6,
            strategy="story_beats_only",
        ),
    )


def test_planning_development_visual_strategy_accepts_yaml_off(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    p.write_text(
        "planning:\n"
        "  development:\n"
        "    visual_strategy:\n"
        "      motion:\n"
        "        mode: off\n",
        encoding="utf-8",
    )

    s = load_settings(p)

    assert s.planning.development.visual_strategy.motion.mode == "off"
    assert s.planning.development.visual_strategy.motion.target_per_episode == 0
    assert s.planning.development.budgets.motion_scenes.count == 0


def test_planning_development_audio_strategy_zero_and_null_semantics(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    p.write_text(
        "planning:\n"
        "  development:\n"
        "    audio_strategy:\n"
        "      music:\n"
        "        target_tracks: 0\n"
        "      sfx:\n"
        "        target_cues:\n",
        encoding="utf-8",
    )

    s = load_settings(p)

    assert s.planning.development.audio_strategy.music.target_tracks == 0
    assert s.planning.development.audio_strategy.sfx.target_cues is None
    assert s.planning.development.budgets.music_tracks.count == 0
    assert s.planning.development.budgets.sfx_cues.count == -1


def test_planning_development_overrides_merge_with_global_defaults():
    base = PlanningSettings(
        development=DevelopmentSettings(
            visual_strategy=DevelopmentVisualStrategySettings(
                stills=DevelopmentStillStrategySettings(max_per_scene=5),
                motion=DevelopmentMediaStrategySettings(
                    mode="selective",
                    target_per_episode=8,
                ),
                video=DevelopmentMediaStrategySettings(
                    mode="selective",
                    target_per_episode=2,
                ),
            ),
            audio_strategy=DevelopmentAudioStrategySettings(
                music=DevelopmentMusicStrategySettings(target_tracks=3),
                sfx=DevelopmentAudioCueStrategySettings(target_cues=9),
            ),
        )
    )

    updated = planning_settings_with_development_overrides(
        base,
        {
            "visual_strategy": {
                "motion": {
                    "mode": "off",
                },
                "video": {
                    "target_per_episode": 6,
                },
            },
            "audio_strategy": {
                "sfx": {
                    "target_cues": 4,
                },
            },
        },
        label="channel development",
    )

    assert updated.development.visual_strategy.stills.max_per_scene == 5
    assert updated.development.visual_strategy.motion.mode == "off"
    assert updated.development.visual_strategy.motion.target_per_episode == 0
    assert updated.development.visual_strategy.video.target_per_episode == 6
    assert updated.development.audio_strategy.music.target_tracks == 3
    assert updated.development.audio_strategy.sfx.target_cues == 4
    assert updated.development.budgets.motion_scenes.count == 0
    assert updated.development.budgets.sfx_cues.count == 4


@pytest.mark.parametrize(
    "yaml_body",
    [
        "    quality_profile: quality_first\n",
        "    visual_strategy:\n      stills:\n        pacing: narration_led\n",
        "    visual_strategy:\n      motion:\n        selection: highest_impact\n",
        "    visual_strategy:\n      video:\n        selection: source_or_high_impact\n",
        "    audio_strategy:\n      music:\n        selection: reusable_beds\n",
        "    audio_strategy:\n      sfx:\n        selection: story_beats_only\n",
    ],
)
def test_planning_development_rejects_removed_strategy_policy_keys(
    tmp_path: Path,
    yaml_body: str,
):
    p = tmp_path / "settings.yaml"
    p.write_text(
        "planning:\n"
        "  development:\n"
        f"{yaml_body}",
        encoding="utf-8",
    )

    with pytest.raises(SettingsError, match="unsupported key"):
        load_settings(p)


def test_planning_development_models_parsed(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    p.write_text(
        "planning:\n"
        "  model: anthropic:claude-sonnet-4-6\n"
        "  development:\n"
        "    models:\n"
        "      producer: anthropic:opus\n"
        "      visual_director: openai:gpt-5.5\n",
        encoding="utf-8",
    )

    s = load_settings(p)

    assert s.planning.development.models == {
        "producer": "anthropic:opus",
        "visual_director": "openai:gpt-5.5",
    }
    assert s.planning.model_for_stage("producer") == "opus"
    assert s.planning.model_for_stage("scene_writer") == "claude-sonnet-4-6"
    assert s.planning.provider_for_stage("visual_director") == "openai"


def test_planning_development_models_reject_unknown_stage(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    p.write_text(
        "planning:\n"
        "  development:\n"
        "    models:\n"
        "      unknown_stage: anthropic:opus\n",
        encoding="utf-8",
    )

    with pytest.raises(SettingsError, match="unsupported stage"):
        load_settings(p)


def test_planning_development_models_reject_empty_model(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    p.write_text(
        "planning:\n"
        "  development:\n"
        "    models:\n"
        "      producer: ''\n",
        encoding="utf-8",
    )

    with pytest.raises(SettingsError, match="provider:model"):
        load_settings(p)


def test_planning_development_rejects_removed_token_budgets(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    p.write_text(
        "planning:\n"
        "  development:\n"
        "    token_budgets:\n"
        "      producer: 1000\n",
        encoding="utf-8",
    )

    with pytest.raises(SettingsError, match="unsupported key"):
        load_settings(p)


def test_planning_development_rejects_removed_budgets(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    p.write_text(
        "planning:\n"
        "  development:\n"
        "    budgets:\n"
        "      motion_scenes:\n"
        "        count: 4\n",
        encoding="utf-8",
    )

    with pytest.raises(SettingsError, match="unsupported key"):
        load_settings(p)


def test_planning_development_rejects_removed_production_limits(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    p.write_text(
        "planning:\n"
        "  development:\n"
        "    production_limits:\n"
        "      motion_scenes: 4\n",
        encoding="utf-8",
    )

    with pytest.raises(SettingsError, match="unsupported key"):
        load_settings(p)


def test_planning_development_rejects_removed_media_limits(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    p.write_text(
        "planning:\n"
        "  development:\n"
        "    media_limits:\n"
        "      motion_scenes: 4\n",
        encoding="utf-8",
    )

    with pytest.raises(SettingsError, match="unsupported key"):
        load_settings(p)


def test_planning_settings_reject_invalid_planner(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    p.write_text(
        "planning:\n"
        "  planner: random\n",
        encoding="utf-8",
    )

    with pytest.raises(SettingsError, match="planning.planner"):
        load_settings(p)


def test_planning_settings_reject_removed_provider_key(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    p.write_text(
        "planning:\n"
        "  provider: anthropic\n",
        encoding="utf-8",
    )

    with pytest.raises(SettingsError, match="unsupported key"):
        load_settings(p)


def test_planning_settings_reject_unknown_model_provider(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    p.write_text(
        "planning:\n"
        "  model: other:test-model\n",
        encoding="utf-8",
    )

    with pytest.raises(SettingsError, match="unsupported provider"):
        load_settings(p)


def test_planning_settings_reject_invalid_repair_attempts(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    p.write_text(
        "planning:\n"
        "  max_repair_attempts: -1\n",
        encoding="utf-8",
    )

    with pytest.raises(SettingsError, match="planning.max_repair_attempts"):
        load_settings(p)


def test_generation_retry_settings_reject_invalid_values(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    p.write_text(
        "generation:\n"
        "  retry:\n"
        "    max_attempts: 0\n",
        encoding="utf-8",
    )

    with pytest.raises(SettingsError, match="generation.retry.max_attempts"):
        load_settings(p)


def test_generation_provider_settings_reject_unknown_provider(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    p.write_text(
        "generation:\n"
        "  providers:\n"
        "    other: {}\n",
        encoding="utf-8",
    )

    with pytest.raises(SettingsError, match="generation.providers"):
        load_settings(p)


def test_partial_yaml_uses_defaults_for_missing(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    p.write_text("renderer:\n  default: fake\n", encoding="utf-8")
    s = load_settings(p)
    assert s.renderer.default == "fake"
    assert s.ffmpeg.exe is None
    assert s.content_root == Path.home() / "obify" / "content"


def test_empty_file_returns_defaults(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    p.write_text("", encoding="utf-8")
    s = load_settings(p)
    assert s == Settings()


def test_tilde_in_content_root_expands(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    p.write_text("content_root: ~/my-content\n", encoding="utf-8")
    s = load_settings(p)
    assert s.content_root == Path.home() / "my-content"


def test_malformed_yaml_raises(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    p.write_text("content_root: [unclosed\n", encoding="utf-8")
    with pytest.raises(SettingsError):
        load_settings(p)


def test_top_level_not_mapping_raises(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    p.write_text("- a\n- b\n", encoding="utf-8")
    with pytest.raises(SettingsError):
        load_settings(p)


def test_default_path_uses_obify_home(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("OBIFY_HOME", str(tmp_path))
    assert default_settings_path() == tmp_path / "settings.yaml"


def test_default_path_falls_back_to_home_config(monkeypatch, tmp_path: Path):
    monkeypatch.delenv("OBIFY_HOME", raising=False)
    monkeypatch.chdir(tmp_path)
    p = default_settings_path()
    assert p.parts[-3:] == (".config", "obify", "settings.yaml")


def test_default_path_discovers_parent_obify_settings(monkeypatch, tmp_path):
    monkeypatch.delenv("OBIFY_HOME", raising=False)
    settings = tmp_path / "obify.settings.yaml"
    settings.write_text("content_root: C:/content\n", encoding="utf-8")
    child = tmp_path / "project" / "sub"
    child.mkdir(parents=True)
    monkeypatch.chdir(child)
    assert default_settings_path() == settings


def test_load_settings_reads_dotenv_next_to_settings(monkeypatch, tmp_path):
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    settings = tmp_path / "obify.settings.yaml"
    settings.write_text("", encoding="utf-8")
    (tmp_path / ".env").write_text("ELEVENLABS_API_KEY=sk-from-dotenv\n", encoding="utf-8")

    load_settings(settings)

    assert os.environ["ELEVENLABS_API_KEY"] == "sk-from-dotenv"


def test_load_settings_dotenv_does_not_override_real_env(monkeypatch, tmp_path):
    monkeypatch.setenv("ELEVENLABS_API_KEY", "sk-from-env")
    settings = tmp_path / "obify.settings.yaml"
    settings.write_text("", encoding="utf-8")
    (tmp_path / ".env").write_text("ELEVENLABS_API_KEY=sk-from-dotenv\n", encoding="utf-8")

    load_settings(settings)

    assert os.environ["ELEVENLABS_API_KEY"] == "sk-from-env"


def test_load_settings_reads_dotenv_from_cwd(monkeypatch, tmp_path):
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    monkeypatch.chdir(tmp_path)
    missing_settings = tmp_path / "missing.yaml"
    (tmp_path / ".env").write_text(
        'ELEVENLABS_API_KEY="sk-from-cwd-dotenv"\n',
        encoding="utf-8",
    )

    load_settings(missing_settings)

    assert os.environ["ELEVENLABS_API_KEY"] == "sk-from-cwd-dotenv"
