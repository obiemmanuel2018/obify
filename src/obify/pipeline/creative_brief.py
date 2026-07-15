from __future__ import annotations

from typing import Any


CREATIVE_BRIEF_KEYS = {
    "viewer_promise",
    "click_trigger",
    "title_angle",
    "thumbnail_angle",
    "visual_click_object",
    "retention_promise",
    "opening_contract",
    "payoff",
}


def production_creative_brief(brief: Any) -> dict[str, str]:
    if brief is None or not isinstance(getattr(brief, "metadata", None), dict):
        return {}
    value = brief.metadata.get("creative_brief")
    if not isinstance(value, dict):
        return {}
    return {
        key: cleaned
        for key, raw in value.items()
        if key in CREATIVE_BRIEF_KEYS
        for cleaned in (_clean_text(raw),)
        if cleaned
    }


def promise_alignment_payload(brief: Any) -> dict[str, str]:
    creative = production_creative_brief(brief)
    if not creative:
        return {}
    return {
        "viewer_promise": creative.get("viewer_promise", ""),
        "click_trigger": creative.get("click_trigger", ""),
        "title_angle": creative.get("title_angle", ""),
        "thumbnail_angle": creative.get("thumbnail_angle", ""),
        "visual_click_object": creative.get("visual_click_object", ""),
        "retention_promise": creative.get("retention_promise", ""),
        "opening_contract": creative.get("opening_contract", ""),
        "payoff": creative.get("payoff", ""),
    }


def promise_alignment_metadata(brief: Any) -> dict[str, Any]:
    payload = promise_alignment_payload(brief)
    return {"promise_alignment": payload} if payload else {}


def _clean_text(value: Any) -> str:
    return " ".join(str(value or "").split()).strip()
