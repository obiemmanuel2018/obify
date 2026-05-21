from __future__ import annotations

import json
from typing import Any

from obify.planning.development.models import StoryDevelopmentRequest


def build_story_development_messages(request: StoryDevelopmentRequest) -> list[tuple[str, str]]:
    return [
        ("system", system_prompt()),
        ("human", json.dumps(development_payload(request), indent=2, ensure_ascii=False)),
    ]


def system_prompt() -> str:
    return (
        "You are Obify's script development agent. Convert a raw story into a "
        "production-ready Obify script plan. Return only valid JSON. Do not use markdown. "
        "Split the story into visual production beats, usually 6-15 seconds per scene. "
        "Every scene must include voiceover narration and a specific visual prompt. "
        "Add motion only where movement improves the scene. Add music and SFX only where useful. "
        "Preserve the story's meaning and voice. Use stable lowercase-kebab-case character ids. "
        "Avoid output paths, provider names, or generated asset filenames."
    )


def development_payload(request: StoryDevelopmentRequest) -> dict[str, Any]:
    return {
        "task": "Develop this story into an Obify-ready script JSON object.",
        "expected_schema": expected_schema(),
        "story": {
            "path": str(request.path),
            "title": request.title,
            "frontmatter": request.frontmatter,
            "target_duration": request.target_duration,
            "tone": request.tone,
            "visual_style": request.visual_style,
            "audience": request.audience,
            "constraints": list(request.constraints),
            "body": request.body,
        },
    }


def repair_agent_input(
    request: StoryDevelopmentRequest,
    *,
    payload: str,
    errors: list[str],
) -> dict[str, Any]:
    content = json.dumps(
        {
            "task": "Repair the previous Obify script development response. Return valid JSON only.",
            "errors": errors,
            "expected_schema": expected_schema(),
            "story": {
                "title": request.title,
                "frontmatter": request.frontmatter,
                "body": request.body,
            },
            "previous_response": payload,
            "rules": [
                "Return only a JSON object.",
                "Every scene must include title, voiceover, and visual.",
                "Use unique sequential scene ids like scene-01.",
                "Keep scene duration hints between 6s and 15s unless strongly justified.",
                "Do not include markdown headings inside field values.",
            ],
        },
        indent=2,
        ensure_ascii=False,
    )
    return {
        "messages": [{"role": "user", "content": content}],
        "input": content,
    }


def agent_input(request: StoryDevelopmentRequest) -> dict[str, Any]:
    content = json.dumps(development_payload(request), indent=2, ensure_ascii=False)
    return {
        "messages": [{"role": "user", "content": content}],
        "input": content,
    }


def expected_schema() -> dict[str, Any]:
    return {
        "title": "string",
        "frontmatter": {
            "title": "string",
            "target_duration": "optional string",
            "tone": "optional string",
            "visual_style": "optional string",
            "audience": "optional string",
        },
        "notes": ["review note"],
        "scenes": [
            {
                "id": "scene-01",
                "title": "scene title",
                "duration": "6s to 15s duration hint",
                "characters": ["stable lowercase-kebab-case ids"],
                "voiceover": "narration for this visual beat",
                "visual": "specific still image prompt",
                "motion": "optional image-to-video motion prompt",
                "music": "optional music prompt",
                "sfx": "optional sound effect prompt",
                "notes": "optional production note",
            }
        ],
    }
