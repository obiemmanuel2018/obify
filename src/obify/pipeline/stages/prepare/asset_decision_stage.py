from __future__ import annotations

import json
import re
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from obify.domain import AssetDecision, AssetDecisionPlan, AssetPlan, AssetRequest
from obify.pipeline.context import PipelineContext
from obify.pipeline.state import PipelineState
from obify.quality.thumbnails import thumbnail_asset_requests
from obify.storage import ChannelRef


class AssetDecisionError(ValueError):
    """Raised when asset generation would happen without an auditable decision."""


@dataclass(frozen=True)
class AssetDecisionStage:
    """Create an auditable decision for every requested production asset."""

    name: str = "asset_decisions"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        state = _with_prepare_thumbnail_requests(context, state, stage_name=self.name)
        if state.asset_decisions is not None and _covers_requests(context, state):
            return state
        if state.assets is None or not state.assets.requests:
            return state.with_asset_decisions(
                AssetDecisionPlan(metadata={"stage": self.name, "request_count": 0, "decision_count": 0})
            )

        existing_assets = {
            asset.asset_id: asset
            for asset in state.assets.assets
            if _asset_ref_available(context, asset)
        }
        stale_asset_count = len(state.assets.assets) - len(existing_assets)
        approved_media = tuple(_approved_media_entries(context.settings))
        decisions: list[AssetDecision] = []
        requests: list[AssetRequest] = []
        for index, request in enumerate(state.assets.requests, start=1):
            decision = _decision_for_request(
                context,
                request,
                index=index,
                existing_assets=existing_assets,
                approved_media=approved_media,
            )
            decisions.append(decision)
        decisions = _apply_cost_budget(context.settings, decisions)
        decision_by_request_id = {decision.request_id: decision for decision in decisions}
        for request in state.assets.requests:
            requests.append(_request_with_decision(request, decision_by_request_id[request.request_id]))

        estimated_paid_cost = round(sum(decision.estimated_cost or 0.0 for decision in decisions), 4)
        plan = AssetDecisionPlan(
            decisions=tuple(decisions),
            metadata={
                "stage": self.name,
                "request_count": len(state.assets.requests),
                "decision_count": len(decisions),
                "force_regenerate": _force_regenerate_enabled(context.settings),
                "estimated_paid_cost": estimated_paid_cost,
                "by_kind": _decision_counts(decisions),
                "safety_review": _decision_safety_review(decisions),
                "budget": _budget_summary(context.settings, decisions),
                "decision_summary": _decision_summary(decisions),
            },
        )
        assets = AssetPlan(
            requests=tuple(requests),
            assets=state.assets.assets,
            metadata={
                **state.assets.metadata,
                "asset_decision_stage": self.name,
                "asset_decision_count": len(decisions),
                "stale_asset_ref_count": stale_asset_count,
            },
        )
        return state.with_assets(assets).with_asset_decisions(plan)


def _with_prepare_thumbnail_requests(
    context: PipelineContext,
    state: PipelineState,
    *,
    stage_name: str,
) -> PipelineState:
    if state.publish_package is None:
        return state
    existing = state.assets or AssetPlan()
    thumbnail_requests = thumbnail_asset_requests(
        state.publish_package,
        settings=context.settings,
        project_root=context.project.root,
        source_assets=existing.assets,
    )
    plan = AssetPlan(
        requests=(
            *(request for request in existing.requests if request.metadata.get("stage") != "thumbnail"),
            *thumbnail_requests,
        ),
        assets=existing.assets,
        metadata={
            **existing.metadata,
            "upload_package_source": "plan",
            "publish_thumbnail_request_count": len(thumbnail_requests),
        },
    )
    return state.with_assets(plan).with_artifact(
        "thumbnail_assets",
        {
            "stage": stage_name,
            "source_manifest_path": "cache/plans/publish-package.json",
            "thumbnail_request_count": len(thumbnail_requests),
        },
    )


def _covers_requests(context: PipelineContext, state: PipelineState) -> bool:
    if state.assets is None or state.asset_decisions is None:
        return False
    decisions = {decision.request_id: decision for decision in state.asset_decisions.decisions}
    assets = {asset.asset_id: asset for asset in state.assets.assets}
    for request in state.assets.requests:
        decision = decisions.get(request.request_id)
        if decision is None:
            return False
        asset = assets.get(request.request_id)
        if decision.kind in {"reuse", "cache"}:
            if asset is None or not _asset_ref_available(context, asset):
                return False
    return True


def _decision_for_request(
    context: PipelineContext,
    request: AssetRequest,
    *,
    index: int,
    existing_assets: dict[str, Any],
    approved_media: tuple[dict[str, Any], ...],
) -> AssetDecision:
    force_regenerate = _force_regenerate_enabled(context.settings, request)
    clip_id = request.metadata.get("clip_id") if isinstance(request.metadata.get("clip_id"), str) else None
    source_path = _explicit_source_path(request)
    cached_path = _expected_cached_path(context, request)

    existing_asset = existing_assets.get(request.request_id)
    if existing_asset is not None and not force_regenerate:
        return _decision(
            request,
            index=index,
            kind="reuse",
            reason="Resolved asset already exists in the current asset plan.",
            clip_id=clip_id,
            source_path=None,
            estimated_cost=0.0,
            metadata={"reuse_source": "asset_plan"},
        )

    if source_path is not None and not force_regenerate:
        resolved = _resolve_project_path(context, source_path)
        if resolved.exists():
            import_source = str(request.metadata.get("source") or "request_metadata")
            metadata = {"import_source": import_source}
            for key in ("media_library_scope", "media_library_match_score", "media_library_match_reason"):
                if key in request.metadata:
                    metadata[key] = request.metadata[key]
            return _decision(
                request,
                index=index,
                kind="import",
                reason="Explicit user media is available and must be used before generation.",
                clip_id=clip_id,
                source_path=resolved.as_posix(),
                estimated_cost=0.0,
                metadata=metadata,
            )
        return _decision(
            request,
            index=index,
            kind="blocked",
            reason="Explicit user media was requested but the source file is missing.",
            clip_id=clip_id,
            source_path=resolved.as_posix(),
            estimated_cost=0.0,
            metadata={"blocked_reason": "missing_explicit_source"},
        )

    approved = _matching_approved_media(context, request, approved_media)
    if approved is not None and not force_regenerate:
        approved_path = _resolve_project_path(context, str(approved["source_path"]))
        return _decision(
            request,
            index=index,
            kind="import",
            reason="Approved episode/channel media matches this request and is preferred before generation.",
            clip_id=clip_id,
            source_path=approved_path.as_posix(),
            estimated_cost=0.0,
            metadata={"import_source": approved.get("source", "approved_media")},
        )

    library_match = _matching_media_library_item(context, request)
    if library_match is not None and not force_regenerate:
        return _decision(
            request,
            index=index,
            kind="import",
            reason="Episode/channel media library matches this request and is preferred before generation.",
            clip_id=clip_id,
            source_path=library_match["source_path"],
            estimated_cost=0.0,
            metadata={
                "import_source": "media_library",
                "media_library_scope": library_match["scope"],
                "media_library_match_score": library_match["score"],
                "media_library_match_reason": library_match["reason"],
                "media_library_root": library_match.get("root"),
            },
        )

    if (
        cached_path.exists()
        and cached_path.stat().st_size > 0
        and not force_regenerate
    ):
        return _decision(
            request,
            index=index,
            kind="cache",
            reason="A cached generated output exists for this request.",
            clip_id=clip_id,
            source_path=cached_path.as_posix(),
            estimated_cost=0.0,
            metadata={"cache_path": context.project.relative_path(cached_path)},
        )

    return _decision(
        request,
        index=index,
        kind="generate",
        reason="No explicit, approved, or cached media satisfied this request.",
        clip_id=clip_id,
        source_path=None,
        provider=_provider_for_kind(context.settings, request.kind),
        estimated_cost=_estimated_cost(context.settings, request),
        metadata={"force_regenerate": force_regenerate},
    )


def _decision(
    request: AssetRequest,
    *,
    index: int,
    kind: str,
    reason: str,
    clip_id: str | None,
    source_path: str | None,
    provider: str | None = None,
    estimated_cost: float | None = None,
    metadata: dict[str, Any] | None = None,
) -> AssetDecision:
    request_metadata = {
        key: request.metadata[key]
        for key in ("stage", "publish_thumbnail", "concept_id")
        if key in request.metadata
    }
    merged_metadata = {**request_metadata, **(metadata or {})}
    return AssetDecision(
        decision_id=f"asset-decision-{index:03d}",
        request_id=request.request_id,
        kind=kind,  # type: ignore[arg-type]
        asset_kind=request.kind,
        reason=reason,
        scene_id=request.scene_id,
        clip_id=clip_id,
        source_path=source_path,
        provider=provider,
        estimated_cost=estimated_cost,
        metadata=merged_metadata,
    )


def _apply_cost_budget(settings: dict[str, Any], decisions: list[AssetDecision]) -> list[AssetDecision]:
    budget = _asset_budget(settings)
    if not budget["enabled"] or not budget["enforce"]:
        return decisions
    max_paid_cost = budget["max_paid_cost"]
    max_paid_generations = budget["max_paid_generations"]
    spent = 0.0
    paid_generations = 0
    guarded: list[AssetDecision] = []
    for decision in decisions:
        is_paid_generate = decision.kind == "generate" and (decision.estimated_cost or 0.0) > 0
        if not is_paid_generate:
            guarded.append(decision)
            continue
        next_spent = round(spent + float(decision.estimated_cost or 0.0), 4)
        next_count = paid_generations + 1
        over_cost = max_paid_cost is not None and next_spent > max_paid_cost
        over_count = max_paid_generations is not None and next_count > max_paid_generations
        if over_cost or over_count:
            reasons = []
            if over_cost:
                reasons.append(f"paid asset budget would exceed {max_paid_cost:.4f}")
            if over_count:
                reasons.append(f"paid generation count would exceed {max_paid_generations}")
            guarded.append(
                replace(
                    decision,
                    kind="blocked",
                    reason="Asset generation blocked by configured budget: " + "; ".join(reasons) + ".",
                    estimated_cost=0.0,
                    metadata={
                        **decision.metadata,
                        "blocked_reason": "asset_budget_exceeded",
                        "budget_max_paid_cost": max_paid_cost,
                        "budget_max_paid_generations": max_paid_generations,
                        "budget_spent_before_decision": round(spent, 4),
                    },
                )
            )
            continue
        spent = next_spent
        paid_generations = next_count
        guarded.append(decision)
    return guarded


def _request_with_decision(request: AssetRequest, decision: AssetDecision) -> AssetRequest:
    metadata = {
        **request.metadata,
        "asset_decision_id": decision.decision_id,
        "asset_decision_kind": decision.kind,
        "asset_decision_reason": decision.reason,
        "asset_decision_estimated_cost": decision.estimated_cost,
    }
    if decision.source_path and decision.kind == "import":
        metadata["source_path"] = decision.source_path
    if decision.kind == "blocked":
        metadata["blocked"] = True
        metadata["blocked_reason"] = decision.metadata.get("blocked_reason", decision.reason)
    return replace(request, metadata=metadata)


def _asset_ref_available(context: PipelineContext, asset) -> bool:
    path = Path(asset.path)
    if not path.is_absolute():
        path = context.project.root / path
    return path.exists() and path.stat().st_size > 0


def _asset_satisfies_reference_requirements(request: AssetRequest, asset: Any) -> bool:
    reference_count = len(_request_reference_images(request))
    if reference_count <= 0:
        return True
    metadata = getattr(asset, "metadata", {}) or {}
    asset_reference_count = _int_value(metadata.get("reference_image_count") or metadata.get("reference_count"))
    if asset_reference_count < reference_count:
        return False
    return metadata.get("reference_model_used") is True


def _request_reference_images(request: AssetRequest) -> tuple[str, ...]:
    raw = request.metadata.get("reference_images") or ()
    if isinstance(raw, str):
        raw = (raw,)
    if isinstance(raw, (list, tuple)):
        return tuple(str(path).strip() for path in raw if str(path).strip())
    return ()


def _int_value(value: object) -> int:
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0


def _explicit_source_path(request: AssetRequest) -> str | None:
    for key in ("source_path", "local_path", "image_path", "video_path"):
        value = request.metadata.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _expected_cached_path(context: PipelineContext, request: AssetRequest) -> Path:
    suffix = _fallback_suffix(request)
    return context.cache.asset_artifact(request.kind, f"{request.request_id}{suffix}")


def _fallback_suffix(request: AssetRequest) -> str:
    if request.kind == "image":
        return ".png"
    if request.kind == "video":
        return ".placeholder.txt"
    if request.kind in {"music", "sfx", "voiceover"}:
        return ".placeholder.txt"
    return ".json"


def _approved_media_entries(settings: dict[str, Any]) -> tuple[dict[str, Any], ...]:
    raw = settings.get("approved_media") or settings.get("media_library") or ()
    if isinstance(raw, dict):
        candidates = raw.get("items") or raw.get("assets") or ()
    else:
        candidates = raw
    if not isinstance(candidates, (list, tuple)):
        return ()
    return tuple(item for item in candidates if isinstance(item, dict) and item.get("source_path"))


def _matching_approved_media(
    context: PipelineContext,
    request: AssetRequest,
    approved_media: tuple[dict[str, Any], ...],
) -> dict[str, Any] | None:
    scored: list[tuple[dict[str, Any], int]] = []
    for item in approved_media:
        if item.get("kind") not in {None, request.kind}:
            continue
        if not _asset_metadata_compatible(item, request):
            continue
        source = _resolve_project_path(context, str(item["source_path"]))
        if not source.exists():
            continue
        scene_id = item.get("scene_id")
        clip_id = item.get("clip_id")
        request_clip_id = request.metadata.get("clip_id")
        if scene_id is not None and scene_id != request.scene_id:
            continue
        if clip_id is not None and clip_id != request_clip_id:
            continue
        score = _approved_media_match_score(item, source=source, request=request)
        if scene_id == request.scene_id:
            score += 100
        if clip_id is not None and clip_id == request_clip_id:
            score += 100
        if score > 0 or scene_id is not None or clip_id is not None:
            scored.append(({**item, "source_path": source.as_posix()}, score))
    if not scored:
        return None
    return max(scored, key=lambda entry: (entry[1], _approved_media_priority(entry[0]), str(entry[0]["source_path"])))[0]


def _approved_media_match_score(item: dict[str, Any], *, source: Path, request: AssetRequest) -> int:
    media_words = _tokens(
        " ".join(
            str(value)
            for value in (
                source.stem,
                item.get("title"),
                item.get("description"),
                item.get("tags"),
                item.get("character_ids"),
                item.get("visible_characters"),
                item.get("visual_beat_role"),
                item.get("clip_purpose"),
                item.get("reference_set_id"),
                item.get("reference_set_ids"),
            )
            if value
        )
    )
    request_words = _tokens(
        " ".join(
            str(value)
            for value in (
                request.prompt,
                request.scene_id,
                request.metadata.get("clip_id"),
                request.metadata.get("narration"),
                request.metadata.get("visual_brief"),
                request.metadata.get("visual_anchor"),
                request.metadata.get("visual_beat_role"),
                request.metadata.get("clip_purpose"),
                request.metadata.get("character_ids"),
                request.metadata.get("visible_characters"),
                request.metadata.get("reference_set_id"),
                request.metadata.get("reference_set_ids"),
            )
            if value
        )
    )
    score = len(media_words & request_words)
    character_overlap = len(_metadata_character_ids(item) & _request_character_ids(request))
    if character_overlap:
        score += character_overlap * 8
    if _metadata_visual_beat_role(item) and _metadata_visual_beat_role(item) == _request_visual_beat_role(request):
        score += 4
    if _metadata_clip_purpose(item) and _metadata_clip_purpose(item) == _request_clip_purpose(request):
        score += 3
    if _metadata_reference_set_ids(item) & _request_reference_set_ids(request):
        score += 5
    return score


def _asset_metadata_compatible(item: dict[str, Any], request: AssetRequest) -> bool:
    item_characters = _metadata_character_ids(item)
    request_characters = _request_character_ids(request)
    if item_characters:
        if not request_characters:
            return False
        if not request_characters.issubset(item_characters):
            return False

    item_beat_role = _metadata_visual_beat_role(item)
    request_beat_role = _request_visual_beat_role(request)
    if item_beat_role and request_beat_role and item_beat_role != request_beat_role:
        return False

    item_reference_sets = _metadata_reference_set_ids(item)
    request_reference_sets = _request_reference_set_ids(request)
    if item_reference_sets and request_reference_sets and not item_reference_sets.intersection(request_reference_sets):
        return False
    return True


def _metadata_character_ids(item: dict[str, Any]) -> set[str]:
    return _string_set(item.get("character_ids")) | _string_set(item.get("visible_characters"))


def _request_character_ids(request: AssetRequest) -> set[str]:
    return _string_set(request.metadata.get("character_ids")) | _string_set(request.metadata.get("visible_characters"))


def _metadata_visual_beat_role(item: dict[str, Any]) -> str | None:
    return _normalized_string(_first_present(item, "visual_beat_role", "beat_role"))


def _request_visual_beat_role(request: AssetRequest) -> str | None:
    return _normalized_string(request.metadata.get("visual_beat_role"))


def _metadata_clip_purpose(item: dict[str, Any]) -> str | None:
    return _normalized_string(_first_present(item, "clip_purpose", "purpose"))


def _request_clip_purpose(request: AssetRequest) -> str | None:
    return _normalized_string(request.metadata.get("clip_purpose"))


def _metadata_reference_set_ids(item: dict[str, Any]) -> set[str]:
    return _string_set(_first_present(item, "reference_set_ids", "reference_set_id"))


def _request_reference_set_ids(request: AssetRequest) -> set[str]:
    return _string_set(_first_present(request.metadata, "reference_set_ids", "reference_set_id"))


def _normalized_string(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = value.strip().lower()
    return normalized or None


def _approved_media_priority(item: dict[str, Any]) -> int:
    source = str(item.get("source") or item.get("scope") or "")
    if source == "episode":
        return 2
    if source == "channel":
        return 1
    return 0


def _tokens(value: str) -> set[str]:
    stop_words = {
        "a",
        "an",
        "and",
        "as",
        "by",
        "for",
        "in",
        "of",
        "on",
        "scene",
        "the",
        "to",
        "with",
    }
    return {
        token
        for token in re.findall(r"[a-z0-9]+", value.lower())
        if len(token) > 2 and token not in stop_words
    }


def _string_set(value: Any) -> set[str]:
    if isinstance(value, str):
        value = (value,)
    if not isinstance(value, (list, tuple, set)):
        return set()
    return {str(item).strip().lower() for item in value if str(item).strip()}


def _matching_media_library_item(context: PipelineContext, request: AssetRequest) -> dict[str, Any] | None:
    if not _media_library_scan_enabled(context.settings):
        return None
    candidates = _media_library_candidates(context.project.root)
    scored: list[tuple[dict[str, Any], int]] = []
    for candidate in candidates:
        if candidate["kind"] != request.kind:
            continue
        item_metadata = candidate.get("metadata") if isinstance(candidate.get("metadata"), dict) else {}
        item = {
            "source_path": candidate["path"].as_posix(),
            "source": candidate["scope"],
            "title": candidate["path"].stem,
            **item_metadata,
        }
        if not _asset_metadata_compatible(item, request):
            continue
        score = _approved_media_match_score(
            item,
            source=candidate["path"],
            request=request,
        )
        if score <= 0:
            continue
        scored.append((candidate, score))
    if not scored:
        return None
    candidate, score = max(scored, key=lambda entry: (entry[1], _media_library_priority(entry[0]), entry[0]["path"].name))
    return {
        "source_path": candidate["path"].as_posix(),
        "scope": candidate["scope"],
        "score": score,
        "reason": "metadata_and_filename_text_overlap" if candidate.get("metadata") else "filename_text_overlap",
        "root": candidate.get("root"),
    }


def _media_library_scan_enabled(settings: dict[str, Any]) -> bool:
    inputs = settings.get("inputs")
    if isinstance(inputs, dict) and inputs.get("inherit_channel_existing_assets") is True:
        return True
    if settings.get("inherit_channel_existing_assets") is True:
        return True
    media_library = settings.get("media_library")
    if isinstance(media_library, dict) and media_library.get("scan") is True:
        return True
    return settings.get("scan_media_library") is True


def _media_library_candidates(project_root: Path) -> tuple[dict[str, Any], ...]:
    channel_root = _channel_root_for_project(project_root)
    roots: list[tuple[str, Path, str | None]] = [
        ("episode", project_root / "assets" / "stills", "image"),
        ("episode", project_root / "assets" / "video", "video"),
        ("episode", project_root / "assets" / "music", "music"),
        ("episode", project_root / "assets" / "sfx", "sfx"),
        ("episode", project_root / "assets" / "sound", None),
        ("episode", project_root / "assets" / "audio", None),
        ("episode", project_root / "media", None),
    ]
    if channel_root is not None:
        roots.extend(
            (
                ("channel", channel_root / "assets" / "stills", "image"),
                ("channel", channel_root / "assets" / "video", "video"),
                ("channel", channel_root / "assets" / "music", "music"),
                ("channel", channel_root / "assets" / "sfx", "sfx"),
                ("channel", channel_root / "assets" / "sound", None),
                ("channel", channel_root / "assets" / "audio", None),
                ("channel", channel_root / "media", None),
            )
        )
    candidates: list[dict[str, Any]] = []
    seen: set[Path] = set()
    for scope, root, kind_hint in roots:
        if not root.exists():
            continue
        for path in sorted(item for item in root.rglob("*") if item.is_file()):
            resolved = path.resolve()
            if resolved in seen:
                continue
            seen.add(resolved)
            kind = kind_hint or _media_kind_from_path(path)
            if kind is None:
                continue
            candidates.append(
                {
                    "path": path,
                    "kind": kind,
                    "scope": scope,
                    "root": root.name,
                    "metadata": _media_library_sidecar_metadata(path),
                }
            )
    return tuple(candidates)


def _media_library_sidecar_metadata(path: Path) -> dict[str, Any]:
    candidates = (path.with_suffix(path.suffix + ".json"), path.with_suffix(".json"))
    for sidecar in candidates:
        if not sidecar.exists() or not sidecar.is_file():
            continue
        try:
            raw = json.loads(sidecar.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(raw, dict):
            continue
        metadata = raw.get("metadata") if isinstance(raw.get("metadata"), dict) else raw
        return {str(key): value for key, value in metadata.items()}
    return {}


def _channel_root_for_project(project_root: Path) -> Path | None:
    channel = ChannelRef.from_episode_root(project_root)
    return channel.root if channel is not None else None


def _media_kind_from_path(path: Path) -> str | None:
    suffix = path.suffix.lower()
    if suffix in {".png", ".jpg", ".jpeg", ".webp"}:
        return "image"
    if suffix in {".mp4", ".mov", ".mkv", ".webm"}:
        return "video"
    if suffix in {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg"}:
        parts = {part.lower() for part in path.parts}
        if parts.intersection({"sfx", "sound-effects", "sound_effects", "effects"}):
            return "sfx"
        if parts.intersection({"music", "score", "soundtrack"}):
            return "music"
    return None


def _media_library_priority(candidate: dict[str, Any]) -> int:
    if candidate.get("scope") == "episode":
        return 3
    if candidate.get("scope") == "channel":
        return 2
    return 0


def _decision_safety_review(decisions: list[AssetDecision]) -> dict[str, Any]:
    missing_reason_ids = tuple(decision.decision_id for decision in decisions if not str(decision.reason or "").strip())
    paid_generation = tuple(decision.decision_id for decision in decisions if decision.kind == "generate" and (decision.estimated_cost or 0.0) > 0)
    free_generation = tuple(decision.decision_id for decision in decisions if decision.kind == "generate" and not (decision.estimated_cost or 0.0) > 0)
    imported = tuple(decision.decision_id for decision in decisions if decision.kind == "import")
    blocked = tuple(decision.decision_id for decision in decisions if decision.kind == "blocked")
    return {
        "status": "passed" if not missing_reason_ids else "needs_attention",
        "missing_reason_ids": missing_reason_ids,
        "paid_generation_count": len(paid_generation),
        "free_generation_count": len(free_generation),
        "import_count": len(imported),
        "blocked_count": len(blocked),
        "cost_risk": "paid_generation" if paid_generation else "none",
    }


def _resolve_project_path(context: PipelineContext, value: str) -> Path:
    path = Path(value)
    if path.is_absolute():
        return path
    return context.project.root / path


def _force_regenerate_enabled(settings: dict[str, Any], request: AssetRequest | None = None) -> bool:
    if request is not None and request.metadata.get("force_regenerate") is True:
        return True
    value = settings.get("force_regenerate_assets") or settings.get("force_regenerate")
    if isinstance(value, bool):
        return value
    if isinstance(value, (list, tuple)) and request is not None:
        return request.request_id in value
    return False


def _provider_for_kind(settings: dict[str, Any], kind: str) -> str | None:
    generation = settings.get("generation")
    if not isinstance(generation, dict):
        return None
    section = generation.get(kind)
    if not isinstance(section, dict) and kind in {"image", "video"}:
        section = generation.get("visual")
    if isinstance(section, dict):
        provider = section.get("provider")
        return str(provider) if provider else None
    return None


def _estimated_cost(settings: dict[str, Any], request: AssetRequest) -> float | None:
    costs = settings.get("estimated_asset_costs")
    if not isinstance(costs, dict):
        costs = settings.get("asset_costs") if isinstance(settings.get("asset_costs"), dict) else {}
    value = costs.get(request.kind) if isinstance(costs, dict) else None
    if isinstance(value, (int, float)):
        return float(value)
    generation = settings.get("generation")
    if isinstance(generation, dict):
        section = generation.get(request.kind)
        if isinstance(section, dict) and isinstance(section.get("estimated_cost"), (int, float)):
            return float(section["estimated_cost"])
    return 0.0


def _asset_budget(settings: dict[str, Any]) -> dict[str, Any]:
    raw = settings.get("asset_budget")
    if not isinstance(raw, dict):
        raw = settings.get("cost_budget") if isinstance(settings.get("cost_budget"), dict) else {}
    max_paid_cost = _float_or_none(_first_present(raw, "max_paid_cost", "max_asset_cost", fallback=settings.get("max_asset_paid_cost")))
    max_paid_generations = _int_or_none(
        _first_present(raw, "max_paid_generations", "max_generation_count", fallback=settings.get("max_paid_asset_generations"))
    )
    enabled = max_paid_cost is not None or max_paid_generations is not None
    warn_only = raw.get("warn_only") is True
    enforce = raw.get("enforce", True) is not False and not warn_only
    return {
        "enabled": enabled,
        "enforce": enforce,
        "warn_only": warn_only,
        "max_paid_cost": max_paid_cost,
        "max_paid_generations": max_paid_generations,
    }


def _budget_summary(settings: dict[str, Any], decisions: list[AssetDecision]) -> dict[str, Any]:
    budget = _asset_budget(settings)
    paid_generation_decisions = tuple(
        decision for decision in decisions if decision.kind == "generate" and (decision.estimated_cost or 0.0) > 0
    )
    blocked_by_budget = tuple(
        decision.decision_id
        for decision in decisions
        if decision.kind == "blocked" and decision.metadata.get("blocked_reason") == "asset_budget_exceeded"
    )
    estimated_paid_cost = round(sum(decision.estimated_cost or 0.0 for decision in paid_generation_decisions), 4)
    over_warn_cost = budget["max_paid_cost"] is not None and estimated_paid_cost > budget["max_paid_cost"]
    over_warn_count = budget["max_paid_generations"] is not None and len(paid_generation_decisions) > budget["max_paid_generations"]
    return {
        **budget,
        "estimated_paid_cost": estimated_paid_cost,
        "paid_generation_count": len(paid_generation_decisions),
        "blocked_by_budget_count": len(blocked_by_budget),
        "blocked_by_budget_ids": blocked_by_budget,
        "status": "blocked" if blocked_by_budget else "warning" if (over_warn_cost or over_warn_count) else "ok",
    }


def _decision_summary(decisions: list[AssetDecision]) -> tuple[dict[str, Any], ...]:
    return tuple(
        {
            "decision_id": decision.decision_id,
            "request_id": decision.request_id,
            "kind": decision.kind,
            "asset_kind": decision.asset_kind,
            "reason": decision.reason,
            "source_path": decision.source_path,
            "estimated_cost": decision.estimated_cost,
            "provider": decision.provider,
        }
        for decision in decisions
    )


def _decision_counts(decisions: list[AssetDecision]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for decision in decisions:
        counts[decision.kind] = counts.get(decision.kind, 0) + 1
    return counts


def _float_or_none(value: Any) -> float | None:
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            return None
    return None


def _int_or_none(value: Any) -> int | None:
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.isdigit():
        return int(value)
    return None


def _first_present(values: dict[str, Any], *keys: str, fallback: Any = None) -> Any:
    for key in keys:
        if key in values:
            return values[key]
    return fallback
