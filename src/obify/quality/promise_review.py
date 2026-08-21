from __future__ import annotations

from typing import Any

from obify.domain import ReviewFinding
from obify.pipeline.shared.creative_brief import promise_alignment_payload
from obify.pipeline.contracts.state import PipelineState
from obify.pipeline.stages.plan.strategy.handoff import episode_strategy_from_state


def build_promise_review(state: PipelineState) -> dict[str, Any]:
    promise = promise_alignment_payload(state.production_brief)
    if not promise:
        return {
            "status": "not_configured",
            "summary": "No production creative brief was available for promise alignment review.",
            "findings": (),
        }

    checks = {
        "script": _script_hits(state, promise),
        "visuals": _visual_hits(state, promise),
        "publisher": _publisher_hits(state, promise),
    }
    strategy = episode_strategy_from_state(state)
    strategy_checks = _strategy_trace_checks(state, strategy.opportunity_id) if strategy else {}
    missing = tuple(name for name, passed in checks.items() if not passed)
    missing_strategy = tuple(
        f"strategy_{name}" for name, passed in strategy_checks.items() if not passed
    )
    missing = (*missing, *missing_strategy)
    status = "aligned" if not missing else "advisory"
    summary = (
        "Script, visuals, and publisher metadata carry the same viewer promise."
        if status == "aligned"
        else f"Promise alignment is thin in: {', '.join(missing)}."
    )
    findings = tuple(_finding_for_missing(name) for name in missing)
    return {
        "status": status,
        "summary": summary,
        "promise": promise,
        "checks": checks,
        "strategy_opportunity_id": strategy.opportunity_id if strategy else None,
        "strategy_checks": strategy_checks,
        "missing": missing,
        "findings": findings,
    }


def promise_review_findings(report: dict[str, Any]) -> tuple[ReviewFinding, ...]:
    return tuple(item for item in report.get("findings") or () if isinstance(item, ReviewFinding))


def _strategy_trace_checks(state: PipelineState, opportunity_id: str) -> dict[str, bool]:
    return {
        "production_brief": _metadata_opportunity_id(state.production_brief) == opportunity_id,
        "retention": _metadata_opportunity_id(state.retention) == opportunity_id,
        "script": _metadata_opportunity_id(state.script) == opportunity_id,
        "visuals": _metadata_opportunity_id(state.assets) == opportunity_id,
        "publisher": _metadata_opportunity_id(state.publish_package) == opportunity_id,
    }


def _metadata_opportunity_id(value: Any) -> str | None:
    metadata = getattr(value, "metadata", None)
    if not isinstance(metadata, dict):
        return None
    opportunity_id = metadata.get("strategy_opportunity_id")
    return _clean_text(opportunity_id) or None


def _script_hits(state: PipelineState, promise: dict[str, str]) -> bool:
    if state.script is None:
        return False
    metadata = state.script.metadata if isinstance(state.script.metadata, dict) else {}
    if isinstance(metadata.get("promise_alignment"), dict):
        return True
    text = " ".join(
        str(value or "")
        for segment in state.script.segments
        for value in (
            segment.text,
            segment.metadata.get("visual_anchor") if isinstance(segment.metadata, dict) else None,
        )
    )
    return _contains_any_promise_token(text, promise)


def _visual_hits(state: PipelineState, promise: dict[str, str]) -> bool:
    if state.assets is None:
        return False
    if isinstance(state.assets.metadata.get("promise_alignment"), dict):
        return True
    for request in state.assets.requests:
        if isinstance(request.metadata.get("promise_alignment"), dict):
            return True
        if _contains_any_promise_token(" ".join((request.prompt, str(request.metadata.get("visual_brief") or ""))), promise):
            return True
    return False


def _publisher_hits(state: PipelineState, promise: dict[str, str]) -> bool:
    if state.publish_package is None:
        return False
    package = state.publish_package
    strategy = package.metadata.get("publisher_strategy") if isinstance(package.metadata, dict) else None
    if isinstance(strategy, dict) and any(_clean_text(strategy.get(key)) for key in ("viewer_promise", "click_trigger", "title_thumbnail_pairing")):
        return True
    text = " ".join(
        (
            package.title,
            package.description,
            " ".join(package.alternate_titles),
            " ".join(concept.overlay_text for concept in package.thumbnail_concepts),
            " ".join(concept.visual_direction for concept in package.thumbnail_concepts),
        )
    )
    return _contains_any_promise_token(text, promise)


def _contains_any_promise_token(text: str, promise: dict[str, str]) -> bool:
    haystack = _clean_text(text).lower()
    if not haystack:
        return False
    needles = {
        token
        for value in promise.values()
        for token in _meaningful_tokens(value)
    }
    return any(token in haystack for token in needles)


def _meaningful_tokens(value: str) -> tuple[str, ...]:
    stopwords = {"about", "after", "before", "from", "that", "their", "them", "this", "what", "when", "where", "with", "viewer"}
    tokens = []
    for raw in _clean_text(value).lower().replace("$", " $").split():
        token = raw.strip(".,:;!?()[]{}\"'")
        if len(token) < 4 and not token.startswith("$"):
            continue
        if token in stopwords:
            continue
        tokens.append(token)
    return tuple(dict.fromkeys(tokens))


def _finding_for_missing(name: str) -> ReviewFinding:
    labels = {
        "script": "Script does not visibly carry the production viewer promise.",
        "visuals": "Visual requests do not visibly carry the production visual click object or promise.",
        "publisher": "Publish package does not visibly carry the production viewer promise.",
        "strategy_production_brief": "Production brief lost the selected opportunity trace.",
        "strategy_retention": "Retention plan lost the selected opportunity trace.",
        "strategy_script": "Script plan lost the selected opportunity trace.",
        "strategy_visuals": "Visual plan lost the selected opportunity trace.",
        "strategy_publisher": "Publish package lost the selected opportunity trace.",
    }
    hints = {
        "script": "Review the opening and payoff so the narration answers what the viewer clicked for.",
        "visuals": "Make an early visual request include the visual click object or evidence object.",
        "publisher": "Tighten title, thumbnail concept, or packaging strategy around the same promise.",
        "strategy_production_brief": "Reapply EpisodeStrategyBrief before creative planning.",
        "strategy_retention": "Carry the selected opportunity ID into retention metadata.",
        "strategy_script": "Carry the selected opportunity ID into script metadata.",
        "strategy_visuals": "Carry the selected opportunity ID into visual-plan metadata.",
        "strategy_publisher": "Carry the selected opportunity ID into publish-package metadata.",
    }
    return ReviewFinding(
        severity="warning",
        category="publishability",
        message=labels.get(name, "Promise alignment is thin."),
        fix_hint=hints.get(name, "Keep the package, script, and visuals pointed at the same viewer promise."),
    )


def _clean_text(value: Any) -> str:
    return " ".join(str(value or "").split()).strip()
