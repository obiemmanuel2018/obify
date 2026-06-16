from __future__ import annotations

import os
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

import yaml

@dataclass(frozen=True)
class FFmpegSettings:
    exe: str | None = None  # None means use "ffmpeg" from PATH
    temp_dir: Path | None = None  # None means use the OS temp directory


def _default_templates_dir() -> Path:
    return Path.home() / "obify" / "templates"


@dataclass(frozen=True)
class AfterEffectsSettings:
    app_exe: str | None = None
    aerender_exe: str | None = None
    templates_dir: Path = field(default_factory=_default_templates_dir)
    template: str | None = None
    render_mode: str | None = None
    allow_title_fallback: bool = True
    optional_overlay_passes: bool = False
    require_smoke_render: bool = False


@dataclass(frozen=True)
class RendererSettings:
    default: str = "ffmpeg"


@dataclass(frozen=True)
class ElevenLabsProviderSettings:
    api_key_env: str = "ELEVENLABS_API_KEY"
    base_url: str = "https://api.elevenlabs.io"
    voice_id: str = "JBFqnCBsd6RMkjVDRZzb"
    model_id: str = "eleven_v3"


@dataclass(frozen=True)
class ElevenLabsMusicProviderSettings:
    api_key_env: str = "ELEVENLABS_API_KEY"
    base_url: str = "https://api.elevenlabs.io"
    model_id: str = "music_v1"
    output_format: str = "mp3_44100_128"
    force_instrumental: bool = True


@dataclass(frozen=True)
class ElevenLabsSoundEffectsProviderSettings:
    api_key_env: str = "ELEVENLABS_API_KEY"
    base_url: str = "https://api.elevenlabs.io"
    model_id: str = "eleven_text_to_sound_v2"
    output_format: str = "mp3_44100_128"
    prompt_influence: float = 0.3


@dataclass(frozen=True)
class FalProviderSettings:
    api_key_env: str = "FAL_KEY"
    image_model: str = "openai/gpt-image-2"
    image_reference_model: str | None = "openai/gpt-image-2/edit"
    image_size: str = "landscape_16_9"
    image_reference_argument: str = "image_urls"
    image_reference_mode: str = "list"
    motion_model: str = "fal-ai/kling-video/v2.1/master/image-to-video"
    video_model: str = "bytedance/seedance-2.0/text-to-video"
    motion_aspect_ratio: str = "16:9"
    motion_cfg_scale: float = 0.5


@dataclass(frozen=True)
class DepthFlowProviderSettings:
    exe: str = "depthflow"
    default_model: str = "cinematic-parallax"
    command_template: tuple[str, ...] | None = None
    depth_estimator: str = "anything2"
    depth_model: str = "small"
    depth_dtype: str = "uint8"
    depth_command_template: tuple[str, ...] | None = None


@dataclass(frozen=True)
class GenerationProviderSettings:
    elevenlabs: ElevenLabsProviderSettings = field(default_factory=ElevenLabsProviderSettings)
    elevenlabs_music: ElevenLabsMusicProviderSettings = field(
        default_factory=ElevenLabsMusicProviderSettings
    )
    elevenlabs_sfx: ElevenLabsSoundEffectsProviderSettings = field(
        default_factory=ElevenLabsSoundEffectsProviderSettings
    )
    fal: FalProviderSettings = field(default_factory=FalProviderSettings)
    depthflow: DepthFlowProviderSettings = field(default_factory=DepthFlowProviderSettings)


@dataclass(frozen=True)
class GenerationRetrySettings:
    max_attempts: int = 3
    initial_delay_sec: float = 1.0
    backoff_factor: float = 2.0


@dataclass(frozen=True)
class AudioMixFloorSettings:
    base_gain_db: float
    ducked_gain_db: float


@dataclass(frozen=True)
class AudioMixLoudnessFloorSettings:
    music: AudioMixFloorSettings = field(
        default_factory=lambda: AudioMixFloorSettings(base_gain_db=-16.0, ducked_gain_db=-22.0)
    )
    ambience: AudioMixFloorSettings = field(
        default_factory=lambda: AudioMixFloorSettings(base_gain_db=-14.0, ducked_gain_db=-20.0)
    )
    sfx_background: AudioMixFloorSettings = field(
        default_factory=lambda: AudioMixFloorSettings(base_gain_db=-20.0, ducked_gain_db=-26.0)
    )
    sfx_foreground: AudioMixFloorSettings = field(
        default_factory=lambda: AudioMixFloorSettings(base_gain_db=-16.0, ducked_gain_db=-22.0)
    )


@dataclass(frozen=True)
class GenerationSettings:
    providers: GenerationProviderSettings = field(default_factory=GenerationProviderSettings)
    retry: GenerationRetrySettings = field(default_factory=GenerationRetrySettings)
    audio_mix_floors: AudioMixLoudnessFloorSettings = field(
        default_factory=AudioMixLoudnessFloorSettings
    )


@dataclass(frozen=True)
class ResearchDiscoverySettings:
    depth: str | None = None
    max_topics: int = 5


@dataclass(frozen=True)
class ResearchSelectedTopicSettings:
    depth: str | None = None


@dataclass(frozen=True)
class ResearchSettings:
    provider: str = "gpt_researcher"
    depth: str = "standard"
    report_type: str = "research_report"
    report_format: str = "markdown"
    tone: str = "objective"
    retriever: str = "tavily"
    fast_llm: str = "openai:gpt-4o-mini"
    smart_llm: str = "openai:gpt-4o"
    strategic_llm: str = "openai:gpt-4o"
    embedding: str = "openai:text-embedding-3-small"
    openai_api_key_env: str = "OPENAI_API_KEY"
    anthropic_api_key_env: str = "ANTHROPIC_API_KEY"
    tavily_api_key_env: str = "TAVILY_API_KEY"
    max_subtopics: int = 5
    timeout_sec: float | None = None
    time_window: str | None = None
    source_urls: tuple[str, ...] = ()
    document_urls: tuple[str, ...] = ()
    query_domains: tuple[str, ...] = ()
    complement_source_urls: bool = True
    max_iterations: int | None = None
    max_search_results_per_query: int | None = None
    curate_sources: bool | None = None
    scraper: str | None = None
    language: str | None = None
    fast_token_limit: int | None = None
    smart_token_limit: int | None = None
    strategic_token_limit: int | None = None
    browse_chunk_max_length: int | None = None
    summary_token_limit: int | None = None
    similarity_threshold: float | None = None
    user_agent: str | None = None
    discovery: ResearchDiscoverySettings = field(default_factory=ResearchDiscoverySettings)
    selected_topic: ResearchSelectedTopicSettings = field(default_factory=ResearchSelectedTopicSettings)


@dataclass(frozen=True)
class DevelopmentBudgetSettings:
    mode: str = "max"
    count: int = 4
    strategy: str = "highest_impact"

    @property
    def is_disabled(self) -> bool:
        return self.count == 0

    @property
    def is_unlimited(self) -> bool:
        return self.mode == "max" and self.count == -1


@dataclass(frozen=True)
class DevelopmentBudgetsSettings:
    motion_scenes: DevelopmentBudgetSettings = field(
        default_factory=DevelopmentBudgetSettings
    )
    still_clips_per_scene: DevelopmentBudgetSettings = field(
        default_factory=lambda: DevelopmentBudgetSettings(count=-1, strategy="narration_led")
    )
    music_tracks: DevelopmentBudgetSettings = field(
        default_factory=lambda: DevelopmentBudgetSettings(count=2, strategy="reusable_beds")
    )
    sfx_cues: DevelopmentBudgetSettings = field(
        default_factory=lambda: DevelopmentBudgetSettings(count=6, strategy="story_beats_only")
    )


@dataclass(frozen=True)
class DevelopmentStillStrategySettings:
    max_per_scene: int | None = None


@dataclass(frozen=True)
class DevelopmentMediaStrategySettings:
    mode: str = "selective"
    target_per_episode: int | None = 4


@dataclass(frozen=True)
class DevelopmentVisualStrategySettings:
    stills: DevelopmentStillStrategySettings = field(
        default_factory=DevelopmentStillStrategySettings
    )
    motion: DevelopmentMediaStrategySettings = field(
        default_factory=DevelopmentMediaStrategySettings
    )
    video: DevelopmentMediaStrategySettings = field(
        default_factory=lambda: DevelopmentMediaStrategySettings(
            target_per_episode=3,
        )
    )


@dataclass(frozen=True)
class DevelopmentAudioCueStrategySettings:
    target_cues: int | None = 6


@dataclass(frozen=True)
class DevelopmentMusicStrategySettings:
    target_tracks: int | None = 2


@dataclass(frozen=True)
class DevelopmentAudioStrategySettings:
    music: DevelopmentMusicStrategySettings = field(
        default_factory=DevelopmentMusicStrategySettings
    )
    sfx: DevelopmentAudioCueStrategySettings = field(
        default_factory=DevelopmentAudioCueStrategySettings
    )


@dataclass(frozen=True)
class DevelopmentSettings:
    budgets: DevelopmentBudgetsSettings = field(default_factory=DevelopmentBudgetsSettings)
    visual_strategy: DevelopmentVisualStrategySettings = field(
        default_factory=DevelopmentVisualStrategySettings
    )
    audio_strategy: DevelopmentAudioStrategySettings = field(
        default_factory=DevelopmentAudioStrategySettings
    )
    allow_deterministic_fallback: bool = False
    models: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class PlanningSettings:
    planner: str = "script"
    fallback: str = "fail"
    model: str = "anthropic:claude-sonnet-4-6"
    temperature: float = 0.2
    max_tokens: int | None = None
    max_repair_attempts: int = 1
    development: DevelopmentSettings = field(default_factory=DevelopmentSettings)

    @property
    def provider(self) -> str:
        return self.provider_for_stage("")

    @property
    def api_key_env(self) -> str:
        return self.api_key_env_for_provider(self.provider)

    def api_key_env_for_provider(self, provider: str) -> str:
        if provider == "openai":
            return "OPENAI_API_KEY"
        if provider == "anthropic":
            return "ANTHROPIC_API_KEY"
        raise SettingsError(f"unsupported planning provider: {provider}")

    def provider_for_stage(self, stage: str) -> str:
        return _split_planning_model_ref(self.model_ref_for_stage(stage), label="planning.model")[0]

    def model_for_stage(self, stage: str) -> str:
        return _split_planning_model_ref(self.model_ref_for_stage(stage), label="planning.model")[1]

    def model_ref_for_stage(self, stage: str) -> str:
        return self.development.models.get(stage, self.model)


def _default_content_root() -> Path:
    return Path.home() / "obify" / "content"


@dataclass(frozen=True)
class Settings:
    content_root: Path = field(default_factory=_default_content_root)
    renderer: RendererSettings = field(default_factory=RendererSettings)
    ffmpeg: FFmpegSettings = field(default_factory=FFmpegSettings)
    after_effects: AfterEffectsSettings = field(default_factory=AfterEffectsSettings)
    planning: PlanningSettings = field(default_factory=PlanningSettings)
    generation: GenerationSettings = field(default_factory=GenerationSettings)
    research: ResearchSettings = field(default_factory=ResearchSettings)
    whisper_cache_dir: Path | None = None


def planning_settings_with_development_overrides(
    settings: PlanningSettings,
    overrides,
    *,
    label: str = "development",
) -> PlanningSettings:
    """Return planning settings with channel/episode development overrides applied."""
    if not overrides:
        return settings
    if not isinstance(overrides, dict):
        raise SettingsError(f"{label} must be a mapping")
    allowed = {"visual_strategy", "audio_strategy"}
    unknown = sorted(set(overrides) - allowed)
    if unknown:
        raise SettingsError(
            f"{label} contains unsupported key(s): "
            + ", ".join(unknown)
        )

    development = settings.development
    visual_strategy = development.visual_strategy
    audio_strategy = development.audio_strategy
    if "visual_strategy" in overrides:
        visual_strategy = _development_visual_strategy_settings(
            _deep_merge_mapping(
                asdict(development.visual_strategy),
                overrides.get("visual_strategy") or {},
            )
        )
    if "audio_strategy" in overrides:
        audio_strategy = _development_audio_strategy_settings(
            _deep_merge_mapping(
                asdict(development.audio_strategy),
                overrides.get("audio_strategy") or {},
            )
        )
    budgets = _development_budgets_from_strategies(visual_strategy, audio_strategy)
    return replace(
        settings,
        development=replace(
            development,
            visual_strategy=visual_strategy,
            audio_strategy=audio_strategy,
            budgets=budgets,
        ),
    )


def _deep_merge_mapping(base: dict, override: dict) -> dict:
    if not isinstance(override, dict):
        raise SettingsError("development override values must be mappings")
    merged = dict(base)
    for key, override_value in override.items():
        base_value = merged.get(key)
        if isinstance(base_value, dict) and isinstance(override_value, dict):
            merged[key] = _deep_merge_mapping(base_value, override_value)
        else:
            merged[key] = override_value
    return merged


def default_settings_path() -> Path:
    """Return the auto-discovery path for settings.yaml.

    Order of preference:
      1. $OBIFY_HOME/settings.yaml (if OBIFY_HOME is set)
      2. ~/.config/obify/settings.yaml (XDG-style fallback)
    """
    home = os.environ.get("OBIFY_HOME")
    if home:
        return Path(home) / "settings.yaml"
    cwd = Path.cwd().resolve()
    for parent in (cwd, *cwd.parents):
        candidate = parent / "obify.settings.yaml"
        if candidate.exists():
            return candidate
    return Path.home() / ".config" / "obify" / "settings.yaml"


def load_settings(path: Path | None = None) -> Settings:
    """Load settings from `path`, or auto-discover, or return all-defaults.

    If the file is missing, returns a fresh `Settings()` (defaults). If the
    file exists but is malformed YAML or has the wrong shape, raises
    `SettingsError` so the caller can surface a clear CLI error.
    """
    if path is None:
        path = default_settings_path()
    _load_dotenv_for_settings(path)
    if not path.exists():
        return Settings()
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as e:
        raise SettingsError(f"could not parse {path}: {e}") from e
    if not isinstance(raw, dict):
        raise SettingsError(f"{path}: top-level must be a mapping, got {type(raw).__name__}")
    allowed_top_level = {
        "content_root",
        "renderer",
        "ffmpeg",
        "after_effects",
        "planning",
        "generation",
        "research",
        "whisper_cache_dir",
    }
    unknown_top_level = sorted(set(raw) - allowed_top_level)
    if unknown_top_level:
        raise SettingsError(
            "settings contains unsupported key(s): "
            + ", ".join(unknown_top_level)
        )

    cr = raw.get("content_root")
    rd = raw.get("renderer", {}) or {}
    fm = raw.get("ffmpeg", {}) or {}
    ae = raw.get("after_effects", {}) or {}
    pl = raw.get("planning", {}) or {}
    gn = raw.get("generation", {}) or {}
    rs = raw.get("research", {}) or {}
    planning = _planning_settings(pl)
    generation = _generation_settings(gn)

    ffmpeg_temp_dir = fm.get("temp_dir")

    return Settings(
        content_root=Path(cr).expanduser() if cr else _default_content_root(),
        renderer=RendererSettings(default=rd.get("default", "ffmpeg")),
        ffmpeg=FFmpegSettings(
            exe=fm.get("exe"),
            temp_dir=Path(ffmpeg_temp_dir).expanduser() if ffmpeg_temp_dir else None,
        ),
        after_effects=_after_effects_settings(ae),
        planning=planning,
        generation=generation,
        research=_research_settings(rs),
    )


def _after_effects_settings(value) -> AfterEffectsSettings:
    if not isinstance(value, dict):
        raise SettingsError("after_effects must be a mapping")
    allowed = {
        "app_exe",
        "aerender_exe",
        "templates_dir",
        "template",
        "render_mode",
        "allow_title_fallback",
        "optional_overlay_passes",
        "require_smoke_render",
    }
    unknown = sorted(set(value) - allowed)
    if unknown:
        raise SettingsError("after_effects contains unsupported key(s): " + ", ".join(unknown))
    templates_dir = value.get("templates_dir")
    return AfterEffectsSettings(
        app_exe=_optional_non_empty_string(
            value.get("app_exe"),
            default=None,
            label="after_effects.app_exe",
        ),
        aerender_exe=_optional_non_empty_string(
            value.get("aerender_exe"),
            default=None,
            label="after_effects.aerender_exe",
        ),
        templates_dir=(
            Path(templates_dir).expanduser() if templates_dir else _default_templates_dir()
        ),
        template=_optional_non_empty_string(
            value.get("template"),
            default=None,
            label="after_effects.template",
        ),
        render_mode=_optional_choice(
            value.get("render_mode"),
            default=None,
            label="after_effects.render_mode",
            choices={"after_effects", "hybrid", "overlay"},
        ),
        allow_title_fallback=_bool(
            value.get("allow_title_fallback"),
            default=True,
            label="after_effects.allow_title_fallback",
        ),
        optional_overlay_passes=_bool(
            value.get("optional_overlay_passes"),
            default=False,
            label="after_effects.optional_overlay_passes",
        ),
        require_smoke_render=_bool(
            value.get("require_smoke_render"),
            default=False,
            label="after_effects.require_smoke_render",
        ),
    )


def _research_settings(value) -> ResearchSettings:
    if not isinstance(value, dict):
        raise SettingsError("research must be a mapping")
    allowed = {
        "provider",
        "depth",
        "report_type",
        "report_format",
        "tone",
        "retriever",
        "fast_llm",
        "smart_llm",
        "strategic_llm",
        "embedding",
        "openai_api_key_env",
        "anthropic_api_key_env",
        "tavily_api_key_env",
        "max_subtopics",
        "timeout_sec",
        "time_window",
        "source_urls",
        "document_urls",
        "query_domains",
        "complement_source_urls",
        "max_iterations",
        "max_search_results_per_query",
        "curate_sources",
        "scraper",
        "language",
        "fast_token_limit",
        "smart_token_limit",
        "strategic_token_limit",
        "browse_chunk_max_length",
        "summary_token_limit",
        "similarity_threshold",
        "user_agent",
        "discovery",
        "selected_topic",
    }
    unknown = sorted(set(value) - allowed)
    if unknown:
        raise SettingsError(
            "research contains unsupported key(s): "
            + ", ".join(unknown)
        )
    return ResearchSettings(
        provider=_choice(
            value.get("provider"),
            default="gpt_researcher",
            label="research.provider",
            choices={"gpt_researcher", "manual"},
        ),
        depth=_choice(
            value.get("depth"),
            default="standard",
            label="research.depth",
            choices={"quick", "standard", "deep"},
        ),
        report_type=_non_empty_string(
            value.get("report_type"),
            default="research_report",
            label="research.report_type",
        ),
        report_format=_non_empty_string(
            value.get("report_format"),
            default="markdown",
            label="research.report_format",
        ),
        tone=_non_empty_string(
            value.get("tone"),
            default="objective",
            label="research.tone",
        ),
        retriever=_non_empty_string(
            value.get("retriever"),
            default="tavily",
            label="research.retriever",
        ),
        fast_llm=_research_llm_ref(
            value.get("fast_llm"),
            default="openai:gpt-4o-mini",
            label="research.fast_llm",
        ),
        smart_llm=_research_llm_ref(
            value.get("smart_llm"),
            default="openai:gpt-4o",
            label="research.smart_llm",
        ),
        strategic_llm=_research_llm_ref(
            value.get("strategic_llm"),
            default="openai:gpt-4o",
            label="research.strategic_llm",
        ),
        embedding=_research_embedding_ref(
            value.get("embedding"),
            default="openai:text-embedding-3-small",
            label="research.embedding",
        ),
        openai_api_key_env=_env_var_name(
            value.get("openai_api_key_env"),
            default="OPENAI_API_KEY",
        ),
        anthropic_api_key_env=_env_var_name(
            value.get("anthropic_api_key_env"),
            default="ANTHROPIC_API_KEY",
        ),
        tavily_api_key_env=_env_var_name(
            value.get("tavily_api_key_env"),
            default="TAVILY_API_KEY",
        ),
        max_subtopics=_int_at_least(
            value.get("max_subtopics"),
            default=5,
            label="research.max_subtopics",
            minimum=1,
        ),
        timeout_sec=_float_at_least(
            value.get("timeout_sec"),
            default=None,
            label="research.timeout_sec",
            minimum=1.0,
        ),
        time_window=_optional_choice(
            value.get("time_window"),
            default=None,
            label="research.time_window",
            choices={"daily", "weekly", "monthly"},
        ),
        source_urls=_string_tuple(value.get("source_urls"), label="research.source_urls"),
        document_urls=_string_tuple(value.get("document_urls"), label="research.document_urls"),
        query_domains=_string_tuple(value.get("query_domains"), label="research.query_domains"),
        complement_source_urls=_bool(
            value.get("complement_source_urls"),
            default=True,
            label="research.complement_source_urls",
        ),
        max_iterations=_int_at_least(
            value.get("max_iterations"),
            default=None,
            label="research.max_iterations",
            minimum=1,
        ),
        max_search_results_per_query=_int_at_least(
            value.get("max_search_results_per_query"),
            default=None,
            label="research.max_search_results_per_query",
            minimum=1,
        ),
        curate_sources=_optional_bool(
            value.get("curate_sources"),
            default=None,
            label="research.curate_sources",
        ),
        scraper=_optional_non_empty_string(
            value.get("scraper"),
            default=None,
            label="research.scraper",
        ),
        language=_optional_non_empty_string(
            value.get("language"),
            default=None,
            label="research.language",
        ),
        fast_token_limit=_int_at_least(
            value.get("fast_token_limit"),
            default=None,
            label="research.fast_token_limit",
            minimum=1,
        ),
        smart_token_limit=_int_at_least(
            value.get("smart_token_limit"),
            default=None,
            label="research.smart_token_limit",
            minimum=1,
        ),
        strategic_token_limit=_int_at_least(
            value.get("strategic_token_limit"),
            default=None,
            label="research.strategic_token_limit",
            minimum=1,
        ),
        browse_chunk_max_length=_int_at_least(
            value.get("browse_chunk_max_length"),
            default=None,
            label="research.browse_chunk_max_length",
            minimum=1,
        ),
        summary_token_limit=_int_at_least(
            value.get("summary_token_limit"),
            default=None,
            label="research.summary_token_limit",
            minimum=1,
        ),
        similarity_threshold=_float_at_least(
            value.get("similarity_threshold"),
            default=None,
            label="research.similarity_threshold",
            minimum=0.0,
        ),
        user_agent=_optional_non_empty_string(
            value.get("user_agent"),
            default=None,
            label="research.user_agent",
        ),
        discovery=_research_discovery_settings(value.get("discovery", {}) or {}),
        selected_topic=_research_selected_topic_settings(
            value.get("selected_topic", {}) or {}
        ),
    )


def _research_discovery_settings(value) -> ResearchDiscoverySettings:
    if not isinstance(value, dict):
        raise SettingsError("research.discovery must be a mapping")
    allowed = {"depth", "max_topics"}
    unknown = sorted(set(value) - allowed)
    if unknown:
        raise SettingsError(
            "research.discovery contains unsupported key(s): "
            + ", ".join(unknown)
        )
    return ResearchDiscoverySettings(
        depth=_optional_choice(
            value.get("depth"),
            default=None,
            label="research.discovery.depth",
            choices={"quick", "standard", "deep"},
        ),
        max_topics=_int_at_least(
            value.get("max_topics"),
            default=5,
            label="research.discovery.max_topics",
            minimum=1,
        ),
    )


def _research_selected_topic_settings(value) -> ResearchSelectedTopicSettings:
    if not isinstance(value, dict):
        raise SettingsError("research.selected_topic must be a mapping")
    allowed = {"depth"}
    unknown = sorted(set(value) - allowed)
    if unknown:
        raise SettingsError(
            "research.selected_topic contains unsupported key(s): "
            + ", ".join(unknown)
        )
    return ResearchSelectedTopicSettings(
        depth=_optional_choice(
            value.get("depth"),
            default=None,
            label="research.selected_topic.depth",
            choices={"quick", "standard", "deep"},
        ),
    )


def _planning_settings(value) -> PlanningSettings:
    if not isinstance(value, dict):
        raise SettingsError("planning must be a mapping")
    if not value:
        return PlanningSettings()
    allowed = {
        "api_key_env",
        "planner",
        "fallback",
        "model",
        "temperature",
        "max_tokens",
        "max_repair_attempts",
        "development",
    }
    unknown = sorted(set(value) - allowed)
    if unknown:
        raise SettingsError(
            "planning contains unsupported key(s): "
            + ", ".join(unknown)
        )
    planner = _choice(
        value.get("planner"),
        default="script",
        label="planning.planner",
        choices={"script", "deterministic", "intelligent"},
    )
    fallback = _choice(
        value.get("fallback"),
        default="fail",
        label="planning.fallback",
        choices={"deterministic", "fail"},
    )
    max_tokens = _int_at_least(
        value.get("max_tokens"),
        default=8000,
        label="planning.max_tokens",
        minimum=1,
    )
    return PlanningSettings(
        planner=planner,
        fallback=fallback,
        model=_planning_model_ref(
            value.get("model"),
            default="anthropic:claude-sonnet-4-6",
            label="planning.model",
        ),
        temperature=_float_between(
            value.get("temperature"),
            default=0.2,
            label="planning.temperature",
            minimum=0.0,
            maximum=2.0,
        ),
        max_tokens=max_tokens,
        max_repair_attempts=_int_at_least(
            value.get("max_repair_attempts"),
            default=1,
            label="planning.max_repair_attempts",
            minimum=0,
        ),
        development=_development_settings(value.get("development", {}) or {}),
    )


def _development_settings(value) -> DevelopmentSettings:
    if not isinstance(value, dict):
        raise SettingsError("planning.development must be a mapping")
    allowed = {
        "visual_strategy",
        "audio_strategy",
        "allow_deterministic_fallback",
        "models",
    }
    unknown = sorted(set(value) - allowed)
    if unknown:
        raise SettingsError(
            "planning.development contains unsupported key(s): "
            + ", ".join(unknown)
        )
    visual_strategy = _development_visual_strategy_settings(
        value.get("visual_strategy", {}) or {}
    )
    audio_strategy = _development_audio_strategy_settings(
        value.get("audio_strategy", {}) or {}
    )
    budgets = _development_budgets_from_strategies(
        visual_strategy,
        audio_strategy,
    )
    return DevelopmentSettings(
        budgets=budgets,
        visual_strategy=visual_strategy,
        audio_strategy=audio_strategy,
        allow_deterministic_fallback=_bool(
            value.get("allow_deterministic_fallback"),
            default=False,
            label="planning.development.allow_deterministic_fallback",
        ),
        models=_development_models_settings(value.get("models", {}) or {}),
    )


_DEVELOPMENT_STAGE_NAMES = {
    "producer",
    "story_editor",
    "scene_writer",
    "visual_director",
    "sound_music_designer",
}


def _validate_development_stage_map(value, *, label: str) -> None:
    if not isinstance(value, dict):
        raise SettingsError(f"{label} must be a mapping")
    unknown = sorted(set(value) - _DEVELOPMENT_STAGE_NAMES)
    if unknown:
        raise SettingsError(
            f"{label} contains unsupported stage(s): "
            + ", ".join(unknown)
        )


def _development_models_settings(value) -> dict[str, str]:
    _validate_development_stage_map(value, label="planning.development.models")
    return {
        stage: _planning_model_ref(
            model,
            default=None,
            label=f"planning.development.models.{stage}",
        )
        for stage, model in value.items()
    }


def _development_visual_strategy_settings(value) -> DevelopmentVisualStrategySettings:
    if not isinstance(value, dict):
        raise SettingsError("planning.development.visual_strategy must be a mapping")
    allowed = {"stills", "motion", "video"}
    unknown = sorted(set(value) - allowed)
    if unknown:
        raise SettingsError(
            "planning.development.visual_strategy contains unsupported key(s): "
            + ", ".join(unknown)
        )
    return DevelopmentVisualStrategySettings(
        stills=_development_still_strategy_settings(value.get("stills", {}) or {}),
        motion=_development_media_strategy_settings(
            value.get("motion", {}) or {},
            label="planning.development.visual_strategy.motion",
            default_target=4,
        ),
        video=_development_media_strategy_settings(
            value.get("video", {}) or {},
            label="planning.development.visual_strategy.video",
            default_target=3,
        ),
    )


def _development_still_strategy_settings(value) -> DevelopmentStillStrategySettings:
    if not isinstance(value, dict):
        raise SettingsError("planning.development.visual_strategy.stills must be a mapping")
    allowed = {"max_per_scene"}
    unknown = sorted(set(value) - allowed)
    if unknown:
        raise SettingsError(
            "planning.development.visual_strategy.stills contains unsupported key(s): "
            + ", ".join(unknown)
        )
    return DevelopmentStillStrategySettings(
        max_per_scene=_strategy_count(
            value.get("max_per_scene", _MISSING),
            default=None,
            label="planning.development.visual_strategy.stills.max_per_scene",
        ),
    )


def _development_media_strategy_settings(
    value,
    *,
    label: str,
    default_target: int,
) -> DevelopmentMediaStrategySettings:
    if not isinstance(value, dict):
        raise SettingsError(f"{label} must be a mapping")
    allowed = {"mode", "target_per_episode"}
    unknown = sorted(set(value) - allowed)
    if unknown:
        raise SettingsError(
            f"{label} contains unsupported key(s): "
            + ", ".join(unknown)
        )
    mode_value = value.get("mode")
    if mode_value is False:
        mode_value = "off"
    mode = _choice(
        mode_value,
        default="selective",
        label=f"{label}.mode",
        choices={"off", "selective", "unlimited"},
    )
    target = _strategy_count(
        value.get("target_per_episode", _MISSING),
        default=default_target,
        label=f"{label}.target_per_episode",
    )
    if mode == "off":
        target = 0
    elif mode == "unlimited":
        target = None
    return DevelopmentMediaStrategySettings(
        mode=mode,
        target_per_episode=target,
    )


def _development_audio_strategy_settings(value) -> DevelopmentAudioStrategySettings:
    if not isinstance(value, dict):
        raise SettingsError("planning.development.audio_strategy must be a mapping")
    allowed = {"music", "sfx"}
    unknown = sorted(set(value) - allowed)
    if unknown:
        raise SettingsError(
            "planning.development.audio_strategy contains unsupported key(s): "
            + ", ".join(unknown)
        )
    return DevelopmentAudioStrategySettings(
        music=_development_music_strategy_settings(value.get("music", {}) or {}),
        sfx=_development_sfx_strategy_settings(value.get("sfx", {}) or {}),
    )


def _development_music_strategy_settings(value) -> DevelopmentMusicStrategySettings:
    if not isinstance(value, dict):
        raise SettingsError("planning.development.audio_strategy.music must be a mapping")
    allowed = {"target_tracks"}
    unknown = sorted(set(value) - allowed)
    if unknown:
        raise SettingsError(
            "planning.development.audio_strategy.music contains unsupported key(s): "
            + ", ".join(unknown)
        )
    return DevelopmentMusicStrategySettings(
        target_tracks=_strategy_count(
            value.get("target_tracks", _MISSING),
            default=2,
            label="planning.development.audio_strategy.music.target_tracks",
        ),
    )


def _development_sfx_strategy_settings(value) -> DevelopmentAudioCueStrategySettings:
    if not isinstance(value, dict):
        raise SettingsError("planning.development.audio_strategy.sfx must be a mapping")
    allowed = {"target_cues"}
    unknown = sorted(set(value) - allowed)
    if unknown:
        raise SettingsError(
            "planning.development.audio_strategy.sfx contains unsupported key(s): "
            + ", ".join(unknown)
        )
    return DevelopmentAudioCueStrategySettings(
        target_cues=_strategy_count(
            value.get("target_cues", _MISSING),
            default=6,
            label="planning.development.audio_strategy.sfx.target_cues",
        ),
    )


def _development_budgets_from_strategies(
    visual: DevelopmentVisualStrategySettings,
    audio: DevelopmentAudioStrategySettings,
) -> DevelopmentBudgetsSettings:
    return DevelopmentBudgetsSettings(
        motion_scenes=DevelopmentBudgetSettings(
            mode="max",
            count=_budget_count(visual.motion.target_per_episode),
            strategy="highest_impact",
        ),
        still_clips_per_scene=DevelopmentBudgetSettings(
            mode="max",
            count=_budget_count(visual.stills.max_per_scene),
            strategy="narration_led",
        ),
        music_tracks=DevelopmentBudgetSettings(
            mode="max",
            count=_budget_count(audio.music.target_tracks),
            strategy="reusable_beds",
        ),
        sfx_cues=DevelopmentBudgetSettings(
            mode="max",
            count=_budget_count(audio.sfx.target_cues),
            strategy="story_beats_only",
        ),
    )


def _strategy_count(value, *, default: int | None, label: str) -> int | None:
    if value is _MISSING:
        return default
    if value is None:
        return None
    return _int_at_least(value, default=default, label=label, minimum=0)


def _budget_count(value: int | None) -> int:
    return -1 if value is None else value


_MISSING = object()


def _generation_settings(value) -> GenerationSettings:
    if not isinstance(value, dict):
        raise SettingsError("generation must be a mapping")
    allowed = {"providers", "defaults", "retry", "audio_mix_floors"}
    unknown = sorted(set(value) - allowed)
    if unknown:
        raise SettingsError(
            "generation contains unsupported key(s): "
            + ", ".join(unknown)
        )
    providers = value.get("providers", {}) or {}
    if not isinstance(providers, dict):
        raise SettingsError("generation.providers must be a mapping")
    allowed_providers = {
        "elevenlabs",
        "elevenlabs_music",
        "elevenlabs_sfx",
        "fal",
        "depthflow",
    }
    unknown_providers = sorted(set(providers) - allowed_providers)
    if unknown_providers:
        raise SettingsError(
            "generation.providers contains unsupported provider(s): "
            + ", ".join(unknown_providers)
        )
    return GenerationSettings(
        providers=GenerationProviderSettings(
            elevenlabs=_elevenlabs_provider_settings(providers.get("elevenlabs", {}) or {}),
            elevenlabs_music=_elevenlabs_music_provider_settings(
                providers.get("elevenlabs_music", {}) or {}
            ),
            elevenlabs_sfx=_elevenlabs_sfx_provider_settings(
                providers.get("elevenlabs_sfx", {}) or {}
            ),
            fal=_fal_provider_settings(providers.get("fal", {}) or {}),
            depthflow=_depthflow_provider_settings(providers.get("depthflow", {}) or {}),
        ),
        retry=_generation_retry_settings(value.get("retry", {}) or {}),
        audio_mix_floors=_audio_mix_loudness_floor_settings(
            value.get("audio_mix_floors", {}) or {}
        ),
    )


def _audio_mix_loudness_floor_settings(value) -> AudioMixLoudnessFloorSettings:
    if not isinstance(value, dict):
        raise SettingsError("generation.audio_mix_floors must be a mapping")
    allowed = {"music", "ambience", "sfx_background", "sfx_foreground"}
    unknown = sorted(set(value) - allowed)
    if unknown:
        raise SettingsError(
            "generation.audio_mix_floors contains unsupported key(s): "
            + ", ".join(unknown)
        )
    defaults = AudioMixLoudnessFloorSettings()
    return AudioMixLoudnessFloorSettings(
        music=_audio_mix_floor_settings(
            value.get("music", {}) or {},
            default=defaults.music,
            label="generation.audio_mix_floors.music",
        ),
        ambience=_audio_mix_floor_settings(
            value.get("ambience", {}) or {},
            default=defaults.ambience,
            label="generation.audio_mix_floors.ambience",
        ),
        sfx_background=_audio_mix_floor_settings(
            value.get("sfx_background", {}) or {},
            default=defaults.sfx_background,
            label="generation.audio_mix_floors.sfx_background",
        ),
        sfx_foreground=_audio_mix_floor_settings(
            value.get("sfx_foreground", {}) or {},
            default=defaults.sfx_foreground,
            label="generation.audio_mix_floors.sfx_foreground",
        ),
    )


def _audio_mix_floor_settings(
    value,
    *,
    default: AudioMixFloorSettings,
    label: str,
) -> AudioMixFloorSettings:
    if not isinstance(value, dict):
        raise SettingsError(f"{label} must be a mapping")
    allowed = {"base_gain_db", "ducked_gain_db"}
    unknown = sorted(set(value) - allowed)
    if unknown:
        raise SettingsError(f"{label} contains unsupported key(s): " + ", ".join(unknown))
    return AudioMixFloorSettings(
        base_gain_db=_db_value(
            value.get("base_gain_db"),
            default=default.base_gain_db,
            label=f"{label}.base_gain_db",
        ),
        ducked_gain_db=_db_value(
            value.get("ducked_gain_db"),
            default=default.ducked_gain_db,
            label=f"{label}.ducked_gain_db",
        ),
    )


def _generation_retry_settings(value) -> GenerationRetrySettings:
    if not isinstance(value, dict):
        raise SettingsError("generation.retry must be a mapping")
    allowed = {"max_attempts", "initial_delay_sec", "backoff_factor"}
    unknown = sorted(set(value) - allowed)
    if unknown:
        raise SettingsError(
            "generation.retry contains unsupported key(s): "
            + ", ".join(unknown)
        )
    return GenerationRetrySettings(
        max_attempts=_int_at_least(
            value.get("max_attempts"),
            default=3,
            label="generation.retry.max_attempts",
            minimum=1,
        ),
        initial_delay_sec=_float_at_least(
            value.get("initial_delay_sec"),
            default=1.0,
            label="generation.retry.initial_delay_sec",
            minimum=0.0,
        ),
        backoff_factor=_float_at_least(
            value.get("backoff_factor"),
            default=2.0,
            label="generation.retry.backoff_factor",
            minimum=1.0,
        ),
    )


def _elevenlabs_provider_settings(value) -> ElevenLabsProviderSettings:
    if not isinstance(value, dict):
        raise SettingsError("generation.providers.elevenlabs must be a mapping")
    allowed = {"api_key_env", "base_url", "voice_id", "model_id"}
    unknown = sorted(set(value) - allowed)
    if unknown:
        raise SettingsError(
            "generation.providers.elevenlabs contains unsupported key(s): "
            + ", ".join(unknown)
        )
    return ElevenLabsProviderSettings(
        api_key_env=_env_var_name(value.get("api_key_env"), default="ELEVENLABS_API_KEY"),
        base_url=_non_empty_string(
            value.get("base_url"),
            default="https://api.elevenlabs.io",
            label="generation.providers.elevenlabs.base_url",
        ).rstrip("/"),
        voice_id=_non_empty_string(
            value.get("voice_id"),
            default="JBFqnCBsd6RMkjVDRZzb",
            label="generation.providers.elevenlabs.voice_id",
        ),
        model_id=_non_empty_string(
            value.get("model_id"),
            default="eleven_v3",
            label="generation.providers.elevenlabs.model_id",
        ),
    )


def _elevenlabs_music_provider_settings(value) -> ElevenLabsMusicProviderSettings:
    if not isinstance(value, dict):
        raise SettingsError("generation.providers.elevenlabs_music must be a mapping")
    allowed = {
        "api_key_env",
        "base_url",
        "model_id",
        "output_format",
        "force_instrumental",
    }
    unknown = sorted(set(value) - allowed)
    if unknown:
        raise SettingsError(
            "generation.providers.elevenlabs_music contains unsupported key(s): "
            + ", ".join(unknown)
        )
    return ElevenLabsMusicProviderSettings(
        api_key_env=_env_var_name(value.get("api_key_env"), default="ELEVENLABS_API_KEY"),
        base_url=_non_empty_string(
            value.get("base_url"),
            default="https://api.elevenlabs.io",
            label="generation.providers.elevenlabs_music.base_url",
        ).rstrip("/"),
        model_id=_non_empty_string(
            value.get("model_id"),
            default="music_v1",
            label="generation.providers.elevenlabs_music.model_id",
        ),
        output_format=_non_empty_string(
            value.get("output_format"),
            default="mp3_44100_128",
            label="generation.providers.elevenlabs_music.output_format",
        ),
        force_instrumental=_bool(
            value.get("force_instrumental"),
            default=True,
            label="generation.providers.elevenlabs_music.force_instrumental",
        ),
    )


def _elevenlabs_sfx_provider_settings(value) -> ElevenLabsSoundEffectsProviderSettings:
    if not isinstance(value, dict):
        raise SettingsError("generation.providers.elevenlabs_sfx must be a mapping")
    allowed = {"api_key_env", "base_url", "model_id", "output_format", "prompt_influence"}
    unknown = sorted(set(value) - allowed)
    if unknown:
        raise SettingsError(
            "generation.providers.elevenlabs_sfx contains unsupported key(s): "
            + ", ".join(unknown)
        )
    return ElevenLabsSoundEffectsProviderSettings(
        api_key_env=_env_var_name(value.get("api_key_env"), default="ELEVENLABS_API_KEY"),
        base_url=_non_empty_string(
            value.get("base_url"),
            default="https://api.elevenlabs.io",
            label="generation.providers.elevenlabs_sfx.base_url",
        ).rstrip("/"),
        model_id=_non_empty_string(
            value.get("model_id"),
            default="eleven_text_to_sound_v2",
            label="generation.providers.elevenlabs_sfx.model_id",
        ),
        output_format=_non_empty_string(
            value.get("output_format"),
            default="mp3_44100_128",
            label="generation.providers.elevenlabs_sfx.output_format",
        ),
        prompt_influence=_float_between(
            value.get("prompt_influence"),
            default=0.3,
            label="generation.providers.elevenlabs_sfx.prompt_influence",
            minimum=0.0,
            maximum=1.0,
        ),
    )


def _fal_provider_settings(value) -> FalProviderSettings:
    if not isinstance(value, dict):
        raise SettingsError("generation.providers.fal must be a mapping")
    allowed = {
        "api_key_env",
        "image_model",
        "image_reference_model",
        "image_size",
        "image_reference_argument",
        "image_reference_mode",
        "motion_model",
        "video_model",
        "motion_aspect_ratio",
        "motion_cfg_scale",
    }
    unknown = sorted(set(value) - allowed)
    if unknown:
        raise SettingsError(
            "generation.providers.fal contains unsupported key(s): "
            + ", ".join(unknown)
        )
    return FalProviderSettings(
        api_key_env=_env_var_name(value.get("api_key_env"), default="FAL_KEY"),
        image_model=_non_empty_string(
            value.get("image_model"),
            default="openai/gpt-image-2",
            label="generation.providers.fal.image_model",
        ),
        image_reference_model=_optional_non_empty_string(
            value.get("image_reference_model"),
            default="openai/gpt-image-2/edit",
            label="generation.providers.fal.image_reference_model",
        ),
        image_size=_non_empty_string(
            value.get("image_size"),
            default="landscape_16_9",
            label="generation.providers.fal.image_size",
        ),
        image_reference_argument=_non_empty_string(
            value.get("image_reference_argument"),
            default="image_urls",
            label="generation.providers.fal.image_reference_argument",
        ),
        image_reference_mode=_choice(
            value.get("image_reference_mode"),
            default="list",
            label="generation.providers.fal.image_reference_mode",
            choices={"list", "single"},
        ),
        motion_model=_non_empty_string(
            value.get("motion_model"),
            default="fal-ai/kling-video/v2.1/master/image-to-video",
            label="generation.providers.fal.motion_model",
        ),
        video_model=_non_empty_string(
            value.get("video_model"),
            default="bytedance/seedance-2.0/text-to-video",
            label="generation.providers.fal.video_model",
        ),
        motion_aspect_ratio=_non_empty_string(
            value.get("motion_aspect_ratio"),
            default="16:9",
            label="generation.providers.fal.motion_aspect_ratio",
        ),
        motion_cfg_scale=_float_between(
            value.get("motion_cfg_scale"),
            default=0.5,
            label="generation.providers.fal.motion_cfg_scale",
            minimum=0.0,
            maximum=1.0,
        ),
    )


def _depthflow_provider_settings(value) -> DepthFlowProviderSettings:
    if not isinstance(value, dict):
        raise SettingsError("generation.providers.depthflow must be a mapping")
    allowed = {
        "exe",
        "default_model",
        "command_template",
        "depth_estimator",
        "depth_model",
        "depth_dtype",
        "depth_command_template",
    }
    unknown = sorted(set(value) - allowed)
    if unknown:
        raise SettingsError(
            "generation.providers.depthflow contains unsupported key(s): "
            + ", ".join(unknown)
        )
    return DepthFlowProviderSettings(
        exe=_non_empty_string(
            value.get("exe"),
            default="depthflow",
            label="generation.providers.depthflow.exe",
        ),
        default_model=_non_empty_string(
            value.get("default_model"),
            default="cinematic-parallax",
            label="generation.providers.depthflow.default_model",
        ),
        command_template=_optional_string_tuple(
            value.get("command_template"),
            label="generation.providers.depthflow.command_template",
        ),
        depth_estimator=_choice(
            value.get("depth_estimator"),
            default="anything2",
            label="generation.providers.depthflow.depth_estimator",
            choices={"anything2", "anything1", "depthpro", "zoedepth", "marigold"},
        ),
        depth_model=_non_empty_string(
            value.get("depth_model"),
            default="small",
            label="generation.providers.depthflow.depth_model",
        ),
        depth_dtype=_choice(
            value.get("depth_dtype"),
            default="uint8",
            label="generation.providers.depthflow.depth_dtype",
            choices={"float64", "float32", "float16", "uint16", "uint8"},
        ),
        depth_command_template=_optional_string_tuple(
            value.get("depth_command_template"),
            label="generation.providers.depthflow.depth_command_template",
        ),
    )


def _float_between(
    value,
    *,
    default: float,
    label: str,
    minimum: float,
    maximum: float,
) -> float:
    if value is None:
        return default
    try:
        parsed = float(value)
    except (TypeError, ValueError) as exc:
        raise SettingsError(f"{label} must be a number between {minimum} and {maximum}") from exc
    if parsed < minimum or parsed > maximum:
        raise SettingsError(f"{label} must be between {minimum} and {maximum}")
    return parsed


def _int_at_least(value, *, default: int | None, label: str, minimum: int) -> int | None:
    if value is None:
        return default
    if isinstance(value, bool):
        raise SettingsError(f"{label} must be an integer greater than or equal to {minimum}")
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise SettingsError(
            f"{label} must be an integer greater than or equal to {minimum}"
        ) from exc
    if parsed < minimum:
        raise SettingsError(f"{label} must be greater than or equal to {minimum}")
    return parsed


def _float_at_least(
    value,
    *,
    default: float | None,
    label: str,
    minimum: float,
) -> float | None:
    if value is None:
        return default
    try:
        parsed = float(value)
    except (TypeError, ValueError) as exc:
        raise SettingsError(f"{label} must be a number greater than or equal to {minimum}") from exc
    if parsed < minimum:
        raise SettingsError(f"{label} must be greater than or equal to {minimum}")
    return parsed


def _db_value(value, *, default: float, label: str) -> float:
    if value is None:
        return default
    if isinstance(value, bool):
        raise SettingsError(f"{label} must be a number")
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise SettingsError(f"{label} must be a number") from exc


def _non_empty_string(value, *, default: str, label: str) -> str:
    if value is None:
        return default
    if not isinstance(value, str) or not value.strip():
        raise SettingsError(f"{label} must be a non-empty string")
    return value.strip()


def _research_llm_ref(value, *, default: str, label: str) -> str:
    ref = _non_empty_string(value, default=default, label=label)
    provider, model = _split_research_model_ref(ref, label=label)
    if provider not in {"openai", "anthropic"}:
        raise SettingsError(f"{label} has unsupported provider: {provider}")
    if not model:
        raise SettingsError(f"{label} must include a model name")
    return ref


def _research_embedding_ref(value, *, default: str, label: str) -> str:
    ref = _non_empty_string(value, default=default, label=label)
    provider, model = _split_research_model_ref(ref, label=label)
    if provider != "openai":
        raise SettingsError(f"{label} must use an OpenAI embedding model")
    if not model:
        raise SettingsError(f"{label} must include an embedding model name")
    return ref


def _split_research_model_ref(value: str, *, label: str) -> tuple[str, str]:
    if "/" in value:
        provider, model = value.split("/", 1)
    elif ":" in value:
        provider, model = value.split(":", 1)
    else:
        raise SettingsError(f"{label} must use provider:model or Provider/model format")
    return provider.strip().lower(), model.strip()


def _planning_model_ref(value, *, default: str | None, label: str) -> str:
    raw = default if value is None else value
    if not isinstance(raw, str) or not raw.strip():
        raise SettingsError(f"{label} must be a non-empty provider:model string")
    ref = raw.strip()
    _split_planning_model_ref(ref, label=label)
    return ref


def _split_planning_model_ref(value: str, *, label: str) -> tuple[str, str]:
    if ":" not in value:
        raise SettingsError(f"{label} must use provider:model format")
    provider, model = value.split(":", 1)
    provider = provider.strip()
    model = model.strip()
    if provider not in {"anthropic", "openai"}:
        raise SettingsError(f"{label} has unsupported provider: {provider}")
    if not model:
        raise SettingsError(f"{label} must include a model after provider:")
    return provider, model


def _optional_non_empty_string(value, *, default: str | None, label: str) -> str | None:
    if value is None:
        return default
    if not isinstance(value, str) or not value.strip():
        raise SettingsError(f"{label} must be a non-empty string when set")
    return value.strip()


def _string_tuple(value, *, label: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        items = [value]
    elif isinstance(value, list):
        items = value
    else:
        raise SettingsError(f"{label} must be a string or list of strings")
    parsed = []
    for item in items:
        if not isinstance(item, str) or not item.strip():
            raise SettingsError(f"{label} must contain only non-empty strings")
        parsed.append(item.strip())
    return tuple(parsed)


def _optional_choice(
    value,
    *,
    default: str | None,
    label: str,
    choices: set[str],
) -> str | None:
    if value is None:
        return default
    if not isinstance(value, str) or value.strip() not in choices:
        return _invalid_choice(label, choices)
    return value.strip()


def _optional_string_tuple(value, *, label: str) -> tuple[str, ...] | None:
    if value is None:
        return None
    if not isinstance(value, list):
        raise SettingsError(f"{label} must be a list of strings when set")
    parsed: list[str] = []
    for index, item in enumerate(value):
        if not isinstance(item, str) or not item.strip():
            raise SettingsError(f"{label}[{index}] must be a non-empty string")
        parsed.append(item.strip())
    if not parsed:
        raise SettingsError(f"{label} must contain at least one argument")
    return tuple(parsed)


def _bool(value, *, default: bool, label: str) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    raise SettingsError(f"{label} must be true or false")


def _optional_bool(value, *, default: bool | None, label: str) -> bool | None:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    raise SettingsError(f"{label} must be true or false")


def _choice(value, *, default: str, label: str, choices: set[str]) -> str:
    if value is None:
        return default
    if not isinstance(value, str) or value not in choices:
        return _invalid_choice(label, choices)
    return value


def _invalid_choice(label: str, choices: set[str]) -> str:
    expected = ", ".join(sorted(choices))
    raise SettingsError(f"{label} must be one of: {expected}")


def _env_var_name(value, *, default: str) -> str:
    if value is None:
        return default
    if not isinstance(value, str) or not value.strip():
        raise SettingsError("environment variable names must be non-empty strings")
    return value.strip()


def _load_dotenv_for_settings(settings_path: Path) -> None:
    candidates: list[Path] = []
    if settings_path.exists():
        candidates.append(settings_path.parent / ".env")
    cwd_env = Path.cwd() / ".env"
    if cwd_env not in candidates:
        candidates.append(cwd_env)
    for dotenv_path in candidates:
        _load_dotenv_file(dotenv_path)


def _load_dotenv_file(path: Path) -> None:
    if not path.exists():
        return
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].strip()
        key, sep, value = line.partition("=")
        if not sep:
            continue
        key = key.strip()
        if not key or key in os.environ:
            continue
        os.environ[key] = _parse_dotenv_value(value.strip())


def _parse_dotenv_value(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
        return value[1:-1]
    return value


class SettingsError(Exception):
    """Raised when a settings file is unparseable or malformed."""
