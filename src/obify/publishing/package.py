from __future__ import annotations

from pathlib import Path
from typing import Any

from obify.publishing.context import channel_name
from obify.publishing.models import PublishAgentError
from obify.publishing.settings import (
    public_figure_settings,
    publishing_youtube_settings,
    resolved_thumbnail_brief,
)
from obify.publishing.thumbnail_quality import publish_thumbnail_quality_issues


def normalize_agent_package(
    data: dict[str, Any],
    *,
    video_dir: Path,
    context: dict[str, Any],
    brief: str | None,
) -> dict[str, Any]:
    publishing = publishing_youtube_settings(context)
    resolved_brief = resolved_thumbnail_brief(publishing, brief)
    public_figures = public_figure_settings(publishing)
    for key in ("selected_title", "description", "pinned_comment"):
        if not isinstance(data.get(key), str) or not data[key].strip():
            raise PublishAgentError(f"publisher response missing {key}")
    thumbnail = data.get("thumbnail")
    if not isinstance(thumbnail, dict):
        raise PublishAgentError("publisher response missing thumbnail object")
    for key in ("concept", "prompt", "negative_prompt", "composition_notes"):
        if not isinstance(thumbnail.get(key), str) or not thumbnail[key].strip():
            raise PublishAgentError(f"publisher thumbnail missing {key}")

    package = {
        "platform": "youtube",
        "episode_slug": video_dir.name,
        "channel": channel_name(context),
        "publishing_settings": publishing,
        "selected_title": data["selected_title"].strip(),
        "title_options": string_list(data.get("title_options")),
        "description": data["description"].strip(),
        "thumbnail": {
            "concept": thumbnail["concept"].strip(),
            "brief": str(thumbnail.get("brief") or resolved_brief),
            "visual_hook": optional_string(thumbnail.get("visual_hook")),
            "focal_subject": optional_string(thumbnail.get("focal_subject")),
            "one_second_emotion": optional_string(thumbnail.get("one_second_emotion")),
            "prompt": thumbnail["prompt"].strip(),
            "negative_prompt": thumbnail["negative_prompt"].strip(),
            "text_overlay": str(thumbnail.get("text_overlay") or ""),
            "text_layout": optional_string(thumbnail.get("text_layout")),
            "composition_notes": thumbnail["composition_notes"].strip(),
            "color_contrast": optional_string(thumbnail.get("color_contrast")),
            "forbidden_visuals": string_list(thumbnail.get("forbidden_visuals")),
            "public_figures": normalize_public_figures(
                thumbnail.get("public_figures"),
                fallback=public_figures,
            ),
            "generated_paths": string_list(thumbnail.get("generated_paths")),
        },
        "tags": string_list(data.get("tags")),
        "hashtags": hashtags(data.get("hashtags")),
        "chapters": chapter_list(data.get("chapters")),
        "sources": source_list(data.get("sources")),
        "pinned_comment": data["pinned_comment"].strip(),
        "seo_notes": string_list(data.get("seo_notes")),
        "upload_checklist": string_list(data.get("upload_checklist")),
    }
    if not package["title_options"]:
        raise PublishAgentError("publisher response missing title_options")
    if not package["tags"]:
        raise PublishAgentError("publisher response missing tags")
    if not package["upload_checklist"]:
        raise PublishAgentError("publisher response missing upload_checklist")
    return package


def publish_issues(package: dict[str, Any], video_dir: Path) -> list[str]:
    issues: list[str] = []
    title = str(package.get("selected_title") or "")
    if not title:
        issues.append("selected title is missing")
    if len(title) > 80:
        issues.append("selected title is longer than 80 characters")
    if not str(package.get("description") or "").strip():
        issues.append("description is missing")
    thumbnail = package.get("thumbnail")
    if not isinstance(thumbnail, dict) or not str(thumbnail.get("prompt") or "").strip():
        issues.append("thumbnail prompt is missing")
    generated_paths = thumbnail.get("generated_paths") if isinstance(thumbnail, dict) else []
    if isinstance(generated_paths, list) and generated_paths:
        if not any((video_dir / str(path)).exists() for path in generated_paths):
            issues.append("thumbnail generated_paths are listed but none exist on disk")
    issues.extend(publish_thumbnail_quality_issues(package, video_dir))
    if not package.get("tags"):
        issues.append("tags are missing")
    if not package.get("upload_checklist"):
        issues.append("upload checklist is missing")
    return issues


def package_markdown(package: dict[str, Any]) -> str:
    thumbnail = package.get("thumbnail") if isinstance(package.get("thumbnail"), dict) else {}
    lines = [
        "# YouTube Package",
        "",
        "## Title",
        "",
        str(package.get("selected_title") or ""),
        "",
        "## Title Options",
        "",
    ]
    lines.extend(f"- {title}" for title in package.get("title_options") or [])
    lines.extend(
        [
            "",
            "## Description",
            "",
            str(package.get("description") or ""),
            "",
            "## Thumbnail Prompt",
            "",
            str(thumbnail.get("prompt") or ""),
            "",
            "## Thumbnail Art Direction",
            "",
            f"- Visual hook: {thumbnail.get('visual_hook') or 'Not specified.'}",
            f"- Focal subject: {thumbnail.get('focal_subject') or 'Not specified.'}",
            f"- One-second emotion: {thumbnail.get('one_second_emotion') or 'Not specified.'}",
            f"- Text overlay: {thumbnail.get('text_overlay') or 'None'}",
            f"- Text layout: {thumbnail.get('text_layout') or 'Not specified.'}",
            f"- Color contrast: {thumbnail.get('color_contrast') or 'Not specified.'}",
            "",
            "## Tags",
            "",
            ", ".join(str(tag) for tag in package.get("tags") or []),
            "",
            "## Hashtags",
            "",
            " ".join(str(tag) for tag in package.get("hashtags") or []),
            "",
            "## Chapters",
            "",
        ]
    )
    chapters = package.get("chapters") or []
    if chapters:
        lines.extend(f"{chapter['time']} {chapter['title']}" for chapter in chapters)
    else:
        lines.append("No chapters available yet.")
    sources = package.get("sources") or []
    lines.extend(["", "## Sources", ""])
    if sources:
        lines.extend(f"- {source['label']}: {source['url']}" for source in sources)
    else:
        lines.append("No sources listed.")
    lines.extend(["", "## Pinned Comment", "", str(package.get("pinned_comment") or ""), ""])
    return "\n".join(lines)


def string_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    items: list[str] = []
    for item in value:
        if isinstance(item, str) and item.strip():
            items.append(item.strip())
    return items


def optional_string(value: Any) -> str:
    return value.strip() if isinstance(value, str) and value.strip() else ""


def hashtags(value: Any) -> list[str]:
    tags = []
    for item in string_list(value):
        tag = item if item.startswith("#") else f"#{item}"
        tags.append(tag.replace(" ", ""))
    return tags


def chapter_list(value: Any) -> list[dict[str, str]]:
    if not isinstance(value, list):
        return []
    chapters: list[dict[str, str]] = []
    for item in value:
        if not isinstance(item, dict):
            continue
        time = item.get("time")
        title = item.get("title")
        if isinstance(time, str) and time.strip() and isinstance(title, str) and title.strip():
            chapters.append({"time": time.strip(), "title": title.strip()})
    return chapters


def source_list(value: Any) -> list[dict[str, str]]:
    if not isinstance(value, list):
        return []
    sources: list[dict[str, str]] = []
    for item in value:
        if not isinstance(item, dict):
            continue
        label = item.get("label") or item.get("title")
        url = item.get("url")
        if isinstance(label, str) and label.strip() and isinstance(url, str) and url.strip():
            sources.append({"label": label.strip(), "url": url.strip()})
    return sources


def normalize_public_figures(value: Any, *, fallback: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(value, dict):
        value = {}
    return {
        "enabled": bool(value.get("enabled", fallback.get("enabled", False))),
        "require_episode_relevance": (
            value.get(
                "require_episode_relevance",
                fallback.get("require_episode_relevance", True),
            )
            is not False
        ),
        "policy": str(value.get("policy") or fallback.get("policy") or ""),
    }
