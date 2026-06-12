from __future__ import annotations

from typing import Any

from obify.core.settings import PlanningSettings
from obify.planning.development.pipeline.context import DevelopmentChainContext


def constraints(settings: PlanningSettings) -> dict[str, Any]:
    return _constraints(settings)


def contextual_constraints(
    settings: PlanningSettings,
    context: DevelopmentChainContext,
) -> dict[str, Any]:
    return _constraints(
        settings,
        content_mode=context.request.content_mode,
        format_profile=context.request.format_profile,
    )


def _constraints(
    settings: PlanningSettings,
    *,
    content_mode: str | None = None,
    format_profile: str | None = None,
) -> dict[str, Any]:
    del settings
    profile = _publisher_profile(content_mode=content_mode, format_profile=format_profile)
    return {
        "publisher": {
            "title_strategy": {
                "max_chars_preferred": 70,
                "rules": [
                    "Lead with the clearest viewer promise, not internal episode wording.",
                    "Create curiosity without hiding the topic entirely.",
                    "Use searchable names, places, products, events, or concepts when they are central.",
                    "Avoid fake urgency, unsupported claims, keyword stuffing, and vague poetic titles.",
                    "Return 3-7 options with distinct angles: direct, curiosity, search, emotional, and contrast when useful.",
                ],
            },
            "description_strategy": {
                "rules": [
                    "Open with the topic, stakes, and why the viewer should keep watching.",
                    "Use chapters from supplied timeline markers when available.",
                    "Include credible sources when available and prefer primary or official sources.",
                    "Keep hashtags limited and relevant.",
                    "Do not overpromise beyond the episode evidence.",
                ],
            },
            "thumbnail_strategy": {
                "profile": profile["profile"],
                "primary_hook_types": profile["primary_hook_types"],
                "secondary_hook_types": profile["secondary_hook_types"],
                "avoid_for_profile": profile["avoid_for_profile"],
                "universal_rules": [
                    "Build the thumbnail around one visual question that can be understood in under one second.",
                    "Use one dominant focal subject, or two only when the relationship/contrast is the hook.",
                    "Make the focal subject large enough to read at 120x68 pixels.",
                    "Use strong foreground/background separation and high value contrast.",
                    "Use clean negative space only when text_overlay is needed.",
                    "If text_overlay is used, keep it to 1-4 words and make it readable at mobile size.",
                    "When exact text is important, ask the image model for clean text-safe space and let the production pipeline render the exact overlay.",
                    "Prefer a simple thumbnail formula: one emotion, one visual transformation or consequence, one focal subject, and 1-4 huge words when text is used.",
                    "Use approved character references when the thumbnail depicts named recurring characters.",
                    "Use public figures only when publishing settings allow them and the figure is central to the episode.",
                    "Do not imply fake events, fake documents, endorsements, guilt, crimes, or claims unsupported by the episode.",
                ],
                "reject_if": [
                    "The concept is mainly an empty landscape or generic mood shot.",
                    "The subject is tiny in a wide frame.",
                    "The image only works after the viewer already knows the story.",
                    "The thumbnail depends on text because the image has no hook.",
                    "There are more than two competing focal subjects.",
                    "The contrast is too low for mobile viewing.",
                    "The prompt is a pretty poster rather than a clickable YouTube thumbnail.",
                    "The image is misleading relative to the episode or source material.",
                ],
                "must_state_in_thumbnail_concept": [
                    "the curiosity gap",
                    "the one visual question",
                    "the focal subject",
                    "the emotion the viewer should feel in under one second",
                    "why the concept is honest to the episode",
                ],
                "prompt_requirements": [
                    "visual hook",
                    "subject identity and scale",
                    "action or tension",
                    "foreground/background relationship",
                    "emotion",
                    "lighting and color contrast",
                    "camera framing",
                    "mobile readability target",
                    "text-safe area when text_overlay is not empty",
                    "instruction to avoid model-rendered text when deterministic overlay will be used",
                    "negative prompt exclusions",
                ],
            },
        }
    }


def _publisher_profile(
    *,
    content_mode: str | None,
    format_profile: str | None,
) -> dict[str, Any]:
    key = _profile_key(content_mode=content_mode, format_profile=format_profile)
    profiles: dict[str, dict[str, Any]] = {
        "news": {
            "profile": "news",
            "primary_hook_types": [
                "source/evidence artifact",
                "public figure when central and policy allows",
                "map/location tension",
                "consequence contrast",
            ],
            "secondary_hook_types": ["document close-up", "before/after scene", "number/data shock"],
            "avoid_for_profile": [
                "sensational accusations unsupported by reporting",
                "fake documents",
                "random angry public figure faces",
                "decorative newsroom graphics",
            ],
        },
        "finance": {
            "profile": "finance",
            "primary_hook_types": [
                "number/data shock",
                "market consequence contrast",
                "company/product object reveal",
                "chart or document tension",
            ],
            "secondary_hook_types": ["public figure when central", "before/after price or policy contrast"],
            "avoid_for_profile": [
                "busy charts with unreadable labels",
                "generic trading floors",
                "fake profit/loss claims",
                "too many logos",
            ],
        },
        "tech_review": {
            "profile": "tech_review",
            "primary_hook_types": [
                "product/object reveal",
                "before/after comparison",
                "failure-versus-promise contrast",
                "clear misconception visual",
            ],
            "secondary_hook_types": ["feature close-up", "interface evidence", "human reaction when relevant"],
            "avoid_for_profile": [
                "generic glowing gadgets",
                "unreadable UI screens",
                "overcrowded product collages",
                "fake product capabilities",
            ],
        },
        "education": {
            "profile": "education",
            "primary_hook_types": [
                "clear misconception visual",
                "symbolic object under tension",
                "before/after explanation contrast",
                "simple diagram-like object reveal",
            ],
            "secondary_hook_types": ["map/location tension", "number/data shock", "human confusion or discovery"],
            "avoid_for_profile": [
                "classroom stock imagery",
                "text-heavy diagrams",
                "abstract concepts with no concrete object",
                "low-stakes generic visuals",
            ],
        },
        "sports": {
            "profile": "sports",
            "primary_hook_types": [
                "decisive action moment",
                "score/number shock",
                "rivalry contrast",
                "athlete emotion when central and policy allows",
            ],
            "secondary_hook_types": ["trophy/object reveal", "before/after form contrast"],
            "avoid_for_profile": [
                "fake uniforms or team marks",
                "unclear action",
                "generic stadium shots",
                "unsupported injury or scandal implications",
            ],
        },
        "storytelling": {
            "profile": "storytelling",
            "primary_hook_types": [
                "human emotion",
                "symbolic object under tension",
                "hidden-room or secret-moment visual",
                "before/after fate contrast",
            ],
            "secondary_hook_types": ["map/location tension", "source/evidence artifact", "moral dilemma visual"],
            "avoid_for_profile": [
                "empty scenic landscapes",
                "tiny subjects",
                "generic cinematic mood art",
                "melodrama that misstates the story",
            ],
        },
        "documentary": {
            "profile": "documentary",
            "primary_hook_types": [
                "human emotion",
                "source/evidence artifact",
                "place-based tension with a large focal subject",
                "historical before/after contrast",
            ],
            "secondary_hook_types": ["symbolic object", "public figure when central and policy allows"],
            "avoid_for_profile": [
                "pure landscape mood",
                "fake archival documents",
                "unreadable old papers",
                "overly sensational crime-style framing",
            ],
        },
        "general": {
            "profile": "general",
            "primary_hook_types": [
                "human emotion",
                "symbolic object under tension",
                "before/after contrast",
                "source/evidence artifact",
                "map/location tension",
                "number/data shock",
                "product/object reveal",
                "clear misconception visual",
            ],
            "secondary_hook_types": ["public figure when central and policy allows"],
            "avoid_for_profile": [
                "empty landscapes",
                "tiny subjects",
                "generic mood art",
                "text-only hooks",
            ],
        },
    }
    return profiles.get(key, profiles["general"])


def _profile_key(
    *,
    content_mode: str | None,
    format_profile: str | None,
) -> str:
    raw = f"{content_mode or ''} {format_profile or ''}".lower().replace("-", "_")
    if any(token in raw for token in ("market", "macro", "finance", "business", "economic")):
        return "finance"
    if any(token in raw for token in ("tech", "product_review", "software", "device")):
        return "tech_review"
    if any(token in raw for token in ("education", "educational", "explainer")):
        return "education"
    if "sport" in raw:
        return "sports"
    if any(token in raw for token in ("documentary", "faith", "story", "narrative", "history")):
        return "storytelling"
    if any(token in raw for token in ("news", "current_affairs", "reported_update")):
        return "news"
    return "general"
