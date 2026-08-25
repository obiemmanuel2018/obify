"""Minimal runtime settings for the V2-only Obify application."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from obify.app.credentials import CredentialStore, CredentialStoreError, provider_credential_name


class SettingsError(ValueError):
    """Raised when the V2 settings file is invalid."""


@dataclass(frozen=True)
class FFmpegSettings:
    exe: str | None = None
    temp_dir: Path | None = None


@dataclass(frozen=True)
class FalSettings:
    api_key: str | None = None


@dataclass(frozen=True)
class ElevenLabsSettings:
    api_key: str | None = None


@dataclass(frozen=True)
class OpenAISettings:
    api_key: str | None = None


@dataclass(frozen=True)
class AnthropicSettings:
    api_key: str | None = None


@dataclass(frozen=True)
class TavilySettings:
    api_key: str | None = None


@dataclass(frozen=True)
class YouTubePublicSettings:
    api_key: str | None = field(default=None, repr=False)
    search_request_limit: int = 100
    data_request_limit: int = 1_000
    record_ttl_days: int = 30
    max_results_per_query: int = 25
    max_pages_per_query: int = 1
    approval_path: Path | None = None


@dataclass(frozen=True)
class YouTubeOwnerSettings:
    client_secrets_file: Path | None = None
    lookback_days: int = 90
    reporting_lag_days: int = 2
    max_videos: int = 500


@dataclass(frozen=True)
class YouTubeSettings:
    max_retries: int = 3
    owner: YouTubeOwnerSettings = field(default_factory=YouTubeOwnerSettings)
    public: YouTubePublicSettings = field(default_factory=YouTubePublicSettings)


@dataclass(frozen=True)
class ProviderSettings:
    fal: FalSettings = field(default_factory=FalSettings)
    elevenlabs: ElevenLabsSettings = field(default_factory=ElevenLabsSettings)
    openai: OpenAISettings = field(default_factory=OpenAISettings)
    anthropic: AnthropicSettings = field(default_factory=AnthropicSettings)
    tavily: TavilySettings = field(default_factory=TavilySettings)


@dataclass(frozen=True)
class Settings:
    content_root: Path = field(default_factory=lambda: Path.home() / "obify" / "content")
    ffmpeg: FFmpegSettings = field(default_factory=FFmpegSettings)
    providers: ProviderSettings = field(default_factory=ProviderSettings)
    youtube: YouTubeSettings = field(default_factory=YouTubeSettings)


def default_settings_path() -> Path:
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
    path = path or default_settings_path()
    try:
        exists = path.exists()
    except OSError:
        # A user-level default path can be inaccessible in sandboxed or managed
        # environments; V2 remains usable with its self-contained defaults.
        return Settings()
    if not exists:
        return Settings()
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        raise SettingsError(f"could not parse {path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise SettingsError(f"{path}: top-level must be a mapping")
    # Existing installations may still contain retired V1 configuration blocks.
    # V2 deliberately reads only the runtime fields it owns during cutover.
    return Settings(
        content_root=_path(raw.get("content_root"), default=Settings().content_root),
        ffmpeg=_ffmpeg_settings(raw.get("ffmpeg") or {}),
        providers=_provider_settings(raw.get("providers") or {}),
        youtube=_youtube_settings(raw.get("youtube") or {}),
    )


def _ffmpeg_settings(raw: object) -> FFmpegSettings:
    if not isinstance(raw, dict):
        raise SettingsError("ffmpeg must be a mapping")
    unknown = sorted(set(raw) - {"exe", "temp_dir"})
    if unknown:
        raise SettingsError("ffmpeg contains unsupported key(s): " + ", ".join(unknown))
    return FFmpegSettings(
        exe=_optional_string(raw.get("exe"), "ffmpeg.exe"),
        temp_dir=_optional_path(raw.get("temp_dir")),
    )


def _youtube_settings(raw: object) -> YouTubeSettings:
    if not isinstance(raw, dict):
        raise SettingsError("youtube must be a mapping")
    # Accept retired private-sync keys as ignored input so existing settings
    # continue to load after the feature removal.
    unknown = sorted(
        set(raw)
        - {
            "public",
            "owner",
            "quota_limit",
            "max_retries",
            "lookback_days",
            "include_traffic_sources",
        }
    )
    if unknown:
        raise SettingsError("youtube contains unsupported key(s): " + ", ".join(unknown))
    return YouTubeSettings(
        max_retries=_non_negative_int(
            raw.get("max_retries"),
            default=3,
            label="youtube.max_retries",
        ),
        public=_youtube_public_settings(raw.get("public") or {}),
        owner=_youtube_owner_settings(raw.get("owner") or {}),
    )


def _youtube_owner_settings(raw: object) -> YouTubeOwnerSettings:
    if not isinstance(raw, dict):
        raise SettingsError("youtube.owner must be a mapping")
    unknown = sorted(
        set(raw)
        - {
            "client_secrets_file",
            "lookback_days",
            "reporting_lag_days",
            "max_videos",
        }
    )
    if unknown:
        raise SettingsError("youtube.owner contains unsupported key(s): " + ", ".join(unknown))
    client_secrets_file = _optional_path(raw.get("client_secrets_file"))
    environment_path = os.environ.get("OBIFY_YOUTUBE_OAUTH_CLIENT_SECRETS")
    if environment_path is not None:
        client_secrets_file = _path(environment_path, default=Path())
    lookback_days = _positive_int(
        raw.get("lookback_days"),
        default=90,
        label="youtube.owner.lookback_days",
    )
    if lookback_days > 3650:
        raise SettingsError("youtube.owner.lookback_days must not exceed 3650")
    reporting_lag_days = _non_negative_int(
        raw.get("reporting_lag_days"),
        default=2,
        label="youtube.owner.reporting_lag_days",
    )
    if reporting_lag_days > 30:
        raise SettingsError("youtube.owner.reporting_lag_days must not exceed 30")
    max_videos = _positive_int(
        raw.get("max_videos"),
        default=500,
        label="youtube.owner.max_videos",
    )
    if max_videos > 5000:
        raise SettingsError("youtube.owner.max_videos must not exceed 5000")
    return YouTubeOwnerSettings(
        client_secrets_file=client_secrets_file,
        lookback_days=lookback_days,
        reporting_lag_days=reporting_lag_days,
        max_videos=max_videos,
    )


def _youtube_public_settings(raw: object) -> YouTubePublicSettings:
    if not isinstance(raw, dict):
        raise SettingsError("youtube.public must be a mapping")
    unknown = sorted(
        set(raw)
        - {
            "api_key",
            "search_request_limit",
            "data_request_limit",
            "record_ttl_days",
            "max_results_per_query",
            "max_pages_per_query",
            "approval_path",
        }
    )
    if unknown:
        raise SettingsError("youtube.public contains unsupported key(s): " + ", ".join(unknown))
    api_key = _optional_string(raw.get("api_key"), "youtube.public.api_key")
    environment_key = os.environ.get("OBIFY_YOUTUBE_PUBLIC_API_KEY")
    if environment_key is not None:
        api_key = _optional_string(environment_key, "OBIFY_YOUTUBE_PUBLIC_API_KEY")
    record_ttl_days = _positive_int(
        raw.get("record_ttl_days"), default=30, label="youtube.public.record_ttl_days"
    )
    if record_ttl_days > 30:
        raise SettingsError("youtube.public.record_ttl_days must not exceed 30")
    max_results = _positive_int(
        raw.get("max_results_per_query"),
        default=25,
        label="youtube.public.max_results_per_query",
    )
    if max_results > 50:
        raise SettingsError("youtube.public.max_results_per_query must not exceed 50")
    max_pages = _positive_int(
        raw.get("max_pages_per_query"),
        default=1,
        label="youtube.public.max_pages_per_query",
    )
    if max_pages > 10:
        raise SettingsError("youtube.public.max_pages_per_query must not exceed 10")
    return YouTubePublicSettings(
        api_key=api_key,
        search_request_limit=_positive_int(
            raw.get("search_request_limit"),
            default=100,
            label="youtube.public.search_request_limit",
        ),
        data_request_limit=_positive_int(
            raw.get("data_request_limit"),
            default=1_000,
            label="youtube.public.data_request_limit",
        ),
        record_ttl_days=record_ttl_days,
        max_results_per_query=max_results,
        max_pages_per_query=max_pages,
        approval_path=_optional_path(raw.get("approval_path")),
    )


def _provider_settings(raw: object) -> ProviderSettings:
    if not isinstance(raw, dict):
        raise SettingsError("providers must be a mapping")
    unknown = sorted(set(raw) - {"fal", "elevenlabs", "openai", "anthropic", "tavily"})
    if unknown:
        raise SettingsError("providers contains unsupported key(s): " + ", ".join(unknown))
    return ProviderSettings(
        fal=FalSettings(api_key=_provider_key(raw.get("fal") or {}, "providers.fal", "fal")),
        elevenlabs=ElevenLabsSettings(
            api_key=_provider_key(raw.get("elevenlabs") or {}, "providers.elevenlabs", "elevenlabs")
        ),
        openai=OpenAISettings(api_key=_provider_key(raw.get("openai") or {}, "providers.openai", "openai")),
        anthropic=AnthropicSettings(
            api_key=_provider_key(raw.get("anthropic") or {}, "providers.anthropic", "anthropic")
        ),
        tavily=TavilySettings(api_key=_provider_key(raw.get("tavily") or {}, "providers.tavily", "tavily")),
    )


def _provider_key(raw: object, label: str, provider: str) -> str | None:
    if not isinstance(raw, dict):
        raise SettingsError(f"{label} must be a mapping")
    unknown = sorted(set(raw) - {"api_key"})
    if unknown:
        raise SettingsError(f"{label} contains unsupported key(s): " + ", ".join(unknown))
    legacy_value = _optional_string(raw.get("api_key"), f"{label}.api_key")
    try:
        vault_value = CredentialStore().get(provider_credential_name(provider))
    except CredentialStoreError:
        # Development and legacy CLI installs remain usable until the signed runtime has installed
        # the OS-vault backend and imported the creator's provider credentials.
        vault_value = None
    return vault_value or legacy_value


def _path(value: object, *, default: Path) -> Path:
    if value is None:
        return default
    if not isinstance(value, str) or not value.strip():
        raise SettingsError("path settings must be non-empty strings")
    return Path(value).expanduser()


def _optional_path(value: object) -> Path | None:
    return None if value is None else _path(value, default=Path())


def _optional_string(value: object, label: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise SettingsError(f"{label} must be a non-empty string")
    return value.strip()


def _positive_int(value: object, *, default: int, label: str) -> int:
    result = _non_negative_int(value, default=default, label=label)
    if result < 1:
        raise SettingsError(f"{label} must be at least 1")
    return result


def _non_negative_int(value: object, *, default: int, label: str) -> int:
    if value is None:
        return default
    if not isinstance(value, int) or value < 0:
        raise SettingsError(f"{label} must be a non-negative integer")
    return value
