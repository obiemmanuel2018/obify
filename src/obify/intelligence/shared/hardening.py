from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

import yaml

from obify.intelligence.channel.experiments import load_experiments
from obify.intelligence.shared.io_safety import (
    IntelligenceResourceLimitError,
    read_bounded_bytes,
    read_bounded_text,
)
from obify.intelligence.channel.learning_store import load_strategy_lessons
from obify.intelligence.channel.performance import load_performance_snapshots
from obify.intelligence.strategy.recommendation_queue import (
    load_next_video_queue,
    next_video_queue_path,
)
from obify.storage import ChannelRef


HardeningSeverity = Literal["info", "warning", "error"]


@dataclass(frozen=True)
class IntelligenceLimits:
    max_managed_document_bytes: int = 5_000_000
    max_scanned_files: int = 20_000
    max_snapshots: int = 10_000
    max_experiments: int = 2_000
    max_learning_events: int = 10_000
    max_raw_sync_artifacts: int = 1_000
    max_total_evidence_bytes: int = 2_000_000_000


@dataclass(frozen=True)
class HardeningFinding:
    code: str
    severity: HardeningSeverity
    message: str
    path: str = ""
    remediation: str = ""


@dataclass(frozen=True)
class HardeningAudit:
    channel_id: str
    audited_at: str
    ready: bool
    counts: dict[str, int]
    total_evidence_bytes: int
    findings: tuple[HardeningFinding, ...] = ()


@dataclass(frozen=True)
class FileAction:
    action: str
    source_path: str
    target_path: str = ""
    reason: str = ""
    applied: bool = False


@dataclass(frozen=True)
class MaintenanceResult:
    channel_id: str
    operation: str
    dry_run: bool
    actions: tuple[FileAction, ...] = ()
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class PilotReadinessReport:
    pilot_id: str
    channel_id: str
    generated_at: str
    ready: bool
    mode: str = "dry_run"
    audit: HardeningAudit | None = None
    gates: dict[str, bool] = field(default_factory=dict)
    measurements: dict[str, int] = field(default_factory=dict)
    next_actions: tuple[str, ...] = ()
    report_path: str = ""


class IntelligenceHardeningError(ValueError):
    """Raised when a hardening operation cannot be completed safely."""


def audit_intelligence_channel(
    channel: ChannelRef,
    *,
    limits: IntelligenceLimits | None = None,
    audited_at: str | None = None,
) -> HardeningAudit:
    limits = limits or IntelligenceLimits()
    _validate_limits(limits)
    timestamp = _timestamp(audited_at)
    findings: list[HardeningFinding] = []
    roots = tuple(path for path in (channel.strategy_dir, channel.analytics_dir) if path.exists())
    files = _bounded_files(roots, limits.max_scanned_files, findings, channel)
    total_bytes = 0
    for path in files:
        try:
            if path.is_symlink():
                findings.append(
                    HardeningFinding(
                        code="symlink_in_intelligence_store",
                        severity="error",
                        message="Managed intelligence stores must not contain symbolic links.",
                        path=channel.relative_path(path),
                        remediation="Replace the link with a regular file inside the channel root.",
                    )
                )
                continue
            size = path.stat().st_size
        except OSError as exc:
            findings.append(
                HardeningFinding(
                    code="unreadable_file",
                    severity="error",
                    message=f"Could not inspect managed file: {type(exc).__name__}.",
                    path=channel.relative_path(path),
                )
            )
            continue
        total_bytes += size
        if (
            path.suffix.casefold() in {".yaml", ".yml", ".json"}
            and size > limits.max_managed_document_bytes
        ):
            findings.append(
                HardeningFinding(
                    code="managed_document_too_large",
                    severity="error",
                    message=f"Managed document is {size} bytes; limit is {limits.max_managed_document_bytes}.",
                    path=channel.relative_path(path),
                    remediation="Archive or split the document before loading it into Obify.",
                )
            )
        if path.name.endswith(".tmp"):
            findings.append(
                HardeningFinding(
                    code="interrupted_atomic_write",
                    severity="warning",
                    message="Interrupted atomic-write artifact found.",
                    path=channel.relative_path(path),
                    remediation="Run `obify strategy recover <channel>` and review its dry-run plan.",
                )
            )
        if size <= limits.max_managed_document_bytes and path.suffix.casefold() in {
            ".yaml",
            ".yml",
            ".json",
        }:
            _scan_secret_markers(channel, path, findings)

    if total_bytes > limits.max_total_evidence_bytes:
        findings.append(
            HardeningFinding(
                code="evidence_store_too_large",
                severity="error",
                message=f"Evidence store is {total_bytes} bytes; limit is {limits.max_total_evidence_bytes}.",
                path=channel.relative_path(channel.analytics_dir),
                remediation="Archive old raw API responses before continuing.",
            )
        )

    snapshots = _safe_load(
        "performance snapshots", lambda: load_performance_snapshots(channel), findings
    )
    experiments = _safe_load("experiment registry", lambda: load_experiments(channel), findings)
    lessons = _safe_load("lesson store", lambda: load_strategy_lessons(channel), findings)
    queue = _safe_load("recommendation queue", lambda: load_next_video_queue(channel), findings)
    counts = {
        "files": len(files),
        "snapshots": len(snapshots or ()),
        "experiments": len(experiments.experiments) if experiments else 0,
        "learning_events": _bounded_count(
            channel.learning_events_dir, "*.json", limits.max_learning_events + 1
        ),
        "raw_sync_artifacts": _bounded_count(
            channel.analytics_api_raw_dir, "response.json", limits.max_raw_sync_artifacts + 1
        ),
        "lessons": len(lessons.lessons) if lessons else 0,
        "queue_opportunities": len(queue.opportunities) if queue else 0,
    }
    _check_count(findings, "snapshots", counts["snapshots"], limits.max_snapshots)
    _check_count(findings, "experiments", counts["experiments"], limits.max_experiments)
    _check_count(findings, "learning events", counts["learning_events"], limits.max_learning_events)
    _check_count(
        findings, "raw sync artifacts", counts["raw_sync_artifacts"], limits.max_raw_sync_artifacts
    )
    return HardeningAudit(
        channel_id=channel.channel_id,
        audited_at=timestamp,
        ready=not any(item.severity == "error" for item in findings),
        counts=counts,
        total_evidence_bytes=total_bytes,
        findings=tuple(findings),
    )


def migrate_intelligence_documents(
    channel: ChannelRef,
    *,
    apply: bool = False,
) -> MaintenanceResult:
    actions: list[FileAction] = []
    warnings: list[str] = []
    for path in _managed_versioned_documents(channel):
        if not path.exists():
            continue
        raw = _read_yaml_mapping(path)
        schema = raw.get("schema_version")
        version = raw.get("document_version")
        if schema not in {None, 1}:
            warnings.append(
                f"Unsupported schema_version {schema!r} at {channel.relative_path(path)}."
            )
            continue
        if version is not None and (
            not isinstance(version, int) or isinstance(version, bool) or version < 1
        ):
            warnings.append(f"Invalid document_version at {channel.relative_path(path)}.")
            continue
        if schema == 1 and version is not None:
            continue
        migrated = dict(raw)
        migrated["schema_version"] = 1
        migrated["document_version"] = version or 1
        backup = (
            channel.analytics_dir
            / "migrations"
            / (
                _slug(channel.relative_path(path))
                + f".{_sha256(read_bounded_bytes(path))[:12]}.yaml"
            )
        )
        if apply:
            backup.parent.mkdir(parents=True, exist_ok=True)
            if not backup.exists():
                backup.write_bytes(read_bounded_bytes(path))
            _write_yaml_atomic(path, migrated)
        actions.append(
            FileAction(
                action="add_schema_metadata",
                source_path=channel.relative_path(path),
                target_path=channel.relative_path(backup),
                reason="Legacy managed document omitted schema_version or document_version.",
                applied=apply,
            )
        )
    return MaintenanceResult(
        channel_id=channel.channel_id,
        operation="migrate",
        dry_run=not apply,
        actions=tuple(actions),
        warnings=tuple(warnings),
    )


def recover_intelligence_store(
    channel: ChannelRef,
    *,
    apply: bool = False,
) -> MaintenanceResult:
    actions: list[FileAction] = []
    warnings: list[str] = []
    recovery_root = channel.analytics_dir / "recovery" / _timestamp_slug()
    roots = tuple(path for path in (channel.strategy_dir, channel.analytics_dir) if path.exists())
    recovery_directory = channel.analytics_dir / "recovery"
    temporary_files = sorted(
        path
        for root in roots
        for path in root.rglob("*.tmp")
        if recovery_directory not in path.parents
    )
    for temporary in temporary_files:
        target = temporary.with_suffix("")
        if target.exists():
            quarantine = recovery_root / "interrupted" / _relative_under_channel(channel, temporary)
            if apply:
                _move_to_quarantine(temporary, quarantine)
            actions.append(
                FileAction(
                    action="quarantine_interrupted_write",
                    source_path=channel.relative_path(temporary),
                    target_path=channel.relative_path(quarantine),
                    reason="The completed primary document already exists.",
                    applied=apply,
                )
            )
        elif _valid_structured_file(temporary):
            if apply:
                target.parent.mkdir(parents=True, exist_ok=True)
                temporary.replace(target)
            actions.append(
                FileAction(
                    action="complete_interrupted_write",
                    source_path=channel.relative_path(temporary),
                    target_path=channel.relative_path(target),
                    reason="The primary document is missing and the temporary document parses successfully.",
                    applied=apply,
                )
            )
        else:
            quarantine = (
                recovery_root / "invalid-temporary" / _relative_under_channel(channel, temporary)
            )
            if apply:
                _move_to_quarantine(temporary, quarantine)
            actions.append(
                FileAction(
                    action="quarantine_invalid_temporary",
                    source_path=channel.relative_path(temporary),
                    target_path=channel.relative_path(quarantine),
                    reason="Temporary document is malformed and cannot be promoted.",
                    applied=apply,
                )
            )

    for primary, backups in _recoverable_documents(channel):
        if not primary.exists() or _valid_managed_document(primary, primary):
            continue
        backup = next((item for item in backups if _valid_managed_document(primary, item)), None)
        if backup is None:
            warnings.append(f"No valid backup is available for {channel.relative_path(primary)}.")
            continue
        quarantine = recovery_root / "corrupt-primary" / _relative_under_channel(channel, primary)
        if apply:
            _move_to_quarantine(primary, quarantine)
            primary.parent.mkdir(parents=True, exist_ok=True)
            primary.write_bytes(read_bounded_bytes(backup))
        actions.append(
            FileAction(
                action="restore_validated_backup",
                source_path=channel.relative_path(backup),
                target_path=channel.relative_path(primary),
                reason=f"Malformed primary was quarantined at {channel.relative_path(quarantine)}.",
                applied=apply,
            )
        )
    return MaintenanceResult(
        channel_id=channel.channel_id,
        operation="recover",
        dry_run=not apply,
        actions=tuple(actions),
        warnings=tuple(warnings),
    )


def build_pilot_readiness_report(
    channel: ChannelRef,
    *,
    generated_at: str | None = None,
    persist: bool = True,
    limits: IntelligenceLimits | None = None,
) -> PilotReadinessReport:
    timestamp = _timestamp(generated_at)
    audit = audit_intelligence_channel(channel, limits=limits, audited_at=timestamp)
    experiments = _optional_pilot_load(lambda: load_experiments(channel))
    lessons = _optional_pilot_load(lambda: load_strategy_lessons(channel))
    snapshots = _optional_pilot_load(lambda: load_performance_snapshots(channel)) or ()
    accepted = sum(item.status == "accepted" for item in lessons.lessons) if lessons else 0
    concluded = (
        sum(item.status == "concluded" for item in experiments.experiments) if experiments else 0
    )
    gates = {
        "channel_strategy_present": channel.default_strategy_path.exists(),
        "hardening_audit_clean": audit.ready,
        "comparable_evidence_present": len(snapshots) >= 2,
        "human_promotion_policy_preserved": all(
            item.metadata.get("promotion_policy") in {None, "human_only"}
            for item in (lessons.lessons if lessons else ())
        ),
        "production_remains_independent": True,
    }
    ready = all(gates.values())
    measurements = {
        "snapshots": len(snapshots),
        "experiments": len(experiments.experiments) if experiments else 0,
        "concluded_experiments": concluded,
        "lessons": len(lessons.lessons) if lessons else 0,
        "accepted_lessons": accepted,
        "audit_findings": len(audit.findings),
    }
    next_actions = tuple(
        action
        for condition, action in (
            (not gates["channel_strategy_present"], "Create and validate channel strategy memory."),
            (
                not gates["hardening_audit_clean"],
                "Resolve hardening audit errors before the pilot.",
            ),
            (
                not gates["comparable_evidence_present"],
                "Import at least two same-window performance snapshots.",
            ),
            (
                concluded == 0,
                "Run one controlled experiment and conclude it against a comparable baseline.",
            ),
            (
                accepted == 0,
                "Review candidate lessons; accept only evidence-backed rules worth reusing.",
            ),
        )
        if condition
    )
    identity = {
        "channel_id": channel.channel_id,
        "generated_at": timestamp,
        "gates": gates,
        "measurements": measurements,
    }
    pilot_id = f"pilot-{_sha256(json.dumps(identity, sort_keys=True).encode())[:16]}"
    report_path = channel.analytics_dir / "pilots" / f"{pilot_id}.json"
    report = PilotReadinessReport(
        pilot_id=pilot_id,
        channel_id=channel.channel_id,
        generated_at=timestamp,
        ready=ready,
        audit=audit,
        gates=gates,
        measurements=measurements,
        next_actions=next_actions,
        report_path=channel.relative_path(report_path),
    )
    if persist:
        _write_json_atomic(report_path, asdict(report))
    return report


def _optional_pilot_load(loader):
    try:
        return loader()
    except Exception:
        return None


def _managed_versioned_documents(channel: ChannelRef) -> tuple[Path, ...]:
    return (
        channel.strategy_lessons_path,
        channel.experiments_path,
        next_video_queue_path(channel),
    )


def _recoverable_documents(channel: ChannelRef) -> tuple[tuple[Path, tuple[Path, ...]], ...]:
    analytics_history = channel.analytics_dir / "history"
    strategy_history = channel.strategy_dir / "history"
    return (
        (
            channel.strategy_lessons_path,
            _newest_backups(analytics_history.glob("lessons.v*.yaml")),
        ),
        (
            channel.experiments_path,
            _newest_backups(analytics_history.glob("experiments.v*.yaml")),
        ),
        (
            next_video_queue_path(channel),
            _newest_backups(strategy_history.glob("next-video-queue.v*.yaml")),
        ),
    )


def _newest_backups(paths) -> tuple[Path, ...]:
    def version(path: Path) -> int:
        match = re.search(r"\.v(\d+)\.", path.name)
        return int(match.group(1)) if match else 0

    return tuple(sorted(paths, key=lambda path: (version(path), path.name), reverse=True))


def _scan_secret_markers(
    channel: ChannelRef,
    path: Path,
    findings: list[HardeningFinding],
) -> None:
    try:
        text = read_bounded_text(path)
    except (OSError, UnicodeError):
        return
    pattern = re.compile(
        r"(?im)[\"']?(refresh_token|access_token|client_secret|client_secret_file)[\"']?\s*[:=]"
    )
    if pattern.search(text):
        findings.append(
            HardeningFinding(
                code="credential_material_in_project",
                severity="error",
                message="Credential-like material is stored inside channel intelligence artifacts.",
                path=channel.relative_path(path),
                remediation="Remove it, rotate the credential, and reconnect through the OS keyring.",
            )
        )


def _safe_load(label: str, loader, findings: list[HardeningFinding]):
    try:
        return loader()
    except Exception as exc:
        findings.append(
            HardeningFinding(
                code="managed_document_invalid",
                severity="error",
                message=f"Could not load {label}: {type(exc).__name__}.",
                remediation="Run the recovery dry-run and restore only a validated archived version.",
            )
        )
        return None


def _bounded_files(
    roots: tuple[Path, ...],
    limit: int,
    findings: list[HardeningFinding],
    channel: ChannelRef,
) -> tuple[Path, ...]:
    files: list[Path] = []
    for root in roots:
        for path in root.rglob("*"):
            if path.is_file() or path.is_symlink():
                files.append(path)
                if len(files) > limit:
                    findings.append(
                        HardeningFinding(
                            code="managed_file_limit_exceeded",
                            severity="error",
                            message=f"Managed store exceeds the scan limit of {limit} files.",
                            path=channel.relative_path(root),
                            remediation="Archive old evidence before running intelligence workflows.",
                        )
                    )
                    return tuple(files)
    return tuple(files)


def _bounded_count(directory: Path, pattern: str, limit: int) -> int:
    if not directory.exists():
        return 0
    count = 0
    for _ in directory.rglob(pattern):
        count += 1
        if count >= limit:
            break
    return count


def _check_count(
    findings: list[HardeningFinding],
    label: str,
    count: int,
    limit: int,
) -> None:
    if count > limit:
        findings.append(
            HardeningFinding(
                code="resource_limit_exceeded",
                severity="error",
                message=f"{label.title()} count {count} exceeds limit {limit}.",
                remediation="Archive older evidence before continuing.",
            )
        )


def _read_yaml_mapping(path: Path) -> dict[str, Any]:
    try:
        raw = yaml.safe_load(read_bounded_text(path))
    except (IntelligenceResourceLimitError, yaml.YAMLError) as exc:
        raise IntelligenceHardeningError(f"Could not parse {path}: {type(exc).__name__}.") from exc
    if not isinstance(raw, dict):
        raise IntelligenceHardeningError(f"{path} must contain a YAML mapping.")
    return raw


def _valid_managed_document(primary: Path, candidate: Path) -> bool:
    try:
        raw = yaml.safe_load(read_bounded_text(candidate))
    except (IntelligenceResourceLimitError, yaml.YAMLError):
        return False
    if not isinstance(raw, dict):
        return False
    schema = raw.get("schema_version", 1)
    version = raw.get("document_version", 1)
    if schema != 1 or not isinstance(version, int) or isinstance(version, bool) or version < 1:
        return False
    if primary.name == "lessons.yaml":
        return isinstance(raw.get("lessons"), list)
    if primary.name == "experiments.yaml":
        return isinstance(raw.get("experiments"), list)
    if primary.name == "next-video-queue.yaml":
        return isinstance(raw.get("opportunities"), list)
    return False


def _valid_structured_file(path: Path) -> bool:
    try:
        text = read_bounded_text(path)
        raw = json.loads(text) if _structured_suffix(path) == ".json" else yaml.safe_load(text)
    except (
        OSError,
        UnicodeError,
        json.JSONDecodeError,
        yaml.YAMLError,
        IntelligenceResourceLimitError,
    ):
        return False
    return isinstance(raw, dict)


def _structured_suffix(path: Path) -> str:
    without_tmp = path.with_suffix("") if path.suffix == ".tmp" else path
    return without_tmp.suffix.casefold()


def _move_to_quarantine(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    source.replace(target)


def _relative_under_channel(channel: ChannelRef, path: Path) -> Path:
    try:
        return path.resolve().relative_to(channel.root.resolve())
    except ValueError as exc:
        raise IntelligenceHardeningError(f"Recovery path escaped channel root: {path}.") from exc


def _write_yaml_atomic(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")
    temporary.replace(path)


def _write_json_atomic(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    encoded = json.dumps(payload, indent=2, sort_keys=True) + "\n"
    if path.exists() and read_bounded_text(path) == encoded:
        return
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(encoded, encoding="utf-8")
    temporary.replace(path)


def _validate_limits(limits: IntelligenceLimits) -> None:
    if any(value < 1 for value in asdict(limits).values()):
        raise IntelligenceHardeningError("All intelligence resource limits must be positive.")


def _timestamp(value: str | None = None) -> str:
    if value:
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise IntelligenceHardeningError("Timestamp must use ISO 8601.") from exc
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
    else:
        parsed = datetime.now(timezone.utc)
    return parsed.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _timestamp_slug() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _slug(value: str) -> str:
    return re.sub(r"[^a-zA-Z0-9._-]+", "-", value.strip()).strip("-._").lower()


def _sha256(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()
