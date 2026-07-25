from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any, cast

import yaml

from obify.domain.opportunity_preview import (
    OpportunityPreview,
    OpportunityPreviewSet,
    OpportunityPreviewStatus,
    OpportunityThumbnailPreview,
)
from obify.intelligence.shared.io_safety import IntelligenceResourceLimitError, read_bounded_text
from obify.storage import ChannelRef


OPPORTUNITY_PREVIEW_SCHEMA_VERSION = 1


class OpportunityPreviewStoreError(ValueError):
    """Raised when a preview artifact is missing, stale, or malformed."""


def opportunity_preview_path(channel: ChannelRef) -> Path:
    return channel.strategy_dir / "opportunity-previews.yaml"


def load_opportunity_previews(channel: ChannelRef) -> OpportunityPreviewSet | None:
    path = opportunity_preview_path(channel)
    if not path.exists():
        return None
    try:
        raw = yaml.safe_load(read_bounded_text(path, encoding="utf-8"))
    except (IntelligenceResourceLimitError, OSError, UnicodeError, yaml.YAMLError) as exc:
        raise OpportunityPreviewStoreError(f"Could not read {path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise OpportunityPreviewStoreError(f"{path} must contain a YAML mapping.")
    return _preview_set(raw, path=path, fallback_channel_id=channel.channel_id)


def write_opportunity_previews(
    channel: ChannelRef,
    previews: OpportunityPreviewSet,
    *,
    expected_version: int | None = None,
) -> OpportunityPreviewSet:
    path = opportunity_preview_path(channel)
    current_source = path.read_bytes() if path.exists() else None
    current = load_opportunity_previews(channel) if current_source is not None else None
    current_version = current.document_version if current is not None else 0
    if expected_version is not None and expected_version != current_version:
        raise OpportunityPreviewStoreError(
            f"{path} is version {current_version}, not expected version {expected_version}."
        )
    if previews.channel_id != channel.channel_id:
        raise OpportunityPreviewStoreError("preview channel does not match the target channel")
    updated = replace(
        previews,
        schema_version=OPPORTUNITY_PREVIEW_SCHEMA_VERSION,
        document_version=current_version + 1,
    )
    payload = json.loads(json.dumps(asdict(updated), ensure_ascii=False))
    encoded = yaml.safe_dump(payload, sort_keys=False, allow_unicode=True).encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    if current_source is not None:
        history_dir = channel.strategy_dir / "history"
        history_dir.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256(current_source).hexdigest()[:12]
        history_path = history_dir / (f"opportunity-previews.v{current_version}.{digest}.yaml")
        if not history_path.exists():
            history_path.write_bytes(current_source)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_bytes(encoded)
    temporary.replace(path)
    return updated


def _preview_set(
    value: dict[str, Any],
    *,
    path: Path,
    fallback_channel_id: str,
) -> OpportunityPreviewSet:
    try:
        schema_version = int(value.get("schema_version", 1))
        if schema_version != OPPORTUNITY_PREVIEW_SCHEMA_VERSION:
            raise OpportunityPreviewStoreError(
                f"{path}: unsupported schema_version {schema_version}."
            )
        previews = OpportunityPreviewSet(
            channel_id=_text(value.get("channel_id")) or fallback_channel_id,
            queue_document_version=int(value["queue_document_version"]),
            evidence_map_id=_required(value.get("evidence_map_id"), "evidence_map_id"),
            scan_id=_required(value.get("scan_id"), "scan_id"),
            previews=tuple(_preview(item) for item in _list(value.get("previews"), "previews")),
            generated_at=_required(value.get("generated_at"), "generated_at"),
            analysis_version=_required(value.get("analysis_version"), "analysis_version"),
            queue_input_fingerprint=_text(value.get("queue_input_fingerprint")) or "",
            agent_trace=_mapping(value.get("agent_trace")),
            warnings=_strings(value.get("warnings")),
            creator_selection_required=bool(value.get("creator_selection_required", True)),
            selected_opportunity_id=_text(value.get("selected_opportunity_id")),
            schema_version=schema_version,
            document_version=int(value.get("document_version", 1)),
        )
    except OpportunityPreviewStoreError:
        raise
    except (KeyError, TypeError, ValueError) as exc:
        raise OpportunityPreviewStoreError(f"Malformed preview artifact {path}: {exc}") from exc
    if previews.channel_id != fallback_channel_id:
        raise OpportunityPreviewStoreError(f"Preview artifact channel mismatch in {path}.")
    return previews


def _preview(value: Any) -> OpportunityPreview:
    if not isinstance(value, dict):
        raise OpportunityPreviewStoreError("preview entries must be mappings")
    status = _text(value.get("status")) or "ready"
    if status not in {"ready", "needs_review"}:
        raise OpportunityPreviewStoreError(f"unsupported preview status {status!r}")
    confidence = value.get("confidence")
    return OpportunityPreview(
        preview_id=_required(value.get("preview_id"), "preview_id"),
        opportunity_id=_required(value.get("opportunity_id"), "opportunity_id"),
        topic=_required(value.get("topic"), "topic"),
        rank=int(value["rank"]),
        channel_fit=_required(value.get("channel_fit"), "channel_fit"),
        target_viewer=_required(value.get("target_viewer"), "target_viewer"),
        viewer_tension=_required(value.get("viewer_tension"), "viewer_tension"),
        viewer_promise=_required(value.get("viewer_promise"), "viewer_promise"),
        click_trigger=_required(value.get("click_trigger"), "click_trigger"),
        title_directions=_strings(value.get("title_directions")),
        thumbnail_concepts=tuple(
            OpportunityThumbnailPreview(
                overlay_text=_required(item.get("overlay_text"), "overlay_text"),
                visual_direction=_required(item.get("visual_direction"), "visual_direction"),
                title_pairing=_required(item.get("title_pairing"), "title_pairing"),
            )
            for item in _mappings(value.get("thumbnail_concepts"), "thumbnail_concepts")
        ),
        opening_hook=_required(value.get("opening_hook"), "opening_hook"),
        retention_path=_strings(value.get("retention_path")),
        differentiation=_required(value.get("differentiation"), "differentiation"),
        evidence_requirements=_strings(value.get("evidence_requirements")),
        creative_risks=_strings(value.get("creative_risks")),
        unknowns=_strings(value.get("unknowns")),
        selection_case=_required(value.get("selection_case"), "selection_case"),
        selection_risk=_required(value.get("selection_risk"), "selection_risk"),
        source_record_ids=_strings(value.get("source_record_ids")),
        source_urls=_strings(value.get("source_urls")),
        coverage_classification=_required(
            value.get("coverage_classification"), "coverage_classification"
        ),
        coverage_reference_id=_text(value.get("coverage_reference_id")),
        coverage_differentiation_terms=_strings(value.get("coverage_differentiation_terms")),
        confidence=(float(confidence) if confidence is not None else None),
        status=cast(OpportunityPreviewStatus, status),
        metadata=_mapping(value.get("metadata")),
    )


def _required(value: Any, field: str) -> str:
    text = _text(value)
    if not text:
        raise OpportunityPreviewStoreError(f"{field} is required")
    return text


def _text(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    return " ".join(value.split()).strip() or None


def _strings(value: Any) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, list):
        raise OpportunityPreviewStoreError("expected a list of strings")
    return tuple(text for item in value if (text := _text(item)))


def _list(value: Any, field: str) -> list[Any]:
    if not isinstance(value, list):
        raise OpportunityPreviewStoreError(f"{field} must be a list")
    return value


def _mappings(value: Any, field: str) -> tuple[dict[str, Any], ...]:
    items = _list(value, field)
    if any(not isinstance(item, dict) for item in items):
        raise OpportunityPreviewStoreError(f"{field} entries must be mappings")
    return tuple(item for item in items if isinstance(item, dict))


def _mapping(value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise OpportunityPreviewStoreError("expected a mapping")
    return {str(key): _freeze(item) for key, item in value.items()}


def _freeze(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): _freeze(item) for key, item in value.items()}
    if isinstance(value, list):
        return tuple(_freeze(item) for item in value)
    return value
