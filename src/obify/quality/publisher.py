from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from obify.pipeline.context import PipelineContext
from obify.pipeline.state import PipelineState
from obify.quality.approval import PublishReadinessPolicy, build_publish_gate


def build_publish_package(context: PipelineContext, state: PipelineState) -> dict[str, Any]:
    """Create the deterministic publish handoff for a completed episode."""

    episode = state.require_episode()
    editorial = state.editorial
    script = state.script
    title = _clean_text(episode.title or context.episode_id)
    final_output_path = _final_output_path(context, state)
    gate = build_publish_gate(
        context,
        state,
        decision=state.approval.decision if state.approval is not None else None,
        policy=_readiness_policy_from_context(context),
    )
    tags = _tags_for_state(state)
    description = _description_for_state(state)
    return {
        "kind": "obify.v2.publish_package",
        "episode_id": context.episode_id,
        "channel_id": episode.channel_id,
        "status": gate["status"],
        "final_status": gate["final_status"],
        "final_decision": gate["final_decision"],
        "publishable": gate["publishable"],
        "publish_gate": gate,
        "final_output_path": context.project.relative_path(final_output_path) if final_output_path else None,
        "review_summary": state.review.summary if state.review is not None else None,
        "title_options": _title_options(title, editorial.premise if editorial else None),
        "description": description,
        "tags": tags,
        "thumbnail_brief": _thumbnail_brief(state),
        "checklist": _checklist(state, final_output_path=final_output_path),
        "metadata": {
            "duration_sec": state.timing.duration_sec if state.timing is not None else None,
            "scene_count": len(state.scenes),
            "script_segment_count": len(script.segments) if script is not None else 0,
            "template_assignment_count": len(state.templates.assignments) if state.templates is not None else 0,
            "audio_mix_status": state.assembly.metadata.get("audio_mix_status") if state.assembly is not None else None,
            "audio_mean_volume_db": state.assembly.metadata.get("audio_mean_volume_db") if state.assembly is not None else None,
            "audio_max_volume_db": state.assembly.metadata.get("audio_max_volume_db") if state.assembly is not None else None,
        },
    }


def write_publish_package(context: PipelineContext, state: PipelineState) -> tuple[Path, Path]:
    package = build_publish_package(context, state)
    manifest_path = context.cache.review_artifact("publish-package")
    checklist_path = context.project.reviews_dir / "publish-checklist.md"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(package, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
    checklist_path.write_text(_checklist_markdown(package), encoding="utf-8")
    return manifest_path, checklist_path


def _readiness_policy_from_context(context: PipelineContext) -> PublishReadinessPolicy | None:
    policy = context.settings.get("readiness_policy")
    return policy if isinstance(policy, PublishReadinessPolicy) else None


def _final_output_path(context: PipelineContext, state: PipelineState) -> Path | None:
    if state.assembly is None or not state.assembly.output_path:
        return None
    return context.project.resolve(state.assembly.output_path)


def _title_options(title: str, premise: str | None) -> tuple[str, ...]:
    compact = title[:80].strip()
    if not premise:
        return (compact,)
    hook = _sentence(premise)
    options = [compact]
    if hook and hook.lower() not in compact.lower():
        options.append(f"{compact}: {hook}"[:100].rstrip(" :-"))
    options.append(f"What {compact} Reveals"[:100].rstrip())
    return tuple(dict.fromkeys(option for option in options if option))


def _description_for_state(state: PipelineState) -> str:
    episode = state.require_episode()
    premise = state.editorial.premise if state.editorial is not None else episode.source_prompt or episode.title
    lines = [_sentence(premise) or episode.title, ""]
    if state.research is not None and state.research.sources:
        lines.append("Sources:")
        for source in state.research.sources[:5]:
            label = source.title or source.url or source.source_id
            url = f" - {source.url}" if source.url else ""
            lines.append(f"- {label}{url}")
        lines.append("")
    lines.append("Produced with Obify.")
    return "\n".join(lines).strip() + "\n"


def _tags_for_state(state: PipelineState) -> tuple[str, ...]:
    episode = state.require_episode()
    raw: list[str] = ["obify"]
    raw.extend(_words(episode.channel_id or ""))
    raw.extend(_words(episode.tone or ""))
    raw.extend(_words(episode.title))
    for scene in state.scenes:
        raw.append(scene.role)
        raw.extend(scene.desired_template_tags)
    if state.production_brief is not None:
        raw.extend(_words(state.production_brief.tone or ""))
        raw.extend(_words(state.production_brief.format or ""))
    cleaned = []
    for item in raw:
        tag = _slug(item)
        if tag and tag not in cleaned:
            cleaned.append(tag)
    return tuple(cleaned[:20])


def _thumbnail_brief(state: PipelineState) -> dict[str, Any]:
    episode = state.require_episode()
    first_scene = state.scenes[0] if state.scenes else None
    primary_visual = next(
        (
            asset.path
            for asset in state.assets.assets
            if state.assets is not None and asset.kind in {"image", "video"} and not asset.metadata.get("placeholder")
        ),
        None,
    ) if state.assets is not None else None
    title_text = episode.title[:42].strip()
    return {
        "headline": title_text,
        "visual_direction": first_scene.title if first_scene is not None else episode.title,
        "primary_visual_asset": primary_visual,
        "composition": "strong subject, readable negative space, high contrast title area",
        "avoid": ("tiny text", "cluttered composition", "misleading imagery"),
    }


def _checklist(state: PipelineState, *, final_output_path: Path | None) -> tuple[dict[str, Any], ...]:
    final_exists = final_output_path is not None and final_output_path.exists()
    human_approved = state.approval is not None and state.approval.creative_approved
    publishable = state.approval is not None and state.approval.publishable
    return (
        {"item": "Final MP4 exists", "passed": final_exists},
        {"item": "Automated review passed", "passed": state.review is not None and state.review.passed},
        {"item": "Audio mix completed", "passed": state.assembly is not None and state.assembly.metadata.get("audio_mix_status") == "mixed"},
        {"item": "No blocked render jobs", "passed": state.render is not None and all(job.status != "blocked" for job in state.render.jobs)},
        {"item": "Human approval recorded", "passed": human_approved},
        {"item": "Ready for upload", "passed": publishable},
    )


def _checklist_markdown(package: dict[str, Any]) -> str:
    lines = [
        f"# Publish Checklist: {package['episode_id']}",
        "",
        f"Status: {package['status']}",
        f"Final decision: {package.get('final_status', '-')}",
        f"Final video: {package.get('final_output_path') or '-'}",
        "",
        "## Title Options",
    ]
    lines.extend(f"- {title}" for title in package["title_options"])
    lines.extend(["", "## Checklist"])
    for item in package["checklist"]:
        marker = "x" if item["passed"] else " "
        lines.append(f"- [{marker}] {item['item']}")
    lines.extend(["", "## Thumbnail Brief", package["thumbnail_brief"]["visual_direction"], ""])
    return "\n".join(lines)


def _clean_text(value: str) -> str:
    return " ".join(value.split())


def _sentence(value: str | None) -> str:
    if not value:
        return ""
    text = _clean_text(value)
    if not text:
        return ""
    return text.split(". ", 1)[0].rstrip(".") + "."


def _words(value: str) -> tuple[str, ...]:
    return tuple(part for part in value.replace("-", " ").replace("_", " ").split() if part)


def _slug(value: str) -> str:
    cleaned = "".join(char.lower() if char.isalnum() else "-" for char in value.strip())
    return "-".join(part for part in cleaned.split("-") if part)
