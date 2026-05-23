from __future__ import annotations

import json
from typing import Any

from obify.core.settings import PlanningSettings
from obify.planning.development.models import (
    DevelopedScene,
    DevelopedScript,
    ProductionPriority,
    StoryDevelopmentRequest,
)


def agent_response_text(response: Any) -> str:
    if isinstance(response, dict):
        structured = response.get("structured_response")
        if structured is not None:
            if hasattr(structured, "model_dump_json"):
                return structured.model_dump_json()
            if hasattr(structured, "json"):
                return structured.json()
            if isinstance(structured, dict):
                return json.dumps(structured, ensure_ascii=False)
        if isinstance(response.get("output"), str):
            return response["output"]
        messages = response.get("messages")
        if isinstance(messages, list) and messages:
            return message_content(messages[-1])
    return message_content(response)


def message_content(response: Any) -> str:
    content = getattr(response, "content", response)
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and isinstance(item.get("text"), str):
                parts.append(item["text"])
        return "\n".join(parts)
    return str(content)


def developed_script_from_json(
    payload: str,
    *,
    request: StoryDevelopmentRequest,
    settings: PlanningSettings,
) -> DevelopedScript:
    data = json_object(payload)
    scenes_raw = data.get("scenes")
    if not isinstance(scenes_raw, list) or not scenes_raw:
        raise ValueError("script development JSON must include non-empty scenes")
    title = string(data.get("title")) or request.title or request.path.stem.replace("-", " ").title()
    frontmatter = data.get("frontmatter") if isinstance(data.get("frontmatter"), dict) else {}
    merged_frontmatter: dict[str, Any] = {
        **request.frontmatter,
        **frontmatter,
        "title": title,
        "source": request.path.name,
        "development_stage": "draft",
        "development_method": "intelligent",
        "development_provider": settings.provider,
        "development_model": settings.model,
        "generated_by": f"{settings.provider}:{settings.model}",
    }
    scenes: list[DevelopedScene] = []
    for index, item in enumerate(scenes_raw, start=1):
        if not isinstance(item, dict):
            raise ValueError(f"scene {index} must be an object")
        scenes.append(
            DevelopedScene(
                id=string(item.get("id")) or f"scene-{index:02d}",
                title=string(item.get("title")) or f"Scene {index:02d}",
                voiceover=required_string(item, "voiceover", index),
                voiceover_direction=string(item.get("voiceover_direction")),
                visual=required_string(item, "visual", index),
                motion=string(item.get("motion")),
                music=string(item.get("music")),
                sfx=string(item.get("sfx")),
                characters=string_tuple(item.get("characters")),
                duration=string(item.get("duration")),
                notes=string(item.get("notes")),
                production_priority=production_priority(item.get("production_priority")),
            )
        )
    notes = string_tuple(data.get("notes"))
    if not notes:
        notes = ("Review scene pacing, character locks, music, and SFX before generation.",)
    return DevelopedScript(title=title, scenes=tuple(scenes), frontmatter=merged_frontmatter, notes=notes)


def json_object(payload: str) -> dict[str, Any]:
    text = payload.strip()
    if text.startswith("```"):
        text = text.removeprefix("```json").removeprefix("```").strip()
        text = text.removesuffix("```").strip()
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("script development JSON must be an object")
    return data


def required_string(item: dict[str, Any], key: str, index: int) -> str:
    value = string(item.get(key))
    if not value:
        raise ValueError(f"scene {index} missing {key}")
    return value


def string(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def string_tuple(value: Any) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        return tuple(part.strip() for part in value.split(",") if part.strip())
    if isinstance(value, list):
        return tuple(str(item).strip() for item in value if str(item).strip())
    return (str(value).strip(),) if str(value).strip() else ()


def production_priority(value: Any) -> ProductionPriority:
    if not isinstance(value, dict):
        return ProductionPriority()
    return ProductionPriority(
        motion=int_between(value.get("motion"), minimum=0, maximum=10),
        music=int_between(value.get("music"), minimum=0, maximum=10),
        sfx=int_between(value.get("sfx"), minimum=0, maximum=10),
        reason=string(value.get("reason")),
    )


def int_between(value: Any, *, minimum: int, maximum: int) -> int:
    if value is None:
        return 0
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return 0
    return max(minimum, min(maximum, parsed))
