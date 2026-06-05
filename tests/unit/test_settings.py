from pathlib import Path
import os

import pytest

from obify.core.settings import (
    AudioMixFloorSettings,
    AudioMixLoudnessFloorSettings,
    DevelopmentBudgetSettings,
    DevelopmentBudgetsSettings,
    DevelopmentSettings,
    DepthFlowProviderSettings,
    ElevenLabsProviderSettings,
    FalProviderSettings,
    FFmpegSettings,
    GenerationRetrySettings,
    PlanningSettings,
    PresentationPlanningSettings,
    ResearchSettings,
    RemotionSettings,
    RendererSettings,
    Settings,
    SettingsError,
    default_settings_path,
    load_settings,
)
from obify.presentation.grammar import ChannelPresentationGrammar


def test_missing_file_returns_defaults(tmp_path: Path):
    s = load_settings(tmp_path / "nope.yaml")
    assert s == Settings()
    assert s.renderer.default == "hybrid"
    assert s.ffmpeg.exe is None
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
        "  time_window: weekly\n",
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


def test_remotion_settings_parsed(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    p.write_text(
        "remotion:\n"
        "  workspace: C:/obify-remotion\n"
        "  composition: DocumentaryEpisode\n"
        "  concurrency: 4\n"
        "  timeout_ms: 240000\n",
        encoding="utf-8",
    )

    s = load_settings(p)

    assert s.remotion == RemotionSettings(
        workspace=Path("C:/obify-remotion"),
        composition="DocumentaryEpisode",
        concurrency=4,
        timeout_ms=240000,
    )


def test_remotion_timeout_defaults_to_unbounded(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    p.write_text(
        "remotion:\n"
        "  timeout_ms: 0\n",
        encoding="utf-8",
    )

    s = load_settings(p)

    assert s.remotion.timeout_ms is None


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


def test_planning_presentation_settings_parsed(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    p.write_text(
        "planning:\n"
        "  presentation:\n"
        "    template_family: news\n",
        encoding="utf-8",
    )

    s = load_settings(p)

    assert s.planning.presentation == PresentationPlanningSettings(
        template_family="news",
        style_pack="news_editorial",
    )


def test_planning_presentation_grammar_settings_parsed(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    p.write_text(
        "planning:\n"
        "  presentation:\n"
        "    template_family: news\n"
        "    style_pack: news_editorial\n"
        "    format_profile: reported_update\n"
        "    density: low_to_medium\n"
        "    max_active_overlays: 1\n"
        "    source_policy: compact\n"
        "    chart_policy: prefer_renderer_charts\n"
        "    motion_style: restrained\n"
        "    darkness_limit: medium\n"
        "    avoid:\n"
        "      - theatrical_red_boxes\n"
        "      - paragraph_overlays\n",
        encoding="utf-8",
    )

    s = load_settings(p)

    assert s.planning.presentation == PresentationPlanningSettings(
        template_family="news",
        style_pack="news_editorial",
        grammar=ChannelPresentationGrammar(
            format_profile="reported_update",
            density="low_to_medium",
            max_active_overlays=1,
            source_policy="compact",
            chart_policy="prefer_renderer_charts",
            motion_style="restrained",
            darkness_limit="medium",
            avoid=("theatrical_red_boxes", "paragraph_overlays"),
        ),
    )


def test_planning_development_media_limits_parsed(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    p.write_text(
        "planning:\n"
        "  development:\n"
        "    media_limits:\n"
        "      motion_scenes: 4\n"
        "      still_clips_per_scene: 5\n"
        "      music_tracks: 2\n"
        "      sfx_cues: 6\n",
        encoding="utf-8",
    )

    s = load_settings(p)

    assert s.planning.development == DevelopmentSettings(
        budgets=DevelopmentBudgetsSettings(
            motion_scenes=DevelopmentBudgetSettings(
                mode="max",
                count=4,
                strategy="highest_impact",
            ),
            still_clips_per_scene=DevelopmentBudgetSettings(
                mode="max",
                count=5,
                strategy="dense_anchors",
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
    )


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


def test_planning_development_media_limit_allows_unlimited_null(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    p.write_text(
        "planning:\n"
        "  development:\n"
        "    media_limits:\n"
        "      motion_scenes:\n",
        encoding="utf-8",
    )

    s = load_settings(p)

    assert s.planning.development.budgets.motion_scenes == DevelopmentBudgetSettings(
        mode="max",
        count=-1,
        strategy="highest_impact",
    )
    assert s.planning.development.budgets.motion_scenes.is_unlimited


def test_planning_development_still_clip_media_limit_allows_unlimited_minus_one(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    p.write_text(
        "planning:\n"
        "  development:\n"
        "    media_limits:\n"
        "      still_clips_per_scene: -1\n",
        encoding="utf-8",
    )

    s = load_settings(p)

    assert s.planning.development.budgets.still_clips_per_scene == DevelopmentBudgetSettings(
        mode="max",
        count=-1,
        strategy="dense_anchors",
    )
    assert s.planning.development.budgets.still_clips_per_scene.is_unlimited


def test_planning_development_media_limit_rejects_nested_mapping(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    p.write_text(
        "planning:\n"
        "  development:\n"
        "    media_limits:\n"
        "      motion_scenes:\n"
        "        count: -1\n",
        encoding="utf-8",
    )

    with pytest.raises(SettingsError, match="media_limits.motion_scenes"):
        load_settings(p)


def test_planning_development_media_limit_rejects_unknown_key(tmp_path: Path):
    p = tmp_path / "settings.yaml"
    p.write_text(
        "planning:\n"
        "  development:\n"
        "    media_limits:\n"
        "      random: 1\n",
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
