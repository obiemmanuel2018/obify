from __future__ import annotations

import shutil
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any

from obify.agents import (
    AgentContractError,
    AgentInput,
    AgentRegistry,
    AgentResult,
    agent_failure_diagnostic,
    agent_trace_metadata,
    validated_intent,
)
from obify.domain import (
    PublishChapter,
    PublishPackage,
    ThumbnailConcept,
    UploadChecklistItem,
)
from obify.pipeline.context import PipelineContext
from obify.pipeline.state import PipelineState


class PublishPackageError(RuntimeError):
    """Raised when the publish package cannot satisfy configured publish policy."""


def build_publish_package_model(
    context: PipelineContext,
    state: PipelineState,
    *,
    agents: AgentRegistry | None = None,
    stage_name: str = "publish_package",
) -> PublishPackage:
    """Create the deterministic upload handoff for a completed episode."""

    package = _deterministic_publish_package(context, state)
    if agents is None or agents.get("publisher") is None:
        if publisher_role_enabled(context.settings):
            raise PublishPackageError(
                "Publisher agent is required because agents.roles.publisher is true, but no publisher agent was configured."
            )
        return _package_with_metadata(package, publisher_used=False, publisher_status="not_configured")
    return _agent_enhanced_package(context, state, package, agents=agents, stage_name=stage_name)


def publisher_role_enabled(settings: dict[str, Any]) -> bool:
    agents = settings.get("agents")
    if not isinstance(agents, dict) or agents.get("enabled", True) is False:
        return False
    roles = agents.get("roles")
    return isinstance(roles, dict) and roles.get("publisher") is True


def validate_publish_package_policy(context: PipelineContext, package: PublishPackage | None) -> None:
    if not publisher_role_enabled(context.settings):
        return
    if package is None:
        raise PublishPackageError(
            "Publisher agent is required because agents.roles.publisher is true, but no publish package was produced."
        )
    if package.metadata.get("publisher_status") != "applied":
        status = package.metadata.get("publisher_status") or "unknown"
        raise PublishPackageError(
            "Publisher agent is required because agents.roles.publisher is true, "
            f"but publish package status is {status!r}."
        )


def _deterministic_publish_package(context: PipelineContext, state: PipelineState) -> PublishPackage:
    episode = state.require_episode()
    publish_config = _publish_config(context)
    title = _apply_title_style(
        _clean_text(state.script.title if state.script and state.script.title else episode.title or context.episode_id),
        publish_config,
    )
    final_video_path = _final_output_path(context, state)
    chapters = _chapters_for_state(state)
    hashtags = _merge_hashtags(_hashtags_for_state(state), publish_config.get("default_hashtags"))
    tags = _tags_for_state(state)
    description = _description_for_state(state, title=title, chapters=chapters, hashtags=hashtags, publish_config=publish_config)
    return PublishPackage(
        episode_id=context.episode_id,
        title=title,
        alternate_titles=_title_options(title, state),
        description=description,
        chapters=chapters,
        hashtags=hashtags,
        tags=tags,
        pinned_comment=_pinned_comment(title, state, publish_config=publish_config),
        thumbnail_concepts=_thumbnail_concepts(state, title=title),
        upload_checklist=_checklist(state, final_video_path=final_video_path),
        final_video_path=context.project.relative_path(final_video_path) if final_video_path else None,
        metadata={
            "kind": "obify.v2.publish_package",
            "phase": "phase_1_copy_ready_publish_pack",
            "channel_id": episode.channel_id,
            "duration_sec": state.timing.duration_sec if state.timing is not None else None,
            "scene_count": len(state.scenes),
            "script_segment_count": len(state.script.segments) if state.script is not None else 0,
            "review_passed": state.review.passed if state.review is not None else None,
            "review_summary": state.review.summary if state.review is not None else None,
            "audio_mix_status": state.assembly.metadata.get("audio_mix_status") if state.assembly is not None else None,
            "subtitle_status": state.assembly.metadata.get("subtitle_status") if state.assembly is not None else None,
            "publish_platform": _publish_platform(publish_config),
            "publish_template": _publish_template_metadata(publish_config),
        },
    )


def build_publish_package(context: PipelineContext, state: PipelineState) -> dict[str, Any]:
    """Create a JSON-friendly publish package payload."""

    return asdict(build_publish_package_model(context, state))


def write_publish_package(context: PipelineContext, state: PipelineState) -> tuple[Path, Path, Path]:
    package = state.publish_package or build_publish_package_model(context, state)
    manifest_path = context.cache.plan_artifact("publish-package")
    context.manifests.write_json(manifest_path, package)
    markdown_path, upload_handoff_path, _thumbnail_path = write_publish_handoff(context, package)
    return manifest_path, markdown_path, upload_handoff_path


def write_publish_handoff(context: PipelineContext, package: PublishPackage) -> tuple[Path, Path, Path | None]:
    """Write the copy-ready upload bundle under dist/upload."""

    upload_dir = context.project.dist_dir / "upload"
    upload_dir.mkdir(parents=True, exist_ok=True)
    thumbnail_path = _copy_selected_thumbnail(context, package, upload_dir)
    thumbnail_relative = context.project.relative_path(thumbnail_path) if thumbnail_path is not None else None
    markdown_path = upload_dir / "publish.md"
    upload_handoff_path = upload_dir / "upload-handoff.json"
    markdown_path.write_text(publish_markdown(package, selected_thumbnail_path=thumbnail_relative), encoding="utf-8")
    context.manifests.write_json(
        upload_handoff_path,
        upload_handoff_payload(
            package,
            platform=_publish_platform(_publish_config(context)),
            upload_thumbnail_path=thumbnail_relative,
        ),
    )
    return markdown_path, upload_handoff_path, thumbnail_path


def upload_handoff_payload(
    package: PublishPackage,
    *,
    platform: str = "youtube",
    upload_thumbnail_path: str | None = None,
) -> dict[str, Any]:
    """Create a platform-targeted handoff file for manual upload."""

    selected_thumbnail = next((candidate for candidate in package.thumbnail_candidates if candidate.selected), None)
    return {
        "platform": platform,
        "episode_id": package.episode_id,
        "ready_to_upload": all(item.passed for item in package.upload_checklist),
        "snippet": {
            "title": package.title,
            "description": package.description.rstrip(),
            "tags": list(package.tags),
        },
        "copy": {
            "alternate_titles": list(package.alternate_titles),
            "hashtags": list(package.hashtags),
            "pinned_comment": package.pinned_comment,
        },
        "assets": {
            "video_path": package.final_video_path,
            "thumbnail_path": upload_thumbnail_path or package.selected_thumbnail_path,
            "selected_thumbnail": asdict(selected_thumbnail) if selected_thumbnail is not None else None,
            "thumbnail_candidates": [asdict(candidate) for candidate in package.thumbnail_candidates],
        },
        "checklist": [asdict(item) for item in package.upload_checklist],
        "metadata": {
            "source_manifest": "cache/plans/publish-package.json",
            "publish_phase": package.metadata.get("phase"),
            "publish_platform": platform,
            "publisher_status": package.metadata.get("publisher_status"),
            "thumbnail_settings": package.metadata.get("thumbnail_settings"),
        },
    }


def publish_markdown(package: PublishPackage, *, selected_thumbnail_path: str | None = None) -> str:
    lines = [
        f"# Publish Package: {package.title}",
        "",
        "## Publisher Status",
        "",
        _publisher_status_text(package),
        "",
        "## Final Title",
        "",
        package.title,
        "",
        "## Alternate Titles",
        "",
    ]
    if package.alternate_titles:
        lines.extend(f"- {title}" for title in package.alternate_titles)
    else:
        lines.append("-")
    lines.extend(["", "## Description", "", _markdown_preserve_linebreaks(package.description), "", "## Tags", ""])
    lines.append(", ".join(package.tags) if package.tags else "-")
    lines.extend(["", "## Hashtags", ""])
    lines.append(" ".join(package.hashtags) if package.hashtags else "-")
    lines.extend(["", "## Pinned Comment", "", package.pinned_comment or "-", "", "## Chapters", ""])
    if package.chapters:
        lines.extend(f"- {_timestamp(chapter.start_sec)} {chapter.label}" for chapter in package.chapters)
    else:
        lines.append("-")
    lines.extend(["", "## Thumbnail Concepts", ""])
    if package.thumbnail_concepts:
        for concept in package.thumbnail_concepts:
            lines.extend(
                [
                    f"### {concept.concept_id}: {concept.overlay_text}",
                    "",
                    f"Visual: {concept.visual_direction}",
                    f"Source: {concept.source_hint or '-'}",
                    f"Why it works: {concept.rationale or '-'}",
                    "",
                ]
            )
    else:
        lines.append("-")
    lines.extend(["## Generated Thumbnails", ""])
    selected_path = selected_thumbnail_path or package.selected_thumbnail_path
    if selected_path:
        lines.append(f"Selected: {selected_path}")
        lines.append("")
    if package.thumbnail_candidates:
        for candidate in package.thumbnail_candidates:
            marker = "selected" if candidate.selected else "candidate"
            lines.append(f"- {candidate.path} ({candidate.width}x{candidate.height}, {marker})")
    else:
        lines.append("-")
    thumbnail_settings = package.metadata.get("thumbnail_settings")
    if isinstance(thumbnail_settings, dict):
        lines.extend(
            [
                "",
                "Settings:",
                f"- candidate_count: {thumbnail_settings.get('candidate_count')}",
                f"- selected_candidate: {thumbnail_settings.get('selected_candidate')}",
                f"- size: {thumbnail_settings.get('width')}x{thumbnail_settings.get('height')}",
                f"- aspect_ratio: {thumbnail_settings.get('aspect_ratio')}",
            ]
        )
    lines.append("")
    lines.extend(["## Upload Checklist", ""])
    for item in package.upload_checklist:
        marker = "x" if item.passed else " "
        detail = f" - {item.detail}" if item.detail else ""
        lines.append(f"- [{marker}] {item.item}{detail}")
    lines.append("")
    return "\n".join(lines)


def _copy_selected_thumbnail(context: PipelineContext, package: PublishPackage, upload_dir: Path) -> Path | None:
    selected_path = package.selected_thumbnail_path
    if not selected_path:
        selected = next((candidate for candidate in package.thumbnail_candidates if candidate.selected), None)
        selected_path = selected.path if selected is not None else None
    if not selected_path:
        return None
    source = context.project.resolve(selected_path)
    if not source.exists() or not source.is_file():
        return None
    target = upload_dir / "thumbnail.png"
    shutil.copyfile(source, target)
    return target


def _publisher_status_text(package: PublishPackage) -> str:
    status = str(package.metadata.get("publisher_status") or "unknown")
    if status == "applied":
        trace = package.metadata.get("publisher_trace")
        agent = trace.get("agent_name") if isinstance(trace, dict) else None
        suffix = f" ({agent})" if agent else ""
        return f"Agent-polished{suffix}"
    if status == "rejected":
        return "Agent attempted, deterministic fallback used"
    if status == "not_configured":
        return "Deterministic fallback (publisher agent not configured for this run)"
    return status


def _markdown_preserve_linebreaks(value: str) -> str:
    lines = value.rstrip().splitlines()
    return "\n".join(f"{line}  " if line else "" for line in lines)


def _agent_enhanced_package(
    context: PipelineContext,
    state: PipelineState,
    package: PublishPackage,
    *,
    agents: AgentRegistry,
    stage_name: str,
) -> PublishPackage:
    agent_input = AgentInput(
        role="publisher",
        task="Polish the finished episode's YouTube upload package.",
        context=_publisher_context(context, state, package),
        prior_intent=asdict(package),
        constraints=(
            "return paste-ready YouTube upload copy",
            "do not invent facts, sources, scenes, or visual moments",
            "keep title under 100 characters unless the channel context strongly requires otherwise",
            "make thumbnail overlay text short enough to read on mobile",
            "preserve factual/source transparency for researched episodes",
            "return thumbnail concepts only; do not generate image files",
        ),
    )
    try:
        result = agents.run(agent_input)
    except Exception as exc:
        if publisher_role_enabled(context.settings):
            raise PublishPackageError(
                "Publisher agent failed while agents.roles.publisher is true; deterministic publish fallback is disabled."
            ) from exc
        result = AgentResult(confidence=0.0)
        return _package_with_diagnostic(
            package,
            result,
            error=exc,
            stage_name=stage_name,
            fallback="deterministic publish package",
        )

    try:
        intent = validated_intent(result, role="publisher", required_keys=("title", "description", "thumbnail_concepts"))
        return _apply_publisher_intent(package, intent, result, state=state, publish_config=_publish_config(context))
    except AgentContractError as exc:
        if publisher_role_enabled(context.settings):
            raise PublishPackageError(
                "Publisher agent output was rejected while agents.roles.publisher is true; "
                "deterministic publish fallback is disabled."
            ) from exc
        return _package_with_diagnostic(
            package,
            result,
            error=exc,
            stage_name=stage_name,
            fallback="deterministic publish package",
        )


def _publisher_context(context: PipelineContext, state: PipelineState, package: PublishPackage) -> dict[str, Any]:
    episode = state.require_episode()
    return {
        "episode": {
            "episode_id": context.episode_id,
            "title": episode.title,
            "channel_id": episode.channel_id,
            "audience": episode.audience,
            "tone": episode.tone,
            "format": episode.format,
            "language": episode.language,
        },
        "deterministic_package": asdict(package),
        "production_brief": {
            "title": state.production_brief.title,
            "premise": state.production_brief.premise,
            "hook": state.production_brief.hook,
            "audience": state.production_brief.audience,
            "tone": state.production_brief.tone,
            "format": state.production_brief.format,
            "research_need": state.production_brief.research_need,
        }
        if state.production_brief is not None
        else None,
        "retention": {
            "core_question": state.retention.core_question,
            "opening_hook": state.retention.opening_hook,
            "viewer_implication": state.retention.viewer_implication,
            "closing_payoff": state.retention.closing_payoff,
            "reveal_ladder": state.retention.reveal_ladder,
        }
        if state.retention is not None
        else None,
        "editorial": {
            "title": state.editorial.title,
            "premise": state.editorial.premise,
            "beat_count": len(state.editorial.beats),
        }
        if state.editorial is not None
        else None,
        "script": {
            "title": state.script.title,
            "synopsis": state.script.synopsis,
            "segment_count": len(state.script.segments),
            "opening_text": state.script.segments[0].text if state.script.segments else None,
        }
        if state.script is not None
        else None,
        "scenes": tuple(
            {
                "scene_id": scene.scene_id,
                "title": scene.title,
                "role": scene.role,
                "duration_sec": scene.actual_duration_sec or scene.estimated_duration_sec,
                "narration_excerpt": _short_phrase(scene.narration, max_words=22),
            }
            for scene in state.scenes[:12]
        ),
        "research": {
            "topic": state.research.topic,
            "source_count": len(state.research.sources),
            "claim_count": len(state.research.claims),
            "sources": tuple(
                {
                    "source_id": source.source_id,
                    "title": source.title,
                    "publisher": source.publisher,
                    "url": source.url,
                }
                for source in state.research.sources[:8]
            ),
        }
        if state.research is not None
        else None,
        "review": {
            "passed": state.review.passed,
            "summary": state.review.summary,
            "warning_count": sum(1 for finding in state.review.findings if finding.severity == "warning"),
            "error_count": sum(1 for finding in state.review.findings if finding.severity == "error"),
        }
        if state.review is not None
        else None,
        "publish": _publish_config(context),
        "final_video_path": package.final_video_path,
        "primary_visual_asset": _primary_visual_asset(state),
    }


def _apply_publisher_intent(
    package: PublishPackage,
    intent: dict[str, Any],
    result: AgentResult,
    *,
    state: PipelineState,
    publish_config: dict[str, Any],
) -> PublishPackage:
    title = _apply_title_style(_clean_text(intent.get("title") or package.title)[:120].strip() or package.title, publish_config)
    thumbnail_concepts = _agent_thumbnail_concepts(intent.get("thumbnail_concepts"), fallback=package.thumbnail_concepts)
    alternate_titles = _alternate_title_options(
        title,
        [*_string_list(intent.get("alternate_titles")), *package.alternate_titles],
        limit=10,
    )
    hashtags = _merge_hashtags(_agent_hashtags(intent.get("hashtags"), fallback=package.hashtags), publish_config.get("default_hashtags"))
    description = _clean_multiline(intent.get("description")) or package.description
    description = _description_with_template_sections(
        description,
        state,
        chapters=package.chapters,
        hashtags=hashtags,
        publish_config=publish_config,
    )
    tags = _agent_tags(intent.get("tags"), fallback=package.tags)
    pinned_comment = _clean_text(intent.get("pinned_comment") or "") or _pinned_comment(
        title,
        state,
        publish_config=publish_config,
    )
    metadata = {
        **package.metadata,
        "phase": "phase_2_agent_polished_publish_pack",
        "publisher_used": True,
        "publisher_status": "applied",
        "publisher_trace": agent_trace_metadata(result, role="publisher", source="publisher_agent"),
        "publisher_notes": tuple(result.notes),
        "publisher_packaging_rationale": _clean_text(intent.get("packaging_rationale") or ""),
        "publisher_warnings": tuple(_string_list(intent.get("warnings"))),
        "publish_template": _publish_template_metadata(publish_config),
    }
    return replace(
        package,
        title=title,
        alternate_titles=alternate_titles,
        description=description.rstrip() + "\n",
        hashtags=hashtags,
        tags=tags,
        pinned_comment=pinned_comment,
        thumbnail_concepts=thumbnail_concepts,
        metadata=metadata,
    )


def _agent_thumbnail_concepts(value: Any, *, fallback: tuple[ThumbnailConcept, ...]) -> tuple[ThumbnailConcept, ...]:
    if not isinstance(value, (list, tuple)):
        return fallback
    concepts: list[ThumbnailConcept] = []
    for index, item in enumerate(value, start=1):
        if not isinstance(item, dict):
            continue
        overlay_text = _overlay_text(item.get("overlay_text") or "")
        visual_direction = _clean_text(item.get("visual_direction") or "")
        if not overlay_text or not visual_direction:
            continue
        concepts.append(
            ThumbnailConcept(
                concept_id=_clean_text(item.get("concept_id") or f"thumb-{index:02d}"),
                overlay_text=overlay_text,
                visual_direction=visual_direction,
                source_hint=_clean_optional(item.get("source_hint")),
                rationale=_clean_optional(item.get("rationale")),
            )
        )
    return tuple(concepts[:5]) or fallback


def _agent_hashtags(value: Any, *, fallback: tuple[str, ...]) -> tuple[str, ...]:
    hashtags = []
    for item in _string_list(value):
        tag = item.strip()
        if not tag:
            continue
        if not tag.startswith("#"):
            tag = f"#{tag}"
        tag = "#" + "".join(char for char in tag[1:] if char.isalnum())
        if len(tag) > 1 and tag not in hashtags:
            hashtags.append(tag)
    return tuple(hashtags[:5]) or fallback


def _agent_tags(value: Any, *, fallback: tuple[str, ...]) -> tuple[str, ...]:
    tags = []
    for item in _string_list(value):
        tag = _tag(item)
        if tag and tag not in tags:
            tags.append(tag)
    return tuple(tags[:30]) or fallback


def _package_with_diagnostic(
    package: PublishPackage,
    result: AgentResult,
    *,
    error: Exception,
    stage_name: str,
    fallback: str,
) -> PublishPackage:
    diagnostic = agent_failure_diagnostic(
        result,
        role="publisher",
        source="publisher_agent",
        error=error,
        stage=stage_name,
        fallback=fallback,
    )
    return _package_with_metadata(
        package,
        publisher_used=True,
        publisher_status="rejected",
        agent_diagnostics=(diagnostic,),
    )


def _package_with_metadata(package: PublishPackage, **metadata: Any) -> PublishPackage:
    return replace(package, metadata={**package.metadata, **metadata})


def _description_for_state(
    state: PipelineState,
    *,
    title: str,
    chapters: tuple[PublishChapter, ...],
    hashtags: tuple[str, ...],
    publish_config: dict[str, Any] | None = None,
) -> str:
    publish_config = publish_config or {}
    hook = _description_hook(state, title)
    summary = _summary_body(state, title)
    template = _description_template(publish_config)
    opening = _format_template_text(template.get("opening") or "{hook}\n\n{summary}", title=title, hook=hook, summary=summary)
    lines = [opening]
    _append_description_template_sections(lines, state, chapters=chapters, hashtags=hashtags, publish_config=publish_config)
    return "\n".join(line for line in lines if line is not None).strip() + "\n"


def _description_with_template_sections(
    description: str,
    state: PipelineState,
    *,
    chapters: tuple[PublishChapter, ...],
    hashtags: tuple[str, ...],
    publish_config: dict[str, Any],
) -> str:
    lines = [description.strip()]
    _append_description_template_sections(lines, state, chapters=chapters, hashtags=hashtags, publish_config=publish_config)
    return "\n".join(line for line in lines if line is not None).strip() + "\n"


def _append_description_template_sections(
    lines: list[str],
    state: PipelineState,
    *,
    chapters: tuple[PublishChapter, ...],
    hashtags: tuple[str, ...],
    publish_config: dict[str, Any],
) -> None:
    template = _description_template(publish_config)
    if template.get("include_chapters", True) and chapters:
        lines.extend(["", "Chapters:"])
        lines.extend(f"{_timestamp(chapter.start_sec)} {chapter.label}" for chapter in chapters)
    if template.get("include_sources", True) and state.research is not None and state.research.sources:
        lines.extend(["", "Sources:"])
        for source in state.research.sources[:8]:
            label = _clean_text(source.title or source.publisher or source.source_id)
            url = f" - {source.url}" if source.url else ""
            lines.append(f"- {label}{url}")
    links = _default_links(publish_config)
    if links:
        lines.extend(["", "Links:"])
        lines.extend(f"- {label}: {url}" for label, url in links)
    recurring_cta = _clean_text(publish_config.get("recurring_cta") or "")
    if recurring_cta:
        lines.extend(["", recurring_cta])
    closing = _clean_multiline(template.get("closing"))
    if closing:
        lines.extend(["", closing])
    if hashtags:
        lines.extend(["", " ".join(hashtags)])


def _publish_config(context: PipelineContext) -> dict[str, Any]:
    value = context.settings.get("publish") if isinstance(context.settings, dict) else None
    return value if isinstance(value, dict) else {}


def _publish_platform(publish_config: dict[str, Any]) -> str:
    platform = _tag(str(publish_config.get("platform") or "youtube"))
    return platform or "youtube"


def _description_template(publish_config: dict[str, Any]) -> dict[str, Any]:
    value = publish_config.get("description_template")
    return value if isinstance(value, dict) else {}


def _title_style(publish_config: dict[str, Any]) -> dict[str, Any]:
    value = publish_config.get("title_style")
    return value if isinstance(value, dict) else {}


def _apply_title_style(title: str, publish_config: dict[str, Any]) -> str:
    styled = _clean_text(title)
    style = _title_style(publish_config)
    for phrase in _string_list(style.get("avoid")):
        styled = _remove_phrase(styled, phrase)
    max_length = _positive_int(style.get("max_length"), default=0)
    if max_length > 0:
        styled = _truncate_title(styled, max_length=max(16, max_length))
    return styled or _clean_text(title)


def _merge_hashtags(base: tuple[str, ...], configured: Any) -> tuple[str, ...]:
    result: list[str] = []
    for item in [*base, *_string_list(configured)]:
        tag = item.strip()
        if not tag:
            continue
        if not tag.startswith("#"):
            tag = f"#{tag}"
        tag = "#" + "".join(char for char in tag[1:] if char.isalnum())
        if len(tag) > 1 and tag not in result:
            result.append(tag)
    return tuple(result[:8])


def _default_links(publish_config: dict[str, Any]) -> tuple[tuple[str, str], ...]:
    raw = publish_config.get("default_links")
    if not isinstance(raw, (list, tuple)):
        return ()
    links: list[tuple[str, str]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        label = _clean_text(item.get("label") or "")
        url = _clean_text(item.get("url") or "")
        if label and url:
            links.append((label, url))
    return tuple(links[:8])


def _publish_template_metadata(publish_config: dict[str, Any]) -> dict[str, Any]:
    title_style = _title_style(publish_config)
    description_template = _description_template(publish_config)
    pinned_comment_style = publish_config.get("pinned_comment_style")
    thumbnail_style = publish_config.get("thumbnail_style")
    return {
        "title_max_length": title_style.get("max_length"),
        "title_pattern": title_style.get("pattern"),
        "default_link_count": len(_default_links(publish_config)),
        "default_hashtags": tuple(_merge_hashtags((), publish_config.get("default_hashtags"))),
        "description_template_used": bool(description_template),
        "include_chapters": description_template.get("include_chapters", True),
        "include_sources": description_template.get("include_sources", True),
        "pinned_comment_template_used": isinstance(pinned_comment_style, dict)
        and bool(_clean_text(pinned_comment_style.get("template") or "")),
        "thumbnail_style": thumbnail_style if isinstance(thumbnail_style, dict) else {},
    }


def _format_template_text(template: str, *, title: str, hook: str, summary: str) -> str:
    values = {"title": title, "hook": hook, "summary": summary}
    try:
        return _clean_multiline(template.format(**values))
    except (KeyError, ValueError):
        return _clean_multiline(f"{hook}\n\n{summary}")


def _remove_phrase(value: str, phrase: str) -> str:
    cleaned = _clean_text(value)
    target = _clean_text(phrase)
    if not target:
        return cleaned
    lowered = cleaned.lower()
    needle = target.lower()
    while needle in lowered:
        index = lowered.index(needle)
        cleaned = _clean_text(f"{cleaned[:index]} {cleaned[index + len(target):]}")
        lowered = cleaned.lower()
    return cleaned.strip(" -:|")


def _truncate_title(value: str, *, max_length: int) -> str:
    cleaned = _clean_text(value)
    if len(cleaned) <= max_length:
        return cleaned
    words = cleaned.split()
    result = ""
    for word in words:
        candidate = f"{result} {word}".strip()
        if len(candidate) > max_length - 1:
            break
        result = candidate
    return (result.rstrip(" -:|") + "...") if result else cleaned[: max_length - 3].rstrip() + "..."


def _positive_int(value: Any, *, default: int) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return default
    return parsed if parsed > 0 else default


def _description_hook(state: PipelineState, title: str) -> str:
    if state.retention is not None and state.retention.opening_hook:
        return _sentence(state.retention.opening_hook)
    if state.editorial is not None and state.editorial.premise:
        return _sentence(state.editorial.premise)
    if state.script is not None and state.script.synopsis:
        return _sentence(state.script.synopsis)
    return _sentence(title)


def _summary_body(state: PipelineState, title: str) -> str:
    if state.script is not None and state.script.synopsis:
        return _sentence(state.script.synopsis)
    if state.editorial is not None and state.editorial.premise:
        return _sentence(state.editorial.premise)
    if state.scenes:
        labels = ", ".join(scene.title for scene in state.scenes[:3])
        return f"This episode follows {labels}."
    return f"Watch {title}."


def _title_options(title: str, state: PipelineState) -> tuple[str, ...]:
    options = []
    if state.retention is not None and state.retention.core_question:
        question = _clean_text(state.retention.core_question).rstrip("?")
        options.append(f"{question}?")
    if state.editorial is not None and state.editorial.premise:
        premise = _short_phrase(state.editorial.premise, max_words=8)
        options.append(f"{title}: {premise}"[:100].rstrip(" :-"))
    if state.scenes:
        options.append(f"What {title} Reveals"[:90].rstrip())
        options.append(f"The Moment Behind {title}"[:90].rstrip())
    return _alternate_title_options(title, options, limit=8)


def _chapters_for_state(state: PipelineState) -> tuple[PublishChapter, ...]:
    if state.timing is not None and state.timing.cues:
        scene_by_id = {scene.scene_id: scene for scene in state.scenes}
        chapters: list[PublishChapter] = []
        seen: set[str] = set()
        for cue in sorted(state.timing.cues, key=lambda item: item.start_sec):
            if cue.scene_id in seen:
                continue
            seen.add(cue.scene_id)
            scene = scene_by_id.get(cue.scene_id)
            label = scene.title if scene is not None else cue.text or cue.scene_id
            chapters.append(PublishChapter(start_sec=max(0.0, cue.start_sec), label=_chapter_label(label)))
        if chapters and chapters[0].start_sec > 0:
            chapters[0] = PublishChapter(start_sec=0.0, label=chapters[0].label)
        return tuple(chapters[:12])

    start = 0.0
    chapters = []
    for scene in state.scenes[:12]:
        chapters.append(PublishChapter(start_sec=start, label=_chapter_label(scene.title)))
        start += scene.actual_duration_sec or scene.estimated_duration_sec or 30.0
    return tuple(chapters)


def _tags_for_state(state: PipelineState) -> tuple[str, ...]:
    raw: list[str] = []
    if state.episode is not None:
        raw.extend(_words(state.episode.channel_id or ""))
        raw.extend(_words(state.episode.tone or ""))
        raw.extend(_words(state.episode.title))
    if state.production_brief is not None:
        raw.extend(_words(state.production_brief.format or ""))
        raw.extend(_words(state.production_brief.tone or ""))
    if state.editorial is not None:
        raw.extend(_words(state.editorial.title))
    for scene in state.scenes:
        raw.append(scene.role)
        raw.extend(_words(scene.title))
    tags = []
    for value in raw:
        tag = _tag(value)
        if tag and tag not in tags:
            tags.append(tag)
    return tuple(tags[:25])


def _hashtags_for_state(state: PipelineState) -> tuple[str, ...]:
    tags = _tags_for_state(state)
    selected = [tag for tag in tags if len(tag) > 3][:3]
    if not selected and state.episode is not None:
        selected = [_tag(state.episode.title)]
    return tuple(f"#{tag.replace('-', '')}" for tag in selected if tag)


def _pinned_comment(title: str, state: PipelineState, *, publish_config: dict[str, Any] | None = None) -> str:
    publish_config = publish_config or {}
    pinned_style = publish_config.get("pinned_comment_style")
    if isinstance(pinned_style, dict):
        template = _clean_text(pinned_style.get("template") or "")
        if template:
            hook = _description_hook(state, title)
            summary = _summary_body(state, title)
            return _format_template_text(template, title=title, hook=hook, summary=summary) or template
    question = None
    if state.retention is not None:
        question = state.retention.core_question or state.retention.viewer_implication
    if question:
        return f"What stood out to you most: {_clean_text(question).rstrip('?')}?"
    return f"What part of {title} stayed with you most?"


def _thumbnail_concepts(state: PipelineState, *, title: str) -> tuple[ThumbnailConcept, ...]:
    strongest_scene = _strongest_scene(state)
    visual_asset = _primary_visual_asset(state)
    overlay = _overlay_text(title)
    scene_label = strongest_scene.title if strongest_scene is not None else title
    visual_direction = strongest_scene.beats[0].description if strongest_scene and strongest_scene.beats else scene_label
    return (
        ThumbnailConcept(
            concept_id="thumb-01",
            overlay_text=overlay,
            visual_direction=f"One clear subject from '{scene_label}' with high contrast negative space for text.",
            source_hint=visual_asset or "Use the strongest final-video frame.",
            rationale="Fast to read and closely tied to the finished episode.",
        ),
        ThumbnailConcept(
            concept_id="thumb-02",
            overlay_text=_overlay_text(scene_label),
            visual_direction=f"Close, emotional crop of the central conflict: {visual_direction}",
            source_hint=visual_asset or "Use the strongest planned visual asset.",
            rationale="Makes the viewer feel the question before reading the title.",
        ),
        ThumbnailConcept(
            concept_id="thumb-03",
            overlay_text="WHAT HAPPENED?",
            visual_direction=f"Before-and-after style composition built around {scene_label}.",
            source_hint="Generated or composited from episode visuals.",
            rationale="Creates a curiosity gap without changing the promise of the video.",
        ),
    )


def _checklist(state: PipelineState, *, final_video_path: Path | None) -> tuple[UploadChecklistItem, ...]:
    final_exists = final_video_path is not None and final_video_path.exists()
    review_passed = state.review is not None and state.review.passed
    return (
        UploadChecklistItem("Final MP4 exists", final_exists, _path_detail(final_video_path)),
        UploadChecklistItem("Automated review passed", review_passed, state.review.summary if state.review else None),
        UploadChecklistItem(
            "Audio mix completed",
            state.assembly is not None and state.assembly.metadata.get("audio_mix_status") == "mixed",
            state.assembly.metadata.get("audio_mix_status") if state.assembly else None,
        ),
        UploadChecklistItem(
            "Subtitles prepared",
            state.assembly is not None and state.assembly.metadata.get("subtitle_status") in {"written", "burned_in", "skipped"},
            state.assembly.metadata.get("subtitle_status") if state.assembly else None,
        ),
        UploadChecklistItem("Title and description ready", True),
        UploadChecklistItem("Thumbnail concept selected", bool(_thumbnail_concepts(state, title=state.episode.title if state.episode else "Episode"))),
    )


def _final_output_path(context: PipelineContext, state: PipelineState) -> Path | None:
    if state.assembly is None or not state.assembly.output_path:
        return None
    return context.project.resolve(state.assembly.output_path)


def _primary_visual_asset(state: PipelineState) -> str | None:
    if state.assets is None:
        return None
    for asset in state.assets.assets:
        if asset.kind in {"image", "video"} and not asset.metadata.get("placeholder"):
            return asset.path
    return None


def _strongest_scene(state: PipelineState):
    if not state.scenes:
        return None
    for scene in state.scenes:
        if scene.role in {"intro", "evidence"}:
            return scene
    return state.scenes[0]


def _path_detail(path: Path | None) -> str | None:
    if path is None:
        return None
    return path.as_posix()


def _chapter_label(value: str) -> str:
    return _short_phrase(value, max_words=7).strip(" .:-") or "Chapter"


def _overlay_text(value: str) -> str:
    phrase = _short_phrase(value, max_words=4).upper()
    return phrase[:28].strip(" .:-") or "WATCH THIS"


def _short_phrase(value: str | None, *, max_words: int) -> str:
    text = _clean_text(value or "")
    if not text:
        return ""
    words = text.replace("?", "").replace("!", "").split()
    return " ".join(words[:max_words])


def _sentence(value: str | None) -> str:
    text = _clean_text(value or "")
    if not text:
        return ""
    first = text.split(". ", 1)[0].strip()
    if first and first[-1] not in ".!?":
        first += "."
    return first


def _timestamp(seconds: float) -> str:
    total = max(0, int(seconds))
    minutes, sec = divmod(total, 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{sec:02d}"
    return f"{minutes}:{sec:02d}"


def _words(value: str) -> tuple[str, ...]:
    return tuple(part for part in value.replace("-", " ").replace("_", " ").split() if part)


def _tag(value: str) -> str:
    cleaned = "".join(char.lower() if char.isalnum() else "-" for char in value.strip())
    return "-".join(part for part in cleaned.split("-") if part)


def _unique_text(values: list[str], *, limit: int) -> tuple[str, ...]:
    result = []
    for value in values:
        cleaned = _clean_text(value)
        if cleaned and cleaned not in result:
            result.append(cleaned)
    return tuple(result[:limit])


def _alternate_title_options(title: str, values: list[str], *, limit: int) -> tuple[str, ...]:
    final = _clean_text(title).casefold()
    return tuple(value for value in _unique_text(values, limit=limit + 1) if value.casefold() != final)[:limit]


def _string_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [_clean_text(value)] if _clean_text(value) else []
    if isinstance(value, (list, tuple)):
        return [_clean_text(item) for item in value if _clean_text(item)]
    return []


def _clean_optional(value: Any) -> str | None:
    text = _clean_text(value)
    return text or None


def _clean_multiline(value: Any) -> str:
    if value is None:
        return ""
    lines = [_clean_text(line) for line in str(value).splitlines()]
    return "\n".join(line for line in lines if line).strip()


def _clean_text(value: str) -> str:
    return " ".join(str(value or "").split())
