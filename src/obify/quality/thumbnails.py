from __future__ import annotations

import shutil
import math
import subprocess
import struct
import zlib
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Protocol

from obify.domain import AssetRef, AssetRequest, PublishPackage, ThumbnailCandidate, ThumbnailConcept, UploadChecklistItem
from obify.pipeline.contracts.context import PipelineContext
from obify.quality.packaging import finalize_rendered_packaging, packaging_candidate_for_concept


DEFAULT_THUMBNAIL_WIDTH = 1280
DEFAULT_THUMBNAIL_HEIGHT = 720
DEFAULT_THUMBNAIL_CALLOUT_DEVICE = "auto"
THUMBNAIL_CALLOUT_DEVICES = {
    "auto", "none", "arrow", "circle", "underline", "highlight", "divider", "custom"
}
THUMBNAIL_VIEWER_TENSION_WORDS = {
    "broke",
    "cost",
    "gone",
    "hidden",
    "less",
    "lost",
    "money",
    "paycheck",
    "pressure",
    "rent",
    "salary",
    "smaller",
    "tax",
    "tight",
    "trap",
    "why",
    "where",
    "wrong",
}
THUMBNAIL_GENERIC_OVERLAYS = {
    "WATCH THIS", "THE TRUTH", "WHAT HAPPENED", "WHAT CHANGED",
    "WHY NOW", "STILL STUCK", "SHOCKING", "HIDDEN TRUTH",
}
THUMBNAIL_INCOMPLETE_END_WORDS = {"A", "AN", "AND", "ARE", "FOR", "FROM", "OF", "THE", "TO", "YOUR"}


class ThumbnailImageProvider(Protocol):
    """Provider boundary for generated thumbnail images."""

    name: str

    def output_suffix(self, request: AssetRequest) -> str:
        """Return the image suffix this provider will write."""

    def generate(self, request: AssetRequest, output_path: Path) -> AssetRef:
        """Generate an image thumbnail candidate."""


@dataclass(frozen=True)
class ThumbnailSettings:
    candidate_count: int = 3
    selected_candidate: int | str = "auto"
    width: int = DEFAULT_THUMBNAIL_WIDTH
    height: int = DEFAULT_THUMBNAIL_HEIGHT
    quality: str | None = None

    @property
    def aspect_ratio(self) -> str:
        return "16:9"


@dataclass(frozen=True)
class ThumbnailSourceContext:
    reference_images: tuple[str, ...] = ()
    source_asset_id: str | None = None
    source_prompt: str | None = None
    negative_prompt: str | None = None


def resolve_thumbnail_settings(settings: dict[str, Any]) -> ThumbnailSettings:
    raw_publish = settings.get("publish")
    publish = raw_publish if isinstance(raw_publish, dict) else {}
    raw_thumbnail = publish.get("thumbnail")
    thumbnail = raw_thumbnail if isinstance(raw_thumbnail, dict) else {}
    candidate_count = _bounded_int(thumbnail.get("candidate_count"), default=3, minimum=1, maximum=5)
    selected_raw = thumbnail.get("selected_candidate", "auto")
    selected_candidate: int | str
    if isinstance(selected_raw, str) and selected_raw.strip().lower() == "auto":
        selected_candidate = "auto"
    else:
        selected_candidate = _bounded_int(
            selected_raw, default=1, minimum=1, maximum=candidate_count
        )
    width = _positive_int(thumbnail.get("width"), default=DEFAULT_THUMBNAIL_WIDTH)
    height = _positive_int(thumbnail.get("height"), default=DEFAULT_THUMBNAIL_HEIGHT)
    if width * 9 != height * 16:
        width = DEFAULT_THUMBNAIL_WIDTH
        height = DEFAULT_THUMBNAIL_HEIGHT
    quality = _thumbnail_quality(thumbnail.get("quality"))
    return ThumbnailSettings(
        candidate_count=candidate_count,
        selected_candidate=selected_candidate,
        width=width,
        height=height,
        quality=quality,
    )


def generate_thumbnail_candidates(
    context: PipelineContext,
    package: PublishPackage,
    *,
    provider: ThumbnailImageProvider | None = None,
) -> PublishPackage:
    """Generate thumbnail candidates and selected thumbnail output."""

    settings = resolve_thumbnail_settings(context.settings)
    concepts = package.thumbnail_concepts or ()
    candidates: list[ThumbnailCandidate] = []
    prompt_records: list[dict[str, Any]] = []
    for index in range(1, settings.candidate_count + 1):
        concept = concepts[(index - 1) % len(concepts)] if concepts else _fallback_concept(package, index)
        candidate_id = f"thumbnail-{index:02d}"
        if provider is not None:
            request = _thumbnail_asset_request(package, concept, candidate_id=candidate_id, settings=settings)
            suffix = provider.output_suffix(request) or ".png"
            output_path = context.cache.asset_artifact("image", f"{candidate_id}{suffix}")
            asset = provider.generate(request, output_path)
            if not output_path.exists():
                raise RuntimeError(f"{candidate_id}: thumbnail provider {provider.name!r} did not write {output_path}")
            composited_path = context.cache.asset_artifact("image", f"{candidate_id}-final.png")
            _composite_thumbnail(
                output_path, composited_path, package=package, concept=concept, settings=settings
            )
            output_path = composited_path
            prompt_records.append(
                {
                    "candidate_id": candidate_id,
                    "concept_id": concept.concept_id,
                    "provider": provider.name,
                    "prompt": request.prompt,
                    "asset_id": asset.asset_id,
                }
            )
        else:
            output_path = context.cache.asset_artifact("image", f"{candidate_id}.png")
            _write_thumbnail_png(
                output_path,
                concept=concept,
                title=package.title,
                index=index,
                width=settings.width,
                height=settings.height,
            )
            prompt_records.append(
                {
                    "candidate_id": candidate_id,
                    "concept_id": concept.concept_id,
                    "provider": "deterministic_thumbnail",
                    "prompt": _thumbnail_prompt(package, concept, settings=settings),
                }
            )
        candidates.append(
            ThumbnailCandidate(
                candidate_id=candidate_id,
                path=context.project.relative_path(output_path),
                width=settings.width,
                height=settings.height,
                selected=index == settings.selected_candidate,
                concept_id=concept.concept_id,
            )
        )

    scoring_package = replace(
        package,
        metadata={**package.metadata, "thumbnail_placeholder": provider is None},
    )
    quality_report = build_thumbnail_quality_report(scoring_package, tuple(candidates), settings=settings)
    selected_index = _automatic_selection_index(settings, quality_report, candidates)
    candidates = [
        replace(candidate, selected=index == selected_index)
        for index, candidate in enumerate(candidates, start=1)
    ]
    scored_settings = replace(settings, selected_candidate=selected_index)
    quality_report = build_thumbnail_quality_report(scoring_package, tuple(candidates), settings=scored_settings)
    selected = candidates[selected_index - 1]
    selected_path = context.project.dist_dir / "upload" / "thumbnail.png"
    selected_path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(context.project.resolve(selected.path), selected_path)
    metadata = {
        **package.metadata,
        "thumbnail_settings": {
            "candidate_count": settings.candidate_count,
            "selected_candidate": selected_index,
            "width": settings.width,
            "height": settings.height,
            "aspect_ratio": settings.aspect_ratio,
        },
        "thumbnail_generation_provider": provider.name if provider is not None else "deterministic_thumbnail",
        "thumbnail_prompts": tuple(prompt_records),
        "thumbnail_placeholder": provider is None,
        "thumbnail_quality_report": quality_report,
        "thumbnail_recommended_candidate": quality_report.get("recommended_candidate_id"),
        "thumbnail_selection_status": quality_report.get("selection_status"),
    }
    checklist = tuple(item for item in package.upload_checklist if item.item not in {"Thumbnail candidates generated", "Rendered thumbnail selected"})
    updated = replace(
        package,
        thumbnail_candidates=tuple(candidates),
        upload_checklist=(
            *checklist,
            UploadChecklistItem("Thumbnail candidates generated", True, context.project.relative_path(selected_path)),
            UploadChecklistItem("Rendered thumbnail selected", True, context.project.relative_path(selected_path)),
        ),
        selected_thumbnail_path=context.project.relative_path(selected_path),
        metadata=metadata,
    )
    return finalize_rendered_packaging(updated, quality_report)


def thumbnail_asset_requests(
    package: PublishPackage,
    *,
    settings: dict[str, Any],
    project_root: Path | None = None,
    source_assets: tuple[AssetRef, ...] = (),
) -> tuple[AssetRequest, ...]:
    """Create normal image asset requests for upload thumbnail candidates."""

    thumbnail_settings = resolve_thumbnail_settings(settings)
    concepts = package.thumbnail_concepts or ()
    requests: list[AssetRequest] = []
    for index in range(1, thumbnail_settings.candidate_count + 1):
        concept = concepts[(index - 1) % len(concepts)] if concepts else _fallback_concept(package, index)
        candidate_id = f"thumbnail-{index:02d}"
        source_context = _thumbnail_source_context(concept, source_assets=source_assets, project_root=project_root)
        requests.append(
            _thumbnail_asset_request(
                package,
                concept,
                candidate_id=candidate_id,
                settings=thumbnail_settings,
                source_context=source_context,
            )
        )
    return tuple(requests)


def publish_package_with_thumbnail_assets(
    context: PipelineContext,
    package: PublishPackage,
    assets: tuple[AssetRef, ...],
) -> PublishPackage:
    """Attach resolved thumbnail asset paths to a publish package."""

    settings = resolve_thumbnail_settings(context.settings)
    thumbnail_assets = tuple(
        asset
        for asset in assets
        if asset.kind == "image" and asset.metadata.get("stage") == "thumbnail" and asset.metadata.get("publish_thumbnail")
    )
    if not thumbnail_assets:
        return package
    by_id = {asset.asset_id: asset for asset in thumbnail_assets}
    candidates: list[ThumbnailCandidate] = []
    for index in range(1, settings.candidate_count + 1):
        candidate_id = f"thumbnail-{index:02d}"
        asset = by_id.get(candidate_id)
        if asset is None:
            continue
        concept_id = asset.metadata.get("concept_id") if isinstance(asset.metadata.get("concept_id"), str) else None
        concept = _concept_for_id(package, concept_id, index=index)
        source_path = context.project.resolve(asset.path)
        output_path = context.cache.asset_artifact("image", f"{candidate_id}-final.png")
        if source_path.exists():
            _composite_thumbnail(
                source_path, output_path, package=package, concept=concept, settings=settings
            )
        else:
            output_path = source_path
        candidates.append(
            ThumbnailCandidate(
                candidate_id=candidate_id,
                path=context.project.relative_path(output_path),
                width=asset.width or settings.width,
                height=asset.height or settings.height,
                selected=index == settings.selected_candidate,
                concept_id=concept_id,
            )
        )
    if not candidates:
        return package
    placeholder = any(bool(asset.metadata.get("placeholder")) for asset in thumbnail_assets)
    scoring_package = replace(
        package, metadata={**package.metadata, "thumbnail_placeholder": placeholder}
    )
    quality_report = build_thumbnail_quality_report(scoring_package, tuple(candidates), settings=settings)
    selected_index = _automatic_selection_index(settings, quality_report, candidates)
    candidates = [
        replace(candidate, selected=index == selected_index)
        for index, candidate in enumerate(candidates, start=1)
    ]
    scored_settings = replace(settings, selected_candidate=selected_index)
    quality_report = build_thumbnail_quality_report(scoring_package, tuple(candidates), settings=scored_settings)
    selected = candidates[selected_index - 1]
    checklist = tuple(item for item in package.upload_checklist if item.item not in {"Thumbnail candidates generated", "Rendered thumbnail selected"})
    updated = replace(
        package,
        thumbnail_candidates=tuple(candidates),
        selected_thumbnail_path=selected.path,
        upload_checklist=(
            *checklist,
            UploadChecklistItem("Thumbnail candidates generated", True, selected.path),
            UploadChecklistItem("Rendered thumbnail selected", True, selected.path),
        ),
        metadata={
            **package.metadata,
            "thumbnail_settings": {
                "candidate_count": settings.candidate_count,
                "selected_candidate": selected_index,
                "width": settings.width,
                "height": settings.height,
                "aspect_ratio": settings.aspect_ratio,
            },
            "thumbnail_generation_provider": _thumbnail_provider_name(thumbnail_assets),
            "thumbnail_asset_request_ids": tuple(candidate.candidate_id for candidate in candidates),
            "thumbnail_quality_report": quality_report,
            "thumbnail_recommended_candidate": quality_report.get("recommended_candidate_id"),
            "thumbnail_placeholder": placeholder,
            "thumbnail_selection_status": quality_report.get("selection_status"),
        },
    )
    return finalize_rendered_packaging(updated, quality_report)


def _automatic_selection_index(
    settings: ThumbnailSettings,
    report: dict[str, Any],
    candidates: list[ThumbnailCandidate],
) -> int:
    if isinstance(settings.selected_candidate, int):
        return max(1, min(len(candidates), settings.selected_candidate))
    recommended_id = report.get("recommended_candidate_id")
    for index, candidate in enumerate(candidates, start=1):
        if candidate.candidate_id == recommended_id:
            return index
    return 1


def build_thumbnail_quality_report(
    package: PublishPackage,
    candidates: tuple[ThumbnailCandidate, ...],
    *,
    settings: ThumbnailSettings | None = None,
) -> dict[str, Any]:
    """Score thumbnail candidates for mobile CTR risk before upload."""

    if settings is None:
        selected_index = next((index for index, candidate in enumerate(candidates, start=1) if candidate.selected), 1)
        settings = ThumbnailSettings(candidate_count=max(1, len(candidates)), selected_candidate=selected_index)
    concepts = _concepts_by_candidate(package, candidates)
    scored = tuple(
        _thumbnail_candidate_score(package, candidate, concepts.get(candidate.candidate_id), settings=settings)
        for candidate in candidates
    )
    recommended = _recommended_thumbnail_score(scored)
    selected = next((item for item in scored if item.get("selected")), scored[0] if scored else None)
    selected_id = selected.get("candidate_id") if selected else None
    recommended_id = recommended.get("candidate_id") if recommended else None
    selection_status = "recommended_selected" if selected_id == recommended_id else "review_recommended_candidate"
    if not scored:
        selection_status = "no_candidates"
    return {
        "kind": "obify.v2.thumbnail_quality_report",
        "candidate_count": len(scored),
        "recommended_candidate_id": recommended_id,
        "selected_candidate_id": selected_id,
        "selection_status": selection_status,
        "selected_score": selected.get("score") if selected else None,
        "recommended_score": recommended.get("score") if recommended else None,
        "findings": tuple(finding for item in scored for finding in item.get("findings", ())),
        "candidates": scored,
    }


def _concepts_by_candidate(package: PublishPackage, candidates: tuple[ThumbnailCandidate, ...]) -> dict[str, ThumbnailConcept]:
    concepts = package.thumbnail_concepts or ()
    by_concept_id = {concept.concept_id: concept for concept in concepts if concept.concept_id}
    result: dict[str, ThumbnailConcept] = {}
    for index, candidate in enumerate(candidates, start=1):
        concept = by_concept_id.get(candidate.concept_id or "")
        if concept is None and concepts:
            concept = concepts[(index - 1) % len(concepts)]
        if concept is None:
            concept = _fallback_concept(package, index)
        result[candidate.candidate_id] = concept
    return result


def _thumbnail_candidate_score(
    package: PublishPackage,
    candidate: ThumbnailCandidate,
    concept: ThumbnailConcept | None,
    *,
    settings: ThumbnailSettings,
) -> dict[str, Any]:
    concept = concept or _fallback_concept(package, 1)
    overlay = _normalized_overlay(concept.overlay_text)
    title = _normalized_overlay(package.title)
    words = overlay.split()
    findings: list[dict[str, str]] = []
    score = 1.0

    if overlay and (len(words) > 4 or len(overlay) > 30):
        score -= 0.2
        findings.append(_thumbnail_finding(candidate, "overlay_mobile_readability", "Overlay should be zero to four short words and about 30 characters or less."))
    if words and words[-1] in THUMBNAIL_INCOMPLETE_END_WORDS:
        score -= 0.25
        findings.append(_thumbnail_finding(candidate, "overlay_truncated", "Overlay ends like an incomplete phrase."))
    if overlay in THUMBNAIL_GENERIC_OVERLAYS or overlay.rstrip("?") in THUMBNAIL_GENERIC_OVERLAYS:
        score -= 0.2
        findings.append(_thumbnail_finding(candidate, "overlay_generic", "Overlay is generic and may not stop a cold impression."))
    if title.startswith(overlay) and overlay != title:
        score -= 0.2
        findings.append(_thumbnail_finding(candidate, "overlay_repeats_title_prefix", "Overlay repeats a title prefix instead of adding new pressure."))
    if not _overlay_pairs_with_title(overlay, title):
        score -= 0.15
        findings.append(_thumbnail_finding(candidate, "weak_title_pairing", "Overlay should sharpen the title with a clear tension, number, or question."))

    visual = _clean_text(concept.visual_direction)
    if not visual:
        score -= 0.25
        findings.append(_thumbnail_finding(candidate, "visual_direction_missing", "Thumbnail needs one clear visual subject."))
    elif _visual_direction_is_generic(visual):
        score -= 0.12
        findings.append(_thumbnail_finding(candidate, "visual_direction_generic", "Visual direction is too generic for a strong click promise."))
    if not _clean_text(concept.source_hint):
        score -= 0.05
        findings.append(_thumbnail_finding(candidate, "source_hint_missing", "Thumbnail concept does not identify a source frame or generated visual basis."))
    if candidate.width * 9 != candidate.height * 16:
        score -= 0.2
        findings.append(_thumbnail_finding(candidate, "wrong_aspect_ratio", "Thumbnail candidate is not 16:9."))
    if candidate.width < settings.width or candidate.height < settings.height:
        score -= 0.1
    if package.metadata.get("thumbnail_placeholder"):
        score = min(score, 0.59)
        findings.append(
            _thumbnail_finding(
                candidate, "placeholder_artwork", "Placeholder artwork requires manual replacement."
            )
        )
        findings.append(_thumbnail_finding(candidate, "low_resolution", "Thumbnail candidate is smaller than configured output size."))

    paired = packaging_candidate_for_concept(package, candidate.concept_id)
    packaging_score = paired.score if paired is not None and paired.score is not None else None
    if packaging_score is not None:
        score = score * 0.55 + packaging_score * 0.45
    rounded = _round_score(score)
    return {
        "candidate_id": candidate.candidate_id,
        "concept_id": candidate.concept_id,
        "selected": candidate.selected,
        "score": rounded,
        "ctr_risk": _thumbnail_ctr_risk(rounded),
        "overlay_text": concept.overlay_text,
        "packaging_score": packaging_score,
        "mobile_readability": "pass" if not overlay or (len(words) <= 4 and len(overlay) <= 30) else "warning",
        "title_pairing": "pass" if _overlay_pairs_with_title(overlay, title) else "warning",
        "visual_clarity": "pass" if visual and not _visual_direction_is_generic(visual) else "warning",
        "dimensions": {"width": candidate.width, "height": candidate.height, "aspect_ratio": "16:9" if candidate.width * 9 == candidate.height * 16 else "other"},
        "findings": tuple(findings),
    }


def _recommended_thumbnail_score(scored: tuple[dict[str, Any], ...]) -> dict[str, Any] | None:
    if not scored:
        return None
    return max(scored, key=lambda item: (float(item.get("score") or 0.0), bool(item.get("selected"))))


def _thumbnail_finding(candidate: ThumbnailCandidate, code: str, message: str) -> dict[str, str]:
    return {"candidate_id": candidate.candidate_id, "code": code, "message": message}


def _thumbnail_ctr_risk(score: float) -> str:
    if score >= 0.8:
        return "low"
    if score >= 0.6:
        return "medium"
    return "high"


def _normalized_overlay(value: str | None) -> str:
    cleaned = _clean_text(value).upper().strip(" .:-")
    return "".join(char for char in cleaned if char.isalnum() or char in " ?'$%+-").strip()


def _overlay_pairs_with_title(overlay: str, title: str) -> bool:
    if not overlay:
        return True
    lowered = overlay.casefold()
    if ("?" in overlay and overlay.rstrip("?") not in THUMBNAIL_GENERIC_OVERLAYS) or any(
        word in lowered.split() for word in THUMBNAIL_VIEWER_TENSION_WORDS
    ):
        return True
    if "$" in overlay or any(char.isdigit() for char in overlay):
        return True
    title_words = {word for word in title.casefold().split() if len(word) > 3}
    overlay_words = {word for word in lowered.split() if len(word) > 3}
    return bool(title_words & overlay_words) and not title.startswith(overlay)


def _visual_direction_is_generic(value: str) -> bool:
    lowered = _clean_text(value).casefold()
    generic_phrases = ("generic", "stock", "image", "thumbnail", "visual", "picture")
    return len(lowered.split()) <= 3 or any(phrase in lowered for phrase in generic_phrases)


def _round_score(value: float) -> float:
    return round(max(0.0, min(1.0, float(value))), 3)

def _clean_text(value: Any) -> str:
    return " ".join(str(value or "").split())

def _thumbnail_asset_request(
    package: PublishPackage,
    concept: ThumbnailConcept,
    *,
    candidate_id: str,
    settings: ThumbnailSettings,
    source_context: ThumbnailSourceContext | None = None,
) -> AssetRequest:
    source_context = source_context or ThumbnailSourceContext()
    paired_candidate = packaging_candidate_for_concept(package, concept.concept_id)
    paired_title = paired_candidate.title if paired_candidate is not None else package.title
    return AssetRequest(
        request_id=candidate_id,
        kind="image",
        prompt=_thumbnail_prompt(package, concept, settings=settings, source_context=source_context),
        style_tags=("youtube_thumbnail", "publish_thumbnail", "episode_visual_style", settings.aspect_ratio),
        metadata={
            "stage": "thumbnail",
            "publish_thumbnail": True,
            "source_resolution_status": (
                "resolved"
                if source_context.source_asset_id or source_context.reference_images
                else "missing_explicit_evidence"
            ),
            "title": paired_title,
            "concept_id": concept.concept_id,
            "overlay_text": concept.overlay_text,
            "source_hint": concept.source_hint,
            "source_asset_id": source_context.source_asset_id,
            "reference_images": source_context.reference_images,
            "thumbnail_style_lock": "match_episode_visual_director_style",
            "visual_director_prompt": source_context.source_prompt,
            "visual_director_negative_prompt": source_context.negative_prompt,
            "generation_arguments": _thumbnail_generation_arguments(settings),
            "width": settings.width,
            "height": settings.height,
            "aspect_ratio": settings.aspect_ratio,
        },
    )


def _thumbnail_provider_name(assets: tuple[AssetRef, ...]) -> str:
    providers = tuple(
        str(asset.metadata.get("provider"))
        for asset in assets
        if isinstance(asset.metadata.get("provider"), str) and asset.metadata.get("provider")
    )
    return providers[0] if providers else "asset_provider"


def _thumbnail_prompt(
    package: PublishPackage,
    concept: ThumbnailConcept,
    *,
    settings: ThumbnailSettings,
    source_context: ThumbnailSourceContext | None = None,
) -> str:
    source_context = source_context or ThumbnailSourceContext()
    art = concept.art_direction
    layout = art.visual_strategy if art is not None else "unanswered_evidence"
    paired_candidate = packaging_candidate_for_concept(package, concept.concept_id)
    paired_title = paired_candidate.title if paired_candidate is not None else package.title
    thumbnail_style = _thumbnail_style(package)
    lines = [
        "Create a high-retention YouTube thumbnail image as artwork in the exact established episode visual style and channel visual world.",
        f"Canvas: {settings.width}x{settings.height}, {settings.aspect_ratio} aspect ratio.",
        f"Video title for context only: {paired_title}.",
        f"Visual direction: {concept.visual_direction}.",
        f"What the title communicates: {paired_candidate.title_message if paired_candidate else paired_title}.",
        f"What the thumbnail adds: {paired_candidate.thumbnail_message if paired_candidate else concept.visual_direction}.",
        f"Unresolved click question: {paired_candidate.click_question if paired_candidate else ''}.",
        f"Click trigger: {paired_candidate.click_trigger if paired_candidate else ''}.",
        f"Viewer promise: {paired_candidate.viewer_promise if paired_candidate else ''}.",
        f"Personal stakes: {paired_candidate.personal_stakes if paired_candidate else ''}.",
        f"Claim support: {paired_candidate.claim_support if paired_candidate else ''}.",
        f"Controlled layout family: {layout}.",
        (
            "Generate image artwork only. Do not render words, letters, numbers, captions, logos, "
            "watermarks, UI, signs, or random typography; Obify adds exact overlay text afterward. "
            "Do not include extra readable text anywhere in the artwork."
        ),
        (
            "Composition must follow the controlled layout family: reaction plus evidence, split-screen "
            "contradiction, hidden-mechanism diagram, before-and-after transformation, surprising object "
            "close-up, or unanswered evidence. Use only the people and proof objects that layout needs. "
            "The idea must read instantly at mobile size."
        ),
        (
            "Reserve a clean high-contrast text-safe area opposite the subject when the concept uses "
            "overlay copy. Keep faces, hands, evidence objects, and important edges away from crops."
        ),
        (
            "Match the episode's subject, period, material culture, palette, and rendering style. "
            "Do not import visual language, props, characters, or colors from an unrelated niche."
        ),
        (
            "Use strong silhouette, controlled detail, emotional clarity, and truthful evidence. "
            "Avoid stock-photo staging, clutter, misleading objects, gore, and sensational fabrication."
        ),
        _thumbnail_callout_instruction(package),
    ]
    if thumbnail_style:
        lines.append(f"Channel thumbnail style: {thumbnail_style}.")
    if source_context.reference_images:
        lines.append(
            "Use supplied reference images as binding style, character, palette, and setting references; "
            "recompose them for thumbnail clarity."
        )
    if source_context.source_prompt:
        lines.append(f"Episode source visual prompt to match: {_short_prompt(source_context.source_prompt)}")
    if source_context.negative_prompt:
        lines.append(f"Also avoid: {_short_prompt(source_context.negative_prompt)}")
    if art is not None:
        lines.extend((
            f"Primary subject: {art.primary_subject}. Emotional read: {art.emotional_read}.",
            f"Supporting proof object: {art.supporting_proof or 'none'}.",
            f"Composition instruction: {art.composition}.",
            f"Text-safe zone: {art.text_safe_zone}. Graphic device: {art.graphic_device}.",
            f"Truthful evidence anchor: {art.evidence_anchor}.",
        ))
    if concept.source_hint:
        lines.append(f"Source/reference hint: {concept.source_hint}.")
    if concept.rationale:
        lines.append(f"Click-idea rationale: {concept.rationale}.")
    return "\n".join(lines)


def _thumbnail_source_context(
    concept: ThumbnailConcept,
    *,
    source_assets: tuple[AssetRef, ...],
    project_root: Path | None,
) -> ThumbnailSourceContext:
    source_asset = _source_asset_for_concept(concept, source_assets=source_assets)
    reference_path = _reference_path_for_concept(concept, source_asset=source_asset, project_root=project_root)
    metadata = source_asset.metadata if source_asset is not None else {}
    return ThumbnailSourceContext(
        reference_images=(reference_path,) if reference_path else (),
        source_asset_id=source_asset.asset_id if source_asset is not None else None,
        source_prompt=_optional_metadata_text(metadata.get("visual_director_prompt")),
        negative_prompt=_optional_metadata_text(metadata.get("visual_director_negative_prompt")),
    )


def _source_asset_for_concept(concept: ThumbnailConcept, *, source_assets: tuple[AssetRef, ...]) -> AssetRef | None:
    hint = _clean_path_hint(concept.source_hint)
    art = concept.art_direction
    explicit_ids = tuple(
        value.strip()
        for value in (
            concept.source_hint,
            art.evidence_anchor if art is not None else None,
            art.supporting_proof if art is not None else None,
        )
        if value and value.strip()
    )
    for asset in source_assets:
        if asset.asset_id in explicit_ids:
            return asset
    if hint:
        for asset in source_assets:
            if asset.path.replace("\\", "/").endswith(hint):
                return asset
    return None


def _reference_path_for_concept(
    concept: ThumbnailConcept,
    *,
    source_asset: AssetRef | None,
    project_root: Path | None,
) -> str | None:
    candidates = []
    hint = _clean_path_hint(concept.source_hint)
    if hint:
        candidates.append(hint)
    if source_asset is not None:
        candidates.append(source_asset.path)
    for value in candidates:
        path = Path(value)
        if not path.is_absolute() and project_root is not None:
            path = project_root / path
        if path.exists() and path.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}:
            return path.as_posix()
    return None


def _clean_path_hint(value: str | None) -> str | None:
    if not value:
        return None
    text = value.strip().replace("\\", "/").strip(" .")
    if not text.lower().endswith((".png", ".jpg", ".jpeg", ".webp")):
        return None
    return text


def _thumbnail_style(package: PublishPackage) -> str:
    template = package.metadata.get("publish_template")
    if not isinstance(template, dict):
        return ""
    style = template.get("thumbnail_style")
    if not isinstance(style, dict):
        return ""
    parts: list[str] = []
    mood = style.get("mood")
    overlay_words = style.get("overlay_words")
    callout_device = _thumbnail_callout_device(style)
    avoid = style.get("avoid")
    if isinstance(mood, str) and mood.strip():
        parts.append(f"mood {mood.strip()}")
    if isinstance(overlay_words, str) and overlay_words.strip():
        parts.append(f"overlay reserve {overlay_words.strip()} words")
    if callout_device != DEFAULT_THUMBNAIL_CALLOUT_DEVICE:
        parts.append(f"callout device {callout_device}")
    if isinstance(avoid, (list, tuple)):
        avoid_text = ", ".join(str(item).strip() for item in avoid if str(item).strip())
        if avoid_text:
            parts.append(f"avoid {avoid_text}")
    return "; ".join(parts)

def _thumbnail_callout_instruction(package: PublishPackage) -> str:
    template = package.metadata.get("publish_template")
    style = template.get("thumbnail_style") if isinstance(template, dict) else None
    style = style if isinstance(style, dict) else {}
    device = _thumbnail_callout_device(style)
    if device == "custom":
        instruction = _thumbnail_callout_instruction_text(style)
        if instruction:
            return (
                f"Callout device: {instruction}. Reserve composition for this later callout. "
                "Do not draw it in the artwork; Obify adds the exact graphic afterward."
            )
    if device == "none":
        return (
            "Callout device: do not add arrows, circles, underlines, highlights, "
            "dividers, pointer marks, or other callout graphics."
        )
    if device == "auto":
        return (
            "Callout device: auto. Reserve a clean path between the text-safe zone and the evidence subject. "
            "Do not draw callout graphics; Obify selects and adds one afterward."
        )
    return (
        f"Reserve composition for one {device} callout that clarifies the evidence. "
        "Do not draw it in the artwork; Obify adds the exact graphic afterward."
    )


def _thumbnail_callout_instruction_text(style: dict[str, Any]) -> str:
    raw = style.get("callout_instruction")
    if not isinstance(raw, str):
        return ""
    return " ".join(raw.strip().split())


def _thumbnail_callout_device(style: dict[str, Any]) -> str:
    raw = style.get("graphic_device", style.get("callout_device"))
    if not isinstance(raw, str):
        return DEFAULT_THUMBNAIL_CALLOUT_DEVICE
    value = raw.strip().lower().replace("-", "_")
    if value == "off":
        value = "none"
    if value in THUMBNAIL_CALLOUT_DEVICES:
        return value
    return DEFAULT_THUMBNAIL_CALLOUT_DEVICE

def _thumbnail_overlay_style(package: PublishPackage) -> str:
    template = package.metadata.get("publish_template")
    style = template.get("thumbnail_style") if isinstance(template, dict) else None
    style = style if isinstance(style, dict) else {}
    position = _style_text(style.get("text_position"), default="left side")
    color = _style_text(style.get("text_color"), default="warm off-white")
    stroke = _style_text(style.get("stroke_color"), default="dark stroke or shadow")
    font = _style_text(style.get("font"), default="bold condensed sans-serif")
    return (
        f"{font}; {color} letters; {stroke} for contrast; position on the {position}; "
        "2 to 5 words, no tiny text, no misspellings, no extra words"
    )


def _style_text(value: Any, *, default: str) -> str:
    if isinstance(value, str) and value.strip():
        return " ".join(value.strip().split())
    return default


def _optional_metadata_text(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return " ".join(value.split())
    return None


def _short_prompt(value: str, *, limit: int = 900) -> str:
    text = " ".join(value.split())
    if len(text) <= limit:
        return text
    return text[: limit - 3].rstrip() + "..."


def _concept_for_id(
    package: PublishPackage, concept_id: str | None, *, index: int
) -> ThumbnailConcept:
    if concept_id:
        for concept in package.thumbnail_concepts:
            if concept.concept_id == concept_id:
                return concept
    if package.thumbnail_concepts:
        return package.thumbnail_concepts[(index - 1) % len(package.thumbnail_concepts)]
    return _fallback_concept(package, index)
def _thumbnail_style_mapping(package: PublishPackage) -> dict[str, Any]:
    template = package.metadata.get("publish_template")
    style = template.get("thumbnail_style") if isinstance(template, dict) else None
    return style if isinstance(style, dict) else {}


def _ffmpeg_color(value: Any, default: str) -> str:
    text = str(value or "").strip().replace("#", "0x")
    if text.startswith("0x") and all(char in "0123456789abcdefABCDEFx" for char in text):
        return text
    if text.lower() in {
        "black", "white", "yellow", "red", "blue", "orange", "cyan", "magenta"
    }:
        return text.lower()
    return default


def _wrapped_overlay(value: str, *, width: int) -> str:
    words = value.split()
    lines: list[str] = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip()
        if current and len(candidate) > width:
            lines.append(current)
            current = word
        else:
            current = candidate
    if current:
        lines.append(current)
    return "\n".join(lines[:3])


def _graphic_rgb(value: str) -> tuple[int, int, int]:
    normalized = value.removeprefix("0x")
    if len(normalized) == 6:
        try:
            return tuple(int(normalized[index : index + 2], 16) for index in (0, 2, 4))  # type: ignore[return-value]
        except ValueError:
            pass
    return {
        "yellow": (255, 212, 0),
        "red": (255, 56, 56),
        "orange": (255, 145, 48),
        "cyan": (44, 220, 240),
        "magenta": (245, 71, 255),
        "white": (255, 255, 255),
    }.get(value, (255, 212, 0))


def _write_graphic_overlay(
    path: Path,
    *,
    device: str,
    width: int,
    height: int,
    accent: str,
    text_side: str,
    margin: int,
) -> Path | None:
    if device not in {"arrow", "circle", "underline", "highlight", "divider"}:
        return None
    pixels = bytearray(width * height * 4)
    color = _graphic_rgb(accent)

    def pixel(x: int, y: int, alpha: int = 235) -> None:
        if 0 <= x < width and 0 <= y < height:
            offset = (y * width + x) * 4
            pixels[offset : offset + 4] = bytes((*color, alpha))

    def rect(x: int, y: int, box_width: int, box_height: int, alpha: int = 235) -> None:
        for row in range(max(0, y), min(height, y + box_height)):
            for column in range(max(0, x), min(width, x + box_width)):
                pixel(column, row, alpha)

    def line(x0: int, y0: int, x1: int, y1: int, thickness: int = 10) -> None:
        steps = max(abs(x1 - x0), abs(y1 - y0), 1)
        for step in range(steps + 1):
            x = round(x0 + (x1 - x0) * step / steps)
            y = round(y0 + (y1 - y0) * step / steps)
            rect(x - thickness // 2, y - thickness // 2, thickness, thickness)

    subject_x = int(width * (0.72 if text_side == "left" else 0.28))
    text_x = margin if text_side == "left" else int(width * 0.55)
    if device == "divider":
        rect(width // 2 - 4, margin, 8, height - margin * 2)
    elif device == "highlight":
        rect(text_x, int(height * 0.38), int(width * 0.38), int(height * 0.24), 72)
    elif device == "underline":
        rect(text_x, int(height * 0.69), int(width * 0.34), 12)
    elif device == "arrow":
        start_x = int(width * (0.42 if text_side == "left" else 0.58))
        end_x = subject_x
        y = int(height * 0.5)
        line(start_x, y, end_x, y, 12)
        direction = 1 if end_x > start_x else -1
        line(end_x, y, end_x - direction * 45, y - 34, 12)
        line(end_x, y, end_x - direction * 45, y + 34, 12)
    elif device == "circle":
        center_x = subject_x
        center_y = height // 2
        radius_x = int(width * 0.15)
        radius_y = int(height * 0.28)
        for degree in range(360):
            radians = degree * 3.141592653589793 / 180
            x = round(center_x + radius_x * math.cos(radians))
            y = round(center_y + radius_y * math.sin(radians))
            rect(x - 5, y - 5, 10, 10)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(_encode_rgba_png(width, height, bytes(pixels)))
    return path


def _encode_rgba_png(width: int, height: int, rgba: bytes) -> bytes:
    stride = width * 4
    raw = bytearray()
    for y in range(height):
        raw.append(0)
        raw.extend(rgba[y * stride : (y + 1) * stride])
    return b"".join(
        (
            bytes.fromhex("89504e470d0a1a0a"),
            _chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)),
            _chunk(b"IDAT", zlib.compress(bytes(raw), 6)),
            _chunk(b"IEND", b""),
        )
    )



def _text_xy(position: str, *, margin: int) -> tuple[str, str, str]:
    side = "right" if "right" in position else "left"
    x = f"w-text_w-{margin}" if side == "right" else str(margin)
    if "top" in position:
        y = str(margin)
    elif "bottom" in position:
        y = f"h-text_h-{margin}"
    else:
        y = "(h-text_h)/2"
    return x, y, side




def _composite_thumbnail(
    source_path: Path,
    output_path: Path,
    *,
    concept: ThumbnailConcept,
    settings: ThumbnailSettings,
    package: PublishPackage,
) -> bool:
    """Normalize image artwork and add exact overlay copy outside the image model."""

    output_path.parent.mkdir(parents=True, exist_ok=True)
    if not _looks_like_image(source_path):
        shutil.copyfile(source_path, output_path)
        return False
    overlay = _clean_text(concept.overlay_text)
    filters = [
        (
            f"scale={settings.width}:{settings.height}:force_original_aspect_ratio=increase,"
            f"crop={settings.width}:{settings.height}"
        )
    ]
    style = _thumbnail_style_mapping(package)
    margin = _bounded_int(style.get("safe_margin"), default=70, minimum=24, maximum=180)
    position = _style_text(style.get("text_position"), default=(
        concept.art_direction.text_safe_zone if concept.art_direction else "left"
    )).lower()
    x, y, text_side = _text_xy(position, margin=margin)
    font = _style_text(style.get("font"), default="Arial").replace("'", "")
    font_size = _bounded_int(style.get("font_size"), default=76, minimum=42, maximum=110)
    wrap_width = _bounded_int(style.get("max_chars_per_line"), default=14, minimum=7, maximum=24)
    font_color = _ffmpeg_color(style.get("text_color"), "0xFFF8E7")
    stroke_color = _ffmpeg_color(style.get("stroke_color"), "0x171717")
    backplate = _ffmpeg_color(style.get("backplate_color"), "0x111111")
    accent = _ffmpeg_color(style.get("accent_color"), "0xFFD400")
    device = (
        concept.art_direction.graphic_device if concept.art_direction else "auto"
    )
    device = _thumbnail_callout_device(style) if device == "auto" else device
    graphic_path = _write_graphic_overlay(
        output_path.with_name(f"{output_path.stem}-graphics.png"),
        device=device,
        width=settings.width,
        height=settings.height,
        accent=accent,
        text_side=text_side,
        margin=margin,
    )
    if overlay:
        overlay = _wrapped_overlay(overlay, width=wrap_width)
        escaped = (
            overlay.replace("\\", "\\\\")
            .replace("'", "\\'")
            .replace(":", "\\:")
            .replace("%", "\\%")
        )
        filters.append(
            "drawtext="
            f"text='{escaped}':expansion=none:font='{font}':fontsize={font_size}:"
            f"fontcolor={font_color}:borderw=4:bordercolor={stroke_color}:"
            f"box=1:boxcolor={backplate}@0.60:boxborderw=24:"
            f"x={x}:y={y}"
        )
    command = [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-i",
        str(source_path),
    ]
    if graphic_path is not None:
        command.extend(
            [
                "-i",
                str(graphic_path),
                "-filter_complex",
                f"[0:v]{','.join(filters)}[base];[base][1:v]overlay=0:0:format=auto[out]",
                "-map",
                "[out]",
            ]
        )
    else:
        command.extend(["-vf", ",".join(filters)])
    command.extend([
        "-frames:v",
        "1",
        str(output_path),
    ])
    try:
        completed = subprocess.run(command, check=False, capture_output=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        completed = None
    if completed is None or completed.returncode != 0 or not output_path.exists():
        shutil.copyfile(source_path, output_path)
        return False
    return True


def write_thumbnail_mobile_preview(source: Path, target: Path) -> Path | None:
    """Write a 320x180 preview that reflects a mobile feed impression."""

    if not source.exists() or not _looks_like_image(source):
        return None
    target.parent.mkdir(parents=True, exist_ok=True)
    command = [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-i",
        str(source),
        "-vf",
        "scale=320:180:force_original_aspect_ratio=increase,crop=320:180",
        "-frames:v",
        "1",
        str(target),
    ]
    try:
        completed = subprocess.run(command, check=False, capture_output=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        completed = None
    if completed is None or completed.returncode != 0 or not target.exists():
        shutil.copyfile(source, target)
    return target


def write_thumbnail_contact_sheet(
    context: PipelineContext, candidates: tuple[ThumbnailCandidate, ...]
) -> Path | None:
    """Write a simple side-by-side comparison image for the rendered finalists."""

    paths = [context.project.resolve(candidate.path) for candidate in candidates]
    paths = [path for path in paths if path.exists() and _looks_like_image(path)]
    if not paths:
        return None
    target = context.project.dist_dir / "upload" / "thumbnail-contact-sheet.png"
    target.parent.mkdir(parents=True, exist_ok=True)
    if len(paths) == 1:
        shutil.copyfile(paths[0], target)
        return target
    command = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"]
    for path in paths:
        command.extend(["-i", str(path)])
    filters = []
    labels = []
    width = max(1, 1280 // len(paths))
    for index in range(len(paths)):
        filters.append(f"[{index}:v]scale={width}:240:force_original_aspect_ratio=increase,crop={width}:240[v{index}]")
        labels.append(f"[v{index}]")
    filters.append("".join(labels) + f"hstack=inputs={len(paths)}[out]")
    command.extend(["-filter_complex", ";".join(filters), "-map", "[out]", "-frames:v", "1", str(target)])
    try:
        completed = subprocess.run(command, check=False, capture_output=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        completed = None
    if completed is None or completed.returncode != 0 or not target.exists():
        shutil.copyfile(paths[0], target)
    return target


def _looks_like_image(path: Path) -> bool:
    if not path.exists() or not path.is_file():
        return False
    header = path.read_bytes()[:12]
    return (
        header.startswith(bytes.fromhex("89504e470d0a1a0a"))
        or header.startswith(bytes.fromhex("ffd8ff"))
        or header.startswith(b"RIFF") and header[8:12] == b"WEBP"
    )

def _write_thumbnail_png(
    path: Path,
    *,
    concept: ThumbnailConcept,
    title: str,
    index: int,
    width: int,
    height: int,
) -> None:
    canvas = _Canvas(width, height)
    palette = _palette(index)
    canvas.fill(palette["background"])
    canvas.fill_rect(0, 0, width, height, palette["background"])
    canvas.fill_rect(0, 0, max(18, width // 42), height, palette["accent"])
    canvas.fill_rect(width - max(42, width // 8), 0, max(42, width // 8), height, palette["deep"])
    canvas.fill_rect(width // 12, height // 10, width * 7 // 12, height * 4 // 5, palette["panel"])
    canvas.fill_rect(width // 12, height // 10, width * 7 // 12, max(8, height // 72), palette["accent"])
    canvas.fill_rect(width * 2 // 3, height // 5, width // 5, height // 3, palette["accent"])
    canvas.fill_rect(width * 2 // 3 + width // 40, height // 5 + height // 24, width // 5, height // 3, palette["shadow"])

    overlay = concept.overlay_text or title
    _draw_wrapped_text(
        canvas,
        overlay,
        x=width // 9,
        y=height // 4,
        max_width=width * 13 // 24,
        max_lines=3,
        color=(255, 255, 255),
        shadow=(0, 0, 0),
    )
    subtitle = concept.visual_direction or title
    _draw_wrapped_text(
        canvas,
        subtitle,
        x=width // 9,
        y=height * 3 // 4,
        max_width=width * 13 // 24,
        max_lines=2,
        color=palette["muted"],
        shadow=None,
        max_scale=6,
    )
    _draw_label(canvas, f"{index:02d}", width=width, height=height, color=palette["background"], background=palette["accent"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(_encode_png(width, height, bytes(canvas.pixels)))


class _Canvas:
    def __init__(self, width: int, height: int) -> None:
        self.width = width
        self.height = height
        self.pixels = bytearray(width * height * 3)

    def fill(self, color: tuple[int, int, int]) -> None:
        row = bytes(color) * self.width
        for y in range(self.height):
            start = y * self.width * 3
            self.pixels[start : start + self.width * 3] = row

    def fill_rect(self, x: int, y: int, width: int, height: int, color: tuple[int, int, int]) -> None:
        x0 = max(0, x)
        y0 = max(0, y)
        x1 = min(self.width, x + width)
        y1 = min(self.height, y + height)
        if x1 <= x0 or y1 <= y0:
            return
        row = bytes(color) * (x1 - x0)
        for yy in range(y0, y1):
            start = (yy * self.width + x0) * 3
            self.pixels[start : start + len(row)] = row


def _draw_wrapped_text(
    canvas: _Canvas,
    text: str,
    *,
    x: int,
    y: int,
    max_width: int,
    max_lines: int,
    color: tuple[int, int, int],
    shadow: tuple[int, int, int] | None,
    max_scale: int = 22,
) -> None:
    lines = _wrap_text(text, max_chars=18, max_lines=max_lines)
    if not lines:
        return
    longest = max(len(line) for line in lines)
    scale = max(3, min(max_scale, max_width // max(1, longest * 6)))
    line_height = scale * 9
    for offset, line in enumerate(lines):
        yy = y + offset * line_height
        if shadow is not None:
            _draw_text(canvas, line, x + scale, yy + scale, scale=scale, color=shadow)
        _draw_text(canvas, line, x, yy, scale=scale, color=color)


def _draw_label(
    canvas: _Canvas,
    text: str,
    *,
    width: int,
    height: int,
    color: tuple[int, int, int],
    background: tuple[int, int, int],
) -> None:
    label_width = max(84, width // 12)
    label_height = max(54, height // 12)
    x = width - label_width - width // 30
    y = height - label_height - height // 24
    canvas.fill_rect(x, y, label_width, label_height, background)
    _draw_text(canvas, text, x + label_width // 5, y + label_height // 4, scale=max(5, height // 100), color=color)


def _draw_text(
    canvas: _Canvas,
    text: str,
    x: int,
    y: int,
    *,
    scale: int,
    color: tuple[int, int, int],
) -> None:
    cursor = x
    for char in text.upper():
        if char == " ":
            cursor += scale * 4
            continue
        pattern = _FONT.get(char, _FONT.get("?"))
        if pattern is not None:
            for row_index, row in enumerate(pattern):
                for col_index, enabled in enumerate(row):
                    if enabled == "1":
                        canvas.fill_rect(
                            cursor + col_index * scale,
                            y + row_index * scale,
                            scale,
                            scale,
                            color,
                        )
        cursor += scale * 6


def _wrap_text(text: str, *, max_chars: int, max_lines: int) -> tuple[str, ...]:
    words = [word.strip() for word in str(text or "").replace("\n", " ").split() if word.strip()]
    lines: list[str] = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip()
        if len(candidate) <= max_chars or not current:
            current = candidate[:max_chars]
            continue
        lines.append(current)
        current = word[:max_chars]
        if len(lines) >= max_lines:
            break
    if current and len(lines) < max_lines:
        lines.append(current)
    return tuple(lines[:max_lines])


def _encode_png(width: int, height: int, rgb: bytes) -> bytes:
    stride = width * 3
    raw = bytearray()
    for y in range(height):
        raw.append(0)
        raw.extend(rgb[y * stride : (y + 1) * stride])
    return b"".join(
        (
            b"\x89PNG\r\n\x1a\n",
            _chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)),
            _chunk(b"IDAT", zlib.compress(bytes(raw), 6)),
            _chunk(b"IEND", b""),
        )
    )


def _chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)


def _palette(index: int) -> dict[str, tuple[int, int, int]]:
    palettes = (
        {
            "background": (22, 24, 28),
            "panel": (43, 48, 55),
            "accent": (255, 191, 90),
            "deep": (12, 13, 16),
            "shadow": (119, 67, 29),
            "muted": (212, 219, 224),
        },
        {
            "background": (18, 35, 43),
            "panel": (34, 57, 66),
            "accent": (89, 202, 183),
            "deep": (8, 19, 25),
            "shadow": (30, 96, 89),
            "muted": (214, 233, 230),
        },
        {
            "background": (44, 23, 32),
            "panel": (68, 39, 50),
            "accent": (255, 101, 116),
            "deep": (22, 11, 16),
            "shadow": (126, 39, 51),
            "muted": (242, 221, 225),
        },
        {
            "background": (29, 29, 48),
            "panel": (49, 49, 77),
            "accent": (161, 139, 255),
            "deep": (15, 15, 26),
            "shadow": (72, 59, 139),
            "muted": (226, 224, 244),
        },
        {
            "background": (28, 37, 24),
            "panel": (48, 61, 42),
            "accent": (183, 222, 89),
            "deep": (14, 20, 12),
            "shadow": (82, 109, 37),
            "muted": (228, 239, 214),
        },
    )
    return palettes[(index - 1) % len(palettes)]


def _fallback_concept(package: PublishPackage, index: int) -> ThumbnailConcept:
    return ThumbnailConcept(
        concept_id=f"thumb-{index:02d}",
        overlay_text=package.title,
        visual_direction=package.title,
        source_hint="Generated from publish package title.",
        rationale="Fallback thumbnail concept.",
    )


def _bounded_int(value: Any, *, default: int, minimum: int, maximum: int) -> int:
    parsed = _positive_int(value, default=default)
    return max(minimum, min(maximum, parsed))


def _positive_int(value: Any, *, default: int) -> int:
    if isinstance(value, bool):
        return default
    if isinstance(value, int) and value > 0:
        return value
    if isinstance(value, str) and value.strip().isdigit():
        parsed = int(value.strip())
        return parsed if parsed > 0 else default
    return default


def _thumbnail_quality(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = value.strip().lower()
    return normalized if normalized in {"low", "medium", "high"} else None


def _thumbnail_generation_arguments(settings: ThumbnailSettings) -> dict[str, Any]:
    arguments: dict[str, Any] = {
        "image_size": {"width": settings.width, "height": settings.height},
    }
    if settings.quality:
        arguments["quality"] = settings.quality
    return arguments


_FONT: dict[str, tuple[str, ...]] = {
    "A": ("01110", "10001", "10001", "11111", "10001", "10001", "10001"),
    "B": ("11110", "10001", "10001", "11110", "10001", "10001", "11110"),
    "C": ("01111", "10000", "10000", "10000", "10000", "10000", "01111"),
    "D": ("11110", "10001", "10001", "10001", "10001", "10001", "11110"),
    "E": ("11111", "10000", "10000", "11110", "10000", "10000", "11111"),
    "F": ("11111", "10000", "10000", "11110", "10000", "10000", "10000"),
    "G": ("01111", "10000", "10000", "10111", "10001", "10001", "01111"),
    "H": ("10001", "10001", "10001", "11111", "10001", "10001", "10001"),
    "I": ("11111", "00100", "00100", "00100", "00100", "00100", "11111"),
    "J": ("00111", "00010", "00010", "00010", "10010", "10010", "01100"),
    "K": ("10001", "10010", "10100", "11000", "10100", "10010", "10001"),
    "L": ("10000", "10000", "10000", "10000", "10000", "10000", "11111"),
    "M": ("10001", "11011", "10101", "10101", "10001", "10001", "10001"),
    "N": ("10001", "11001", "10101", "10011", "10001", "10001", "10001"),
    "O": ("01110", "10001", "10001", "10001", "10001", "10001", "01110"),
    "P": ("11110", "10001", "10001", "11110", "10000", "10000", "10000"),
    "Q": ("01110", "10001", "10001", "10001", "10101", "10010", "01101"),
    "R": ("11110", "10001", "10001", "11110", "10100", "10010", "10001"),
    "S": ("01111", "10000", "10000", "01110", "00001", "00001", "11110"),
    "T": ("11111", "00100", "00100", "00100", "00100", "00100", "00100"),
    "U": ("10001", "10001", "10001", "10001", "10001", "10001", "01110"),
    "V": ("10001", "10001", "10001", "10001", "10001", "01010", "00100"),
    "W": ("10001", "10001", "10001", "10101", "10101", "10101", "01010"),
    "X": ("10001", "10001", "01010", "00100", "01010", "10001", "10001"),
    "Y": ("10001", "10001", "01010", "00100", "00100", "00100", "00100"),
    "Z": ("11111", "00001", "00010", "00100", "01000", "10000", "11111"),
    "0": ("01110", "10001", "10011", "10101", "11001", "10001", "01110"),
    "1": ("00100", "01100", "00100", "00100", "00100", "00100", "01110"),
    "2": ("01110", "10001", "00001", "00010", "00100", "01000", "11111"),
    "3": ("11110", "00001", "00001", "01110", "00001", "00001", "11110"),
    "4": ("00010", "00110", "01010", "10010", "11111", "00010", "00010"),
    "5": ("11111", "10000", "10000", "11110", "00001", "00001", "11110"),
    "6": ("01110", "10000", "10000", "11110", "10001", "10001", "01110"),
    "7": ("11111", "00001", "00010", "00100", "01000", "01000", "01000"),
    "8": ("01110", "10001", "10001", "01110", "10001", "10001", "01110"),
    "9": ("01110", "10001", "10001", "01111", "00001", "00001", "01110"),
    "?": ("01110", "10001", "00001", "00010", "00100", "00000", "00100"),
    "!": ("00100", "00100", "00100", "00100", "00100", "00000", "00100"),
    "-": ("00000", "00000", "00000", "11111", "00000", "00000", "00000"),
    ".": ("00000", "00000", "00000", "00000", "00000", "01100", "01100"),
    "'": ("00100", "00100", "01000", "00000", "00000", "00000", "00000"),
}
