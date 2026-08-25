from __future__ import annotations

import shutil
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any, Mapping

from obify.agents import (
    AgentContractError,
    AgentInput,
    AgentRegistry,
    AgentResult,
    agent_failure_diagnostic,
    agent_trace_metadata,
    validated_intent,
)
from obify.agents.runtime import agent_timeout_sec, run_agent_with_timeout
from obify.domain import (
    EpisodeStrategyBrief,
    PackagingCandidate,
    PublishChapter,
    PublishPackage,
    ThumbnailArtDirection,
    ThumbnailConcept,
    UploadChecklistItem,
)
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.shared.creative_brief import creative_brief_for_role
from obify.pipeline.observability.activity import emit_stage_activity
from obify.pipeline.contracts.state import PipelineState
from obify.quality.thumbnails import write_thumbnail_mobile_preview
from obify.pipeline.stages.plan.strategy.handoff import (
    episode_strategy_from_state,
    episode_strategy_payload,
    strategy_handoff_metadata,
)


class PublishPackageError(RuntimeError):
    """Raised when the publish package cannot satisfy configured publish policy."""


INTERNAL_PUBLIC_COPY_PHRASES = (
    "viewer-centered",
    "documentary explainer",
    "direct explainer",
    "this episode follows",
    "upload package",
    "production brief",
    "audience avatar",
    "retention",
)
DESCRIPTION_METADATA_HEADINGS = ("Chapters", "Sources", "Links", "Tags", "Hashtags")
PACKAGING_PSYCHOLOGY_ANGLES = (
    "identity_tension",
    "contradiction",
    "hidden_mechanism",
    "relief_promise",
    "mistake_correction",
    "unfinished_question",
)
THUMBNAIL_VISUAL_STRATEGIES = (
    "reaction_evidence",
    "contradiction",
    "mechanism",
    "object",
    "transformation",
    "unanswered_evidence",
)
GENERIC_THUMBNAIL_OVERLAYS = {
    "WHAT HAPPENED",
    "WATCH THIS",
    "THE TRUTH",
    "SHOCKING",
    "HIDDEN TRUTH",
    "WHAT CHANGED",
    "WHY NOW",
    "STILL STUCK",
}
INCOMPLETE_OVERLAY_END_WORDS = {
    "A",
    "AN",
    "AND",
    "ARE",
    "AT",
    "FOR",
    "FROM",
    "FEELS",
    "IN",
    "OF",
    "ON",
    "OR",
    "THE",
    "TO",
    "WITH",
    "WITHOUT",
    "YOUR",
}
VIEWER_TENSION_WORDS = {
    "broke",
    "tight",
    "smaller",
    "stuck",
    "wrong",
    "hidden",
    "why",
    "where",
    "still",
    "never",
    "trap",
    "cost",
    "contradiction",
    "curiosity",
    "doubt",
    "expectation",
    "question",
    "reality",
    "pressure",
    "money",
    "salary",
    "rent",
}
BLAND_DESCRIPTION_STARTS = (
    "a documentary",
    "an explainer",
    "in this video",
    "this episode",
    "this video",
    "we explain",
    "we explore",
)
GENERIC_DISCOVERY_TAGS = {
    "a",
    "about",
    "after",
    "and",
    "clear",
    "cinematic",
    "documentary",
    "explainer",
    "feels",
    "for",
    "from",
    "how",
    "move",
    "personal",
    "practical",
    "the",
    "this",
    "video",
    "why",
    "with",
    "you",
    "your",
}
DISCOVERY_STOP_WORDS = GENERIC_DISCOVERY_TAGS | {
    "actually",
    "become",
    "because",
    "before",
    "behind",
    "better",
    "bigger",
    "every",
    "into",
    "less",
    "like",
    "more",
    "once",
    "only",
    "really",
    "still",
    "than",
    "that",
    "what",
    "when",
    "where",
}
DISCOVERY_TAG_LIBRARY: tuple[tuple[tuple[str, ...], str], ...] = (
    (("salary", "abroad"), "salary abroad"),
    (("bigger salary", "abroad"), "higher salary abroad"),
    (("cost of living",), "cost of living"),
    (("cost of living", "abroad"), "cost of living abroad"),
    (("move abroad",), "moving abroad finances"),
    (("moving abroad",), "moving abroad finances"),
    (("expat",), "expat finance"),
    (("rent", "abroad"), "rent abroad"),
    (("tax", "abroad"), "taxes abroad"),
    (("exchange rate",), "exchange rates"),
    (("currency",), "currency exchange"),
    (("monthly", "budget"), "monthly budget abroad"),
    (("take-home",), "take home pay"),
    (("take home",), "take home pay"),
    (("new country",), "new country expenses"),
    (("cross-border",), "cross border money"),
    (("cross border",), "cross border money"),
    (("personal finance",), "personal finance"),
    (("family", "messages"), "family obligations abroad"),
    (("numbeo",), "cost of living comparison"),
    (("rentcafe",), "cost of living calculator"),
)
DISCOVERY_HASHTAG_BY_TAG: dict[str, str] = {
    "salary abroad": "#SalaryAbroad",
    "higher salary abroad": "#SalaryAbroad",
    "cost of living abroad": "#CostOfLiving",
    "cost of living": "#CostOfLiving",
    "moving abroad finances": "#MovingAbroad",
    "expat finance": "#ExpatFinance",
    "personal finance": "#PersonalFinance",
    "cross border money": "#MoneyAbroad",
}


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
        return _package_with_metadata(
            package, publisher_used=False, publisher_status="not_configured"
        )
    return _agent_metadata_package(context, state, package, agents=agents, stage_name=stage_name)


def publisher_role_enabled(settings: dict[str, Any]) -> bool:
    agents = settings.get("agents")
    if not isinstance(agents, dict) or agents.get("enabled", True) is False:
        return False
    roles = agents.get("roles")
    return isinstance(roles, dict) and roles.get("publisher") is True


def _locked_thumbnail_config(
    context: PipelineContext, *, episode_title: str
) -> dict[str, Any] | None:
    """Read and validate the creator-owned one-title, one-thumbnail contract."""

    publish = _publish_config(context)
    thumbnail = publish.get("thumbnail") if isinstance(publish.get("thumbnail"), dict) else {}
    if not thumbnail:
        return None
    # Existing persisted plans and third-party callers may still carry the former
    # thumbnail settings shape. They keep the legacy path until their YAML is
    # migrated; a config that starts the locked shape must satisfy it completely.
    if "prompt" not in thumbnail and "overlay_text" not in thumbnail:
        return None
    title = _clean_text(context.settings.get("title") or episode_title)
    prompt = _clean_text(thumbnail.get("prompt"))
    overlay = _clean_text(thumbnail.get("overlay_text"))
    if not title:
        raise PublishPackageError("YAML-locked packaging requires a non-empty top-level title.")
    if len(title) > 100:
        raise PublishPackageError("YAML-locked packaging title must be 100 characters or fewer.")
    if not prompt:
        raise PublishPackageError("YAML-locked packaging requires publish.thumbnail.prompt.")
    if not overlay:
        raise PublishPackageError("YAML-locked packaging requires publish.thumbnail.overlay_text.")
    if len(overlay.split()) > 5:
        raise PublishPackageError(
            "publish.thumbnail.overlay_text must contain five words or fewer for mobile readability."
        )
    raw_references = thumbnail.get("reference_images") or ()
    if isinstance(raw_references, str):
        raw_references = (raw_references,)
    if not isinstance(raw_references, (list, tuple)):
        raise PublishPackageError(
            "publish.thumbnail.reference_images must be null, one local image path, or a list of local image paths."
        )
    references: list[str] = []
    for raw_path in raw_references:
        path_text = _clean_text(raw_path)
        if not path_text:
            continue
        path = context.project.resolve(path_text)
        if not path.is_file() or path.suffix.lower() not in {".jpg", ".jpeg", ".png", ".webp"}:
            raise PublishPackageError(
                f"Thumbnail reference image does not exist or is unsupported: {path_text}"
            )
        references.append(path.as_posix())
    concept = ThumbnailConcept(
        concept_id="yaml-thumbnail-01",
        overlay_text=overlay,
        visual_direction=prompt,
        source_hint=references[0] if references else None,
        rationale="Creator-locked YAML thumbnail prompt.",
        art_direction=ThumbnailArtDirection(
            visual_strategy="reaction_evidence",
            primary_subject="Creator-defined in publish.thumbnail.prompt.",
            emotional_read="Creator-defined thumbnail composition.",
            supporting_proof="Creator-defined in publish.thumbnail.prompt.",
            composition="Use the creator-authored thumbnail prompt verbatim.",
            text_safe_zone="left",
            graphic_device="arrow",
            evidence_anchor="Creator-defined in publish.thumbnail.prompt.",
        ),
    )
    candidate = PackagingCandidate(
        candidate_id="yaml-package-01",
        title=title,
        thumbnail=concept,
        title_thumbnail_relationship="Creator-locked YAML title and thumbnail prompt.",
        status="creator_locked",
        selected=True,
    )
    return {
        "title": title,
        "prompt": prompt,
        "reference_images": tuple(references),
        "concept": concept,
        "candidate": candidate,
    }


def refresh_yaml_locked_thumbnail(
    context: PipelineContext, package: PublishPackage
) -> PublishPackage:
    """Refresh creator-owned thumbnail fields without regenerating upload metadata."""

    locked = _locked_thumbnail_config(context, episode_title=package.title)
    if locked is None:
        return package
    return replace(
        package,
        title=locked["title"],
        alternate_titles=(),
        thumbnail_concepts=(locked["concept"],),
        packaging_candidates=(locked["candidate"],),
        metadata={
            **package.metadata,
            "yaml_locked_packaging": True,
            "yaml_thumbnail_prompt": locked["prompt"],
            "yaml_thumbnail_reference_images": locked["reference_images"],
            "packaging_mode": "yaml_locked",
            "packaging_idea_count": 1,
            "packaging_finalist_count": 1,
            "packaging_selected_candidate_id": locked["candidate"].candidate_id,
            "packaging_selection_status": "creator_locked",
        },
    )


def _agent_metadata_package(
    context: PipelineContext,
    state: PipelineState,
    package: PublishPackage,
    *,
    agents: AgentRegistry,
    stage_name: str,
) -> PublishPackage:
    """Ask the publisher for metadata only; title and thumbnail remain creator-owned."""

    try:
        emit_stage_activity(
            context,
            stage=stage_name,
            action="asking publisher",
            subject="upload metadata",
            progress="one pass",
            detail="description, tags, hashtags, and pinned comment",
            prefix="Upload Package",
        )
        result = _run_publisher_agent(
            context,
            agents,
            _metadata_publisher_agent_input(context, state, package),
        )
        intent = validated_intent(
            result,
            role="publisher",
            required_keys=("description", "tags", "hashtags", "pinned_comment"),
        )
        if not _clean_multiline(intent.get("description")):
            raise AgentContractError("publisher metadata response must include a public description")
        return _apply_metadata_intent(
            package,
            intent,
            result,
            state=state,
            publish_config=_publish_config(context),
        )
    except Exception as exc:
        return _package_with_metadata(
            package,
            publisher_used=False,
            publisher_status="deterministic_fallback",
            publisher_final_quality_ready=True,
            publisher_final_quality_status="fallback",
            publisher_metadata_error=str(exc),
        )


def _metadata_publisher_agent_input(
    context: PipelineContext, state: PipelineState, package: PublishPackage
) -> AgentInput:
    return AgentInput(
        role="publisher",
        creative_brief=creative_brief_for_role(context, state, "publisher"),
        task="Write only the YouTube upload metadata for this creator-locked package.",
        context={
            **_publisher_context(context, state, package),
            "locked_title": package.title,
            "locked_thumbnail_prompt": package.metadata.get("yaml_thumbnail_prompt"),
            "locked_thumbnail_overlay": package.thumbnail_concepts[0].overlay_text,
        },
        constraints=(
            "The title and thumbnail are creator-locked; do not propose or modify either.",
            "return description, tags, hashtags, and pinned_comment only",
            "write public-facing YouTube metadata with factual/source transparency",
            "description must not contain Chapters, Sources, Links, hashtags, subscribe CTAs, or upload checklist language",
        ),
    )


def _apply_metadata_intent(
    package: PublishPackage,
    intent: dict[str, Any],
    result: AgentResult,
    *,
    state: PipelineState,
    publish_config: dict[str, Any],
) -> PublishPackage:
    raw_hashtags = _agent_hashtags(intent.get("hashtags"), fallback=package.hashtags)
    public_description = _public_description_copy(
        _clean_multiline(intent.get("description")), publish_config=publish_config
    )
    tags = _youtube_discovery_tags(
        state,
        title=package.title,
        public_description=public_description,
        agent_tags=_agent_tags(intent.get("tags"), fallback=package.tags),
    )
    hashtags = _youtube_hashtags(
        tags,
        agent_hashtags=raw_hashtags,
        configured=publish_config.get("default_hashtags"),
    )
    return replace(
        package,
        description=_description_with_template_sections(
            public_description,
            state,
            chapters=package.chapters,
            hashtags=hashtags,
            publish_config=publish_config,
        ).rstrip()
        + "\n",
        tags=tags,
        hashtags=hashtags,
        pinned_comment=_clean_text(intent.get("pinned_comment"))
        or _pinned_comment(package.title, state, publish_config=publish_config),
        metadata={
            **package.metadata,
            "phase": "phase_2_publisher_metadata",
            "publisher_used": True,
            "publisher_status": "applied",
            "publisher_final_quality_ready": True,
            "publisher_final_quality_status": "ready",
            "publisher_public_description": public_description,
            "publisher_trace": agent_trace_metadata(result, role="publisher", source="publisher_metadata_agent"),
            "publisher_notes": tuple(result.notes),
        },
    )


def validate_publish_package_policy(
    context: PipelineContext, package: PublishPackage | None
) -> None:
    if not publisher_role_enabled(context.settings):
        return
    if package is None:
        raise PublishPackageError(
            "Publisher agent is required because agents.roles.publisher is true, but no publish package was produced."
        )
    # Metadata failures deliberately fall back to deterministic, source-grounded
    # copy. A locked title and thumbnail never need a second remote repair call.
    if package.metadata.get("publisher_status") not in {"applied", "deterministic_fallback"}:
        status = package.metadata.get("publisher_status") or "unknown"
        raise PublishPackageError(
            "Publisher agent is required because agents.roles.publisher is true, "
            f"but publish package status is {status!r}."
        )


def _deterministic_publish_package(
    context: PipelineContext, state: PipelineState
) -> PublishPackage:
    episode = state.require_episode()
    publish_config = _publish_config(context)
    locked_thumbnail = _locked_thumbnail_config(context, episode_title=episode.title)
    strategy = episode_strategy_from_state(state)
    strategy_title = strategy.title_directions[0] if strategy and strategy.title_directions else None
    title = (
        locked_thumbnail["title"]
        if locked_thumbnail is not None
        else _apply_title_style(
            _clean_text(
                strategy_title
                or (state.script.title if state.script and state.script.title else None)
                or episode.title
                or context.episode_id
            ),
            publish_config,
        )
    )
    final_video_path = _final_output_path(context, state)
    chapters = _chapters_for_state(state)
    hashtags = _merge_hashtags(_hashtags_for_state(state), publish_config.get("default_hashtags"))
    tags = _tags_for_state(state)
    description = _description_for_state(
        state, title=title, chapters=chapters, hashtags=hashtags, publish_config=publish_config
    )
    return PublishPackage(
        episode_id=context.episode_id,
        title=title,
        alternate_titles=(
            ()
            if locked_thumbnail is not None
            else _strategy_title_options(strategy, title=title, fallback=_title_options(title, state))
        ),
        description=description,
        chapters=chapters,
        hashtags=hashtags,
        tags=tags,
        pinned_comment=_pinned_comment(title, state, publish_config=publish_config),
        thumbnail_concepts=(
            (locked_thumbnail["concept"],)
            if locked_thumbnail is not None
            else _strategy_thumbnail_concepts(
                strategy, title=title, fallback=_thumbnail_concepts(state, title=title)
            )
        ),
        packaging_candidates=(locked_thumbnail["candidate"],) if locked_thumbnail is not None else (),
        upload_checklist=_checklist(state, final_video_path=final_video_path),
        final_video_path=context.project.relative_path(final_video_path)
        if final_video_path
        else None,
        metadata={
            "kind": "obify.v2.publish_package",
            "phase": "phase_1_copy_ready_publish_pack",
            "channel_id": episode.channel_id,
            "duration_sec": state.timing.duration_sec if state.timing is not None else None,
            "scene_count": len(state.scenes),
            "script_segment_count": len(state.script.segments) if state.script is not None else 0,
            "review_passed": state.review.passed if state.review is not None else None,
            "review_summary": state.review.summary if state.review is not None else None,
            "audio_mix_status": state.assembly.metadata.get("audio_mix_status")
            if state.assembly is not None
            else None,
            "subtitle_status": state.assembly.metadata.get("subtitle_status")
            if state.assembly is not None
            else None,
            "publish_platform": _publish_platform(publish_config),
            "publish_template": _publish_template_metadata(publish_config),
            **(
                {
                    "yaml_locked_packaging": True,
                    "yaml_thumbnail_prompt": locked_thumbnail["prompt"],
                    "yaml_thumbnail_reference_images": locked_thumbnail["reference_images"],
                    "packaging_mode": "yaml_locked",
                    "packaging_idea_count": 1,
                    "packaging_finalist_count": 1,
                    "packaging_selected_candidate_id": locked_thumbnail["candidate"].candidate_id,
                    "packaging_selection_status": "creator_locked",
                    "packaging_ctr_risk": "medium",
                    "packaging_quality_policy": "warn",
                }
                if locked_thumbnail is not None
                else {}
            ),
            "agent_compliance": state.artifacts.get("agent_compliance"),
            **strategy_handoff_metadata(episode_strategy_from_state(state)),
        },
    )


def _strategy_title_options(
    strategy: EpisodeStrategyBrief | None,
    *,
    title: str,
    fallback: tuple[str, ...],
) -> tuple[str, ...]:
    if strategy is None:
        return fallback
    return tuple(
        item
        for item in _unique_text((*strategy.title_directions, *fallback), limit=8)
        if _clean_text(item).casefold() != _clean_text(title).casefold()
    )


def _strategy_thumbnail_concepts(
    strategy: EpisodeStrategyBrief | None,
    *,
    title: str,
    fallback: tuple[ThumbnailConcept, ...],
) -> tuple[ThumbnailConcept, ...]:
    if strategy is None or not strategy.thumbnail_concept:
        return fallback
    overlay_source = strategy.click_trigger or title
    strategy_concept = ThumbnailConcept(
        concept_id="strategy-thumb-001",
        overlay_text=_short_phrase(overlay_source, max_words=4).upper(),
        visual_direction=strategy.thumbnail_concept,
        rationale=strategy.title_thumbnail_relationship
        or "Carries the explicitly selected packaging direction.",
    )
    return (strategy_concept, *fallback)


def build_publish_package(context: PipelineContext, state: PipelineState) -> dict[str, Any]:
    """Create a JSON-friendly publish package payload."""

    return asdict(build_publish_package_model(context, state))


def write_publish_package(
    context: PipelineContext, state: PipelineState
) -> tuple[Path, Path, Path]:
    package = state.publish_package or build_publish_package_model(context, state)
    manifest_path = context.cache.plan_artifact("publish-package")
    context.manifests.write_json(manifest_path, package)
    markdown_path, upload_handoff_path, _thumbnail_path = write_publish_handoff(context, package)
    return manifest_path, markdown_path, upload_handoff_path


def write_publish_handoff(
    context: PipelineContext, package: PublishPackage
) -> tuple[Path, Path, Path | None]:
    """Write the copy-ready upload bundle under dist/upload."""

    upload_dir = context.project.dist_dir / "upload"
    upload_dir.mkdir(parents=True, exist_ok=True)
    thumbnail_path = _copy_selected_thumbnail(context, package, upload_dir)
    report_path = _write_packaging_report(context, package, upload_dir, ())
    thumbnail_relative = (
        context.project.relative_path(thumbnail_path) if thumbnail_path is not None else None
    )
    package = replace(
        package,
        metadata={
            **package.metadata,
            "packaging_report_path": context.project.relative_path(report_path),
        },
    )
    markdown_path = upload_dir / "publish.md"
    upload_handoff_path = upload_dir / "upload-handoff.json"
    markdown_path.write_text(
        publish_markdown(package, selected_thumbnail_path=thumbnail_relative), encoding="utf-8"
    )
    context.manifests.write_json(
        upload_handoff_path,
        upload_handoff_payload(
            package,
            platform=_publish_platform(_publish_config(context)),
            upload_thumbnail_path=thumbnail_relative,
        ),
    )
    return markdown_path, upload_handoff_path, thumbnail_path
def _mobile_preview_enabled(context: PipelineContext) -> bool:
    publish = context.settings.get("publish")
    publish = publish if isinstance(publish, dict) else {}
    style = publish.get("thumbnail_style")
    style = style if isinstance(style, dict) else {}
    value = style.get("mobile_preview", True)
    return value if isinstance(value, bool) else True




def _write_packaging_variants(
    context: PipelineContext, package: PublishPackage, upload_dir: Path
) -> tuple[str, ...]:
    variants_dir = upload_dir / "variants"
    paths: list[str] = []
    thumbnails_by_concept = {
        item.concept_id: item for item in package.thumbnail_candidates if item.concept_id
    }
    for index, candidate in enumerate(package.packaging_candidates, start=1):
        thumbnail = thumbnails_by_concept.get(candidate.thumbnail.concept_id)
        if thumbnail is None:
            continue
        source = context.project.resolve(thumbnail.path)
        if not source.exists() or not source.is_file():
            continue
        variant_dir = variants_dir / f"{index:02d}-{candidate.candidate_id}"
        variant_dir.mkdir(parents=True, exist_ok=True)
        image_path = variant_dir / "thumbnail.png"
        shutil.copyfile(source, image_path)
        manifest_path = variant_dir / "package.json"
        mobile_path = variant_dir / "mobile-preview.png"
        mobile_preview = (
            write_thumbnail_mobile_preview(source, mobile_path)
            if _mobile_preview_enabled(context)
            else None
        )
        context.manifests.write_json(
            manifest_path,
            {
                "candidate_id": candidate.candidate_id,
                "selected": candidate.selected,
                "status": candidate.status,
                "title": candidate.title,
                "mobile_preview_path": (
                    context.project.relative_path(mobile_preview) if mobile_preview else None
                ),
                "thumbnail_path": context.project.relative_path(image_path),
                "thumbnail": asdict(candidate.thumbnail),
                "description_angle": candidate.viewer_promise,
                "viewer_promise": candidate.viewer_promise,
                "click_trigger": candidate.click_trigger,
                "claim_support": candidate.claim_support,
                "title_thumbnail_relationship": candidate.title_thumbnail_relationship,
                "score": candidate.score,
                "score_breakdown": candidate.score_breakdown,
                "findings": candidate.findings,
            },
        )
        paths.append(context.project.relative_path(manifest_path))
    return tuple(paths)


def _write_packaging_report(
    context: PipelineContext,
    package: PublishPackage,
    upload_dir: Path,
    variant_paths: tuple[str, ...],
) -> Path:
    selected = next(
        (candidate for candidate in package.packaging_candidates if candidate.selected),
        package.packaging_candidates[0] if package.packaging_candidates else None,
    )
    risk = str(package.metadata.get("packaging_ctr_risk") or "medium")
    review_available = package.metadata.get("packaging_visual_review_completed") is True
    recommendations = tuple(package.metadata.get("packaging_repair_recommendations") or ())
    if not recommendations and selected is not None:
        recommendations = selected.findings
    if not recommendations and not review_available:
        recommendations = ("Review the creator-locked thumbnail at mobile size before publishing.",)
    path = upload_dir / "packaging-report.json"
    context.manifests.write_json(
        path,
        {
            "kind": "obify.v2.packaging_report",
            "selected_candidate_id": selected.candidate_id if selected else None,
            "selected_title": selected.title if selected else package.title,
            "creator_locked": package.metadata.get("yaml_locked_packaging") is True,
            "ctr_risk": risk,
            "high_ctr_risk": risk == "high",
            "visual_review_available": review_available,
            "visual_review_status": package.metadata.get(
                "packaging_visual_review_status", "unavailable"
            ),
            "quality_policy": package.metadata.get("packaging_quality_policy", "warn"),
            "recommended_creator_action": "Review the single thumbnail before deployment.",
            "repair_recommendations": recommendations,
            "variant_paths": (),
            "candidates": [asdict(candidate) for candidate in package.packaging_candidates],
            "thumbnail_quality_report": package.metadata.get("thumbnail_quality_report"),
        },
    )
    return path


def _write_packaging_experiment(
    context: PipelineContext, package: PublishPackage, upload_dir: Path
) -> Path:
    selected = next(
        (candidate for candidate in package.packaging_candidates if candidate.selected),
        package.packaging_candidates[0] if package.packaging_candidates else None,
    )
    alternates = tuple(
        candidate
        for candidate in package.packaging_candidates
        if selected is not None and candidate.candidate_id != selected.candidate_id
    )
    title_variant = alternates[0] if alternates else None
    thumbnail_variant = alternates[1] if len(alternates) > 1 else title_variant
    path = upload_dir / "experiment-manifest.json"
    context.manifests.write_json(
        path,
        {
            "kind": "obify.v2.packaging_experiment",
            "video_id": package.episode_id,
            "category": "packaging",
            "status": "planned",
            "expected_direction": "increase",
            "hypothesis": "A clearer complementary title-thumbnail pair will increase CTR.",
            "deployment_status": "creator_controlled",
            "primary_metric": "impressions_ctr",
            "analytics_connected": False,
            "baseline": {
                "candidate_id": selected.candidate_id if selected else None,
                "title": selected.title if selected else package.title,
                "thumbnail_concept_id": (
                    selected.thumbnail.concept_id if selected is not None else None
                ),
            },
            "variants": (
                {
                    "variant_id": "title-only",
                    "changed_variable": "title",
                    "kind": "title",
                    "value": title_variant.title if title_variant else "",
                    "title": title_variant.title if title_variant else None,
                    "thumbnail_concept_id": (
                        selected.thumbnail.concept_id if selected is not None else None
                    ),
                    "ctr_hypothesis": (
                        title_variant.click_question if title_variant else "No compatible variant"
                    ),
                    "deployed": False,
                },
                {
                    "variant_id": "thumbnail-only",
                    "changed_variable": "thumbnail",
                    "title": selected.title if selected is not None else package.title,
                    "kind": "thumbnail",
                    "value": thumbnail_variant.thumbnail.concept_id if thumbnail_variant else "",
                    "thumbnail_concept_id": (
                        thumbnail_variant.thumbnail.concept_id
                        if thumbnail_variant is not None
                        else None
                    ),
                    "ctr_hypothesis": (
                        thumbnail_variant.click_trigger
                        if thumbnail_variant is not None
                        else "No compatible variant"
                    ),
                    "deployed": False,
                },
            ),
        },
    )
    return path

def _publish_package_ready(
    package: PublishPackage, upload_thumbnail_path: str | None
) -> bool:
    if not all(item.passed for item in package.upload_checklist):
        return False
    if not (upload_thumbnail_path or package.selected_thumbnail_path):
        return False
    if not package.thumbnail_candidates or not any(
        candidate.selected for candidate in package.thumbnail_candidates
    ):
        return False
    report = package.metadata.get("thumbnail_quality_report")
    if not isinstance(report, dict) or not report.get("candidates"):
        return False
    if package.metadata.get("publisher_final_quality_ready") is False:
        return False
    return True

def upload_handoff_payload(
    package: PublishPackage,
    *,
    platform: str = "youtube",
    upload_thumbnail_path: str | None = None,
) -> dict[str, Any]:
    """Create a platform-targeted handoff file for manual upload."""

    selected_thumbnail = next(
        (candidate for candidate in package.thumbnail_candidates if candidate.selected), None
    )
    return {
        "platform": platform,
        "episode_id": package.episode_id,
        "ready_to_upload": _publish_package_ready(package, upload_thumbnail_path),
        "snippet": {
            "title": package.title,
            "description": package.description.rstrip(),
            "tags": list(package.tags),
        },
        "copy": {
            "hashtags": list(package.hashtags),
            "pinned_comment": package.pinned_comment,
        },
        "assets": {
            "video_path": package.final_video_path,
            "thumbnail_path": upload_thumbnail_path or package.selected_thumbnail_path,
            "selected_thumbnail": asdict(selected_thumbnail)
            if selected_thumbnail is not None
            else None,
            "thumbnail_candidates": [
                asdict(candidate) for candidate in package.thumbnail_candidates
            ],
            "packaging_variants": [],
        },
        "checklist": [asdict(item) for item in package.upload_checklist],
        "metadata": {
            "source_manifest": "cache/plans/publish-package.json",
            "publish_phase": package.metadata.get("phase"),
            "publish_platform": platform,
            "publisher_status": package.metadata.get("publisher_status"),
            "publisher_strategy": package.metadata.get("publisher_strategy"),
            "episode_strategy": package.metadata.get("episode_strategy"),
            "strategy_alignment": package.metadata.get("strategy_alignment"),
            "publisher_quality_score": package.metadata.get("publisher_quality_score"),
            "publisher_copy_quality_findings": package.metadata.get(
                "publisher_copy_quality_findings"
            ),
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
    ]
    compliance = package.metadata.get("agent_compliance")
    if isinstance(compliance, dict):
        lines.extend(["## Agent Instruction Compliance", ""])
        lines.append(
            f"Status: {compliance.get('status', 'unknown')} "
            f"(audited={compliance.get('audited_call_count', 0)}, "
            f"risks={compliance.get('accepted_with_instruction_risk_count', 0)})"
        )
        risks = compliance.get("unresolved_risks")
        if isinstance(risks, (list, tuple)):
            for risk in risks[:5]:
                if not isinstance(risk, dict):
                    continue
                lines.append(
                    f"- {risk.get('agent_role') or risk.get('path')}: "
                    f"{risk.get('compliance_summary') or 'accepted with instruction risk'}"
                )
        lines.append("")
    strategy = package.metadata.get("publisher_strategy")
    if isinstance(strategy, dict) and any(strategy.get(key) for key in strategy):
        lines.extend(["## Packaging Strategy", ""])
        for label, key in (
            ("Viewer promise", "viewer_promise"),
            ("Psychology angle", "psychology_angle"),
            ("Click trigger", "click_trigger"),
            ("Title/thumbnail pair", "title_thumbnail_pairing"),
            ("CTR risk", "ctr_risk"),
            ("CTR risk reason", "ctr_risk_reason"),
        ):
            value = strategy.get(key)
            if value:
                lines.append(f"- {label}: {value}")
        lines.append("")
    lines.extend(["## Final Title", "", package.title, ""])
    lines.extend(
        [
            "",
            "## Description",
            "",
            _markdown_preserve_linebreaks(package.description),
            "",
            "## Tags",
            "",
        ]
    )
    lines.append(", ".join(package.tags) if package.tags else "-")
    lines.extend(["", "## Hashtags", ""])
    lines.append(" ".join(package.hashtags) if package.hashtags else "-")
    lines.extend(["", "## Pinned Comment", "", package.pinned_comment or "-"])
    if _section_count(package.description, "Chapters") == 0:
        lines.extend(["", "## Chapters", ""])
        if package.chapters:
            lines.extend(
                f"- {_timestamp(chapter.start_sec)} {chapter.label}" for chapter in package.chapters
            )
        else:
            lines.append("-")
    lines.extend(["", "## Creator-Locked Thumbnail", ""])
    if package.thumbnail_concepts:
        for concept in package.thumbnail_concepts:
            lines.extend(
                [
                    f"### Overlay: {concept.overlay_text}",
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
                "- candidate_count: 1",
                "- selected_candidate: 1",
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


def _copy_selected_thumbnail(
    context: PipelineContext, package: PublishPackage, upload_dir: Path
) -> Path | None:
    selected_path = package.selected_thumbnail_path
    if not selected_path:
        selected = next(
            (candidate for candidate in package.thumbnail_candidates if candidate.selected), None
        )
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


def _run_publisher_agent(
    context: PipelineContext,
    agents: AgentRegistry,
    inputs: AgentInput,
) -> AgentResult:
    return run_agent_with_timeout(
        agents.require("publisher"),
        inputs,
        timeout_sec=agent_timeout_sec(context.settings),
    )


def _agent_enhanced_package(
    context: PipelineContext,
    state: PipelineState,
    package: PublishPackage,
    *,
    agents: AgentRegistry,
    stage_name: str,
) -> PublishPackage:
    try:
        publish_config = _publish_config(context)
        thumbnail_concept_target = _thumbnail_concept_target(publish_config)
        agent_input = _publisher_agent_input(context, state, package)
        emit_stage_activity(
            context,
            stage=stage_name,
            action="asking publisher",
            subject="initial upload package",
            progress="pass 1/2",
            detail="title, description, and thumbnail concepts",
            prefix="Upload Package",
        )
        result = _run_publisher_agent(context, agents, agent_input)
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
        intent = validated_intent(
            result, role="publisher", required_keys=("title", "description", "thumbnail_concepts")
        )
        intent_findings = _publisher_intent_quality_findings(
            intent,
            thumbnail_concept_target=thumbnail_concept_target,
        )
        emit_stage_activity(
            context,
            stage=stage_name,
            action="reviewing publisher response",
            subject="initial upload package",
            progress="pass 1/2",
            detail=f"{len(intent_findings)} quality finding(s)",
            prefix="Upload Package",
        )
        _record_publisher_intent_artifact(
            context,
            result=result,
            intent=intent,
            pass_name="initial",
            findings=intent_findings,
        )
        if intent_findings and _blocking_publisher_repair_findings(intent_findings):
            repaired = _repair_publisher_intent(
                context,
                state,
                package,
                agents=agents,
                original_result=result,
                original_intent=intent,
                findings=intent_findings,
                stage_name=stage_name,
            )
            if repaired is not None:
                emit_stage_activity(
                    context,
                    stage=stage_name,
                    action="accepted publisher repair",
                    subject=repaired.title,
                    progress="pass 2/2",
                    prefix="Upload Package",
                )
                return repaired
        updated = _apply_publisher_intent(
            package,
            intent,
            result,
            state=state,
            publish_config=publish_config,
            thumbnail_concept_target=thumbnail_concept_target,
        )
        final_findings = _publisher_final_package_quality_findings(
            updated,
            thumbnail_concept_target=thumbnail_concept_target,
        )
        if not _blocking_publisher_repair_findings(final_findings):
            emit_stage_activity(
                context,
                stage=stage_name,
                action="accepted publisher package",
                subject=updated.title,
                progress="pass 1/2",
                prefix="Upload Package",
            )
            return _package_with_metadata(
                updated,
                publisher_repair_status="not_required",
                publisher_final_quality_status=("advisory" if final_findings else "ready"),
                publisher_final_quality_ready=True,
                publisher_final_quality_findings=final_findings,
            )
        all_findings = _unique_publisher_findings((*intent_findings, *final_findings))
        deterministic = _deterministic_publisher_repair(
            context,
            state,
            updated,
            findings=all_findings,
            thumbnail_concept_target=thumbnail_concept_target,
        )
        if deterministic is not None:
            emit_stage_activity(
                context,
                stage=stage_name,
                action="applied deterministic repair",
                subject=deterministic.title,
                detail=f"{len(all_findings)} quality finding(s)",
                prefix="Upload Package",
            )
            return deterministic
        return _package_with_metadata(
            updated,
            publisher_copy_quality_findings=all_findings,
            publisher_repair_status="not_repaired",
            publisher_final_quality_status="blocked",
            publisher_final_quality_ready=False,
            publisher_final_quality_findings=final_findings,
        )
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


def _publisher_agent_input(
    context: PipelineContext,
    state: PipelineState,
    package: PublishPackage,
    *,
    task: str = "Polish the finished episode's YouTube upload package.",
    prior_intent: dict[str, Any] | None = None,
    copy_quality_findings: tuple[dict[str, str], ...] = (),
) -> AgentInput:
    agent_context = _publisher_context(context, state, package)
    thumbnail_concept_target = _thumbnail_concept_target(_publish_config(context))
    if copy_quality_findings:
        agent_context = {
            **agent_context,
            "copy_quality_findings": copy_quality_findings,
            "repair_instruction": (
                "Rewrite the title, thumbnail concepts, and public description opening to resolve every finding. "
                "Preserve the factual topic and thumbnail truthfulness. Do not include Chapters, Sources, Links, "
                "hashtags, or subscribe CTAs in the description; Obify appends those metadata sections once."
            ),
        }
    return AgentInput(
        role="publisher",
        creative_brief=creative_brief_for_role(context, state, "publisher"),
        task=task,
        context=agent_context,
        prior_intent=prior_intent or asdict(package),
        constraints=(
            "return paste-ready YouTube upload copy",
            "return exactly 12 complete packaging_candidates spanning human pressure, contradiction, hidden mechanism, dangerous object, transformation, and unanswered evidence",
            "treat the working title as one candidate rather than the default winner",
            "each packaging candidate must carry explicit claim support and an inseparable title-thumbnail relationship",
            "each candidate must state title_message, thumbnail_message, click_question, personal_stakes, and complete art_direction",
            "spread candidates across reaction plus evidence, contradiction, mechanism, object, transformation, and unanswered evidence layouts",
            "front-load a concrete subject, outcome, number, or pressure in every title",
            "return viewer_promise, psychology_angle, click_trigger, title_thumbnail_pairing, ctr_risk, and ctr_risk_reason for audit metadata",
            "write public-facing copy for the viewer, not internal production notes",
            "act as a packaging psychologist: make the target viewer feel personally recognized without misleading them",
            "use one psychology angle: identity tension, contradiction, hidden mechanism, relief promise, mistake correction, or unfinished question",
            "lead with the viewer's lived tension, question, mistake, or surprise",
            "when episode_strategy is supplied, preserve its title direction, thumbnail relationship, click trigger, viewer promise, payoff, and truth constraints",
            "treat publish.thumbnail.guide as the highest-priority thumbnail direction; every concept must visibly follow its named subject, proof object, age, identity, composition, and exclusions",
            "never replace a specifically named person or proof object in publish.thumbnail.guide with a symbolic scene, generic setting, unrelated prop, or substitute character",
            "do not invent facts, sources, scenes, or visual moments",
            "prefer long-form titles at 60 characters or fewer",
            "never exceed the YouTube title maximum of 100 characters",
            f"return exactly {thumbnail_concept_target} distinct thumbnail concepts for the configured thumbnail candidate count",
            "make thumbnail overlay text short enough to read on mobile",
            "pair each thumbnail overlay with the title; never return truncated overlay fragments",
            "set ctr_risk to low, medium, or high based on whether the title/thumbnail promise would likely earn clicks from a cold YouTube impression",
            "description must contain public opening/body copy only; do not include Chapters, Sources, Links, hashtags, subscribe CTAs, or upload checklist language",
            "preserve factual/source transparency for researched episodes",
            "return thumbnail concepts only; do not generate image files",
        ),
    )


def _repair_publisher_intent(
    context: PipelineContext,
    state: PipelineState,
    package: PublishPackage,
    *,
    agents: AgentRegistry,
    original_result: AgentResult,
    original_intent: dict[str, Any],
    findings: tuple[dict[str, str], ...],
    stage_name: str,
) -> PublishPackage | None:
    publish_config = _publish_config(context)
    thumbnail_concept_target = _thumbnail_concept_target(publish_config)
    try:
        emit_stage_activity(
            context,
            stage=stage_name,
            action="asking publisher for repair",
            subject=f"{len(findings)} quality finding(s)",
            progress="pass 2/2",
            detail="rewriting weak upload copy",
            prefix="Upload Package",
        )
        repair_result = _run_publisher_agent(
            context,
            agents,
            _publisher_agent_input(
                context,
                state,
                package,
                task="Repair the YouTube upload package copy after quality review.",
                prior_intent=original_intent,
                copy_quality_findings=findings,
            ),
        )
        repair_intent = validated_intent(
            repair_result,
            role="publisher",
            required_keys=("title", "description", "thumbnail_concepts"),
        )
    except (AgentContractError, Exception):
        emit_stage_activity(
            context,
            stage=stage_name,
            action="publisher repair unavailable",
            subject="using deterministic quality repair",
            progress="pass 2/2",
            prefix="Upload Package",
        )
        return None
    repair_findings = _publisher_intent_quality_findings(
        repair_intent,
        thumbnail_concept_target=thumbnail_concept_target,
    )
    _record_publisher_intent_artifact(
        context,
        result=repair_result,
        intent=repair_intent,
        pass_name="repair",
        findings=repair_findings,
    )
    repaired = _apply_publisher_intent(
        package,
        repair_intent,
        repair_result,
        state=state,
        publish_config=publish_config,
        thumbnail_concept_target=thumbnail_concept_target,
    )
    final_findings = _publisher_final_package_quality_findings(
        repaired,
        thumbnail_concept_target=thumbnail_concept_target,
    )
    if _blocking_publisher_repair_findings(final_findings):
        return None
    return _package_with_metadata(
        repaired,
        publisher_repair_status="applied",
        publisher_repair_findings=findings,
        publisher_repair_agent_findings=repair_findings,
        publisher_final_quality_status=("advisory" if final_findings else "ready"),
        publisher_final_quality_ready=True,
        publisher_final_quality_findings=final_findings,
        **({"publisher_repair_remaining_findings": final_findings} if final_findings else {}),
        publisher_original_trace=agent_trace_metadata(
            original_result,
            role="publisher",
            source="publisher_agent",
        ),
    )


def _publisher_final_package_quality_findings(
    package: PublishPackage,
    *,
    thumbnail_concept_target: int,
) -> tuple[dict[str, str], ...]:
    metadata = package.metadata if isinstance(package.metadata, dict) else {}
    strategy = (
        metadata.get("publisher_strategy")
        if isinstance(metadata.get("publisher_strategy"), dict)
        else {}
    )
    intent = {
        "title": package.title,
        "description": (
            metadata.get("publisher_public_description")
            or "\n".join(_public_description_lines(package.description))
        ),
        "thumbnail_concepts": tuple(asdict(item) for item in package.thumbnail_concepts),
        "alternate_titles": package.alternate_titles,
        "viewer_promise": (
            strategy.get("viewer_promise") or metadata.get("publisher_viewer_promise")
        ),
        "psychology_angle": (
            strategy.get("psychology_angle") or metadata.get("publisher_psychology_angle")
        ),
        "click_trigger": (strategy.get("click_trigger") or metadata.get("publisher_click_trigger")),
        "title_thumbnail_pairing": (
            strategy.get("title_thumbnail_pairing")
            or metadata.get("publisher_title_thumbnail_pairing")
        ),
        "ctr_risk": strategy.get("ctr_risk") or metadata.get("publisher_ctr_risk"),
        "ctr_risk_reason": (
            strategy.get("ctr_risk_reason") or metadata.get("publisher_ctr_risk_reason")
        ),
    }
    return _unique_publisher_findings(
        (
            *_publisher_intent_quality_findings(
                intent,
                thumbnail_concept_target=thumbnail_concept_target,
            ),
            *_publisher_package_quality_findings(package),
        )
    )


def _unique_publisher_findings(
    findings: tuple[dict[str, str], ...],
) -> tuple[dict[str, str], ...]:
    selected: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for finding in findings:
        key = (
            _clean_text(finding.get("field") or ""),
            _clean_text(finding.get("code") or ""),
        )
        if key not in seen:
            selected.append(finding)
            seen.add(key)
    return tuple(selected)


def _deterministic_publisher_repair(
    context: PipelineContext,
    state: PipelineState,
    package: PublishPackage,
    *,
    findings: tuple[dict[str, str], ...],
    thumbnail_concept_target: int,
) -> PublishPackage | None:
    strategy = episode_strategy_from_state(state)
    if strategy is None:
        return None
    publish_config = _publish_config(context)
    title = _apply_title_style(
        package.title
        or (strategy.title_directions[0] if strategy.title_directions else strategy.topic),
        publish_config,
    )
    public_description = _deterministic_publisher_public_description(
        state,
        strategy=strategy,
        title=title,
    )
    thumbnail_concepts = _supplemental_thumbnail_concepts(
        state,
        title=title,
        target_count=thumbnail_concept_target,
    )[:thumbnail_concept_target]
    strategy_intent = _deterministic_publisher_strategy_intent(
        package,
        strategy=strategy,
    )
    upload_description = _description_with_template_sections(
        public_description,
        state,
        chapters=package.chapters,
        hashtags=package.hashtags,
        publish_config=publish_config,
    )
    candidate = replace(
        package,
        title=title,
        description=upload_description.rstrip() + "\n",
        thumbnail_concepts=thumbnail_concepts,
        metadata={
            **package.metadata,
            "publisher_used": True,
            "publisher_status": "applied",
            "publisher_repair_status": "deterministic_applied",
            "publisher_public_description": public_description,
            "publisher_strategy": _publisher_strategy_metadata(strategy_intent),
            "publisher_packaging_rationale": (
                "Strategy-based deterministic repair after the agent repair failed final copy quality."
            ),
            "publisher_viewer_promise": strategy_intent["viewer_promise"],
            "publisher_psychology_angle": strategy_intent["psychology_angle"],
            "publisher_click_trigger": strategy_intent["click_trigger"],
            "publisher_title_thumbnail_pairing": strategy_intent["title_thumbnail_pairing"],
            "publisher_ctr_risk": strategy_intent["ctr_risk"],
            "publisher_ctr_risk_reason": strategy_intent["ctr_risk_reason"],
            "publisher_copy_quality_findings": findings,
            "publisher_deterministic_repair_source": "selected_episode_strategy",
        },
    )
    final_findings = _publisher_final_package_quality_findings(
        candidate,
        thumbnail_concept_target=thumbnail_concept_target,
    )
    if _blocking_publisher_repair_findings(final_findings):
        return None
    final_intent = {
        **strategy_intent,
        "title": candidate.title,
        "description": public_description,
        "thumbnail_concepts": tuple(asdict(item) for item in candidate.thumbnail_concepts),
        "alternate_titles": candidate.alternate_titles,
    }
    return _package_with_metadata(
        candidate,
        publisher_quality_score=_publisher_quality_score_for_intent(final_intent),
        publisher_final_quality_status=("advisory" if final_findings else "ready"),
        publisher_final_quality_ready=True,
        publisher_final_quality_findings=final_findings,
    )


def _deterministic_publisher_public_description(
    state: PipelineState,
    *,
    strategy: EpisodeStrategyBrief,
    title: str,
) -> str:
    first_candidates = (
        state.retention.viewer_implication if state.retention is not None else "",
        state.retention.core_question if state.retention is not None else "",
        strategy.viewer_tension,
        state.retention.opening_hook if state.retention is not None else "",
    )
    first = next(
        (_sentence(value) for value in first_candidates if value and _has_viewer_tension(value)),
        f"Why does {title} matter?",
    )
    promise = _clean_text(strategy.viewer_promise or strategy.payoff)
    if promise.lower().startswith("show how "):
        second = "See how " + promise[9:]
    elif _has_explanation_promise(promise):
        second = _sentence(promise)
    else:
        second = _sentence(f"This episode explains how {promise or strategy.topic} works.")
    body = _sentence(strategy.payoff)
    lines = [first, second]
    if body and body.casefold() not in {item.casefold() for item in lines}:
        lines.append(body)
    return "\n".join(lines)


def _deterministic_publisher_strategy_intent(
    package: PublishPackage,
    *,
    strategy: EpisodeStrategyBrief,
) -> dict[str, str]:
    metadata = package.metadata if isinstance(package.metadata, dict) else {}
    existing = (
        metadata.get("publisher_strategy")
        if isinstance(metadata.get("publisher_strategy"), dict)
        else {}
    )
    return {
        "viewer_promise": _clean_text(existing.get("viewer_promise") or strategy.viewer_promise),
        "psychology_angle": (
            _clean_text(existing.get("psychology_angle"))
            if _clean_text(existing.get("psychology_angle")) in PACKAGING_PSYCHOLOGY_ANGLES
            else "hidden_mechanism"
        ),
        "click_trigger": _clean_text(existing.get("click_trigger") or strategy.click_trigger),
        "title_thumbnail_pairing": _clean_text(
            existing.get("title_thumbnail_pairing")
            or strategy.title_thumbnail_relationship
            or "The title names the hidden system while the thumbnail shows its trust mechanism."
        ),
        "ctr_risk": (
            _clean_text(existing.get("ctr_risk")).lower()
            if _clean_text(existing.get("ctr_risk")).lower() in {"low", "medium", "high"}
            else "medium"
        ),
        "ctr_risk_reason": _clean_text(
            existing.get("ctr_risk_reason")
            or "The package is specific and strategy-aligned, but still requires a human thumbnail choice."
        ),
    }


def _record_publisher_intent_artifact(
    context: PipelineContext,
    *,
    result: AgentResult,
    intent: dict[str, Any],
    pass_name: str,
    findings: tuple[dict[str, str], ...],
) -> None:
    path = context.cache.plan_artifact("publisher-intent")
    existing: dict[str, Any] = {}
    if path.exists():
        try:
            payload = context.manifests.read_json(path)
        except (OSError, ValueError):
            payload = {}
        if isinstance(payload, dict):
            existing = payload
    entries = list(existing.get("passes") if isinstance(existing.get("passes"), list) else [])
    entries.append(
        {
            "pass": pass_name,
            "intent": intent,
            "quality_score": _publisher_quality_score_for_intent(intent),
            "quality_findings": findings,
            "trace": agent_trace_metadata(result, role="publisher", source="publisher_agent"),
            "notes": tuple(result.notes),
            "messages": tuple(
                {"level": message.level, "code": message.code, "message": message.message}
                for message in result.messages
            ),
        }
    )
    context.manifests.write_json(
        path,
        {
            "kind": "obify.v2.publisher_intent_trace",
            "passes": entries,
        },
    )


def _publisher_context(
    context: PipelineContext, state: PipelineState, package: PublishPackage
) -> dict[str, Any]:
    episode = state.require_episode()
    publish_config = _publish_config(context)
    thumbnail_concept_target = _thumbnail_concept_target(publish_config)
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
        "episode_strategy": episode_strategy_payload(episode_strategy_from_state(state)),
        "production_brief": {
            "title": state.production_brief.title,
            "premise": state.production_brief.premise,
            "hook": state.production_brief.hook,
            "audience": state.production_brief.audience,
            "tone": state.production_brief.tone,
            "format": state.production_brief.format,
            "research_need": state.production_brief.research_need,
            "creative_brief": _production_creative_brief(state.production_brief),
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
            "warning_count": sum(
                1 for finding in state.review.findings if finding.severity == "warning"
            ),
            "error_count": sum(
                1 for finding in state.review.findings if finding.severity == "error"
            ),
        }
        if state.review is not None
        else None,
        "public_packaging_brief": _public_packaging_brief(
            state,
            package,
            thumbnail_concept_target=thumbnail_concept_target,
        ),
        "best_hook_candidates": _best_hook_candidates(state, package),
        "strongest_visual_moments": _strongest_visual_moments(state),
        "publish": publish_config,
        "thumbnail_concept_target": thumbnail_concept_target,
        "final_video_path": package.final_video_path,
        "primary_visual_asset": _primary_visual_asset(state),
    }


def _public_packaging_brief(
    state: PipelineState,
    package: PublishPackage,
    *,
    thumbnail_concept_target: int,
) -> dict[str, Any]:
    opening_hook = _description_hook(state, package.title)
    producer_creative = _production_creative_brief(state.production_brief)
    core_question = state.retention.core_question if state.retention is not None else None
    viewer_implication = state.retention.viewer_implication if state.retention is not None else None
    closing_payoff = state.retention.closing_payoff if state.retention is not None else None
    reveal_ladder = state.retention.reveal_ladder if state.retention is not None else ()
    opening_text = (
        state.script.segments[0].text
        if state.script is not None and state.script.segments
        else None
    )
    return {
        "copy_goal": "Make the target viewer feel personally recognized, trust the promise, and want the answer now.",
        "role": "YouTube packaging psychologist, title strategist, thumbnail strategist, and truth-bound click strategist.",
        "viewer_problem": _clean_optional(producer_creative.get("viewer_promise"))
        or _clean_optional(core_question)
        or _clean_optional(opening_hook),
        "producer_creative_brief": producer_creative,
        "opening_hook": _clean_optional(opening_hook),
        "viewer_implication": _clean_optional(viewer_implication),
        "first_scene_pressure": _clean_optional(opening_text),
        "closing_payoff": _clean_optional(closing_payoff),
        "truthful_promise": _clean_optional(_summary_body(state, package.title)),
        "thumbnail_concept_count": thumbnail_concept_target,
        "reveal_ladder": tuple(
            _clean_text(item) for item in reveal_ladder[:5] if _clean_text(item)
        ),
        "best_hook_candidates": _best_hook_candidates(state, package),
        "strongest_visual_moments": _strongest_visual_moments(state),
        "psychology_angles": {
            "identity_tension": "Make the viewer feel: this is about me.",
            "contradiction": "Name the mismatch between the visible result and the felt reality.",
            "hidden_mechanism": "Promise the mechanism behind the confusing feeling.",
            "relief_promise": "Explain why the viewer is not careless, irrational, or alone.",
            "mistake_correction": "Show the old comparison was incomplete or wrong.",
            "unfinished_question": "Open a specific question the video resolves.",
        },
        "metadata_boundary": (
            "Publisher writes only title, thumbnail concepts, pinned comment, tags, hashtags, and public description "
            "opening/body. Obify appends Chapters, Sources, Links, recurring CTA, and hashtag footer once in the final "
            "YouTube upload description."
        ),
        "required_diagnostics": (
            "viewer_promise: one sentence naming the payoff a real viewer clicks for.",
            "psychology_angle: one of identity_tension, contradiction, hidden_mechanism, relief_promise, mistake_correction, unfinished_question.",
            "click_trigger: the exact tension, number, contradiction, or question that should stop the scroll.",
            "title_thumbnail_pairing: what the title says, what the overlay/image adds, and why they work together.",
            "ctr_risk: low, medium, or high risk that the impression will be ignored.",
            "ctr_risk_reason: the specific risk or strength in the current package.",
        ),
        "ctr_risk_definition": (
            "Risk that a cold YouTube viewer sees the impression but does not click because the promise is unclear, generic, "
            "too wordy, too dark, not personally relevant, or poorly paired with the thumbnail."
        ),
        "title_guidance": (
            "Use the viewer's pressure, mistake, question, or surprise.",
            "Prefer concrete words over format labels.",
            "A good title should make sense without reading the description.",
            "Pair the title with thumbnail overlay so they create one clean psychological question.",
        ),
        "description_guidance": (
            "Line 1 should sound like a human opening a conversation.",
            "Line 2 should make the viewer want the explanation.",
            "Do not describe the format of the video.",
            "Do not include Chapters, Sources, Links, hashtags, subscribe CTAs, or upload metadata.",
        ),
        "thumbnail_guidance": (
            f"Return exactly {thumbnail_concept_target} distinct concepts, matching publish.thumbnail.candidate_count.",
            "Use one clear emotional subject.",
            "Use 1 to 4 complete overlay words; avoid truncated fragments.",
            "The overlay should intensify the title rather than repeat it.",
            "The rationale should name the viewer psychology.",
        ),
        "avoid_public_phrases": INTERNAL_PUBLIC_COPY_PHRASES,
    }


def _production_creative_brief(brief) -> dict[str, str]:
    if brief is None or not isinstance(getattr(brief, "metadata", None), dict):
        return {}
    value = brief.metadata.get("creative_brief")
    if not isinstance(value, dict):
        return {}
    allowed = {
        "viewer_promise",
        "click_trigger",
        "title_angle",
        "thumbnail_angle",
        "visual_click_object",
        "retention_promise",
    }
    return {
        key: _clean_text(raw) for key, raw in value.items() if key in allowed and _clean_text(raw)
    }


def _best_hook_candidates(state: PipelineState, package: PublishPackage) -> tuple[str, ...]:
    candidates: list[str] = []
    for value in (
        state.retention.opening_hook if state.retention is not None else None,
        state.retention.core_question if state.retention is not None else None,
        state.retention.viewer_implication if state.retention is not None else None,
        state.retention.closing_payoff if state.retention is not None else None,
        *(
            _production_creative_brief(state.production_brief).values()
            if state.production_brief is not None
            else ()
        ),
        state.production_brief.hook if state.production_brief is not None else None,
        state.production_brief.premise if state.production_brief is not None else None,
        state.script.segments[0].text
        if state.script is not None and state.script.segments
        else None,
        package.title,
    ):
        text = _clean_text(value or "")
        if text:
            candidates.append(_short_phrase(text, max_words=24))
    if state.retention is not None:
        candidates.extend(
            _short_phrase(item, max_words=24)
            for item in state.retention.reveal_ladder[:4]
            if _clean_text(item)
        )
    ranked = sorted(
        _unique_text(candidates, limit=12),
        key=lambda item: (_hook_strength(item), len(item)),
        reverse=True,
    )
    return tuple(ranked[:8])


def _strongest_visual_moments(state: PipelineState) -> tuple[dict[str, str], ...]:
    moments: list[dict[str, str]] = []
    for scene in state.scenes[:12]:
        narration = _short_phrase(scene.narration, max_words=24)
        visual_anchor = _clean_text(
            scene.metadata.get("visual_anchor") or scene.metadata.get("title_card") or ""
        )
        beat_visual = ""
        if scene.beats:
            first_beat = scene.beats[0]
            beat_visual = _clean_text(
                first_beat.description or first_beat.metadata.get("visual_anchor") or ""
            )
        moment = visual_anchor or beat_visual or narration or scene.title
        if not moment:
            continue
        moments.append(
            {
                "scene_id": scene.scene_id,
                "scene_title": scene.title,
                "scene_role": scene.role,
                "visual_moment": _short_phrase(moment, max_words=24),
                "narration_pressure": narration,
            }
        )
    ranked = sorted(
        moments,
        key=lambda item: (
            _hook_strength(" ".join((item["visual_moment"], item["narration_pressure"]))),
            item["scene_role"] in {"intro", "hook", "opening"},
        ),
        reverse=True,
    )
    return tuple(ranked[:6])


def _hook_strength(value: str) -> int:
    lowered = _clean_text(value).casefold()
    score = 0
    if "?" in lowered:
        score += 3
    score += sum(1 for word in VIEWER_TENSION_WORDS if word in lowered)
    if any(token in lowered.split() for token in ("you", "your")):
        score += 2
    if any(word in lowered for word in ("because", "hidden", "why", "still", "wrong")):
        score += 1
    return score


def _publisher_quality_score_for_intent(intent: dict[str, Any]) -> dict[str, float]:
    title = _clean_text(intent.get("title") or "")
    description = _clean_multiline(intent.get("description"))
    thumbnails = intent.get("thumbnail_concepts")
    title_score = _score_title_specificity(title)
    curiosity_score = _score_curiosity_gap(title, thumbnails)
    identity_score = _score_viewer_identity_match(title, description)
    thumbnail_score = _score_thumbnail_pair_strength(thumbnails, title=title)
    description_score = _score_description_opening(description)
    strategy_score = _score_packaging_strategy(intent)
    internal_score = 0.0 if _contains_internal_public_copy(" ".join((title, description))) else 1.0
    metadata_score = 0.0 if _description_contains_metadata_sections(description) else 1.0
    scores = {
        "title_specificity": title_score,
        "curiosity_gap": curiosity_score,
        "viewer_identity_match": identity_score,
        "thumbnail_pair_strength": thumbnail_score,
        "description_opening_strength": description_score,
        "packaging_strategy_completeness": strategy_score,
        "no_internal_language": internal_score,
        "no_duplicate_or_embedded_metadata": metadata_score,
    }
    scores["overall"] = _round_score(sum(scores.values()) / len(scores))
    return scores


def _score_title_specificity(title: str) -> float:
    cleaned = _clean_text(title)
    if not cleaned or _contains_internal_public_copy(cleaned):
        return 0.0
    words = cleaned.split()
    score = 0.35
    if 4 <= len(words) <= 12:
        score += 0.25
    if _has_viewer_tension(cleaned):
        score += 0.25
    if not cleaned.lower().startswith(("the untold story", "what happened")):
        score += 0.15
    return _round_score(min(score, 1.0))


def _score_curiosity_gap(title: str, thumbnails: Any) -> float:
    text_parts = [title]
    if isinstance(thumbnails, (list, tuple)):
        for item in thumbnails:
            if isinstance(item, dict):
                text_parts.append(str(item.get("overlay_text") or ""))
                text_parts.append(str(item.get("rationale") or ""))
            elif isinstance(item, ThumbnailConcept):
                text_parts.append(item.overlay_text)
                text_parts.append(item.rationale or "")
    text = " ".join(text_parts)
    strength = _hook_strength(text)
    if "?" in text:
        strength += 2
    return _round_score(min(1.0, strength / 7))


def _score_viewer_identity_match(title: str, description: str) -> float:
    text = _clean_text(f"{title} {description}").casefold()
    score = 0.0
    if any(token in text.split() for token in ("you", "your")):
        score += 0.45
    if any(word in text for word in VIEWER_TENSION_WORDS):
        score += 0.35
    if any(word in text for word in ("feel", "feels", "felt", "pressure", "problem")):
        score += 0.2
    return _round_score(min(score, 1.0))


def _score_thumbnail_pair_strength(thumbnails: Any, *, title: str) -> float:
    if not isinstance(thumbnails, (list, tuple)) or not thumbnails:
        return 0.0
    concept_scores: list[float] = []
    for item in thumbnails:
        if isinstance(item, dict):
            overlay = _clean_text(item.get("overlay_text") or "")
            visual = _clean_text(item.get("visual_direction") or "")
        elif isinstance(item, ThumbnailConcept):
            overlay = item.overlay_text
            visual = item.visual_direction
        else:
            continue
        findings = _thumbnail_quality_findings(
            ({"overlay_text": overlay, "visual_direction": visual},), title=title
        )
        concept_scores.append(0.0 if _blocking_thumbnail_findings(findings) else 1.0)
    if not concept_scores:
        return 0.0
    return _round_score(sum(concept_scores) / len(concept_scores))


def _score_description_opening(description: str) -> float:
    lines = _public_description_lines(description)
    if len(lines) < 2:
        return 0.25 if lines and _has_viewer_tension(lines[0]) else 0.0
    score = 0.0
    if _has_viewer_tension(lines[0]):
        score += 0.45
    if _has_explanation_promise(lines[1]):
        score += 0.45
    if not any(lines[0].casefold().startswith(prefix) for prefix in BLAND_DESCRIPTION_STARTS):
        score += 0.1
    return _round_score(min(score, 1.0))


def _score_packaging_strategy(intent: dict[str, Any]) -> float:
    required = (
        "viewer_promise",
        "psychology_angle",
        "click_trigger",
        "title_thumbnail_pairing",
        "ctr_risk",
        "ctr_risk_reason",
    )
    present = sum(1 for key in required if _clean_text(intent.get(key) or ""))
    score = present / len(required)
    angle = _clean_text(intent.get("psychology_angle") or "")
    risk = _clean_text(intent.get("ctr_risk") or "").lower()
    if angle and angle not in PACKAGING_PSYCHOLOGY_ANGLES:
        score -= 0.2
    if risk and risk not in {"low", "medium", "high"}:
        score -= 0.2
    return _round_score(score)


def _publisher_strategy_quality_findings(intent: dict[str, Any]) -> list[dict[str, str]]:
    findings: list[dict[str, str]] = []
    required_fields = {
        "viewer_promise": "Publisher should name the concrete viewer promise for this package.",
        "click_trigger": "Publisher should name the exact click trigger: tension, number, contradiction, or question.",
        "title_thumbnail_pairing": "Publisher should explain how the title and thumbnail create one click question.",
        "ctr_risk": "Publisher should rate CTR risk as low, medium, or high.",
        "ctr_risk_reason": "Publisher should explain the CTR risk or strength in the title/thumbnail promise.",
    }
    diagnostic_fields = (*required_fields.keys(), "psychology_angle")
    if not any(_clean_text(intent.get(field) or "") for field in diagnostic_fields):
        return findings
    for field, message in required_fields.items():
        if not _clean_text(intent.get(field) or ""):
            findings.append({"field": field, "code": f"missing_{field}", "message": message})
    angle = _clean_text(intent.get("psychology_angle") or "")
    if not angle:
        findings.append(
            {
                "field": "psychology_angle",
                "code": "missing_psychology_angle",
                "message": "Publisher should select the dominant packaging psychology angle.",
            }
        )
    elif angle not in PACKAGING_PSYCHOLOGY_ANGLES:
        findings.append(
            {
                "field": "psychology_angle",
                "code": "invalid_psychology_angle",
                "message": "Psychology angle must match one of the configured packaging psychology angles.",
            }
        )
    risk = _clean_text(intent.get("ctr_risk") or "").lower()
    if risk and risk not in {"low", "medium", "high"}:
        findings.append(
            {
                "field": "ctr_risk",
                "code": "invalid_ctr_risk",
                "message": "CTR risk must be low, medium, or high.",
            }
        )
    return findings


def _publisher_strategy_metadata(intent: dict[str, Any]) -> dict[str, str]:
    return {
        "viewer_promise": _clean_text(intent.get("viewer_promise") or ""),
        "psychology_angle": _clean_text(intent.get("psychology_angle") or ""),
        "click_trigger": _clean_text(intent.get("click_trigger") or ""),
        "title_thumbnail_pairing": _clean_text(intent.get("title_thumbnail_pairing") or ""),
        "ctr_risk": _clean_text(intent.get("ctr_risk") or "").lower(),
        "ctr_risk_reason": _clean_text(intent.get("ctr_risk_reason") or ""),
    }


def _round_score(value: float) -> float:
    return round(max(0.0, min(1.0, float(value))), 3)


def _publisher_intent_quality_findings(
    intent: dict[str, Any],
    *,
    thumbnail_concept_target: int = 3,
) -> tuple[dict[str, str], ...]:
    findings: list[dict[str, str]] = []
    title = _clean_text(intent.get("title") or "")
    description = _clean_multiline(intent.get("description"))
    if _contains_internal_public_copy(title):
        findings.append(
            {
                "field": "title",
                "code": "internal_language",
                "message": "Title contains internal production language instead of public YouTube copy.",
            }
        )
    if _contains_internal_public_copy(description):
        findings.append(
            {
                "field": "description",
                "code": "internal_language",
                "message": "Description contains internal production language; rewrite it around viewer tension.",
            }
        )
    if _non_empty_line_count(description) < 2:
        findings.append(
            {
                "field": "description",
                "code": "thin_opening",
                "message": "Description needs at least two public-facing opening lines before metadata sections.",
            }
        )
    findings.extend(_publisher_strategy_quality_findings(intent))
    if _description_contains_metadata_sections(description):
        findings.append(
            {
                "field": "description",
                "code": "metadata_in_public_copy",
                "message": "Description includes metadata sections; publisher should return public opening/body copy only.",
            }
        )
    findings.extend(_description_opening_quality_findings(description))
    if _section_count(description, "Chapters") > 1:
        findings.append(
            {
                "field": "description",
                "code": "duplicate_chapters",
                "message": "Description repeats the Chapters section.",
            }
        )
    if _section_count(description, "Sources") > 1:
        findings.append(
            {
                "field": "description",
                "code": "duplicate_sources",
                "message": "Description repeats the Sources section.",
            }
        )
    for index, alternate in enumerate(_string_list(intent.get("alternate_titles")), start=1):
        if _contains_internal_public_copy(alternate):
            findings.append(
                {
                    "field": f"alternate_titles[{index}]",
                    "code": "internal_language",
                    "message": "Alternate title contains internal production language.",
                }
            )
    thumbnail_concepts = intent.get("thumbnail_concepts")
    findings.extend(_thumbnail_quality_findings(thumbnail_concepts, title=title))
    usable_thumbnail_count = _usable_thumbnail_concept_count(thumbnail_concepts, title=title)
    if usable_thumbnail_count < thumbnail_concept_target:
        findings.append(
            {
                "field": "thumbnail_concepts",
                "code": "too_few_thumbnail_concepts",
                "message": (
                    f"Publisher returned {usable_thumbnail_count} usable thumbnail concept(s); "
                    f"expected exactly {thumbnail_concept_target} for the configured thumbnail candidate count."
                ),
            }
        )
    return tuple(findings)


def _publisher_package_quality_findings(package: PublishPackage) -> tuple[dict[str, str], ...]:
    findings: list[dict[str, str]] = []
    if _contains_internal_public_copy(package.title):
        findings.append(
            {
                "field": "title",
                "code": "internal_language",
                "message": "Final title contains internal language.",
            }
        )
    if _contains_internal_public_copy(package.description):
        findings.append(
            {
                "field": "description",
                "code": "internal_language",
                "message": "Final description contains internal language.",
            }
        )
    if _section_count(package.description, "Chapters") > 1:
        findings.append(
            {
                "field": "description",
                "code": "duplicate_chapters",
                "message": "Final description repeats Chapters.",
            }
        )
    if _section_count(package.description, "Sources") > 1:
        findings.append(
            {
                "field": "description",
                "code": "duplicate_sources",
                "message": "Final description repeats Sources.",
            }
        )
    return tuple(findings)


def _apply_publisher_intent(
    package: PublishPackage,
    intent: dict[str, Any],
    result: AgentResult,
    *,
    state: PipelineState,
    publish_config: dict[str, Any],
    thumbnail_concept_target: int | None = None,
) -> PublishPackage:
    raw_title = _clean_text(intent.get("title") or package.title)[:120].strip() or package.title
    if _contains_internal_public_copy(raw_title):
        raw_title = package.title
    title = _apply_title_style(raw_title, publish_config)
    thumbnail_concept_target = thumbnail_concept_target or _thumbnail_concept_target(publish_config)
    thumbnail_concepts = _agent_thumbnail_concepts(
        intent.get("thumbnail_concepts"),
        title=title,
        fallback=package.thumbnail_concepts,
        state=state,
        target_count=thumbnail_concept_target,
    )
    alternate_titles = _alternate_title_options(
        title,
        [*_string_list(intent.get("alternate_titles")), *package.alternate_titles],
        limit=10,
    )
    raw_hashtags = _agent_hashtags(intent.get("hashtags"), fallback=package.hashtags)
    raw_description = _clean_multiline(intent.get("description")) or package.description
    if _contains_internal_public_copy(raw_description):
        public_description = _public_description_copy(
            _description_for_state(
                state,
                title=title,
                chapters=package.chapters,
                hashtags=raw_hashtags,
                publish_config=publish_config,
            ),
            publish_config=publish_config,
        )
    else:
        public_description = _public_description_copy(
            raw_description, publish_config=publish_config
        )
    if not public_description:
        public_description = _public_description_copy(
            _description_for_state(
                state,
                title=title,
                chapters=package.chapters,
                hashtags=raw_hashtags,
                publish_config=publish_config,
            ),
            publish_config=publish_config,
        )
    tags = _youtube_discovery_tags(
        state,
        title=title,
        public_description=public_description,
        agent_tags=_agent_tags(intent.get("tags"), fallback=package.tags),
    )
    hashtags = _youtube_hashtags(
        tags, agent_hashtags=raw_hashtags, configured=publish_config.get("default_hashtags")
    )
    upload_description = _description_with_template_sections(
        public_description,
        state,
        chapters=package.chapters,
        hashtags=hashtags,
        publish_config=publish_config,
    )
    pinned_comment = _clean_text(intent.get("pinned_comment") or "") or _pinned_comment(
        title,
        state,
        publish_config=publish_config,
    )
    metadata = {
        **package.metadata,
        "publisher_packaging_candidates": tuple(
            value for value in intent.get("packaging_candidates", ()) if isinstance(value, dict)
        ),
        "phase": "phase_2_agent_polished_publish_pack",
        "publisher_used": True,
        "publisher_status": "applied",
        "publisher_quality_score": _publisher_quality_score_for_intent(
            {
                "title": title,
                "description": public_description,
                "thumbnail_concepts": tuple(asdict(concept) for concept in thumbnail_concepts),
                "alternate_titles": alternate_titles,
            }
        ),
        "publisher_public_description": public_description,
        "publisher_strategy": _publisher_strategy_metadata(intent),
        "publisher_upload_description_includes_metadata": _description_contains_metadata_sections(
            upload_description
        ),
        "publisher_trace": agent_trace_metadata(result, role="publisher", source="publisher_agent"),
        "publisher_notes": tuple(result.notes),
        "publisher_viewer_promise": _clean_text(intent.get("viewer_promise") or ""),
        "publisher_psychology_angle": _clean_text(intent.get("psychology_angle") or ""),
        "publisher_click_trigger": _clean_text(intent.get("click_trigger") or ""),
        "publisher_title_thumbnail_pairing": _clean_text(
            intent.get("title_thumbnail_pairing") or ""
        ),
        "publisher_ctr_risk": _clean_text(intent.get("ctr_risk") or ""),
        "publisher_ctr_risk_reason": _clean_text(intent.get("ctr_risk_reason") or ""),
        "publish_template": _publish_template_metadata(publish_config),
    }
    return replace(
        package,
        title=title,
        alternate_titles=alternate_titles,
        description=upload_description.rstrip() + "\n",
        hashtags=hashtags,
        tags=tags,
        pinned_comment=pinned_comment,
        thumbnail_concepts=thumbnail_concepts,
        metadata=metadata,
    )


def _thumbnail_art_direction(
    value: Any,
    *,
    visual_direction: str,
    source_hint: str | None,
    rationale: str | None,
    index: int,
) -> ThumbnailArtDirection:
    raw = value if isinstance(value, Mapping) else {}
    strategy = _clean_text(raw.get("visual_strategy") or "")
    if strategy not in THUMBNAIL_VISUAL_STRATEGIES:
        strategy = THUMBNAIL_VISUAL_STRATEGIES[(index - 1) % len(THUMBNAIL_VISUAL_STRATEGIES)]
    zone = _clean_text(raw.get("text_safe_zone") or "left").lower()
    if zone not in {"left", "right", "top", "bottom", "none"}:
        zone = "left"
    device = _clean_text(raw.get("graphic_device") or "auto").lower()
    if device not in {
        "auto", "none", "arrow", "circle", "underline", "highlight", "divider"
    }:
        device = "auto"
    composition = _clean_text(raw.get("composition") or "")
    if not composition:
        composition = {
            "reaction_evidence": "Expressive subject paired with one concrete proof object.",
            "contradiction": "Split composition showing two visibly conflicting realities.",
            "mechanism": "Clear subject with a simple cause-and-effect visual path.",
            "object": "Dramatic close-up of one evidence-backed object.",
            "transformation": "Before-and-after composition with an obvious state change.",
            "unanswered_evidence": "One unexplained evidence object isolated as the focal point.",
        }[strategy]
    return ThumbnailArtDirection(
        visual_strategy=strategy,
        primary_subject=_clean_text(raw.get("primary_subject") or visual_direction),
        emotional_read=_clean_text(
            raw.get("emotional_read") or rationale or "Immediate curiosity and personal stakes."
        ),
        supporting_proof=_clean_optional(raw.get("supporting_proof")) or source_hint,
        composition=composition,
        text_safe_zone=zone,
        graphic_device=device,
        evidence_anchor=_clean_text(raw.get("evidence_anchor") or source_hint or rationale or ""),
    )


def _agent_thumbnail_concepts(

    value: Any,
    *,
    title: str,
    fallback: tuple[ThumbnailConcept, ...],
    state: PipelineState,
    target_count: int,
) -> tuple[ThumbnailConcept, ...]:
    concepts: list[ThumbnailConcept] = []
    seen_keys: set[str] = set()
    seen_ids: set[str] = set()
    seen_overlays: set[str] = set()

    def add_concept(concept: ThumbnailConcept) -> None:
        if len(concepts) >= target_count:
            return
        if concept.art_direction is None:
            concept = replace(
                concept,
                art_direction=_thumbnail_art_direction(
                    None,
                    visual_direction=concept.visual_direction,
                    source_hint=concept.source_hint,
                    rationale=concept.rationale,
                    index=len(concepts) + 1,
                ),
            )
        if _blocking_thumbnail_findings(_thumbnail_quality_findings((concept,), title=title)):
            return
        key = f"{_normalized_overlay(concept.overlay_text).casefold()}|{_clean_text(concept.visual_direction).casefold()}"
        overlay_key = _normalized_overlay(concept.overlay_text).casefold()
        if key in seen_keys or overlay_key in seen_overlays:
            return
        seen_keys.add(key)
        seen_overlays.add(overlay_key)
        concept_id = _clean_text(concept.concept_id) or f"thumb-{len(concepts) + 1:02d}"
        if concept_id in seen_ids:
            concept_id = f"thumb-{len(concepts) + 1:02d}"
        seen_ids.add(concept_id)
        concepts.append(replace(concept, concept_id=concept_id))

    if isinstance(value, (list, tuple)):
        for index, item in enumerate(value, start=1):
            if not isinstance(item, dict):
                continue
            overlay_text = _normalized_overlay(_clean_text(item.get("overlay_text") or ""))
            visual_direction = _clean_text(item.get("visual_direction") or "")
            if not overlay_text or not visual_direction:
                continue
            add_concept(
                ThumbnailConcept(
                    concept_id=_clean_text(item.get("concept_id") or f"thumb-{index:02d}"),
                    overlay_text=overlay_text,
                    visual_direction=visual_direction,
                    source_hint=_clean_optional(item.get("source_hint")),
                    rationale=_clean_optional(item.get("rationale")),
                    art_direction=_thumbnail_art_direction(
                        item.get("art_direction"),
                        visual_direction=visual_direction,
                        source_hint=_clean_optional(item.get("source_hint")),
                        rationale=_clean_optional(item.get("rationale")),
                        index=index,
                    ),
                )
            )

    for concept in fallback:
        add_concept(concept)
    for concept in _supplemental_thumbnail_concepts(
        state,
        title=title,
        target_count=target_count,
    ):
        add_concept(concept)
    return tuple(concepts[:target_count]) or fallback[:target_count]


def _usable_thumbnail_concept_count(value: Any, *, title: str) -> int:
    if not isinstance(value, (list, tuple)):
        return 0
    count = 0
    for item in value:
        if isinstance(item, ThumbnailConcept):
            candidate = item
        elif isinstance(item, dict):
            candidate = ThumbnailConcept(
                concept_id=_clean_text(item.get("concept_id") or "thumb"),
                overlay_text=_normalized_overlay(_clean_text(item.get("overlay_text") or "")),
                visual_direction=_clean_text(item.get("visual_direction") or ""),
                source_hint=_clean_optional(item.get("source_hint")),
                rationale=_clean_optional(item.get("rationale")),
            )
        else:
            continue
        if (
            candidate.overlay_text
            and candidate.visual_direction
            and not _blocking_thumbnail_findings(
                _thumbnail_quality_findings((candidate,), title=title)
            )
        ):
            count += 1
    return count


def _supplemental_thumbnail_concepts(
    state: PipelineState,
    *,
    title: str,
    target_count: int = 3,
) -> tuple[ThumbnailConcept, ...]:
    strategy = episode_strategy_from_state(state)
    moments = _strongest_visual_moments(state)
    source_hint = _primary_visual_asset(state) or "Generated or composited from episode visuals."
    concepts: list[ThumbnailConcept] = []

    if strategy is None:
        subject_words = [
            word.upper().strip("?!.,:")
            for word in title.split()
            if len(word.strip("?!.,:")) > 3 and word.casefold() not in {"this", "that", "with", "from", "your", "their", "humanity"}
        ]
        anchor = " ".join(subject_words[:2]) or "THE EVIDENCE"
        overlays = (anchor, f"{anchor} FIRST?", f"{anchor} EVIDENCE")
        for index, overlay in enumerate(overlays, start=1):
            moment = moments[(index - 1) % len(moments)] if moments else {}
            visual = moment.get("visual_moment") or moment.get("narration_pressure") or title
            concepts.append(
                ThumbnailConcept(
                    concept_id=f"thumb-{index:02d}",
                    overlay_text=overlay,
                    visual_direction=f"One clear emotional subject built from: {visual}",
                    source_hint=source_hint,
                    rationale="Creates a direct viewer question tied to the episode's central tension.",
                )
            )
        return tuple(concepts)

    contract: Mapping[str, Any] = {}
    if strategy is not None:
        candidate = strategy.metadata.get("opportunity_preview_contract")
        if isinstance(candidate, Mapping):
            contract = candidate
    raw_concepts = contract.get("thumbnail_concepts")
    if isinstance(raw_concepts, (list, tuple)):
        for item in raw_concepts:
            if len(concepts) >= target_count:
                break
            if not isinstance(item, Mapping):
                continue
            overlay = _normalized_overlay(_clean_text(item.get("overlay_text") or ""))
            if overlay and not _title_overlay_pair_is_strong(overlay, title):
                overlay = overlay.rstrip("?") + "?"
            visual = _clean_text(item.get("visual_direction") or "")
            if overlay and visual:
                concepts.append(
                    ThumbnailConcept(
                        concept_id=f"thumb-{len(concepts) + 1:02d}",
                        overlay_text=overlay,
                        visual_direction=visual,
                        source_hint=source_hint,
                        rationale=(
                            "Creates a clear viewer question while preserving "
                            + (
                                _clean_text(item.get("title_pairing") or "")
                                or "the creator-selected title and thumbnail relationship."
                            )
                        ),
                    )
                )

    fallback_overlays = (
        "WHAT ACTUALLY MOVES?",
        "WHO DO YOU TRUST?",
        "WHY THIS SYSTEM?",
        "WHAT IS THE RISK?",
        "WHO KEEPS RECORDS?",
    )
    for overlay in fallback_overlays:
        if len(concepts) >= target_count:
            break
        moment = moments[len(concepts) % len(moments)] if moments else {}
        visual = (
            moment.get("visual_moment")
            or moment.get("narration_pressure")
            or (strategy.thumbnail_concept if strategy is not None else "")
            or title
        )
        concepts.append(
            ThumbnailConcept(
                concept_id=f"thumb-{len(concepts) + 1:02d}",
                overlay_text=overlay,
                visual_direction=f"One clear emotional subject showing: {visual}",
                source_hint=source_hint,
                rationale="Adds a distinct viewer question while preserving the selected episode promise.",
            )
        )
    return tuple(concepts)


def _blocking_thumbnail_findings(findings: list[dict[str, str]]) -> bool:
    blocking_codes = {
        "missing_overlay",
        "overlay_too_long",
        "truncated_overlay",
        "generic_overlay",
        "title_prefix_overlay",
        "weak_title_thumbnail_pair",
        "missing_visual_direction",
        "too_few_thumbnail_concepts",
    }
    return any(finding.get("code") in blocking_codes for finding in findings)


def _blocking_publisher_repair_findings(findings: tuple[dict[str, str], ...]) -> bool:
    blocking_codes = {
        "internal_language",
        "metadata_sections",
        "metadata_in_public_copy",
        "duplicate_chapters",
        "duplicate_sources",
        "weak_second_line",
        "weak_first_line",
        "bland_opening",
        "weak_opening",
        "missing_overlay",
        "overlay_too_long",
        "truncated_overlay",
        "generic_overlay",
        "title_prefix_overlay",
        "weak_title_thumbnail_pair",
        "missing_visual_direction",
        "too_few_thumbnail_concepts",
    }
    return any(finding.get("code") in blocking_codes for finding in findings)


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
        tag = _clean_youtube_tag(item)
        if tag and tag not in tags:
            tags.append(tag)
    return tuple(tags[:30]) or fallback


def _youtube_discovery_tags(
    state: PipelineState,
    *,
    title: str,
    public_description: str,
    agent_tags: tuple[str, ...],
) -> tuple[str, ...]:
    corpus = _discovery_corpus(state, title=title, public_description=public_description)
    candidates: list[str] = []
    candidates.extend(_topic_title_tags(title))
    if state.episode is not None:
        candidates.extend(_topic_title_tags(state.episode.title))
    if state.research is not None:
        candidates.append(state.research.topic or "")
    for required_terms, tag in DISCOVERY_TAG_LIBRARY:
        if all(term in corpus for term in required_terms):
            candidates.append(tag)
    candidates.extend(
        _contextual_discovery_tags(state, title=title, public_description=public_description)
    )
    candidates.extend(agent_tags)
    candidates.extend(_source_discovery_tags(state))
    return _dedupe_youtube_tags(candidates, limit=18, char_budget=450)


def _youtube_hashtags(
    tags: tuple[str, ...],
    *,
    agent_hashtags: tuple[str, ...],
    configured: Any,
) -> tuple[str, ...]:
    candidates: list[str] = []
    for tag in tags:
        mapped = DISCOVERY_HASHTAG_BY_TAG.get(tag)
        if mapped:
            candidates.append(mapped)
    candidates.extend(agent_hashtags)
    candidates.extend(_merge_hashtags((), configured))
    result: list[str] = []
    for value in candidates:
        normalized = _normalize_hashtag(value)
        if not normalized:
            continue
        if normalized.casefold() in {"#clear", "#personal", "#cinematic", "#practical"}:
            continue
        if normalized not in result:
            result.append(normalized)
    return tuple(result[:5])


def _discovery_corpus(state: PipelineState, *, title: str, public_description: str) -> str:
    parts = [title, public_description]
    if state.episode is not None:
        parts.extend(
            [state.episode.title, state.episode.channel_id or "", state.episode.tone or ""]
        )
    if state.retention is not None:
        parts.extend(
            [
                state.retention.core_question or "",
                state.retention.opening_hook or "",
                state.retention.viewer_implication or "",
            ]
        )
    if state.research is not None:
        parts.append(state.research.topic or "")
        for source in state.research.sources[:12]:
            parts.extend([source.title, source.publisher or "", source.url or ""])
    for scene in state.scenes[:12]:
        parts.extend([scene.title, scene.narration, scene.role])
    return _clean_text(" ".join(part for part in parts if part)).casefold().replace("-", " ")


def _topic_title_tags(title: str) -> list[str]:
    cleaned = _clean_youtube_tag(title)
    if not cleaned:
        return []
    tags = [cleaned]
    words = cleaned.split()
    if len(words) > 5:
        tags.append(
            " ".join(word for word in words if word not in GENERIC_DISCOVERY_TAGS)[:60].strip()
        )
    return tags


def _source_discovery_tags(state: PipelineState) -> list[str]:
    if state.research is None:
        return []
    tags: list[str] = []
    for source in state.research.sources[:8]:
        text = _clean_text(
            " ".join(
                part for part in (source.title, source.publisher or "", source.url or "") if part
            )
        ).casefold()
        if "numbeo" in text:
            tags.extend(["numbeo cost of living", "cost of living index"])
        if "rentcafe" in text:
            tags.extend(["rentcafe cost of living", "cost of living calculator"])
        if "expatica" in text:
            tags.append("expat cost of living")
    return tags


def _contextual_discovery_tags(
    state: PipelineState, *, title: str, public_description: str
) -> list[str]:
    fields: list[str] = [title, public_description]
    if state.episode is not None:
        fields.append(state.episode.title)
    if state.retention is not None:
        fields.extend(
            [
                state.retention.core_question or "",
                state.retention.opening_hook or "",
                state.retention.viewer_implication or "",
            ]
        )
    if state.research is not None:
        fields.append(state.research.topic or "")
        fields.extend(source.title for source in state.research.sources[:6] if source.title)
    if state.production_brief is not None:
        fields.extend([state.production_brief.audience or "", state.production_brief.format or ""])
    candidates: list[str] = []
    for field in fields:
        candidates.extend(_salient_phrase_candidates(field))
    return candidates


def _salient_phrase_candidates(value: str) -> list[str]:
    words = _clean_youtube_tag(value).split()
    if not words:
        return []
    candidates: list[str] = []
    compact = _trim_generic_edges(words)
    if 2 <= len(compact) <= 7 and _phrase_is_specific(compact):
        candidates.append(" ".join(compact))
    for size in (4, 3, 2):
        if len(words) < size:
            continue
        for index in range(0, len(words) - size + 1):
            phrase = _trim_generic_edges(words[index : index + size])
            if not _phrase_is_specific(phrase):
                continue
            text = " ".join(phrase)
            if text not in candidates:
                candidates.append(text)
            if len(candidates) >= 8:
                return candidates
    return candidates


def _trim_generic_edges(words: list[str]) -> list[str]:
    trimmed = list(words)
    while trimmed and trimmed[0] in DISCOVERY_STOP_WORDS:
        trimmed.pop(0)
    while trimmed and trimmed[-1] in DISCOVERY_STOP_WORDS:
        trimmed.pop()
    return trimmed


def _phrase_is_specific(words: list[str]) -> bool:
    if len(words) < 2:
        return False
    meaningful = [word for word in words if word not in DISCOVERY_STOP_WORDS and len(word) >= 4]
    if not meaningful:
        return False
    return len(meaningful) >= 2 or any(len(word) >= 7 for word in meaningful)


def _dedupe_youtube_tags(values: list[str], *, limit: int, char_budget: int) -> tuple[str, ...]:
    result: list[str] = []
    used = 0
    for value in values:
        tag = _clean_youtube_tag(value)
        if _is_generic_youtube_tag(tag) or tag in result:
            continue
        projected = used + len(tag) + (2 if result else 0)
        if projected > char_budget:
            continue
        result.append(tag)
        used = projected
        if len(result) >= limit:
            break
    return tuple(result)


def _clean_youtube_tag(value: str) -> str:
    cleaned = _clean_text(value).casefold()
    cleaned = "".join(char if char.isalnum() or char.isspace() else " " for char in cleaned)
    return " ".join(cleaned.split())[:60].strip()


def _is_generic_youtube_tag(tag: str) -> bool:
    if not tag or len(tag) < 3:
        return True
    words = tag.split()
    if len(words) == 1 and words[0] in GENERIC_DISCOVERY_TAGS:
        return True
    if all(word in GENERIC_DISCOVERY_TAGS for word in words):
        return True
    return False


def _normalize_hashtag(value: str) -> str:
    tag = value.strip()
    if not tag:
        return ""
    if not tag.startswith("#"):
        tag = f"#{tag}"
    body = "".join(char for char in tag[1:] if char.isalnum())
    return f"#{body}" if body else ""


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
    opening = _format_template_text(
        template.get("opening") or "{hook}\n\n{summary}", title=title, hook=hook, summary=summary
    )
    lines = [opening]
    _append_description_template_sections(
        lines, state, chapters=chapters, hashtags=hashtags, publish_config=publish_config
    )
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
    _append_description_template_sections(
        lines, state, chapters=chapters, hashtags=hashtags, publish_config=publish_config
    )
    return "\n".join(line for line in lines if line is not None).strip() + "\n"


def _public_description_copy(description: str, *, publish_config: dict[str, Any]) -> str:
    recurring_cta = _clean_text(publish_config.get("recurring_cta") or "")
    closing = _clean_multiline(_description_template(publish_config).get("closing"))
    blocked_lines = {value.casefold() for value in (recurring_cta, closing) if value}
    kept: list[str] = []
    for raw_line in str(description or "").splitlines():
        line = _clean_text(raw_line)
        if _is_description_metadata_heading(line):
            break
        if not line:
            kept.append("")
            continue
        lowered = line.casefold()
        if lowered in blocked_lines:
            continue
        if _is_hashtag_footer(line):
            continue
        kept.append(line)
    return "\n".join(kept).strip()


def _append_description_template_sections(
    lines: list[str],
    state: PipelineState,
    *,
    chapters: tuple[PublishChapter, ...],
    hashtags: tuple[str, ...],
    publish_config: dict[str, Any],
) -> None:
    template = _description_template(publish_config)
    if (
        template.get("include_chapters", True)
        and chapters
        and not _description_has_section(lines, "Chapters")
    ):
        lines.extend(["", "Chapters:"])
        lines.extend(f"{_timestamp(chapter.start_sec)} {chapter.label}" for chapter in chapters)
    if (
        template.get("include_sources", True)
        and _public_sources(state)
        and not _description_has_section(lines, "Sources")
    ):
        lines.extend(["", "Sources:"])
        for source in _public_sources(state)[:8]:
            label = _clean_text(source.title or source.publisher or source.source_id)
            url = f" - {source.url}" if source.url else ""
            lines.append(f"- {label}{url}")
    links = _default_links(publish_config)
    if links:
        lines.extend(["", "Links:"])
        lines.extend(f"- {label}: {url}" for label, url in links)
    recurring_cta = _clean_text(publish_config.get("recurring_cta") or "")
    if recurring_cta and not _description_has_line(lines, recurring_cta):
        lines.extend(["", recurring_cta])
    closing = _clean_multiline(template.get("closing"))
    if (
        closing
        and not _description_has_line(lines, closing)
        and not _description_has_similar_cta(lines, closing)
    ):
        lines.extend(["", closing])
    if hashtags:
        lines.extend(["", " ".join(hashtags)])


def _public_sources(state: PipelineState):
    if state.research is None:
        return ()
    blocked_labels = (
        "access denied",
        "client challenge",
        "checking your connection",
        "just a moment",
        "security check",
        "scienceDirect",
    )
    result = []
    for source in state.research.sources:
        label = _clean_text(source.title or source.publisher or source.source_id)
        lowered = label.casefold()
        if not label or any(value.casefold() in lowered for value in blocked_labels):
            continue
        if not source.url:
            continue
        result.append(source)
    return tuple(result)

def _description_has_section(lines: list[str], heading: str) -> bool:
    target = heading.strip().lower().rstrip(":")
    for line in "\n".join(lines).splitlines():
        if line.strip().lower().rstrip(":") == target:
            return True
    return False


def _description_contains_metadata_sections(value: str) -> bool:
    lines = value.splitlines()
    return any(_is_description_metadata_heading(line) for line in lines) or any(
        _is_hashtag_footer(line) for line in lines
    )


def _description_opening_quality_findings(description: str) -> list[dict[str, str]]:
    findings: list[dict[str, str]] = []
    lines = _public_description_lines(description)
    if len(lines) < 2:
        first_lower = lines[0].casefold() if lines else ""
        if first_lower and any(
            first_lower.startswith(prefix) for prefix in BLAND_DESCRIPTION_STARTS
        ):
            findings.append(
                {
                    "field": "description",
                    "code": "bland_opening",
                    "message": "First description line starts with format language instead of the viewer's felt problem.",
                }
            )
        findings.append(
            {
                "field": "description",
                "code": "weak_second_line",
                "message": "Description needs a second public line that promises the hidden explanation or mental model.",
            }
        )
        return findings
    first = lines[0]
    second = lines[1]
    first_lower = first.casefold()
    if any(first_lower.startswith(prefix) for prefix in BLAND_DESCRIPTION_STARTS):
        findings.append(
            {
                "field": "description",
                "code": "bland_opening",
                "message": "First description line starts with format language instead of the viewer's felt problem.",
            }
        )
    if not _has_viewer_tension(first):
        findings.append(
            {
                "field": "description",
                "code": "weak_first_line",
                "message": "First description line should name a felt problem, contradiction, or question.",
            }
        )
    if not _has_explanation_promise(second):
        findings.append(
            {
                "field": "description",
                "code": "weak_second_line",
                "message": "Second description line should promise the hidden explanation or mental model.",
            }
        )
    return findings


def _public_description_lines(description: str) -> list[str]:
    lines: list[str] = []
    for raw_line in str(description or "").splitlines():
        line = _clean_text(raw_line)
        if _is_description_metadata_heading(line) or _is_hashtag_footer(line):
            break
        if line:
            lines.append(line)
    return lines


def _has_viewer_tension(value: str) -> bool:
    lowered = _clean_text(value).casefold()
    if "?" in lowered:
        return True
    if any(word in lowered.split() for word in ("you", "your", "why", "where", "still")):
        return True
    return any(word in lowered for word in VIEWER_TENSION_WORDS)


def _has_explanation_promise(value: str) -> bool:
    lowered = _clean_text(value).casefold()
    promise_terms = (
        "because",
        "why",
        "how",
        "hidden",
        "what",
        "this is",
        "this shows",
        "breaks down",
        "explains",
        "mental model",
        "through",
        "behind",
    )
    return any(term in lowered for term in promise_terms)


def _thumbnail_quality_findings(value: Any, *, title: str) -> list[dict[str, str]]:
    findings: list[dict[str, str]] = []
    if not isinstance(value, (list, tuple)):
        return findings
    for index, item in enumerate(value, start=1):
        if isinstance(item, ThumbnailConcept):
            overlay = item.overlay_text
            visual_direction = item.visual_direction
            rationale = item.rationale
        elif isinstance(item, dict):
            overlay = _clean_text(item.get("overlay_text") or "")
            visual_direction = _clean_text(item.get("visual_direction") or "")
            rationale = _clean_text(item.get("rationale") or "")
        else:
            continue
        field = f"thumbnail_concepts[{index}].overlay_text"
        normalized = _normalized_overlay(overlay)
        words = normalized.split()
        if not overlay:
            findings.append(
                {
                    "field": field,
                    "code": "missing_overlay",
                    "message": "Thumbnail concept needs overlay text.",
                }
            )
            continue
        if len(words) > 4:
            findings.append(
                {
                    "field": field,
                    "code": "overlay_too_long",
                    "message": "Thumbnail overlay should be 1 to 4 complete words.",
                }
            )
        if words and words[-1] in INCOMPLETE_OVERLAY_END_WORDS:
            findings.append(
                {
                    "field": field,
                    "code": "truncated_overlay",
                    "message": "Thumbnail overlay ends like an incomplete phrase.",
                }
            )
        if (
            normalized in GENERIC_THUMBNAIL_OVERLAYS
            or normalized.rstrip("?") in GENERIC_THUMBNAIL_OVERLAYS
        ):
            findings.append(
                {
                    "field": field,
                    "code": "generic_overlay",
                    "message": "Thumbnail overlay is generic and does not create specific viewer tension.",
                }
            )
        if _is_title_prefix_overlay(normalized, title):
            findings.append(
                {
                    "field": field,
                    "code": "title_prefix_overlay",
                    "message": "Thumbnail overlay is a truncated prefix of the title.",
                }
            )
        if not _title_overlay_pair_is_strong(normalized, title):
            findings.append(
                {
                    "field": field,
                    "code": "weak_title_thumbnail_pair",
                    "message": "Thumbnail overlay should sharpen the title with a clear emotional pressure or question.",
                }
            )
        if not visual_direction:
            findings.append(
                {
                    "field": f"thumbnail_concepts[{index}].visual_direction",
                    "code": "missing_visual_direction",
                    "message": "Thumbnail concept needs one clear visual subject.",
                }
            )
        if rationale and not _has_viewer_tension(rationale):
            findings.append(
                {
                    "field": f"thumbnail_concepts[{index}].rationale",
                    "code": "weak_thumbnail_rationale",
                    "message": "Thumbnail rationale should explain the viewer psychology, not only production fit.",
                }
            )
    return findings


def _normalized_overlay(value: str) -> str:
    cleaned = _clean_text(value).upper().strip(" .:-")
    return "".join(char for char in cleaned if char.isalnum() or char in " ?'").strip()


def _is_title_prefix_overlay(overlay: str, title: str) -> bool:
    if not overlay:
        return False
    title_norm = _normalized_overlay(title)
    return title_norm.startswith(overlay) and overlay != title_norm


def _title_overlay_pair_is_strong(overlay: str, title: str) -> bool:
    if not overlay:
        return False
    overlay_lower = overlay.casefold()
    if ("?" in overlay and overlay.rstrip("?") not in GENERIC_THUMBNAIL_OVERLAYS) or any(
        word in overlay_lower.split() for word in VIEWER_TENSION_WORDS
    ):
        return True
    title_words = {word for word in _normalized_overlay(title).casefold().split() if len(word) > 3}
    overlay_words = {word for word in overlay_lower.split() if len(word) > 3}
    return bool(title_words & overlay_words) and not _is_title_prefix_overlay(overlay, title)


def _is_description_metadata_heading(value: str) -> bool:
    normalized = _clean_text(value).strip().lower().rstrip(":")
    return normalized in {heading.lower() for heading in DESCRIPTION_METADATA_HEADINGS}


def _is_hashtag_footer(value: str) -> bool:
    parts = _clean_text(value).split()
    return bool(parts) and all(part.startswith("#") and len(part) > 1 for part in parts)


def _section_count(value: str, heading: str) -> int:
    target = heading.strip().lower().rstrip(":")
    return sum(1 for line in value.splitlines() if line.strip().lower().rstrip(":") == target)


def _non_empty_line_count(value: str) -> int:
    return sum(1 for line in value.splitlines() if line.strip())


def _description_has_line(lines: list[str], value: str) -> bool:
    target = _clean_multiline(value).lower()
    if not target:
        return False
    return any(_clean_multiline(line).lower() == target for line in "\n".join(lines).splitlines())


def _description_has_similar_cta(lines: list[str], value: str) -> bool:
    candidate = _clean_multiline(value).lower()
    if "subscribe" not in candidate:
        return False
    return any(
        "subscribe" in _clean_multiline(line).lower() for line in "\n".join(lines).splitlines()
    )


def _publish_config(context: PipelineContext) -> dict[str, Any]:
    value = context.settings.get("publish") if isinstance(context.settings, dict) else None
    return value if isinstance(value, dict) else {}


def _thumbnail_concept_target(publish_config: dict[str, Any]) -> int:
    # The creator-locked package path deliberately has one thumbnail only.
    return 1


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
    thumbnail = publish_config.get("thumbnail")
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
        "thumbnail_prompt": (
            _clean_text(thumbnail.get("prompt"))
            if isinstance(thumbnail, dict) and thumbnail.get("prompt")
            else ""
        ),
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
        cleaned = _clean_text(f"{cleaned[:index]} {cleaned[index + len(target) :]}")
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
    if state.retention is not None and state.retention.core_question:
        return _sentence(state.retention.core_question)
    for value in (
        state.retention.viewer_implication if state.retention is not None else None,
        state.script.synopsis if state.script is not None else None,
        state.editorial.premise if state.editorial is not None else None,
        state.production_brief.premise if state.production_brief is not None else None,
    ):
        summary = _sentence(value)
        if summary and not _contains_internal_public_copy(summary):
            return summary
    if state.scenes:
        labels = ", ".join(scene.title for scene in state.scenes[:3])
        return f"Start with {labels}, then see what the first number misses."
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
            chapters.append(
                PublishChapter(start_sec=max(0.0, cue.start_sec), label=_chapter_label(label))
            )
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
    title = state.script.title if state.script is not None and state.script.title else ""
    if not title and state.episode is not None:
        title = state.episode.title
    description = _summary_body(state, title or "Episode")
    return _youtube_discovery_tags(
        state, title=title or "Episode", public_description=description, agent_tags=()
    )


def _hashtags_for_state(state: PipelineState) -> tuple[str, ...]:
    tags = _tags_for_state(state)
    return _youtube_hashtags(tags, agent_hashtags=(), configured=())


def _pinned_comment(
    title: str, state: PipelineState, *, publish_config: dict[str, Any] | None = None
) -> str:
    publish_config = publish_config or {}
    pinned_style = publish_config.get("pinned_comment_style")
    if isinstance(pinned_style, dict):
        template = _clean_text(pinned_style.get("template") or "")
        if template:
            hook = _description_hook(state, title)
            summary = _summary_body(state, title)
            return (
                _format_template_text(template, title=title, hook=hook, summary=summary) or template
            )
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
    visual_direction = (
        strongest_scene.beats[0].description
        if strongest_scene and strongest_scene.beats
        else scene_label
    )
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


def _checklist(
    state: PipelineState, *, final_video_path: Path | None
) -> tuple[UploadChecklistItem, ...]:
    final_exists = final_video_path is not None and final_video_path.exists()
    review_passed = state.review is not None and state.review.passed
    return (
        UploadChecklistItem("Final MP4 exists", final_exists, _path_detail(final_video_path)),
        UploadChecklistItem(
            "Automated review passed", review_passed, state.review.summary if state.review else None
        ),
        UploadChecklistItem(
            "Audio mix completed",
            state.assembly is not None
            and state.assembly.metadata.get("audio_mix_status") == "mixed",
            state.assembly.metadata.get("audio_mix_status") if state.assembly else None,
        ),
        UploadChecklistItem(
            "Subtitles prepared",
            state.assembly is not None
            and state.assembly.metadata.get("subtitle_status")
            in {"written", "burned_in", "skipped"},
            state.assembly.metadata.get("subtitle_status") if state.assembly else None,
        ),
        UploadChecklistItem("Title and description ready", True),
        UploadChecklistItem("Rendered thumbnail selected", False, "Generate and review real thumbnail candidates."),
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
    return tuple(
        value
        for value in _unique_text(values, limit=limit + 1)
        if value.casefold() != final and not _contains_internal_public_copy(value)
    )[:limit]


def _contains_internal_public_copy(value: str | None) -> bool:
    lowered = _clean_text(value or "").casefold()
    return any(phrase in lowered for phrase in INTERNAL_PUBLIC_COPY_PHRASES)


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
