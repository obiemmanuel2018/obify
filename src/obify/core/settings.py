from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml


@dataclass(frozen=True)
class FFmpegSettings:
    exe: str | None = None  # None means use "ffmpeg" from PATH


@dataclass(frozen=True)
class RendererSettings:
    default: str = "ffmpeg"


@dataclass(frozen=True)
class AgentApiKeyEnvSettings:
    openai: str = "OPENAI_API_KEY"
    anthropic: str = "ANTHROPIC_API_KEY"


@dataclass(frozen=True)
class AgentSettings:
    model: str = "anthropic:claude-sonnet-4-6"
    api_key_env: AgentApiKeyEnvSettings = field(default_factory=AgentApiKeyEnvSettings)


@dataclass(frozen=True)
class ManifestModelSettings:
    episode_analysis: str | None = None
    shot_plan: str | None = None
    music_plan: str | None = None


@dataclass(frozen=True)
class ManifestSettings:
    asset_coverage: str = "flexible"
    min_fit_score: float = 0.8
    models: ManifestModelSettings = field(default_factory=ManifestModelSettings)


@dataclass(frozen=True)
class ElevenLabsProviderSettings:
    api_key_env: str = "ELEVENLABS_API_KEY"
    base_url: str = "https://api.elevenlabs.io"
    voice_id: str = "JBFqnCBsd6RMkjVDRZzb"
    model_id: str = "eleven_multilingual_v2"


@dataclass(frozen=True)
class GenerationProviderSettings:
    elevenlabs: ElevenLabsProviderSettings = field(default_factory=ElevenLabsProviderSettings)


@dataclass(frozen=True)
class GenerationSettings:
    providers: GenerationProviderSettings = field(default_factory=GenerationProviderSettings)


def _default_content_root() -> Path:
    return Path.home() / "obify" / "content"


@dataclass(frozen=True)
class Settings:
    content_root: Path = field(default_factory=_default_content_root)
    renderer: RendererSettings = field(default_factory=RendererSettings)
    ffmpeg: FFmpegSettings = field(default_factory=FFmpegSettings)
    agent: AgentSettings = field(default_factory=AgentSettings)
    manifest: ManifestSettings = field(default_factory=ManifestSettings)
    generation: GenerationSettings = field(default_factory=GenerationSettings)
    whisper_cache_dir: Path | None = None
    agent_cache_dir: Path | None = None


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
        agent = AgentSettings(
            model="anthropic:claude-sonnet-4-6",
        )
        return Settings(agent=agent)
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as e:
        raise SettingsError(f"could not parse {path}: {e}") from e
    if not isinstance(raw, dict):
        raise SettingsError(f"{path}: top-level must be a mapping, got {type(raw).__name__}")

    cr = raw.get("content_root")
    rd = raw.get("renderer", {}) or {}
    fm = raw.get("ffmpeg", {}) or {}
    ag = raw.get("agent", {}) or {}
    mf = raw.get("manifest", {}) or {}
    gn = raw.get("generation", {}) or {}
    if not isinstance(ag, dict):
        raise SettingsError("agent must be a mapping")
    if "api_key" in ag:
        raise SettingsError(
            "agent.api_key is not supported; store secrets in .env and configure agent.api_key_env"
        )
    agent_api_key_env = _agent_api_key_env_settings(ag.get("api_key_env", {}) or {})

    agent = AgentSettings(
        model=ag.get("model", "anthropic:claude-sonnet-4-6"),
        api_key_env=agent_api_key_env,
    )

    if not isinstance(mf, dict):
        raise SettingsError("manifest must be a mapping")
    manifest_min_fit_score = _manifest_min_fit_score(mf.get("min_fit_score", 0.8))
    manifest_models = _manifest_model_settings(mf.get("models", {}) or {})
    generation = _generation_settings(gn)

    return Settings(
        content_root=Path(cr).expanduser() if cr else _default_content_root(),
        renderer=RendererSettings(default=rd.get("default", "ffmpeg")),
        ffmpeg=FFmpegSettings(exe=fm.get("exe")),
        agent=agent,
        manifest=ManifestSettings(
            asset_coverage=mf.get("asset_coverage", "flexible"),
            min_fit_score=manifest_min_fit_score,
            models=manifest_models,
        ),
        generation=generation,
    )


def _manifest_min_fit_score(value) -> float:
    try:
        score = float(value)
    except (TypeError, ValueError) as exc:
        raise SettingsError("manifest.min_fit_score must be a number between 0.0 and 1.0") from exc
    if score < 0.0 or score > 1.0:
        raise SettingsError("manifest.min_fit_score must be between 0.0 and 1.0")
    return score


def _manifest_model_settings(value) -> ManifestModelSettings:
    if not isinstance(value, dict):
        raise SettingsError("manifest.models must be a mapping")
    allowed = {"episode_analysis", "shot_plan", "music_plan"}
    unknown = sorted(set(value) - allowed)
    if unknown:
        raise SettingsError(
            "manifest.models contains unsupported stage(s): "
            + ", ".join(unknown)
        )
    return ManifestModelSettings(
        episode_analysis=_optional_model(value.get("episode_analysis")),
        shot_plan=_optional_model(value.get("shot_plan")),
        music_plan=_optional_model(value.get("music_plan")),
    )


def _optional_model(value) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise SettingsError("manifest.models values must be non-empty strings")
    return value.strip()


def _generation_settings(value) -> GenerationSettings:
    if not isinstance(value, dict):
        raise SettingsError("generation must be a mapping")
    allowed = {"providers", "defaults"}
    unknown = sorted(set(value) - allowed)
    if unknown:
        raise SettingsError(
            "generation contains unsupported key(s): "
            + ", ".join(unknown)
        )
    providers = value.get("providers", {}) or {}
    if not isinstance(providers, dict):
        raise SettingsError("generation.providers must be a mapping")
    allowed_providers = {"elevenlabs"}
    unknown_providers = sorted(set(providers) - allowed_providers)
    if unknown_providers:
        raise SettingsError(
            "generation.providers contains unsupported provider(s): "
            + ", ".join(unknown_providers)
        )
    return GenerationSettings(
        providers=GenerationProviderSettings(
            elevenlabs=_elevenlabs_provider_settings(providers.get("elevenlabs", {}) or {}),
        )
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
            default="eleven_multilingual_v2",
            label="generation.providers.elevenlabs.model_id",
        ),
    )


def _non_empty_string(value, *, default: str, label: str) -> str:
    if value is None:
        return default
    if not isinstance(value, str) or not value.strip():
        raise SettingsError(f"{label} must be a non-empty string")
    return value.strip()


def _agent_api_key_env_settings(value) -> AgentApiKeyEnvSettings:
    if not isinstance(value, dict):
        raise SettingsError("agent.api_key_env must be a mapping")
    allowed = {"openai", "anthropic"}
    unknown = sorted(set(value) - allowed)
    if unknown:
        raise SettingsError(
            "agent.api_key_env contains unsupported provider(s): "
            + ", ".join(unknown)
        )
    return AgentApiKeyEnvSettings(
        openai=_env_var_name(value.get("openai"), default="OPENAI_API_KEY"),
        anthropic=_env_var_name(value.get("anthropic"), default="ANTHROPIC_API_KEY"),
    )


def _env_var_name(value, *, default: str) -> str:
    if value is None:
        return default
    if not isinstance(value, str) or not value.strip():
        raise SettingsError("agent.api_key_env values must be non-empty strings")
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


def agent_api_key_from_env(
    model: str,
    api_key_env: AgentApiKeyEnvSettings | None = None,
) -> str | None:
    api_key_env = api_key_env or AgentApiKeyEnvSettings()
    provider = model.split(":", 1)[0].lower() if ":" in model else ""
    if provider == "openai":
        return os.environ.get(api_key_env.openai)
    if provider == "anthropic" or model.lower().startswith("claude"):
        return os.environ.get(api_key_env.anthropic)
    return os.environ.get(api_key_env.anthropic) or os.environ.get(api_key_env.openai)


class SettingsError(Exception):
    """Raised when a settings file is unparseable or malformed."""
