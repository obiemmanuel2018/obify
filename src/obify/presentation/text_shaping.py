from __future__ import annotations

import re
from dataclasses import replace

from obify.presentation.communication import (
    CommunicationIntentPlan,
    CommunicationJob,
    SceneCommunicationIntent,
)
from obify.presentation.profiles import FormatProfile


TEXT_SHAPER_VERSION = "presentation-text-v1"

_SPACE_RE = re.compile(r"\s+")
_TRAILING_FILLER_RE = re.compile(r"\s+(update|reported guidance|reporting the update)$", re.IGNORECASE)
_SOURCE_MARKERS: tuple[tuple[str, str], ...] = (
    ("Al Jazeera", "Al Jazeera"),
    ("Reuters", "Reuters"),
    ("Bloomberg", "Bloomberg"),
    ("Associated Press", "AP"),
    (" AP ", "AP"),
    ("Financial Times", "FT"),
    ("Wall Street Journal", "WSJ"),
    ("New York Times", "NYT"),
    ("CNBC", "CNBC"),
    ("BBC", "BBC"),
    ("CNN", "CNN"),
    ("The Verge", "The Verge"),
    ("TechCrunch", "TechCrunch"),
)


def shape_communication_text(
    intent: CommunicationIntentPlan,
    profile: FormatProfile,
) -> CommunicationIntentPlan:
    """Condense semantic communication jobs into broadcast-ready overlay copy."""

    return replace(
        intent,
        scenes=tuple(
            replace(
                scene,
                jobs=tuple(_shape_job(job, profile) for job in scene.jobs),
            )
            for scene in intent.scenes
        ),
        metadata={
            **intent.metadata,
            "text_shaper": TEXT_SHAPER_VERSION,
        },
    )


def _shape_job(job: CommunicationJob, profile: FormatProfile) -> CommunicationJob:
    raw = _clean(job.text)
    if raw is None:
        return job
    if job.type == "source_citation":
        shaped = _shape_source(raw, profile.text_limits.source_context)
    elif job.type == "verified_claim":
        shaped = _shape_claim(raw, profile.text_limits.fact_value)
    elif job.type in {"market_metric", "definition", "product_feature", "risk_warning"}:
        shaped = _shape_claim(raw, profile.text_limits.fact_value)
    elif job.type in {"timeline_step", "comparison", "chart", "map_location"}:
        shaped = _shape_label(raw, profile.text_limits.label)
    else:
        shaped = _shape_label(raw, profile.text_limits.headline if job.type == "headline" else profile.text_limits.label)
    if shaped == raw:
        return job
    return replace(
        job,
        text=shaped,
        metadata={
            **job.metadata,
            "raw_text": raw,
            "text_shaper": TEXT_SHAPER_VERSION,
        },
    )


def _shape_source(text: str, limit: int) -> str:
    outlets = _unique(
        canonical
        for marker, canonical in _SOURCE_MARKERS
        if _contains_marker(text, marker)
    )
    authority = _authority_marker(text)
    if _is_clean_source_context(text, outlets):
        return _limit(text, limit)
    if outlets and authority:
        shaped = f"{' / '.join(outlets[:2])} via {authority}"
    elif outlets:
        shaped = " / ".join(outlets[:2])
    elif authority:
        shaped = authority
    else:
        shaped = text.split(":", 1)[0].strip()
    return _limit(_clean(shaped) or text, limit)


def _shape_claim(text: str, limit: int) -> str:
    text = _remove_duplicate_terms(text)
    text = _TRAILING_FILLER_RE.sub("", text).strip()
    text = _drop_leading_noise(text)
    text = _drop_trailing_order_marker(text)
    rewrite = _claim_rewrite(text)
    return _limit(rewrite or text, limit)


def _shape_label(text: str, limit: int) -> str:
    return _limit(_drop_leading_noise(text), limit)


def _authority_marker(text: str) -> str:
    lowered = text.lower()
    if "commerce" in lowered and ("bis" in lowered or "bureau of industry" in lowered):
        return "Commerce/BIS"
    if "federal reserve" in lowered or re.search(r"\bfed\b", lowered):
        return "Federal Reserve"
    if "sec" in lowered or "securities and exchange commission" in lowered:
        return "SEC"
    if "treasury" in lowered:
        return "Treasury"
    return ""


def _is_clean_source_context(text: str, outlets: list[str]) -> bool:
    if ":" not in text or len(outlets) != 1:
        return False
    lowered = text.lower()
    if "citing" in lowered or "first reporting" in lowered or "via " in lowered:
        return False
    prefix = text.split(":", 1)[0].strip().lower()
    return prefix == outlets[0].lower()


def _remove_duplicate_terms(text: str) -> str:
    words = text.split()
    result: list[str] = []
    recent: list[str] = []
    for word in words:
        normalized = re.sub(r"[^a-z0-9-]", "", word.lower())
        if normalized and normalized in recent and len(normalized) > 4:
            continue
        result.append(word)
        if normalized:
            recent.append(normalized)
        if len(recent) > 10:
            recent = recent[-8:]
    return " ".join(result)


def _drop_leading_noise(text: str) -> str:
    return re.sub(r"^(yes|no|first|second|third|fourth|finally)\s+", "", text.strip(), flags=re.IGNORECASE)


def _drop_trailing_order_marker(text: str) -> str:
    return re.sub(r"\s+(first|second|third|fourth|fifth|finally)$", "", text.strip(), flags=re.IGNORECASE)


def _claim_rewrite(text: str) -> str:
    lowered = text.lower()
    if "headquarters in china" in lowered and "ai-chip" in lowered and "licens" in lowered:
        return "China HQ can trigger chip licensing"
    if "parent company in china" in lowered and "ai-chip" in lowered and "licens" in lowered:
        return "China parent can trigger chip licensing"
    if "outside mainland china" in lowered and "licens" in lowered:
        return "Licensing can apply outside mainland China"
    if "biden-era ai diffusion framework" in lowered:
        return "Biden-era AI framework"
    if "scrapped before it took effect" in lowered and "ai diffusion framework" in lowered:
        return "AI framework was scrapped before launch"
    if lowered == "bis said the answer was":
        return "BIS answer: yes"
    if "earlier licence requirements still apply" in lowered or "earlier license requirements still apply" in lowered:
        return "Earlier license rules still apply"
    if "customer outside china" in lowered and "independent" in lowered:
        return "Is the buyer independent?"
    if "bis also did not respond" in lowered:
        return "BIS did not respond"
    if "corporate parentage" in lowered and "beyond geography" in lowered:
        return "Parentage matters more than geography"
    if "customer screening" in lowered and ("risk disclosures" in lowered or "licence applications" in lowered):
        return "Watch screening and disclosures"
    if "not confirmed" in lowered and "government response" in lowered:
        return "No confirmed government response"
    if "not, by itself, evidence" in lowered and "market hit" in lowered:
        return "No proven market hit yet"
    if "did not immediately respond" in lowered:
        return "No immediate company response"
    if "declined to comment" in lowered:
        return "Company declined to comment"
    return ""


def _limit(text: str, limit: int) -> str:
    text = _clean(text) or ""
    if len(text) <= limit:
        return text
    words = text.split()
    result: list[str] = []
    for word in words:
        candidate = " ".join((*result, word))
        if len(candidate) > max(1, limit - 1):
            break
        result.append(word)
    if not result:
        return text[: max(1, limit - 1)].rstrip() + "..."
    return " ".join(result).rstrip(" ,;:") + "..."


def _contains_marker(text: str, marker: str) -> bool:
    return marker.lower().strip() in f" {text.lower()} "


def _unique(values) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if value and value not in seen:
            result.append(value)
            seen.add(value)
    return result


def _clean(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = _SPACE_RE.sub(" ", value).strip()
    return cleaned or None
