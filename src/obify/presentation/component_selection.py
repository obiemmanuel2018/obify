from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from obify.presentation.communication import CommunicationJob, SceneCommunicationIntent
from obify.presentation.profiles import FormatProfile


@dataclass(frozen=True)
class ComponentSelection:
    component: str | None
    reason: str
    metadata: dict[str, Any] = field(default_factory=dict)


def select_component_for_job(
    job: CommunicationJob,
    scene: SceneCommunicationIntent,
    profile: FormatProfile,
) -> ComponentSelection:
    """Choose the best stock component for a communication job.

    Format profiles define the default mapping. This selector adds restrained,
    content-aware rules so finance, macro, policy, tech, and general news can
    share the same stock catalog without flattening into one presentation style.
    """

    preferred = profile.preferred_patterns.get(job.type)
    if preferred is None:
        return ComponentSelection(None, "no_profile_pattern")

    if _is_news_like(profile):
        override = _news_override(job, scene, profile, preferred)
        if override is not None:
            return override

    return ComponentSelection(preferred, "profile_preferred_pattern")


def _news_override(
    job: CommunicationJob,
    scene: SceneCommunicationIntent,
    profile: FormatProfile,
    preferred: str,
) -> ComponentSelection | None:
    text = _combined_text(job, scene).lower()
    props = job.props

    if job.type == "market_metric":
        if _has_numeric_series(props) or profile.id in {"market_brief", "earnings_breakdown"}:
            return ComponentSelection(
                "simple_chart",
                "numeric_market_metric",
                {"selector": "news_component_selector_v1"},
            )
        return ComponentSelection(
            "fact_card",
            "single_market_metric",
            {"selector": "news_component_selector_v1"},
        )

    if job.type == "verified_claim" and _looks_location_or_route(text, props):
        return ComponentSelection(
            "map_focus",
            "location_claim",
            {"selector": "news_component_selector_v1"},
        )

    if job.type in {"comparison", "cause_effect"}:
        return ComponentSelection(
            "comparison_card",
            "relationship_or_change",
            {"selector": "news_component_selector_v1"},
        )

    if job.type == "definition":
        return ComponentSelection(
            "fact_card",
            "definition_card",
            {"selector": "news_component_selector_v1"},
        )

    if job.type == "product_feature":
        if _has_comparison_terms(text, props):
            return ComponentSelection(
                "comparison_card",
                "product_comparison",
                {"selector": "news_component_selector_v1"},
            )
        return ComponentSelection(
            "fact_card",
            "product_feature_card",
            {"selector": "news_component_selector_v1"},
        )

    if job.type == "risk_warning":
        if _has_numeric_series(props):
            return ComponentSelection(
                "simple_chart",
                "risk_series",
                {"selector": "news_component_selector_v1"},
            )
        return ComponentSelection(
            "fact_card",
            "risk_signal",
            {"selector": "news_component_selector_v1"},
        )

    if job.type == "chart" and not _has_numeric_series(props):
        return ComponentSelection(
            preferred,
            "chart_without_series",
            {"selector": "news_component_selector_v1"},
        )

    return None


def _is_news_like(profile: FormatProfile) -> bool:
    return profile.content_mode in {"news", "review"} or profile.id in {
        "reported_update",
        "breaking_update",
        "macro_explainer",
        "market_brief",
        "earnings_breakdown",
        "policy_analysis",
        "geopolitical_brief",
        "tech_review",
    }


def _combined_text(job: CommunicationJob, scene: SceneCommunicationIntent) -> str:
    parts = [
        scene.purpose or "",
        job.text or "",
        job.anchor or "",
        _string_values(job.props),
        _string_values(job.metadata),
    ]
    return " ".join(part for part in parts if part)


def _string_values(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        return " ".join(_string_values(item) for item in value.values())
    if isinstance(value, (list, tuple)):
        return " ".join(_string_values(item) for item in value)
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    return ""


def _has_numeric_series(props: dict[str, Any]) -> bool:
    items = props.get("items")
    if isinstance(items, list):
        numeric_count = sum(1 for item in items if _contains_number(item))
        if numeric_count >= 2:
            return True
    values = props.get("values")
    if isinstance(values, list):
        numeric_count = sum(1 for item in values if _contains_number(item))
        if numeric_count >= 2:
            return True
    return False


def _contains_number(value: Any) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, (int, float)):
        return True
    if isinstance(value, str):
        return any(character.isdigit() for character in value)
    if isinstance(value, dict):
        return any(_contains_number(item) for item in value.values())
    return False


def _looks_location_or_route(text: str, props: dict[str, Any]) -> bool:
    if any(key in props for key in ("location", "lat", "lng", "route", "map")):
        return True
    return any(
        term in text
        for term in (
            "route",
            "border",
            "city",
            "country",
            "location",
            "map",
            "port",
            "airport",
            "region",
        )
    )


def _has_comparison_terms(text: str, props: dict[str, Any]) -> bool:
    if _has_numeric_series(props):
        return True
    if isinstance(props.get("items"), list) and len(props["items"]) >= 2:
        return True
    return any(term in text for term in (" vs ", "versus", "compared", "before", "after"))
