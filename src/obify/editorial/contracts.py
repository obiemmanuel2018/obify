from __future__ import annotations

from dataclasses import asdict
from typing import Any

from obify.editorial.profiles import resolve_character_policy, resolve_request_profiles


def role_editorial_policy(role: str, request) -> dict[str, Any]:
    content, format_profile = resolve_request_profiles(request)
    return {
        "content_profile": asdict(content),
        "format_profile": asdict(format_profile),
        "character_policy": resolve_character_policy(request),
        "role_guidance": _role_guidance(role, content.id),
    }


def role_research_context(role: str, request) -> dict[str, Any] | None:
    dossier = request.research_dossier
    if not isinstance(dossier, dict):
        return None
    keys = _DOSSIER_KEYS_BY_ROLE.get(role, ())
    selected = {key: dossier[key] for key in keys if key in dossier}
    return selected or None


_DOSSIER_KEYS_BY_ROLE = {
    "producer": (
        "version",
        "request",
        "report",
        "sources",
        "claims",
        "open_questions",
        "conflicts",
    ),
    "story_editor": (
        "version",
        "request",
        "report",
        "sources",
        "claims",
        "quotes",
        "open_questions",
        "conflicts",
    ),
    "scene_writer": ("version", "request", "claims", "quotes", "conflicts"),
    "presentation_director": ("version", "claims", "quotes", "sources"),
    "visual_director": ("version", "claims"),
}


def _role_guidance(role: str, content_mode: str) -> tuple[str, ...]:
    if content_mode == "news":
        return _NEWS_GUIDANCE.get(role, _NEWS_SHARED)
    if content_mode == "fictional":
        return (
            "Follow the fictional narrative contract and maintain internal continuity.",
            "Do not present fictional material as sourced reporting.",
        )
    return (
        "Use the narrative contract while preserving source-sensitive claims.",
        "Favor clear storytelling, supported interpretation, and production-ready decisions.",
    )


_NEWS_SHARED = (
    "Use only dossier-grounded reporting and preserve uncertainty.",
    "Keep claims, timestamps, and attribution explicit where they matter.",
)

_NEWS_GUIDANCE = {
    "producer": (
        "Route the package from evidence strength, freshness, conflicts, and open questions.",
        "Define the reporting cutoff and distinguish confirmed facts, disputed claims, and unresolved items.",
    ),
    "story_editor": (
        "Build an editorial map from verified claims, chronology, context, attribution, and uncertainty.",
        "Do not force reported material into a dramatic emotional arc.",
    ),
    "scene_writer": (
        "Write concise reported narration grounded in claim_ids and source_ids.",
        "Carry claim_ids and source_ids on every scene that states consequential facts.",
        "Use qualified language for disputed or unverified claims.",
    ),
    "presentation_director": (
        "Use source labels, headline treatments, factual quotes, timelines, evidence, and data moments where useful.",
        "Copy factual overlay text only from locked claims, quotes, and sources.",
    ),
    "visual_director": (
        "Use approved real media first, renderer-controlled explanatory graphics second, and generated visuals only as clearly illustrative fallback.",
        "Do not create imagery that could be mistaken for authentic news footage.",
    ),
    "sound_music_designer": (
        "Use clean restrained editorial audio.",
        "Avoid cinematic scoring or effects that exaggerate the reported facts.",
    ),
}
