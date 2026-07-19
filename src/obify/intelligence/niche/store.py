from __future__ import annotations

import json
import os
import re
from dataclasses import asdict
from pathlib import Path
from typing import Any

from obify.domain.niche_discovery import (
    NicheAngle,
    NicheDiscoveryBrief,
    NicheDiscoveryReport,
)
from obify.intelligence.shared.io_safety import IntelligenceResourceLimitError, read_bounded_text


class NicheDiscoveryStoreError(ValueError):
    """Raised when a niche discovery artifact is missing, malformed, or unsafe."""


MAX_NICHE_REPORT_BYTES = 5_000_000
_RUN_ID_RE = re.compile(r"niche-run-[a-f0-9]{16}")


def niche_discovery_run_root(content_root: Path, run_id: str) -> Path:
    if not _RUN_ID_RE.fullmatch(run_id):
        raise NicheDiscoveryStoreError(f"unsafe niche discovery run ID: {run_id!r}")
    return content_root / "niche-discovery" / "runs" / run_id


def write_niche_discovery_report(
    content_root: Path,
    report: NicheDiscoveryReport,
) -> Path:
    run_root = niche_discovery_run_root(content_root, report.run_id)
    report_path = run_root / "report.json"
    payload = asdict(report)
    _write_json_atomic(report_path, payload)
    _write_json_atomic(content_root / "niche-discovery" / "current.json", payload)
    return report_path


def load_niche_discovery_report(
    content_root: Path,
    run_id: str | None = None,
) -> NicheDiscoveryReport | None:
    path = (
        niche_discovery_run_root(content_root, run_id) / "report.json"
        if run_id is not None
        else content_root / "niche-discovery" / "current.json"
    )
    if not path.exists():
        return None
    try:
        value = json.loads(read_bounded_text(path, max_bytes=MAX_NICHE_REPORT_BYTES))
    except (IntelligenceResourceLimitError, OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise NicheDiscoveryStoreError(f"could not read niche report {path}: {exc}") from exc
    return _report_from_mapping(value, path=path)


def _report_from_mapping(value: Any, *, path: Path) -> NicheDiscoveryReport:
    if not isinstance(value, dict):
        raise NicheDiscoveryStoreError(f"{path} must contain a JSON object")
    try:
        brief_value = value["brief"]
        if not isinstance(brief_value, dict):
            raise TypeError("brief must be an object")
        brief = NicheDiscoveryBrief(
            interest=str(brief_value["interest"]),
            audience=str(brief_value["audience"]),
            language=str(brief_value.get("language") or "en"),
            regions=_string_tuple(brief_value.get("regions")),
            formats=_string_tuple(brief_value.get("formats")) or ("long_form",),
            horizon_days=int(brief_value.get("horizon_days", 180)),
            constraints=_string_tuple(brief_value.get("constraints")),
        )
        angles = tuple(_angle_from_mapping(item) for item in value.get("angles", ()))
        return NicheDiscoveryReport(
            run_id=str(value["run_id"]),
            status=str(value["status"]),
            brief=brief,
            angles=angles,
            generated_at=str(value["generated_at"]),
            expires_at=_optional_string(value.get("expires_at")),
            analysis_mode=str(value.get("analysis_mode") or "catalog"),
            recommendation_basis=str(value.get("recommendation_basis") or ""),
            recommended_angle_id=_optional_string(value.get("recommended_angle_id")),
            alternative_angle_ids=_string_tuple(value.get("alternative_angle_ids")),
            rationale=str(value.get("rationale") or ""),
            unknowns=_string_tuple(value.get("unknowns")),
            warnings=_string_tuple(value.get("warnings")),
            scan_id=_optional_string(value.get("scan_id")),
            catalog_path=_optional_string(value.get("catalog_path")),
            agent_trace=(value.get("agent_trace") if isinstance(value.get("agent_trace"), dict) else {}),
            creator_selection_required=bool(value.get("creator_selection_required", True)),
            schema_version=int(value.get("schema_version", 1)),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise NicheDiscoveryStoreError(f"malformed niche report {path}: {exc}") from exc


def _angle_from_mapping(value: Any) -> NicheAngle:
    if not isinstance(value, dict):
        raise TypeError("niche angles must be objects")
    return NicheAngle(
        angle_id=str(value["angle_id"]),
        name=str(value["name"]),
        niche=str(value["niche"]),
        target_audience=str(value["target_audience"]),
        channel_promise=str(value["channel_promise"]),
        differentiation=str(value["differentiation"]),
        seed_queries=_string_tuple(value.get("seed_queries")),
        content_pillars=_string_tuple(value.get("content_pillars")),
        first_video_ideas=_string_tuple(value.get("first_video_ideas")),
        suggested_channel_names=_string_tuple(value.get("suggested_channel_names")),
        production_format=str(value["production_format"]),
        production_fit=str(value["production_fit"]),
        risks=_string_tuple(value.get("risks")),
        evidence_record_ids=_string_tuple(value.get("evidence_record_ids")),
        evidence_summary=str(value.get("evidence_summary") or ""),
        unknowns=_string_tuple(value.get("unknowns")),
    )


def _write_json_atomic(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temporary.write_text(
        json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def _string_tuple(value: Any) -> tuple[str, ...]:
    if not isinstance(value, (list, tuple)):
        return ()
    return tuple(str(item) for item in value if isinstance(item, str) and item.strip())


def _optional_string(value: Any) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None
