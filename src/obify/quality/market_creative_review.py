from __future__ import annotations

from typing import Any

from obify.domain import ReviewFinding
from obify.domain.market_creative import MarketCreativeStrategy
from obify.intelligence.market.analysis.creative_strategy import normalized_title_fingerprint
from obify.pipeline.contracts.state import PipelineState


def market_creative_strategy_from_state(
    state: PipelineState,
) -> MarketCreativeStrategy | None:
    value = state.artifacts.get("market_creative_strategy")
    return value if isinstance(value, MarketCreativeStrategy) else None


def market_creative_review_findings(
    state: PipelineState,
) -> tuple[ReviewFinding, ...]:
    """Verify Phase 26 trace continuity and deterministic no-copying rules."""

    market = market_creative_strategy_from_state(state)
    if market is None:
        return ()
    findings: list[ReviewFinding] = []
    consumers = (
        ("Production brief", state.production_brief),
        ("Retention plan", state.retention),
        ("Script", state.script),
        ("Visual plan", state.assets),
        ("Publish package", state.publish_package),
    )
    for label, artifact in consumers:
        if artifact is None:
            continue
        metadata = getattr(artifact, "metadata", None)
        payload = metadata.get("episode_strategy") if isinstance(metadata, dict) else None
        nested = payload.get("market_creative_strategy") if isinstance(payload, dict) else None
        strategy_id = nested.get("strategy_id") if isinstance(nested, dict) else None
        if strategy_id != market.strategy_id:
            findings.append(
                ReviewFinding(
                    severity="error",
                    category="publishability",
                    message=f"{label} lost the selected market creative strategy trace.",
                    fix_hint="Regenerate this artifact from the current selected opportunity.",
                )
            )
    final_title = _final_title(state)
    title_fingerprints = {item.title_fingerprint for item in market.references}
    if final_title and normalized_title_fingerprint(final_title) in title_fingerprints:
        findings.append(
            ReviewFinding(
                severity="error",
                category="publishability",
                message="Final title exactly matches a normalized public reference title.",
                fix_hint="Rewrite the title around the channel-specific promise and differentiation.",
            )
        )
    if not market.counter_evidence:
        findings.append(
            ReviewFinding(
                severity="warning",
                category="editorial",
                message="Selected market bundle contains no recorded counter-evidence.",
                fix_hint="Use independent research to test the leading market interpretation.",
            )
        )
    return tuple(findings)


def market_creative_review_summary(state: PipelineState) -> dict[str, Any]:
    market = market_creative_strategy_from_state(state)
    findings = market_creative_review_findings(state)
    if market is None:
        return {
            "status": "not_applicable",
            "strategy_id": "",
            "finding_count": 0,
        }
    return {
        "status": "blocked"
        if any(item.severity == "error" for item in findings)
        else "advisory"
        if findings
        else "aligned",
        "strategy_id": market.strategy_id,
        "market_decision_id": market.market_decision_id,
        "evidence_bundle_id": market.evidence_bundle_id,
        "reference_count": len(market.references),
        "finding_count": len(findings),
        "no_copying_required": True,
    }


def _final_title(state: PipelineState) -> str:
    if state.publish_package is not None:
        return state.publish_package.title
    if state.production_brief is not None:
        return state.production_brief.title
    if state.script is not None:
        return state.script.title
    return ""
