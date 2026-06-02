from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from obify.core.cache_maintenance import CACHE_AREAS
from obify.core.operations import OperationEvent, read_operation_events
from obify.core.stages import inspect_stage_dag
from obify.generation.report import load_generation_usage_report


OPERATIONS_REPORT_VERSION = 1


@dataclass(frozen=True)
class CacheAreaStatus:
    name: str
    path: str
    exists: bool
    files: int
    dirs: int
    bytes: int
    retention: str
    clean_command: str


@dataclass(frozen=True)
class BudgetStatus:
    name: str
    configured: bool
    estimated_total_usd: float | None
    limit_usd: float | None
    within_limit: bool | None
    detail: str


@dataclass(frozen=True)
class ResearchOpsStatus:
    raw_exists: bool
    dossier_exists: bool
    cost_exists: bool
    estimated_total_usd: float | None
    failures: tuple[str, ...]
    open_questions: int | None
    conflicts: int | None


@dataclass(frozen=True)
class OperationsReport:
    video_dir: Path
    ok: bool
    created_at: str
    stage_ok: bool
    stage_next_command: str | None
    budgets: tuple[BudgetStatus, ...]
    research: ResearchOpsStatus
    cache: tuple[CacheAreaStatus, ...]
    recent_events: tuple[OperationEvent, ...]
    issues: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": OPERATIONS_REPORT_VERSION,
            "created_at": self.created_at,
            "video_dir": str(self.video_dir),
            "ok": self.ok,
            "stage_ok": self.stage_ok,
            "stage_next_command": self.stage_next_command,
            "budgets": [asdict(item) for item in self.budgets],
            "research": asdict(self.research),
            "cache": [asdict(item) for item in self.cache],
            "recent_events": [asdict(item) for item in self.recent_events],
            "issues": list(self.issues),
        }


def default_operations_report_path(video_dir: Path) -> Path:
    return Path(video_dir) / "cache" / "ops" / "report.json"


def inspect_operations(
    video_dir: Path,
    *,
    generation_budget_usd: float | None = None,
    recent_event_limit: int = 20,
) -> OperationsReport:
    root = Path(video_dir)
    stage_report = inspect_stage_dag(root)
    budgets = (_generation_budget(root, generation_budget_usd),)
    research = _research_status(root)
    cache = tuple(_cache_area(root, name, relative) for name, relative in sorted(CACHE_AREAS.items()))
    events = tuple(read_operation_events(root)[-recent_event_limit:])
    issues = [
        issue
        for issue in (
            None if stage_report.ok else f"stage DAG is not current; next: {stage_report.next_command}",
            *_budget_issues(budgets),
            *_research_issues(research),
        )
        if issue
    ]
    return OperationsReport(
        video_dir=root,
        ok=not issues,
        created_at=datetime.now(timezone.utc).isoformat(),
        stage_ok=stage_report.ok,
        stage_next_command=stage_report.next_command,
        budgets=budgets,
        research=research,
        cache=cache,
        recent_events=events,
        issues=tuple(issues),
    )


def write_operations_report(report: OperationsReport, path: Path | None = None) -> Path:
    target = path or default_operations_report_path(report.video_dir)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(target.suffix + ".tmp")
    temporary.write_text(
        json.dumps(report.to_dict(), indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    temporary.replace(target)
    return target


def _generation_budget(video_dir: Path, limit_usd: float | None) -> BudgetStatus:
    try:
        usage = load_generation_usage_report(video_dir)
    except FileNotFoundError:
        return BudgetStatus(
            name="generation",
            configured=limit_usd is not None,
            estimated_total_usd=None,
            limit_usd=limit_usd,
            within_limit=None,
            detail="cache/generation/summary.json is missing",
        )
    total = round(float(usage.estimated_total_usd), 6)
    within_limit = None if limit_usd is None else total <= limit_usd
    if limit_usd is None:
        detail = f"estimated generation spend {total:.2f}; no budget limit supplied"
    elif within_limit:
        detail = f"estimated generation spend {total:.2f} is within {limit_usd:.2f}"
    else:
        detail = f"estimated generation spend {total:.2f} exceeds {limit_usd:.2f}"
    return BudgetStatus(
        name="generation",
        configured=limit_usd is not None,
        estimated_total_usd=total,
        limit_usd=limit_usd,
        within_limit=within_limit,
        detail=detail,
    )


def _research_status(video_dir: Path) -> ResearchOpsStatus:
    research_dir = video_dir / "cache" / "research"
    costs = _read_json(research_dir / "costs.json")
    raw = _read_json(research_dir / "raw.json")
    dossier = _read_json(research_dir / "dossier.json")
    failures: list[str] = []
    for payload in (raw, costs):
        failures.extend(_failure_messages(payload))
    return ResearchOpsStatus(
        raw_exists=(research_dir / "raw.json").exists(),
        dossier_exists=(research_dir / "dossier.json").exists(),
        cost_exists=(research_dir / "costs.json").exists(),
        estimated_total_usd=_estimated_cost(costs),
        failures=tuple(dict.fromkeys(failures)),
        open_questions=(
            len(dossier.get("open_questions", []))
            if isinstance(dossier.get("open_questions"), list)
            else None
        ),
        conflicts=(
            len(dossier.get("conflicts", []))
            if isinstance(dossier.get("conflicts"), list)
            else None
        ),
    )


def _cache_area(video_dir: Path, name: str, relative: Path) -> CacheAreaStatus:
    path = video_dir / relative
    files, dirs, size = _tree_size(path)
    return CacheAreaStatus(
        name=name,
        path=str(relative),
        exists=path.exists(),
        files=files,
        dirs=dirs,
        bytes=size,
        retention=_retention_policy(name),
        clean_command=f"obify cache clean {video_dir} --{name}",
    )


def _tree_size(path: Path) -> tuple[int, int, int]:
    if not path.exists():
        return 0, 0, 0
    if path.is_file():
        return 1, 0, path.stat().st_size
    files = 0
    dirs = 1
    size = 0
    for child in path.rglob("*"):
        if child.is_file():
            files += 1
            size += child.stat().st_size
        elif child.is_dir():
            dirs += 1
    return files, dirs, size


def _retention_policy(name: str) -> str:
    if name == "generation":
        return "keep until final render is approved; clean to force asset regeneration"
    if name == "planning":
        return "keep while script.md is under review; clean after major script rewrites"
    if name == "render":
        return "keep latest render summary and renderer cache until QA passes"
    if name == "qa":
        return "keep release QA and publishability reports for audit"
    if name == "ops":
        return "keep operation logs and reports for release traceability"
    return "keep while referenced by stage DAG"


def _read_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"error": f"could not read {path.name}"}
    return data if isinstance(data, dict) else {"error": f"{path.name} is not an object"}


def _failure_messages(payload: dict[str, Any]) -> list[str]:
    messages: list[str] = []
    for key in ("error", "failure", "message"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            messages.append(value.strip())
    failures = payload.get("failures")
    if isinstance(failures, list):
        for item in failures:
            if isinstance(item, str) and item.strip():
                messages.append(item.strip())
            elif isinstance(item, dict):
                message = item.get("message") or item.get("error")
                if isinstance(message, str) and message.strip():
                    messages.append(message.strip())
    return messages


def _estimated_cost(payload: dict[str, Any]) -> float | None:
    for key in ("estimated_total_usd", "total_usd", "cost_usd"):
        value = payload.get(key)
        if isinstance(value, (int, float)):
            return round(float(value), 6)
    return None


def _budget_issues(budgets: tuple[BudgetStatus, ...]) -> tuple[str, ...]:
    return tuple(item.detail for item in budgets if item.within_limit is False)


def _research_issues(research: ResearchOpsStatus) -> tuple[str, ...]:
    if research.failures:
        return tuple(f"research failure: {message}" for message in research.failures)
    return ()
