from __future__ import annotations

from dataclasses import dataclass

from obify.editorial.models import ContentProfile, FormatProfile


class ProfileError(ValueError):
    pass


CONTENT_PROFILES = (
    ContentProfile(
        id="documentary",
        research_policy="optional",
        editorial_contract="narrative",
        verification_policy="source_sensitive",
        presentation_catalog="documentary",
        media_policy="immersive",
        audio_policy="cinematic_restrained",
    ),
    ContentProfile(
        id="storytelling",
        research_policy="optional",
        editorial_contract="narrative",
        verification_policy="source_sensitive",
        presentation_catalog="documentary",
        media_policy="expressive",
        audio_policy="cinematic",
    ),
    ContentProfile(
        id="fictional",
        research_policy="disabled",
        editorial_contract="fictional_narrative",
        verification_policy="internal_consistency",
        presentation_catalog="documentary",
        media_policy="generated_allowed",
        audio_policy="cinematic",
    ),
    ContentProfile(
        id="news",
        research_policy="required",
        editorial_contract="reported",
        verification_policy="cited_claims",
        presentation_catalog="news",
        media_policy="source_first",
        audio_policy="editorial_clean",
    ),
)

FORMAT_PROFILES = (
    FormatProfile(
        id="long_form_narrative",
        structure=("hook", "development", "turning_points", "resolution"),
    ),
    FormatProfile(
        id="reported_update",
        structure=("headline", "verified_facts", "context", "current_status"),
    ),
    FormatProfile(
        id="explainer",
        structure=("question", "background", "evidence", "implications"),
    ),
    FormatProfile(
        id="recap",
        structure=("result", "key_moments", "context", "next_step"),
    ),
    FormatProfile(
        id="timeline",
        structure=("headline", "chronology", "current_state"),
    ),
)


@dataclass(frozen=True)
class ProfileRegistry:
    content_profiles: tuple[ContentProfile, ...] = CONTENT_PROFILES
    format_profiles: tuple[FormatProfile, ...] = FORMAT_PROFILES

    def content(self, profile_id: str) -> ContentProfile:
        match = next((item for item in self.content_profiles if item.id == profile_id), None)
        if match is None:
            raise ProfileError(f"unknown content profile: {profile_id!r}")
        return match

    def format(self, profile_id: str) -> FormatProfile:
        match = next((item for item in self.format_profiles if item.id == profile_id), None)
        if match is None:
            raise ProfileError(f"unknown format profile: {profile_id!r}")
        return match


def default_profile_registry() -> ProfileRegistry:
    return ProfileRegistry()


def resolve_request_profiles(
    request,
    *,
    registry: ProfileRegistry | None = None,
) -> tuple[ContentProfile, FormatProfile]:
    selected = registry or default_profile_registry()
    content = selected.content(request.content_mode)
    format_profile = selected.format(request.format_profile)
    if content.research_policy == "required" and not _has_text(request.reporting_cutoff):
        raise ProfileError(
            f"content profile {content.id!r} requires reporting_cutoff"
        )
    return content, format_profile


def _has_text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())
