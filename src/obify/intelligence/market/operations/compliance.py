from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import yaml

from obify.domain.market_intelligence import (
    DerivedMetricsApproval,
    MarketAnalysisAccess,
)
from obify.intelligence.shared.io_safety import IntelligenceResourceLimitError, read_bounded_bytes


SUPPORTED_SCHEMA_VERSION = 1
APPROVAL_STATUSES = {"active", "suspended", "revoked"}


class MarketComplianceError(ValueError):
    """Raised when market analysis would cross an unapproved data boundary."""


def resolve_market_analysis_access(
    approval_path: Path | None,
    *,
    as_of: date | None = None,
) -> MarketAnalysisAccess:
    """Resolve catalog or approved mode without silently enabling derived analysis."""

    if approval_path is None:
        return MarketAnalysisAccess(
            mode="catalog",
            reason="No derived-metrics approval record is configured.",
        )
    approval = load_derived_metrics_approval(approval_path)
    today = as_of or date.today()
    effective = date.fromisoformat(approval.effective_date)
    if approval.status != "active":
        return MarketAnalysisAccess(
            mode="catalog",
            reason=f"Approval {approval.approval_id} is {approval.status}.",
            approval=approval,
        )
    if effective > today:
        return MarketAnalysisAccess(
            mode="catalog",
            reason=f"Approval {approval.approval_id} is not effective until {approval.effective_date}.",
            approval=approval,
        )
    return MarketAnalysisAccess(
        mode="approved_analytics",
        reason=f"Active approval record {approval.approval_id} permits configured metric families.",
        approval=approval,
    )


def require_approved_market_analysis(
    access: MarketAnalysisAccess,
    *,
    metric_family: str,
) -> DerivedMetricsApproval:
    """Return the approval only when the requested derived analysis is permitted."""

    approval = access.approval
    if access.mode != "approved_analytics" or approval is None:
        raise MarketComplianceError(
            f"Derived market metric {metric_family!r} is unavailable in catalog mode: {access.reason}"
        )
    if metric_family not in approval.approved_metric_families:
        raise MarketComplianceError(
            f"Approval {approval.approval_id} does not permit metric family {metric_family!r}."
        )
    return approval


def load_derived_metrics_approval(path: Path) -> DerivedMetricsApproval:
    if not path.exists():
        raise MarketComplianceError(
            f"Configured derived-metrics approval record is missing: {path}"
        )
    try:
        source = read_bounded_bytes(path)
        raw = yaml.safe_load(source.decode("utf-8"))
    except (IntelligenceResourceLimitError, UnicodeError, yaml.YAMLError) as exc:
        raise MarketComplianceError(f"Could not read approval record {path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise MarketComplianceError(f"{path} must contain a YAML mapping.")
    return _parse_approval(raw, path=path)


def _parse_approval(raw: dict[str, Any], *, path: Path) -> DerivedMetricsApproval:
    supported = {
        "schema_version",
        "approval_id",
        "api_project_id",
        "approved_use_case",
        "effective_date",
        "policy_version",
        "source_reference",
        "approved_metric_families",
        "statistical_retention_days",
        "metadata_refresh_days",
        "status",
    }
    unknown = sorted(set(raw) - supported)
    if unknown:
        raise MarketComplianceError(f"{path} contains unsupported key(s): {', '.join(unknown)}")
    schema_version = _integer(raw.get("schema_version", 1), "schema_version", path)
    if schema_version != SUPPORTED_SCHEMA_VERSION:
        raise MarketComplianceError(
            f"{path}: unsupported schema_version {schema_version}; expected {SUPPORTED_SCHEMA_VERSION}."
        )
    status = _text(raw.get("status", "active"), "status", path).casefold()
    if status not in APPROVAL_STATUSES:
        raise MarketComplianceError(f"{path}: status must be active, suspended, or revoked.")
    effective_date = _iso_date(raw.get("effective_date"), "effective_date", path)
    metric_families = _text_tuple(
        raw.get("approved_metric_families"), "approved_metric_families", path
    )
    if not metric_families:
        raise MarketComplianceError(f"{path}: approved_metric_families cannot be empty.")
    statistical_retention = _integer(
        raw.get("statistical_retention_days"), "statistical_retention_days", path
    )
    if not 1 <= statistical_retention <= 1_095:
        raise MarketComplianceError(
            f"{path}: statistical_retention_days must be between 1 and 1095."
        )
    metadata_refresh = _integer(raw.get("metadata_refresh_days"), "metadata_refresh_days", path)
    if not 1 <= metadata_refresh <= 30:
        raise MarketComplianceError(f"{path}: metadata_refresh_days must be between 1 and 30.")
    return DerivedMetricsApproval(
        schema_version=schema_version,
        approval_id=_text(raw.get("approval_id"), "approval_id", path),
        api_project_id=_text(raw.get("api_project_id"), "api_project_id", path),
        approved_use_case=_text(raw.get("approved_use_case"), "approved_use_case", path),
        effective_date=effective_date,
        policy_version=_text(raw.get("policy_version"), "policy_version", path),
        source_reference=_text(raw.get("source_reference"), "source_reference", path),
        approved_metric_families=metric_families,
        statistical_retention_days=statistical_retention,
        metadata_refresh_days=metadata_refresh,
        status=status,
    )


def _text_tuple(value: Any, field: str, path: Path) -> tuple[str, ...]:
    if not isinstance(value, list):
        raise MarketComplianceError(f"{path}: {field} must be a list.")
    result: list[str] = []
    seen: set[str] = set()
    for index, item in enumerate(value):
        text = _text(item, f"{field}[{index}]", path)
        if text not in seen:
            seen.add(text)
            result.append(text)
    return tuple(result)


def _iso_date(value: Any, field: str, path: Path) -> str:
    if isinstance(value, date):
        return value.isoformat()
    text = _text(value, field, path)
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError as exc:
        raise MarketComplianceError(f"{path}: {field} must use YYYY-MM-DD.") from exc


def _text(value: Any, field: str, path: Path) -> str:
    if not isinstance(value, str) or not value.strip():
        raise MarketComplianceError(f"{path}: {field} must be a non-empty string.")
    return value.strip()


def _integer(value: Any, field: str, path: Path) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        raise MarketComplianceError(f"{path}: {field} must be an integer.")
    return value
