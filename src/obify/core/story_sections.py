from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class StorySections:
    body: str
    sections: dict[str, str]

    def get(self, *names: str) -> str | None:
        values = []
        for name in names:
            value = self.sections.get(_section_key(name))
            if value:
                values.append(value)
        if not values:
            return None
        return "\n\n".join(values).strip()

    def select(self, *names: str, fallback_to_body: bool = True) -> str | None:
        selected = self.get(*names)
        if selected:
            return selected
        return self.body.strip() if fallback_to_body and self.body.strip() else None


def parse_story_sections(markdown: str) -> StorySections:
    body = markdown.strip()
    sections: dict[str, list[str]] = {}
    current_key: str | None = None
    preface: list[str] = []

    for line in markdown.splitlines():
        match = re.match(r"^(#{1,3})\s+(.+?)\s*$", line)
        if match:
            current_key = _section_key(match.group(2))
            sections.setdefault(current_key, [])
            continue
        if current_key is None:
            preface.append(line)
        else:
            sections[current_key].append(line)

    normalized = {
        key: "\n".join(lines).strip()
        for key, lines in sections.items()
        if "\n".join(lines).strip()
    }
    preface_text = "\n".join(preface).strip()
    if preface_text:
        normalized.setdefault("preface", preface_text)
    return StorySections(body=body, sections=normalized)


def research_story_context(markdown: str) -> str | None:
    return parse_story_sections(markdown).select(
        "episode assignment",
        "episode brief",
        "story details",
        "core question",
        "discovery result",
        "approved discovery result",
        "discovery brief",
        "existing research",
        "research direction",
        "research instructions",
        "what to investigate",
        "source priorities",
        "evidence needed",
        "source material",
        "coverage lanes",
        "avoid",
    )


def planning_story_context(markdown: str, role: str) -> dict[str, str]:
    parsed = parse_story_sections(markdown)
    selected = {
        "episode_brief": parsed.get("episode brief", "episode assignment"),
        "core_question": parsed.get("core question"),
        "discovery_result": parsed.get("discovery result", "approved discovery result"),
        "profile_intent": parsed.get("profile intent"),
    }
    if role in {"producer", "story_editor"}:
        selected.update(
            {
                "source_material": parsed.get("source material"),
                "research_direction": parsed.get(
                    "research direction",
                    "research instructions",
                    "what to investigate",
                    "source priorities",
                    "evidence needed",
                ),
                "editorial_shape": parsed.get("editorial shape"),
                "avoid": parsed.get("avoid"),
            }
        )
    elif role == "scene_writer":
        selected.update(
            {
                "source_material": parsed.get("source material"),
                "editorial_shape": parsed.get("editorial shape"),
                "narration_direction": parsed.get("narration direction"),
                "avoid": parsed.get("avoid"),
            }
        )
    elif role == "visual_director":
        selected.update(
            {
                "source_material": parsed.get("source material"),
                "visual_direction": parsed.get("visual direction", "presentation direction"),
                "avoid_visually": parsed.get("avoid visually"),
                "avoid": parsed.get("avoid"),
            }
        )
    else:
        selected["source_material"] = parsed.get("source material")

    compact = {key: value for key, value in selected.items() if value}
    if not compact and parsed.body:
        compact["body"] = parsed.body
    return compact


def _section_key(value: str) -> str:
    key = value.strip().lower()
    key = re.sub(r"[^a-z0-9]+", "_", key)
    return key.strip("_")
