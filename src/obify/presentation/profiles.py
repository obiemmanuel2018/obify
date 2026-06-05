from __future__ import annotations

from dataclasses import dataclass, field
from importlib.resources import files
from pathlib import Path
from typing import Any, Literal

import yaml

from obify.presentation.communication import COMMUNICATION_JOB_TYPES, CommunicationJobType


class FormatProfileError(ValueError):
    pass


SceneDensity = Literal["low", "medium", "high"]


@dataclass(frozen=True)
class TextLimits:
    headline: int = 72
    source_context: int = 90
    fact_value: int = 42
    label: int = 90
    quote: int = 160

    def __post_init__(self) -> None:
        for name, value in self.to_dict().items():
            _require_positive_int(value, f"text limit {name}")

    def to_dict(self) -> dict[str, int]:
        return {
            "headline": self.headline,
            "source_context": self.source_context,
            "fact_value": self.fact_value,
            "label": self.label,
            "quote": self.quote,
        }


@dataclass(frozen=True)
class LayoutRules:
    no_secondary_headline_over_primary: bool = True
    no_bottom_overlay_over_headline: bool = True
    require_source_for_verified_claim: bool = True
    one_active_overlay: bool = True

    def to_dict(self) -> dict[str, bool]:
        return {
            "no_secondary_headline_over_primary": self.no_secondary_headline_over_primary,
            "no_bottom_overlay_over_headline": self.no_bottom_overlay_over_headline,
            "require_source_for_verified_claim": self.require_source_for_verified_claim,
            "one_active_overlay": self.one_active_overlay,
        }


@dataclass(frozen=True)
class FormatProfile:
    """Presentation policy for a repeatable video format."""

    id: str
    content_mode: str
    max_active_overlays: int = 1
    max_scene_density: SceneDensity = "medium"
    allowed_jobs: tuple[CommunicationJobType, ...] = ()
    preferred_jobs_per_scene: int = 2
    preferred_patterns: dict[str, str] = field(default_factory=dict)
    text_limits: TextLimits = field(default_factory=TextLimits)
    layout_rules: LayoutRules = field(default_factory=LayoutRules)
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _require_text(self.id, "format profile id")
        _require_text(self.content_mode, f"format profile {self.id!r} content_mode")
        _require_positive_int(
            self.max_active_overlays,
            f"format profile {self.id!r} max_active_overlays",
        )
        if self.max_scene_density not in {"low", "medium", "high"}:
            raise FormatProfileError(
                f"unsupported format profile {self.id!r} max_scene_density: "
                f"{self.max_scene_density!r}"
            )
        _require_positive_int(
            self.preferred_jobs_per_scene,
            f"format profile {self.id!r} preferred_jobs_per_scene",
        )
        _require_unique_allowed_jobs(self.allowed_jobs, self.id)
        for job_type, pattern in self.preferred_patterns.items():
            _require_text(job_type, f"format profile {self.id!r} preferred pattern job")
            if job_type not in COMMUNICATION_JOB_TYPES:
                raise FormatProfileError(
                    f"format profile {self.id!r} references unknown job type: {job_type!r}"
                )
            _require_text(pattern, f"format profile {self.id!r} preferred pattern")

    def allows_job(self, job_type: str) -> bool:
        return job_type in self.allowed_jobs

    def to_dict(self) -> dict[str, Any]:
        data = {
            "id": self.id,
            "content_mode": self.content_mode,
            "max_active_overlays": self.max_active_overlays,
            "max_scene_density": self.max_scene_density,
            "allowed_jobs": list(self.allowed_jobs),
            "preferred_jobs_per_scene": self.preferred_jobs_per_scene,
            "preferred_patterns": dict(self.preferred_patterns),
            "text_limits": self.text_limits.to_dict(),
            "layout_rules": self.layout_rules.to_dict(),
            "metadata": self.metadata,
        }
        if not self.preferred_patterns:
            data.pop("preferred_patterns")
        if not self.metadata:
            data.pop("metadata")
        return data


@dataclass(frozen=True)
class FormatProfileCatalog:
    profiles: tuple[FormatProfile, ...]

    def __post_init__(self) -> None:
        seen: set[str] = set()
        for profile in self.profiles:
            if profile.id in seen:
                raise FormatProfileError(f"duplicate format profile id: {profile.id!r}")
            seen.add(profile.id)

    def profile(self, profile_id: str) -> FormatProfile | None:
        return next((item for item in self.profiles if item.id == profile_id), None)

    def profiles_for_content_mode(self, content_mode: str) -> tuple[FormatProfile, ...]:
        return tuple(item for item in self.profiles if item.content_mode == content_mode)


def load_format_profiles(path: Path) -> FormatProfileCatalog:
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise FormatProfileError(f"could not read format profiles: {path}") from exc
    except yaml.YAMLError as exc:
        raise FormatProfileError(f"invalid format profile YAML: {path}") from exc
    return format_profile_catalog_from_dict(raw, source=str(path))


def load_builtin_format_profiles(name: str = "news") -> FormatProfileCatalog:
    if not name or not all(character.isalnum() or character in {"-", "_"} for character in name):
        raise FormatProfileError(f"invalid built-in format profile catalog name: {name!r}")
    resource = files("obify.presentation.profile_catalogs").joinpath(f"{name}.yaml")
    try:
        raw = yaml.safe_load(resource.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise FormatProfileError(f"unknown built-in format profile catalog: {name!r}") from exc
    except yaml.YAMLError as exc:
        raise FormatProfileError(
            f"invalid built-in format profile catalog YAML: {name!r}"
        ) from exc
    return format_profile_catalog_from_dict(raw, source=f"built-in profile catalog {name!r}")


def format_profile_catalog_from_dict(
    data: Any,
    *,
    source: str = "format profile catalog",
) -> FormatProfileCatalog:
    if not isinstance(data, dict):
        raise FormatProfileError(f"{source} must be a mapping")
    return FormatProfileCatalog(
        profiles=tuple(
            _profile_from_dict(item, source=source)
            for item in _list_of_mappings(data.get("profiles"), "profiles", source=source)
        )
    )


def _profile_from_dict(data: dict[str, Any], *, source: str) -> FormatProfile:
    return FormatProfile(
        id=_required_text(data, "id", source=source),
        content_mode=_required_text(data, "content_mode", source=source),
        max_active_overlays=_positive_int(
            data.get("max_active_overlays", 1),
            "max_active_overlays",
            source=source,
        ),
        max_scene_density=_optional_text(
            data.get("max_scene_density", "medium"),
            "max_scene_density",
            source=source,
        ),
        allowed_jobs=_job_tuple(data.get("allowed_jobs", []), source=source),
        preferred_jobs_per_scene=_positive_int(
            data.get("preferred_jobs_per_scene", 2),
            "preferred_jobs_per_scene",
            source=source,
        ),
        preferred_patterns=_string_mapping(
            data.get("preferred_patterns", {}),
            "preferred_patterns",
            source=source,
        ),
        text_limits=_text_limits_from_dict(
            _mapping(data.get("text_limits", {}), "text_limits", source=source),
        ),
        layout_rules=_layout_rules_from_dict(
            _mapping(data.get("layout_rules", {}), "layout_rules", source=source),
        ),
        metadata=_mapping(data.get("metadata", {}), "metadata", source=source),
    )


def _text_limits_from_dict(data: dict[str, Any]) -> TextLimits:
    defaults = TextLimits()
    raw = defaults.to_dict()
    for key, value in data.items():
        if key not in raw:
            raise FormatProfileError(f"unknown text limit: {key!r}")
        raw[key] = _require_positive_int(value, f"text limit {key}")
    return TextLimits(**raw)


def _layout_rules_from_dict(data: dict[str, Any]) -> LayoutRules:
    raw = LayoutRules().to_dict()
    for key, value in data.items():
        if key not in raw:
            raise FormatProfileError(f"unknown layout rule: {key!r}")
        if not isinstance(value, bool):
            raise FormatProfileError(f"layout rule {key} must be a boolean")
        raw[key] = value
    return LayoutRules(**raw)


def _list_of_mappings(value: Any, field_name: str, *, source: str) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        raise FormatProfileError(f"{source} {field_name} must be a list")
    if not all(isinstance(item, dict) for item in value):
        raise FormatProfileError(f"{source} {field_name} entries must be mappings")
    return value


def _mapping(value: Any, field_name: str, *, source: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise FormatProfileError(f"{source} {field_name} must be a mapping")
    return value


def _required_text(data: dict[str, Any], field_name: str, *, source: str) -> str:
    value = data.get(field_name)
    if not isinstance(value, str) or not value.strip():
        raise FormatProfileError(f"{source} {field_name} must be a non-empty string")
    return value


def _optional_text(value: Any, field_name: str, *, source: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise FormatProfileError(f"{source} {field_name} must be a non-empty string")
    return value


def _positive_int(value: Any, field_name: str, *, source: str) -> int:
    try:
        return _require_positive_int(value, f"{source} {field_name}")
    except FormatProfileError:
        raise


def _require_positive_int(value: Any, field_name: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        raise FormatProfileError(f"{field_name} must be a positive integer")
    return value


def _job_tuple(value: Any, *, source: str) -> tuple[CommunicationJobType, ...]:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise FormatProfileError(f"{source} allowed_jobs must be a list of strings")
    for item in value:
        if item not in COMMUNICATION_JOB_TYPES:
            raise FormatProfileError(f"{source} allowed_jobs references unknown job: {item!r}")
    return tuple(value)  # type: ignore[return-value]


def _string_mapping(value: Any, field_name: str, *, source: str) -> dict[str, str]:
    if not isinstance(value, dict):
        raise FormatProfileError(f"{source} {field_name} must be a mapping")
    result: dict[str, str] = {}
    for key, item in value.items():
        if not isinstance(key, str) or not key.strip():
            raise FormatProfileError(f"{source} {field_name} keys must be strings")
        if not isinstance(item, str) or not item.strip():
            raise FormatProfileError(f"{source} {field_name}.{key} must be a string")
        result[key] = item
    return result


def _require_text(value: str, field_name: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise FormatProfileError(f"{field_name} must be a non-empty string")


def _require_unique_allowed_jobs(jobs: tuple[str, ...], profile_id: str) -> None:
    seen: set[str] = set()
    for job in jobs:
        _require_text(job, f"format profile {profile_id!r} allowed job")
        if job not in COMMUNICATION_JOB_TYPES:
            raise FormatProfileError(
                f"format profile {profile_id!r} references unknown job: {job!r}"
            )
        if job in seen:
            raise FormatProfileError(
                f"format profile {profile_id!r} contains duplicate allowed job: {job!r}"
            )
        seen.add(job)
