from __future__ import annotations

import hashlib
import json
import shutil
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from obify.domain.market_intelligence import MarketProfile
from obify.domain.market_operations import (
    MarketCleanupAction,
    MarketCleanupReport,
    MarketOperationsAlert,
    MarketOperationsEvent,
    MarketOperationsPolicy,
    MarketOperationsStatus,
    MarketQuotaUsage,
    MarketRefreshJob,
    MarketWatchEntry,
)
from obify.intelligence.shared.io_safety import IntelligenceResourceLimitError, read_bounded_text
from obify.intelligence.market.operations.compliance import (
    MarketComplianceError,
    resolve_market_analysis_access,
)
from obify.intelligence.market.analysis.decision_store import (
    current_market_decision_path,
    market_decision_store_root,
)
from obify.intelligence.market.analysis.evidence_store import current_market_evidence_map_path
from obify.intelligence.market.operations.store import market_watch_entry_id
from obify.intelligence.market.analysis.signal_store import (
    current_market_signal_set_path,
    market_signal_store_root,
)
from obify.intelligence.market.collection.store import (
    MarketStoreError,
    load_market_catalog,
    market_store_paths,
)
from obify.intelligence.market.operations.validation_store import (
    current_market_replay_path,
    market_validation_root,
)
from obify.storage import ChannelRef


MARKET_OPERATIONS_VERSION = "market-operations-v1"


class MarketOperationsError(ValueError):
    """Raised when operational market controls cannot be evaluated safely."""


def default_market_operations_policy(channel_id: str) -> MarketOperationsPolicy:
    return MarketOperationsPolicy(channel_id=channel_id)


def configure_market_operations_policy(
    current: MarketOperationsPolicy | None,
    *,
    channel_id: str,
    scheduling_enabled: bool | None = None,
    refresh_interval_hours: int | None = None,
    daily_search_request_budget: int | None = None,
    daily_data_request_budget: int | None = None,
    automatic_expiry_cleanup_enabled: bool | None = None,
) -> MarketOperationsPolicy:
    base = current or default_market_operations_policy(channel_id)
    if base.channel_id != channel_id:
        raise MarketOperationsError("Market operations policy belongs to another channel.")
    return replace(
        base,
        scheduling_enabled=(
            base.scheduling_enabled if scheduling_enabled is None else scheduling_enabled
        ),
        refresh_interval_hours=(
            base.refresh_interval_hours if refresh_interval_hours is None else refresh_interval_hours
        ),
        daily_search_request_budget=(
            base.daily_search_request_budget
            if daily_search_request_budget is None
            else daily_search_request_budget
        ),
        daily_data_request_budget=(
            base.daily_data_request_budget
            if daily_data_request_budget is None
            else daily_data_request_budget
        ),
        automatic_expiry_cleanup_enabled=(
            base.automatic_expiry_cleanup_enabled
            if automatic_expiry_cleanup_enabled is None
            else automatic_expiry_cleanup_enabled
        ),
        document_version=base.document_version + (1 if current is not None else 0),
    )


def set_market_watch_entry(
    policy: MarketOperationsPolicy,
    *,
    kind: str,
    value: str,
    enabled: bool,
) -> MarketOperationsPolicy:
    if kind not in {"topic", "query", "channel"}:
        raise MarketOperationsError("Market watch kind must be topic, query, or channel.")
    text = value.strip()
    if not text:
        raise MarketOperationsError("Market watch values cannot be empty.")
    entry_id = market_watch_entry_id(kind, text)
    entry = MarketWatchEntry(entry_id=entry_id, kind=kind, value=text, enabled=enabled)
    entries = {item.entry_id: item for item in policy.watchlist}
    entries[entry_id] = entry
    return replace(
        policy,
        watchlist=tuple(sorted(entries.values(), key=lambda item: item.entry_id)),
        document_version=policy.document_version + 1,
    )


def apply_market_watchlist(
    profile: MarketProfile,
    policy: MarketOperationsPolicy,
) -> MarketProfile:
    if profile.channel_id != policy.channel_id:
        raise MarketOperationsError("Market profile and operations policy channels differ.")
    enabled = tuple(item for item in policy.watchlist if item.enabled)
    topics = tuple(dict.fromkeys((*profile.seed_topics, *(item.value for item in enabled if item.kind == "topic"))))
    queries = tuple(dict.fromkeys((*profile.seed_queries, *(item.value for item in enabled if item.kind == "query"))))
    channels = tuple(
        dict.fromkeys(
            (*profile.tracked_channel_ids, *(item.value for item in enabled if item.kind == "channel"))
        )
    )
    return replace(
        profile,
        seed_topics=topics,
        seed_queries=queries,
        tracked_channel_ids=channels,
    )


def build_market_operations_status(
    channel: ChannelRef,
    policy: MarketOperationsPolicy | None,
    *,
    approval_path: Path | None,
    estimated_search_requests: int = 0,
    estimated_data_requests: int = 0,
    as_of: str | None = None,
) -> MarketOperationsStatus:
    evaluated = _timestamp(as_of)
    moment = _moment(evaluated)
    effective = policy or default_market_operations_policy(channel.channel_id)
    if effective.channel_id != channel.channel_id:
        raise MarketOperationsError("Market operations policy channel mismatch.")
    catalog = load_market_catalog(channel)
    usage = _quota_usage(channel, effective, utc_date=moment.date())
    alerts: list[MarketOperationsAlert] = []
    if policy is None:
        alerts.append(
            _alert(
                "operations_policy_absent",
                "info",
                "No market operations policy exists; scheduled refresh is disabled.",
                f"Run: obify strategy market-ops configure {channel.channel_id}",
            )
        )
    generated = _moment(catalog.generated_at) if catalog is not None else None
    expires = _moment(catalog.expires_at) if catalog is not None else None
    interval_due = generated + timedelta(hours=effective.refresh_interval_hours) if generated else None
    due_at = min(item for item in (interval_due, expires) if item is not None) if catalog else None
    refresh_due = catalog is None or (due_at is not None and moment >= due_at)
    if catalog is None:
        alerts.append(
            _alert(
                "market_catalog_missing",
                "warning",
                "No public market catalog exists for this channel.",
                f"Run: obify discover market {channel.channel_id} --refresh",
            )
        )
    elif expires is not None and moment >= expires:
        alerts.append(
            _alert(
                "market_catalog_expired",
                "error",
                "The current public market catalog is expired.",
                "Refresh or prune the expired catalog before making a market recommendation.",
            )
        )
    if not effective.scheduling_enabled:
        alerts.append(
            _alert(
                "scheduled_refresh_disabled",
                "info",
                "Scheduled public-market refresh is disabled.",
                "Enable it explicitly only when an external scheduler will invoke market-ops run.",
            )
        )
    if usage.search_requests >= int(usage.search_request_budget * 0.8):
        alerts.append(
            _alert(
                "search_budget_high",
                "warning",
                "Daily public search-request use is at least 80 percent of budget.",
                "Wait for the next UTC day or increase the explicit operations budget.",
            )
        )
    if usage.data_requests >= int(usage.data_request_budget * 0.8):
        alerts.append(
            _alert(
                "data_budget_high",
                "warning",
                "Daily public data-request use is at least 80 percent of budget.",
                "Wait for the next UTC day or increase the explicit operations budget.",
            )
        )
    access, compliance_alerts = _approval_status(
        catalog,
        approval_path=approval_path,
        as_of=moment.date(),
    )
    alerts.extend(compliance_alerts)
    alerts.extend(_derived_artifact_alerts(channel, moment=moment))
    remaining_search = max(0, effective.daily_search_request_budget - usage.search_requests)
    remaining_data = max(0, effective.daily_data_request_budget - usage.data_requests)
    blocking_codes = {
        "approval_record_invalid",
        "approval_inactive_for_catalog",
        "approval_id_drift",
        "api_project_drift",
        "policy_version_drift",
    }
    blocking = any(item.code in blocking_codes for item in alerts)
    if not effective.scheduling_enabled:
        job_status = "disabled"
        reason = "Scheduled refresh is disabled by policy."
    elif not refresh_due:
        job_status = "not_due"
        reason = "The current catalog is still within its refresh interval."
    elif estimated_search_requests > remaining_search or estimated_data_requests > remaining_data:
        job_status = "blocked"
        reason = "The planned scan would exceed the remaining daily operations budget."
    elif blocking and catalog is not None:
        job_status = "blocked"
        reason = "Operational audit errors must be resolved before scheduled refresh."
    else:
        job_status = "ready"
        reason = "A scan-only public-market refresh is due and within budget."
    job = MarketRefreshJob(
        job_id="market-refresh-job-" + _hash_parts(
            channel.channel_id,
            evaluated,
            catalog.scan_id if catalog is not None else "none",
            str(estimated_search_requests),
            str(estimated_data_requests),
        )[:24],
        channel_id=channel.channel_id,
        status=job_status,
        reason=reason,
        due_at=_iso(due_at) if due_at is not None else None,
        evaluated_at=evaluated,
        estimated_search_requests=estimated_search_requests,
        estimated_data_requests=estimated_data_requests,
        remaining_search_budget=remaining_search,
        remaining_data_budget=remaining_data,
        scheduling_enabled=effective.scheduling_enabled,
    )
    approval = access.approval
    status_id = "market-ops-status-" + _hash_parts(
        channel.channel_id,
        evaluated,
        job.job_id,
        *(item.code for item in alerts),
    )[:24]
    return MarketOperationsStatus(
        status_id=status_id,
        channel_id=channel.channel_id,
        evaluated_at=evaluated,
        policy_present=policy is not None,
        scheduling_enabled=effective.scheduling_enabled,
        automatic_expiry_cleanup_enabled=effective.automatic_expiry_cleanup_enabled,
        current_scan_id=catalog.scan_id if catalog is not None else None,
        current_catalog_generated_at=catalog.generated_at if catalog is not None else None,
        current_catalog_expires_at=catalog.expires_at if catalog is not None else None,
        refresh_due=refresh_due,
        approval_mode=access.mode,
        approval_id=approval.approval_id if approval is not None else None,
        approval_status=approval.status if approval is not None else None,
        policy_version=approval.policy_version if approval is not None else None,
        quota=usage,
        alerts=tuple(alerts),
        refresh_job=job,
        watchlist_count=len(effective.watchlist),
        enabled_watchlist_count=sum(item.enabled for item in effective.watchlist),
    )


def cleanup_expired_market_data(
    channel: ChannelRef,
    *,
    as_of: str | None = None,
    apply: bool = False,
    approval_revoked: bool = False,
) -> MarketCleanupReport:
    evaluated = _timestamp(as_of)
    moment = _moment(evaluated)
    candidates = _cleanup_candidates(channel, moment=moment, approval_revoked=approval_revoked)
    actions = []
    deleted_files = 0
    deleted_directories = 0
    for path, delete_by, reason in candidates:
        action_name = "delete_directory" if path.is_dir() else "delete_file"
        if apply and path.exists():
            _safe_delete(channel, path)
            if action_name == "delete_directory":
                deleted_directories += 1
            else:
                deleted_files += 1
        actions.append(
            MarketCleanupAction(
                action=action_name,
                relative_path=channel.relative_path(path),
                reason=reason,
                delete_by=delete_by,
                applied=apply,
            )
        )
    cleanup_id = "market-cleanup-" + _hash_parts(
        channel.channel_id,
        evaluated,
        "apply" if apply else "dry-run",
        *(item.relative_path for item in actions),
    )[:24]
    return MarketCleanupReport(
        cleanup_id=cleanup_id,
        channel_id=channel.channel_id,
        evaluated_at=evaluated,
        dry_run=not apply,
        actions=tuple(actions),
        deleted_files=deleted_files,
        deleted_directories=deleted_directories,
    )


def build_market_operations_event(
    channel_id: str,
    *,
    action: str,
    mode: str,
    outcome: str,
    occurred_at: str | None = None,
    artifact_ids: tuple[str, ...] = (),
) -> MarketOperationsEvent:
    occurred = _timestamp(occurred_at)
    event_id = "market-ops-event-" + _hash_parts(
        channel_id,
        action,
        mode,
        outcome,
        occurred,
        *artifact_ids,
    )[:24]
    return MarketOperationsEvent(
        event_id=event_id,
        channel_id=channel_id,
        action=action,
        mode=mode,
        occurred_at=occurred,
        outcome=outcome,
        artifact_ids=artifact_ids,
    )


def _quota_usage(
    channel: ChannelRef,
    policy: MarketOperationsPolicy,
    *,
    utc_date: date,
) -> MarketQuotaUsage:
    search_requests = 0
    data_requests = 0
    scans = market_store_paths(channel).scans
    if scans.exists():
        for path in sorted(scans.glob("market-scan-*/manifest.json")):
            payload = _read_json(path)
            started_at = payload.get("started_at")
            if not isinstance(started_at, str) or _moment(started_at).date() != utc_date:
                continue
            search_requests += _non_negative_int(payload.get("search_requests"))
            data_requests += _non_negative_int(payload.get("data_requests"))
    return MarketQuotaUsage(
        utc_date=utc_date.isoformat(),
        search_requests=search_requests,
        search_request_budget=policy.daily_search_request_budget,
        data_requests=data_requests,
        data_request_budget=policy.daily_data_request_budget,
    )


def _approval_status(
    catalog,
    *,
    approval_path: Path | None,
    as_of: date,
):
    alerts = []
    try:
        access = resolve_market_analysis_access(approval_path, as_of=as_of)
    except (MarketComplianceError, OSError, UnicodeError) as exc:
        from obify.domain.market_intelligence import MarketAnalysisAccess

        access = MarketAnalysisAccess(mode="catalog", reason=str(exc))
        alerts.append(
            _alert(
                "approval_record_invalid",
                "error",
                str(exc),
                "Restore a valid approval record or run in catalog-only mode.",
            )
        )
    if catalog is None or catalog.analysis_mode != "approved_analytics":
        return access, tuple(alerts)
    approval = access.approval
    if access.mode != "approved_analytics" or approval is None:
        alerts.append(
            _alert(
                "approval_inactive_for_catalog",
                "error",
                "The current approved-analytics catalog no longer has active approval.",
                "Prune authorized artifacts and refresh in the currently permitted mode.",
            )
        )
        return access, tuple(alerts)
    comparisons = (
        (
            "approval_id_drift",
            catalog.youtube_derived_metrics_approval_id,
            approval.approval_id,
            "approval ID",
        ),
        ("api_project_drift", catalog.youtube_api_project_id, approval.api_project_id, "API project"),
        (
            "policy_version_drift",
            catalog.youtube_policy_version,
            approval.policy_version,
            "policy version",
        ),
    )
    for code, recorded, current, label in comparisons:
        if recorded != current:
            alerts.append(
                _alert(
                    code,
                    "error",
                    f"The current catalog {label} differs from active approval.",
                    "Prune the mismatched catalog and run a newly approved scan.",
                )
            )
    return access, tuple(alerts)


def _derived_artifact_alerts(
    channel: ChannelRef,
    *,
    moment: datetime,
) -> tuple[MarketOperationsAlert, ...]:
    alerts = []
    for label, path in (
        ("market evidence map", current_market_evidence_map_path(channel)),
        ("market signal set", current_market_signal_set_path(channel)),
        ("market decision", current_market_decision_path(channel)),
    ):
        if not path.exists():
            continue
        payload = _read_json(path)
        expires_at = payload.get("expires_at")
        if isinstance(expires_at, str) and _moment(expires_at) <= moment:
            alerts.append(
                _alert(
                    "stale_" + label.replace(" ", "_"),
                    "error",
                    f"The current {label} is stale.",
                    "Refresh upstream evidence before running strategy recommend.",
                )
            )
    return tuple(alerts)


def _cleanup_candidates(
    channel: ChannelRef,
    *,
    moment: datetime,
    approval_revoked: bool,
) -> tuple[tuple[Path, str, str], ...]:
    candidates: dict[Path, tuple[str, str]] = {}
    paths = market_store_paths(channel)
    if paths.scans.exists():
        for catalog_path in sorted(paths.scans.glob("market-scan-*/catalog.json")):
            payload = _read_json(catalog_path)
            delete_by = str(payload.get("expires_at") or "")
            if approval_revoked or (delete_by and _moment(delete_by) <= moment):
                candidates[catalog_path.parent] = (
                    delete_by or _iso(moment),
                    "Approval was revoked." if approval_revoked else "Public evidence retention expired.",
                )
    for root, pattern in (
        (market_signal_store_root(channel) / "runs", "market-signal-set-*.json"),
        (market_decision_store_root(channel) / "runs", "market-decision-*.json"),
        (market_validation_root(channel) / "replays", "market-replay-*.json"),
    ):
        if not root.exists():
            continue
        for path in sorted(root.glob(pattern)):
            payload = _read_json(path)
            delete_by = str(payload.get("delete_by") or payload.get("expires_at") or "")
            if approval_revoked or (delete_by and _moment(delete_by) <= moment):
                candidates[path] = (
                    delete_by or _iso(moment),
                    "Approval was revoked." if approval_revoked else "Derived artifact retention expired.",
                )
    current_files = (
        paths.current,
        paths.expiry_index,
        current_market_evidence_map_path(channel),
        current_market_signal_set_path(channel),
        current_market_decision_path(channel),
        current_market_replay_path(channel),
    )
    for path in current_files:
        if not path.exists():
            continue
        payload = _read_json(path)
        delete_by = str(payload.get("delete_by") or payload.get("expires_at") or "")
        if approval_revoked or (delete_by and _moment(delete_by) <= moment):
            candidates[path] = (
                delete_by or _iso(moment),
                "Approval was revoked." if approval_revoked else "Current pointer is expired.",
            )
    return tuple(
        (path, values[0], values[1])
        for path, values in sorted(candidates.items(), key=lambda item: str(item[0]))
    )


def _safe_delete(channel: ChannelRef, path: Path) -> None:
    resolved = path.resolve()
    allowed_roots = (
        market_store_paths(channel).root.resolve(),
        market_signal_store_root(channel).resolve(),
        market_decision_store_root(channel).resolve(),
        market_validation_root(channel).resolve(),
    )
    if not any(_is_relative_to(resolved, root) and resolved != root for root in allowed_roots):
        raise MarketOperationsError(f"Refusing to delete path outside market stores: {path}")
    if resolved.is_dir():
        shutil.rmtree(resolved)
    else:
        resolved.unlink(missing_ok=True)


def _is_relative_to(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
    except ValueError:
        return False
    return True


def _read_json(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(read_bounded_text(path, max_bytes=100_000_000))
    except (IntelligenceResourceLimitError, OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise MarketStoreError(f"Could not read market operations input {path}: {exc}") from exc
    if not isinstance(payload, dict):
        raise MarketStoreError(f"{path} must contain a JSON object.")
    return payload


def _non_negative_int(value: Any) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else 0


def _alert(
    code: str,
    severity: str,
    message: str,
    remediation: str,
) -> MarketOperationsAlert:
    return MarketOperationsAlert(
        code=code,
        severity=severity,
        message=message,
        remediation=remediation,
    )


def _hash_parts(*parts: str) -> str:
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()


def _timestamp(value: str | None) -> str:
    if value is None:
        return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    return _iso(_moment(value))


def _moment(value: str) -> datetime:
    candidate = value.strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError as exc:
        raise MarketOperationsError("market operations timestamps must use ISO 8601") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
