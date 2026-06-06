from __future__ import annotations

from dataclasses import dataclass, replace

from obify.editorial.models import ContentProfile, FormatProfile


class ProfileError(ValueError):
    pass


CHARACTER_POLICIES = (
    "disabled",
    "allowed",
    "required",
    "presenter_only",
    "person_led",
)

CONTENT_PROFILES = (
    ContentProfile(
        id="documentary",
        research_policy="optional",
        editorial_contract="narrative",
        verification_policy="source_sensitive",
        media_policy="immersive",
        audio_policy="cinematic_restrained",
        character_policy="allowed",
    ),
    ContentProfile(
        id="storytelling",
        research_policy="optional",
        editorial_contract="narrative",
        verification_policy="source_sensitive",
        media_policy="expressive",
        audio_policy="cinematic",
        character_policy="required",
    ),
    ContentProfile(
        id="fictional",
        research_policy="disabled",
        editorial_contract="fictional_narrative",
        verification_policy="internal_consistency",
        media_policy="generated_allowed",
        audio_policy="cinematic",
        character_policy="required",
    ),
    ContentProfile(
        id="news",
        research_policy="required",
        editorial_contract="reported",
        verification_policy="cited_claims",
        media_policy="source_first",
        audio_policy="editorial_clean",
        character_policy="disabled",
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
        id="market_explainer",
        structure=("market_move", "drivers", "evidence", "audience_impact"),
    ),
    FormatProfile(
        id="macro",
        structure=("headline_signal", "policy_or_data_context", "evidence", "outlook"),
    ),
    FormatProfile(
        id="tech_review",
        structure=("use_case", "test_evidence", "tradeoffs", "verdict"),
    ),
    FormatProfile(
        id="educational_explainer",
        structure=("question", "concept", "example", "takeaway"),
    ),
    FormatProfile(
        id="sports_report",
        structure=("result_or_moment", "key_sequence", "context", "next_step"),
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
    character_policy = _request_character_policy(request) or content.character_policy
    _validate_character_policy(character_policy)
    content = replace(content, character_policy=character_policy)
    if content.research_policy == "required" and not _has_text(request.reporting_cutoff):
        raise ProfileError(
            f"content profile {content.id!r} requires reporting_cutoff"
        )
    return content, format_profile


def resolve_character_policy(request, *, registry: ProfileRegistry | None = None) -> str:
    selected = registry or default_profile_registry()
    content = selected.content(request.content_mode)
    policy = _request_character_policy(request) or content.character_policy
    _validate_character_policy(policy)
    return policy


def _has_text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _request_character_policy(request) -> str | None:
    value = getattr(request, "character_policy", None)
    return value.strip() if isinstance(value, str) and value.strip() else None


def _validate_character_policy(policy: str) -> None:
    if policy not in CHARACTER_POLICIES:
        raise ProfileError(f"unknown character policy: {policy!r}")
