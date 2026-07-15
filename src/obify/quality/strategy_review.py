from __future__ import annotations

from typing import Any

from obify.domain import ReviewFinding, StrategyQualityReport


def strategy_quality_from_state_artifacts(
    artifacts: dict[str, Any],
) -> StrategyQualityReport | None:
    report = artifacts.get("strategy_quality_report")
    return report if isinstance(report, StrategyQualityReport) else None


def strategy_quality_review_findings(
    report: StrategyQualityReport | None,
) -> tuple[ReviewFinding, ...]:
    if report is None:
        return ()
    return tuple(
        ReviewFinding(
            severity="warning",
            category="publishability",
            message=f"Strategy {item.dimension.replace('_', ' ')}: {item.message}",
            fix_hint=item.recommendation,
        )
        for item in report.findings
        if item.severity == "warning"
    )
