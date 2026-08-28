"""Asset-level visual quality acceptance before a shot enters continuity."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from obify.agents import AgentInput, AgentMedia, AgentRegistry, validated_intent
from obify.domain import AssetRef, AssetRequest, VisualQualityFinding, VisualQualityReport
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.contracts.state import PipelineState
from obify.pipeline.shared.creative_brief import creative_brief_for_role


@dataclass(frozen=True)
class VisualQualityGateSettings:
    enabled: bool = True
    max_retries: int = 2
    duplicate_similarity_threshold: float = 0.90
    require_vision_review: bool = True
    retain_rejected_candidates: bool = True


def visual_quality_gate_settings(settings: dict[str, Any]) -> VisualQualityGateSettings:
    generation = settings.get("generation") if isinstance(settings, dict) else None
    image = generation.get("image") if isinstance(generation, dict) else None
    raw = image.get("quality_gate") if isinstance(image, dict) else None
    raw = raw if isinstance(raw, dict) else {}
    return VisualQualityGateSettings(
        enabled=raw.get("enabled", True) is not False,
        max_retries=int(raw.get("max_retries", 2)),
        duplicate_similarity_threshold=float(raw.get("duplicate_similarity_threshold", 0.90)),
        require_vision_review=raw.get("require_vision_review", True) is not False,
        retain_rejected_candidates=raw.get("retain_rejected_candidates", True) is not False,
    )


def candidate_path(context: PipelineContext, request: AssetRequest, attempt: int, suffix: str) -> Path:
    normalized_suffix = suffix if suffix.startswith(".") else f".{suffix}"
    return context.cache.asset_artifact(
        "image", f"candidates/{request.request_id}/attempt-{attempt}{normalized_suffix}"
    )


def review_visual_candidate(
    *,
    context: PipelineContext,
    state: PipelineState,
    request: AssetRequest,
    candidate: AssetRef,
    attempt: int,
    accepted_frames: tuple[AssetRef, ...],
    agents: AgentRegistry | None,
) -> VisualQualityReport:
    """Run deterministic and vision review. A reviewer outage never auto-approves a shot."""
    policy = visual_quality_gate_settings(context.settings)
    path = context.project.resolve(candidate.path)
    relative_path = context.project.relative_path(path)
    findings = list(_technical_findings(context, request, path))
    findings.extend(_duplicate_findings(context, request, path, accepted_frames, policy))
    failed = any(item.status == "failed" for item in findings)
    if failed:
        return VisualQualityReport(
            status="retry",
            request_id=request.request_id,
            attempt=attempt,
            candidate_path=relative_path,
            findings=tuple(findings),
            retry_prompt=_repair_instruction(findings),
            reviewer_trace={"deterministic": True, "vision_used": False},
        )
    if not policy.require_vision_review:
        return VisualQualityReport(
            status="approved",
            request_id=request.request_id,
            attempt=attempt,
            candidate_path=relative_path,
            findings=tuple(findings),
            reviewer_trace={"deterministic": True, "vision_used": False},
        )
    if agents is None or agents.get("quality_reviewer") is None:
        findings.append(
            VisualQualityFinding(
                check="vision_review", status="unavailable", message="No quality_reviewer is configured."
            )
        )
        return VisualQualityReport(
            status="needs_human_review",
            request_id=request.request_id,
            attempt=attempt,
            candidate_path=relative_path,
            findings=tuple(findings),
            reviewer_trace={"deterministic": True, "vision_used": False, "reason": "not_configured"},
        )
    media = [AgentMedia(kind="image", path=path.as_posix(), label="candidate")]
    for index, frame in enumerate(accepted_frames[-1:], start=1):
        media.append(
            AgentMedia(
                kind="image",
                path=context.project.resolve(frame.path).as_posix(),
                label=f"previous_accepted_frame_{index}",
            )
        )
    for reference in request.references:
        if reference.role == "character_identity":
            media.append(AgentMedia(kind="image", path=reference.path, label="character_reference"))
    try:
        result = agents.run(
            AgentInput(
                role="quality_reviewer",
                creative_brief=creative_brief_for_role(context, state, "quality_reviewer"),
                task="Review this generated visual shot only. Return asset_review with a strict decision.",
                context={
                    "asset_quality_review": True,
                    "request_id": request.request_id,
                    "prompt": request.prompt,
                    "visual_state": request.metadata.get("cast", ()),
                    "shot_summary": request.metadata.get("shot_summary"),
                    "storyboard_card": request.metadata.get("storyboard"),
                    "scene_storyboard": request.metadata.get("scene_storyboard"),
                    "previous_accepted_frame_ids": tuple(frame.asset_id for frame in accepted_frames[-3:]),
                },
                constraints=(
                    "Check prompt adherence, storyboard role/claim, continuity, anatomy, identity, wardrobe/props, and uniqueness.",
                    "Set asset_review.status to retry for repairable failures and include revision_instruction.",
                    "Approve only when all six dimensions are visually acceptable.",
                    "Also supply the required top-level status and reason fields for the reviewer contract.",
                ),
                media=tuple(media),
            )
        )
        intent = validated_intent(result, role="quality_reviewer", required_keys=("asset_review",))
        review = intent.get("asset_review")
        if not isinstance(review, dict):
            raise ValueError("quality reviewer did not return asset_review")
    except Exception as exc:
        findings.append(
            VisualQualityFinding(
                check="vision_review", status="unavailable", message=f"Vision review unavailable: {exc}"
            )
        )
        return VisualQualityReport(
            status="needs_human_review",
            request_id=request.request_id,
            attempt=attempt,
            candidate_path=relative_path,
            findings=tuple(findings),
            reviewer_trace={"deterministic": True, "vision_used": True, "error": str(exc)},
        )
    scores = {
        key: float(review[key])
        for key in (
            "prompt_adherence",
            "continuity",
            "anatomy",
            "character_identity",
            "wardrobe",
            "uniqueness",
        )
        if isinstance(review.get(key), (int, float))
    }
    for message in review.get("findings") or ():
        findings.append(VisualQualityFinding(check="vision_review", status="warning", message=str(message)))
    status = str(review.get("status") or "needs_human_review")
    revision = str(review.get("revision_instruction") or "").strip() or None
    if status == "retry" and not revision:
        status = "needs_human_review"
        findings.append(
            VisualQualityFinding(
                check="revision_instruction",
                status="failed",
                message="Reviewer requested retry without a targeted revision instruction.",
            )
        )
    return VisualQualityReport(
        status=status if status in {"approved", "retry", "blocked", "needs_human_review"} else "needs_human_review",  # type: ignore[arg-type]
        request_id=request.request_id,
        attempt=attempt,
        candidate_path=relative_path,
        findings=tuple(findings),
        scores=scores,
        retry_prompt=revision,
        reviewer_trace={"deterministic": True, "vision_used": True, "review": review},
    )


def deterministic_visual_report(
    context: PipelineContext, request: AssetRequest, asset: AssetRef
) -> VisualQualityReport:
    """Validate non-generated media without ever requesting an automatic replacement."""
    path = context.project.resolve(asset.path)
    findings = _technical_findings(context, request, path)
    return VisualQualityReport(
        status="approved" if not any(item.status == "failed" for item in findings) else "needs_human_review",
        request_id=request.request_id,
        attempt=0,
        candidate_path=context.project.relative_path(path),
        findings=findings,
        reviewer_trace={"deterministic": True, "vision_used": False, "source": "import_or_reuse"},
    )


def write_human_review_queue(
    context: PipelineContext,
    request: AssetRequest,
    reports: tuple[VisualQualityReport, ...],
) -> tuple[Path, Path]:
    """Write a compact contact sheet and durable review report for the creator."""
    folder = context.cache.review_artifact("visual-quality").with_suffix("")
    folder.mkdir(parents=True, exist_ok=True)
    report_path = folder / f"{request.request_id}.json"
    payload = {
        "request_id": request.request_id,
        "scene_id": request.scene_id,
        "status": "needs_human_review",
        "reports": tuple(report.to_metadata() for report in reports),
    }
    context.manifests.write_json(report_path, payload)
    contact_sheet = folder / f"{request.request_id}-contact-sheet.png"
    _write_contact_sheet(context, reports, contact_sheet)
    return report_path, contact_sheet


def _technical_findings(
    context: PipelineContext, request: AssetRequest, path: Path
) -> tuple[VisualQualityFinding, ...]:
    try:
        from PIL import Image, ImageOps
        with Image.open(path) as opened:
            actual = ImageOps.exif_transpose(opened).size
    except Exception as exc:
        return (VisualQualityFinding("dimensions", "failed", f"Unreadable candidate: {exc}"),)
    output = context.settings.get("output_spec") if isinstance(context.settings, dict) else None
    expected = (output.get("width"), output.get("height")) if isinstance(output, dict) else (None, None)
    if not all(isinstance(item, int) for item in expected):
        return (VisualQualityFinding("dimensions", "unavailable", "No output_spec dimensions configured."),)
    if actual != expected:
        return (
            VisualQualityFinding(
                "dimensions", "failed", f"Candidate is {actual[0]}x{actual[1]}; exact target is {expected[0]}x{expected[1]}."
            ),
        )
    return (VisualQualityFinding("dimensions", "passed", f"Exact target {actual[0]}x{actual[1]}."),)


def _duplicate_findings(
    context: PipelineContext,
    request: AssetRequest,
    path: Path,
    frames: tuple[AssetRef, ...],
    policy: VisualQualityGateSettings,
) -> tuple[VisualQualityFinding, ...]:
    if request.metadata.get("intentional_hold") is True:
        return (VisualQualityFinding("duplicate", "passed", "Intentional hold bypasses duplicate rejection."),)
    similarities = []
    for frame in frames[-3:]:
        other = context.project.resolve(frame.path)
        similarity = _perceptual_similarity(path, other)
        if similarity is not None:
            similarities.append((frame.asset_id, similarity))
    if not similarities:
        return (VisualQualityFinding("duplicate", "passed", "No prior accepted frame to compare."),)
    frame_id, similarity = max(similarities, key=lambda item: item[1])
    status = "failed" if similarity >= policy.duplicate_similarity_threshold else "passed"
    return (
        VisualQualityFinding(
            "duplicate",
            status,  # type: ignore[arg-type]
            f"Closest accepted frame {frame_id} similarity={similarity:.3f} (threshold={policy.duplicate_similarity_threshold:.3f}).",
            score=similarity,
        ),
    )


def _perceptual_similarity(left: Path, right: Path) -> float | None:
    try:
        from PIL import Image, ImageOps
        with Image.open(left) as first, Image.open(right) as second:
            first_pixels = list(ImageOps.grayscale(ImageOps.exif_transpose(first)).resize((8, 8)).getdata())
            second_pixels = list(ImageOps.grayscale(ImageOps.exif_transpose(second)).resize((8, 8)).getdata())
    except Exception:
        return None
    first_average = sum(first_pixels) / len(first_pixels)
    second_average = sum(second_pixels) / len(second_pixels)
    first_hash = tuple(pixel >= first_average for pixel in first_pixels)
    second_hash = tuple(pixel >= second_average for pixel in second_pixels)
    return 1 - sum(a != b for a, b in zip(first_hash, second_hash, strict=True)) / len(first_hash)


def _repair_instruction(findings: list[VisualQualityFinding]) -> str:
    messages = "; ".join(item.message for item in findings if item.status == "failed")
    return f"Repair this candidate: {messages} Generate a clearly distinct but story-consistent shot."


def _write_contact_sheet(context: PipelineContext, reports: tuple[VisualQualityReport, ...], target: Path) -> None:
    try:
        from PIL import Image, ImageDraw
        images = []
        for report in reports:
            path = context.project.resolve(report.candidate_path)
            with Image.open(path) as source:
                image = source.convert("RGB")
                image.thumbnail((480, 270))
                images.append((report, image.copy()))
        if not images:
            return
        sheet = Image.new("RGB", (520, len(images) * 320), "white")
        draw = ImageDraw.Draw(sheet)
        for index, (report, image) in enumerate(images):
            top = index * 320
            sheet.paste(image, (20, top + 20))
            draw.text((20, top + 295), f"attempt {report.attempt}: {report.status}", fill="black")
        sheet.save(target)
    except Exception:
        # The JSON report remains a complete, resumable queue if Pillow cannot make a preview.
        return
