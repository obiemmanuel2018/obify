from __future__ import annotations

import re
from dataclasses import asdict, replace
from typing import Any

from obify.agents import AgentInput, AgentMedia, AgentRegistry, validated_intent
from obify.domain import PackagingCandidate, PublishPackage, ThumbnailConcept
from obify.pipeline.context import PipelineContext
from obify.pipeline.state import PipelineState

PACKAGING_IDEA_COUNT = 12
PACKAGING_FINALIST_COUNT = 3
GENERIC_OVERLAYS = {
    "WHAT CHANGED",
    "WHY NOW",
    "STILL STUCK",
    "WHAT HAPPENED",
    "WATCH THIS",
    "THE TRUTH",
    "SHOCKING",
    "HIDDEN TRUTH",
}
MOJIBAKE_MARKERS = ("???", "???", "???", "???", "\ufeff")
ANGLE_SEQUENCE = (
    "human_pressure",
    "contradiction",
    "hidden_mechanism",
    "dangerous_object",
    "transformation",
    "unanswered_evidence",
)


def build_packaging_candidates(
    context: PipelineContext,
    state: PipelineState,
    package: PublishPackage,
    *,
    agents: AgentRegistry | None = None,
) -> PublishPackage:
    """Build, independently rank, and project paired title-thumbnail candidates."""

    has_model_pool = bool(package.metadata.get("publisher_packaging_candidates"))
    candidates = _candidate_pool(package)
    review = _review_candidates(context, package, candidates, agents=agents)
    ranked = _apply_review(candidates, review)
    finalists = _diverse_finalists(ranked, count=_configured_finalist_count(context.settings))
    if not finalists:
        finalists = tuple(ranked[:1])
    if not has_model_pool:
        primary = next((item for item in ranked if item.candidate_id == "package-01"), None)
        if primary is not None:
            finalists = (primary, *(item for item in finalists if item.candidate_id != primary.candidate_id))[:_configured_finalist_count(context.settings)]
    selected_id = ("package-01" if not has_model_pool and any(item.candidate_id == "package-01" for item in finalists) else _selected_id(context.settings, finalists, review))
    threshold = 0.72
    projected = tuple(
        replace(
            item,
            status=(
                "selected"
                if item.candidate_id == selected_id and (item.score or 0.0) >= threshold
                else "selected_with_risk"
                if item.candidate_id == selected_id
                else "finalist"
            ),
            selected=item.candidate_id == selected_id,
        )
        for item in finalists
    )
    selected = next((item for item in projected if item.selected), projected[0])
    selected = replace(selected, selected=True)
    projected = tuple(
        selected if item.candidate_id == selected.candidate_id else item for item in projected
    )
    alternate_titles = tuple(
        item.title for item in projected if item.candidate_id != selected.candidate_id
    )
    concepts = tuple(item.thumbnail for item in projected)
    metadata = {
        **package.metadata,
        "packaging_mode": _packaging_mode(context.settings),
        "packaging_idea_count": len(candidates),
        "packaging_finalist_count": len(projected),
        "packaging_selected_candidate_id": selected.candidate_id,
        "packaging_selection_status": selected.status,
        "packaging_selection_score": selected.score,
        "packaging_selection_reason": review.get("selection_reason"),
        "packaging_overall_risk": review.get("overall_risk"),
        "packaging_candidate_pool": tuple(asdict(item) for item in ranked),
        "packaging_review": review,
    }
    strategy = dict(metadata.get("publisher_strategy") or {})
    strategy.update(
        {
            "viewer_promise": selected.viewer_promise,
            "click_trigger": selected.click_trigger,
            "title_thumbnail_pairing": selected.title_thumbnail_relationship,
        }
    )
    metadata["publisher_strategy"] = strategy
    return replace(
        package,
        title=selected.title,
        alternate_titles=alternate_titles,
        thumbnail_concepts=concepts,
        packaging_candidates=projected,
        metadata=metadata,
    )


def review_rendered_packaging(
    context: PipelineContext,
    package: PublishPackage,
    *,
    agents: AgentRegistry | None,
) -> PublishPackage:
    """Use the independent reviewer on the actual finalist images when available."""

    reviewer = agents.get("packaging_reviewer") if agents is not None else None
    if reviewer is None or not package.thumbnail_candidates:
        return package
    media = tuple(
        AgentMedia(
            kind="image",
            path=str(context.project.resolve(thumbnail.path)),
            label=thumbnail.concept_id or thumbnail.candidate_id,
        )
        for thumbnail in package.thumbnail_candidates
        if context.project.resolve(thumbnail.path).exists()
    )
    if not media:
        return package
    try:
        result = reviewer.run(
            AgentInput(
                role="packaging_reviewer",
                task=(
                    "Inspect the actual rendered thumbnail finalists with their paired titles. "
                    "Select the strongest truthful cold-impression package."
                ),
                context={
                    "settings": context.settings,
                    "stage": "rendered_packaging_review",
                    "candidates": tuple(asdict(item) for item in package.packaging_candidates),
                    "deterministic_report": package.metadata.get("thumbnail_quality_report"),
                },
                media=media,
                constraints=(
                    "inspect every attached image rather than only its prompt",
                    "check focal clarity, mobile readability, crop, clutter, period accuracy, and misleading imagery",
                    "truth and safety are hard eligibility gates",
                    "return one selected_candidate_id from the supplied candidates",
                ),
            )
        )
        intent = validated_intent(
            result,
            role="packaging_reviewer",
            required_keys=("rankings", "finalist_ids", "selection_reason", "overall_risk"),
        )
    except Exception as exc:
        return replace(
            package,
            metadata={
                **package.metadata,
                "packaging_visual_review_completed": False,
                "packaging_visual_review_error": str(exc),
            },
        )
    selected_id = intent.get("selected_candidate_id")
    selected_packaging = next(
        (
            item
            for item in package.packaging_candidates
            if item.candidate_id == selected_id
        ),
        None,
    )
    if selected_packaging is None:
        return replace(
            package,
            metadata={
                **package.metadata,
                "packaging_visual_review_completed": False,
                "packaging_visual_agent_review": intent,
            },
        )
    thumbnails = tuple(
        replace(
            thumbnail,
            selected=thumbnail.concept_id == selected_packaging.thumbnail.concept_id,
        )
        for thumbnail in package.thumbnail_candidates
    )
    report = dict(package.metadata.get("thumbnail_quality_report") or {})
    report.update(
        {
            "visual_reviewer": reviewer.name,
            "visual_selection_reason": intent.get("selection_reason"),
            "visual_overall_risk": intent.get("overall_risk"),
            "selected_candidate_id": next(
                (
                    item.candidate_id
                    for item in thumbnails
                    if item.selected
                ),
                None,
            ),
        }
    )
    updated = replace(
        package,
        thumbnail_candidates=thumbnails,
        metadata={
            **package.metadata,
            "thumbnail_quality_report": report,
            "packaging_visual_review_completed": True,
            "packaging_visual_agent_review": intent,
        },
    )
    return finalize_rendered_packaging(updated, report)

def finalize_rendered_packaging(
    package: PublishPackage, report: dict[str, Any]
) -> PublishPackage:
    """Project the automatically selected rendered finalist into legacy publish fields."""

    selected_thumbnail = next(
        (item for item in package.thumbnail_candidates if item.selected), None
    )
    if selected_thumbnail is None:
        return package
    selected = packaging_candidate_for_concept(package, selected_thumbnail.concept_id)
    if selected is None:
        return package
    score_by_id = {
        item.get("concept_id"): item
        for item in report.get("candidates", ())
        if isinstance(item, dict)
    }
    packaging = tuple(
        replace(
            item,
            rendered_path=next(
                (
                    thumb.path
                    for thumb in package.thumbnail_candidates
                    if thumb.concept_id == item.thumbnail.concept_id
                ),
                item.rendered_path,
            ),
            selected=item.candidate_id == selected.candidate_id,
            status=(
                "selected"
                if item.candidate_id == selected.candidate_id
                and float(report.get("selected_score") or 0.0) >= 0.72
                else "selected_with_risk"
                if item.candidate_id == selected.candidate_id
                else "finalist"
            ),
        )
        for item in package.packaging_candidates
    )
    selected = next(item for item in packaging if item.selected)
    metadata = {
        **package.metadata,
        "packaging_selected_candidate_id": selected.candidate_id,
        "packaging_selection_status": selected.status,
        "packaging_visual_review": report,
        "packaging_visual_score": score_by_id.get(selected.thumbnail.concept_id, {}).get(
            "score"
        ),
    }
    return replace(
        package,
        title=selected.title,
        alternate_titles=tuple(
            item.title for item in packaging if item.candidate_id != selected.candidate_id
        ),
        packaging_candidates=packaging,
        selected_thumbnail_path=selected_thumbnail.path,
        metadata=metadata,
    )

def packaging_candidate_for_concept(
    package: PublishPackage, concept_id: str | None
) -> PackagingCandidate | None:
    if concept_id:
        for item in package.packaging_candidates:
            if item.thumbnail.concept_id == concept_id:
                return item
    return None


def _candidate_pool(package: PublishPackage) -> tuple[PackagingCandidate, ...]:
    raw = package.metadata.get("publisher_packaging_candidates")
    candidates: list[PackagingCandidate] = []
    if isinstance(raw, (list, tuple)):
        for index, item in enumerate(raw, start=1):
            candidate = _candidate_from_mapping(item, index=index)
            if candidate is not None:
                candidates.append(candidate)
    if not candidates:
        candidates.extend(_project_existing_package(package))
    return _complete_candidate_pool(package, candidates)


def _candidate_from_mapping(value: Any, *, index: int) -> PackagingCandidate | None:
    if not isinstance(value, dict):
        return None
    title = _public_text(value.get("title"))
    visual = _public_text(value.get("visual_direction"))
    if not title or not visual:
        return None
    candidate_id = _identifier(value.get("candidate_id")) or f"package-{index:02d}"
    overlay = _overlay(value.get("overlay_text"))
    if _generic_overlay(overlay):
        overlay = ""
    return PackagingCandidate(
        candidate_id=candidate_id,
        title=title,
        thumbnail=ThumbnailConcept(
            concept_id=f"{candidate_id}-thumbnail",
            overlay_text=overlay,
            visual_direction=visual,
            source_hint=_optional_text(value.get("source_hint")),
            rationale=_optional_text(value.get("title_thumbnail_relationship")),
        ),
        viewer_promise=_public_text(value.get("viewer_promise")),
        click_trigger=_public_text(value.get("click_trigger")),
        claim_support=_public_text(value.get("claim_support")),
        title_thumbnail_relationship=_public_text(value.get("title_thumbnail_relationship")),
        angle=_optional_text(value.get("angle")),
    )


def _project_existing_package(package: PublishPackage) -> list[PackagingCandidate]:
    titles = [package.title, *package.alternate_titles]
    concepts = list(package.thumbnail_concepts)
    strategy = package.metadata.get("publisher_strategy")
    strategy = strategy if isinstance(strategy, dict) else {}
    result: list[PackagingCandidate] = []
    for index, title in enumerate(titles[:PACKAGING_IDEA_COUNT], start=1):
        concept = concepts[(index - 1) % len(concepts)] if concepts else ThumbnailConcept(
            concept_id=f"package-{index:02d}-thumbnail",
            overlay_text="",
            visual_direction=f"One concrete, evidence-backed subject from {title}.",
        )
        if _generic_overlay(concept.overlay_text):
            concept = replace(concept, overlay_text="")
        result.append(
            PackagingCandidate(
                candidate_id=f"package-{index:02d}",
                title=_public_text(title),
                thumbnail=replace(concept, concept_id=f"package-{index:02d}-thumbnail"),
                viewer_promise=_public_text(strategy.get("viewer_promise")),
                click_trigger=_public_text(strategy.get("click_trigger")),
                claim_support=_public_text(strategy.get("viewer_promise")),
                title_thumbnail_relationship=_public_text(
                    strategy.get("title_thumbnail_pairing")
                ),
                angle=ANGLE_SEQUENCE[(index - 1) % len(ANGLE_SEQUENCE)],
            )
        )
    return result


def _complete_candidate_pool(
    package: PublishPackage, values: list[PackagingCandidate]
) -> tuple[PackagingCandidate, ...]:
    result: list[PackagingCandidate] = []
    seen: set[str] = set()
    for item in values:
        title = _public_text(item.title)
        if not title:
            continue
        key = title.casefold()
        if key in seen:
            continue
        seen.add(key)
        result.append(replace(item, title=title))
        if len(result) >= PACKAGING_IDEA_COUNT:
            return tuple(result)
    subject = _subject_phrase(package.title)
    templates = (
        f"The Risk Behind {subject}",
        f"Before {subject} Was Safe",
        f"What {subject} Cost",
        f"Why Anyone Tried {subject}",
        f"The Evidence Hidden in {subject}",
        f"How {subject} Changed Everything",
        f"The Dangerous Logic of {subject}",
        f"Someone Had to Try {subject}",
        f"What Survived {subject}",
        f"The Human Price of {subject}",
        f"How People Learned {subject}",
        f"The Question {subject} Left Behind",
    )
    concepts = package.thumbnail_concepts or (
        ThumbnailConcept(
            concept_id="subject-thumbnail",
            overlay_text="",
            visual_direction=f"One evidence-backed human action involving {subject}.",
        ),
    )
    for title in templates:
        key = title.casefold()
        if key in seen:
            continue
        index = len(result) + 1
        base = concepts[(index - 1) % len(concepts)]
        overlay = _overlay(base.overlay_text)
        if _generic_overlay(overlay):
            overlay = ""
        result.append(
            PackagingCandidate(
                candidate_id=f"package-{index:02d}",
                title=title,
                thumbnail=replace(
                    base,
                    concept_id=f"package-{index:02d}-thumbnail",
                    overlay_text=overlay,
                ),
                viewer_promise=_public_text(
                    package.metadata.get("publisher_viewer_promise")
                ),
                click_trigger=_public_text(
                    package.metadata.get("publisher_click_trigger")
                ),
                claim_support=_public_text(
                    package.metadata.get("publisher_viewer_promise")
                ),
                title_thumbnail_relationship=(
                    "The title frames the question while the image supplies concrete visual evidence."
                ),
                angle=ANGLE_SEQUENCE[(index - 1) % len(ANGLE_SEQUENCE)],
            )
        )
        seen.add(key)
        if len(result) >= PACKAGING_IDEA_COUNT:
            break
    return tuple(result)


def _review_candidates(
    context: PipelineContext,
    package: PublishPackage,
    candidates: tuple[PackagingCandidate, ...],
    *,
    agents: AgentRegistry | None,
) -> dict[str, Any]:
    deterministic = {
        "rankings": tuple(_deterministic_score(item, candidates) for item in candidates),
        "finalist_ids": (),
        "selected_candidate_id": None,
        "selection_reason": "Deterministic evidence-bound packaging review.",
        "overall_risk": "medium",
        "reviewer": "deterministic",
    }
    reviewer = agents.get("packaging_reviewer") if agents is not None else None
    if reviewer is None:
        return deterministic
    try:
        result = reviewer.run(
            AgentInput(
                role="packaging_reviewer",
                task=(
                    "Independently rank these complete title-thumbnail packages. "
                    "Return three diverse finalists; do not use Publisher CTR claims."
                ),
                context={
                    "settings": context.settings,
                    "episode_id": package.episode_id,
                    "candidates": tuple(asdict(item) for item in candidates),
                    "evidence_rule": (
                        "Ineligible if the public claim is unsupported, deceptive, unsafe, "
                        "or invents a person."
                    ),
                },
                constraints=(
                    "score cold-impression clarity and curiosity at 35 percent",
                    "score title-thumbnail complement at 25 percent",
                    "score specificity and stakes at 20 percent",
                    "score novelty at 10 percent",
                    "score channel fit at 10 percent",
                    "truth and safety are hard eligibility gates",
                    "return at most three diverse finalist ids",
                ),
            )
        )
        intent = validated_intent(
            result,
            role="packaging_reviewer",
            required_keys=("rankings", "finalist_ids", "selection_reason", "overall_risk"),
        )
        return {**intent, "reviewer": reviewer.name}
    except Exception as exc:
        return {**deterministic, "review_error": str(exc)}


def _apply_review(
    candidates: tuple[PackagingCandidate, ...], review: dict[str, Any]
) -> tuple[PackagingCandidate, ...]:
    by_id = {
        item.get("candidate_id"): item
        for item in review.get("rankings", ())
        if isinstance(item, dict)
    }
    scored: list[PackagingCandidate] = []
    for item in candidates:
        external = by_id.get(item.candidate_id)
        if external is None:
            external = _deterministic_score(item, candidates)
        breakdown = {
            "clarity_curiosity": _score_value(external.get("clarity_curiosity")),
            "title_thumbnail_complement": _score_value(
                external.get("title_thumbnail_complement")
            ),
            "specificity_stakes": _score_value(external.get("specificity_stakes")),
            "novelty": _score_value(external.get("novelty")),
            "channel_fit": _score_value(external.get("channel_fit")),
        }
        eligible = bool(external.get("eligible", True))
        score = (
            breakdown["clarity_curiosity"] * 0.35
            + breakdown["title_thumbnail_complement"] * 0.25
            + breakdown["specificity_stakes"] * 0.20
            + breakdown["novelty"] * 0.10
            + breakdown["channel_fit"] * 0.10
        )
        findings = tuple(str(value) for value in external.get("findings", ()) if str(value))
        scored.append(
            replace(
                item,
                score=round(score if eligible else 0.0, 3),
                score_breakdown=breakdown,
                findings=findings,
                status="eligible" if eligible else "ineligible",
            )
        )
    return tuple(
        sorted(
            scored,
            key=lambda item: (
                item.status == "eligible",
                item.score or 0.0,
                item.score_breakdown.get("clarity_curiosity", 0.0),
            ),
            reverse=True,
        )
    )


def _deterministic_score(
    item: PackagingCandidate, all_candidates: tuple[PackagingCandidate, ...]
) -> dict[str, Any]:
    overlay = _overlay(item.thumbnail.overlay_text)
    title_words = _meaningful_words(item.title)
    overlay_words = _meaningful_words(overlay)
    findings: list[str] = []
    eligible = True
    if any(marker in item.title for marker in MOJIBAKE_MARKERS):
        eligible = False
        findings.append("malformed title encoding")
    if _generic_overlay(overlay):
        findings.append("generic thumbnail overlay")
    if len(overlay.split()) > 4:
        findings.append("overlay exceeds four words")
    if not item.claim_support:
        findings.append("claim support is not explicit")
    repeat_ratio = (
        len(title_words & overlay_words) / max(1, len(overlay_words)) if overlay_words else 0.0
    )
    complement = 0.9 if not overlay else max(0.2, 1.0 - repeat_ratio)
    clarity = min(1.0, 0.45 + min(len(title_words), 8) * 0.06)
    if "?" in item.title:
        clarity += 0.06
    specificity = min(1.0, 0.45 + (0.18 if item.click_trigger else 0.0) + (0.18 if item.claim_support else 0.0))
    novelty = _novelty(item, all_candidates)
    channel_fit = 0.8 if item.viewer_promise and item.thumbnail.visual_direction else 0.55
    if _generic_overlay(overlay):
        clarity -= 0.25
        complement -= 0.2
    return {
        "candidate_id": item.candidate_id,
        "eligible": eligible,
        "clarity_curiosity": _score_value(clarity),
        "title_thumbnail_complement": _score_value(complement),
        "specificity_stakes": _score_value(specificity),
        "novelty": novelty,
        "channel_fit": channel_fit,
        "findings": findings,
    }


def _diverse_finalists(
    ranked: tuple[PackagingCandidate, ...], *, count: int
) -> tuple[PackagingCandidate, ...]:
    selected: list[PackagingCandidate] = []
    for item in ranked:
        if item.status != "eligible":
            continue
        if any(_title_similarity(item.title, other.title) > 0.72 for other in selected):
            continue
        if item.thumbnail.overlay_text and any(
            _overlay(item.thumbnail.overlay_text) == _overlay(other.thumbnail.overlay_text)
            for other in selected
        ):
            continue
        selected.append(item)
        if len(selected) >= count:
            return tuple(selected)
    for item in ranked:
        if item.status == "eligible" and item not in selected:
            selected.append(item)
        if len(selected) >= count:
            break
    return tuple(selected)


def _selected_id(
    settings: dict[str, Any],
    finalists: tuple[PackagingCandidate, ...],
    review: dict[str, Any],
) -> str:
    raw_publish = settings.get("publish")
    publish = raw_publish if isinstance(raw_publish, dict) else {}
    raw_thumbnail = publish.get("thumbnail")
    thumbnail = raw_thumbnail if isinstance(raw_thumbnail, dict) else {}
    selected = thumbnail.get("selected_candidate", "auto")
    if isinstance(selected, int) and 1 <= selected <= len(finalists):
        return finalists[selected - 1].candidate_id
    reviewer_selected = review.get("selected_candidate_id")
    if isinstance(reviewer_selected, str) and any(
        item.candidate_id == reviewer_selected for item in finalists
    ):
        return reviewer_selected
    return finalists[0].candidate_id


def _configured_finalist_count(settings: dict[str, Any]) -> int:
    raw_publish = settings.get("publish")
    publish = raw_publish if isinstance(raw_publish, dict) else {}
    raw_thumbnail = publish.get("thumbnail")
    thumbnail = raw_thumbnail if isinstance(raw_thumbnail, dict) else {}
    try:
        count = int(thumbnail.get("candidate_count", PACKAGING_FINALIST_COUNT))
    except (TypeError, ValueError):
        count = PACKAGING_FINALIST_COUNT
    return max(1, min(5, count))


def _packaging_mode(settings: dict[str, Any]) -> str:
    raw_publish = settings.get("publish")
    publish = raw_publish if isinstance(raw_publish, dict) else {}
    raw_packaging = publish.get("packaging")
    packaging = raw_packaging if isinstance(raw_packaging, dict) else {}
    return str(packaging.get("mode") or "automatic")


def _generic_overlay(value: str) -> bool:
    return value.upper().rstrip("?!., ") in GENERIC_OVERLAYS


def _overlay(value: Any) -> str:
    text = _public_text(value).upper().strip(" .:-")
    return " ".join(text.split()[:4])


def _public_text(value: Any) -> str:
    text = " ".join(str(value or "").replace("\ufeff", "").split())
    for marker in MOJIBAKE_MARKERS:
        text = text.replace(marker, "")
    return text.strip()


def _optional_text(value: Any) -> str | None:
    text = _public_text(value)
    return text or None


def _identifier(value: Any) -> str:
    return "-".join(re.findall(r"[a-z0-9]+", str(value or "").casefold()))


def _subject_phrase(title: str) -> str:
    words = [word for word in _public_text(title).split() if word.casefold() not in {"the", "a", "an"}]
    return " ".join(words[:5]) or "This Story"


def _meaningful_words(value: str) -> set[str]:
    return {
        word
        for word in re.findall(r"[a-z0-9]+", value.casefold())
        if len(word) > 3 and word not in {"this", "that", "what", "when", "where", "with"}
    }


def _title_similarity(left: str, right: str) -> float:
    a = _meaningful_words(left)
    b = _meaningful_words(right)
    return len(a & b) / max(1, len(a | b))


def _novelty(
    item: PackagingCandidate, candidates: tuple[PackagingCandidate, ...]
) -> float:
    others = [candidate for candidate in candidates if candidate.candidate_id != item.candidate_id]
    similarity = max((_title_similarity(item.title, candidate.title) for candidate in others), default=0.0)
    return round(max(0.0, 1.0 - similarity), 3)


def _score_value(value: Any) -> float:
    try:
        return round(max(0.0, min(1.0, float(value))), 3)
    except (TypeError, ValueError):
        return 0.0

